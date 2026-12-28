import datetime as dt
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session

from . import models, safety, push
from .database import get_db
from .deps import account_block_reason, get_current_user, iso, user_out
from .moderation import violates

router = APIRouter()

MAX_TEXT = 2000
MAX_GIF = 30_000          # characters of data URL (stickers are small SVGs)
MAX_VOICE = 450_000       # characters of data URL (about 30 s of low-bitrate audio)
STRIKES_BEFORE_SUSPENSION = 3
CHAT_SUSPENSION = dt.timedelta(minutes=30)
HISTORY_LIMIT = 100
REREQUEST_AFTER = dt.timedelta(days=7)    # a declined student may be asked again after this
MAX_PENDING_OUT = 30                      # requests one student can have waiting at once


class SendIn(BaseModel):
    type: Literal["text", "gif", "voice"]
    content: str


# ------------------------------- helpers -------------------------------

def _pair(a: str, b: str):
    return (a, b) if a < b else (b, a)


def _friend_ids(db: Session, me: str) -> list:
    rows = db.query(models.Friendship).filter(
        or_(models.Friendship.user_a == me, models.Friendship.user_b == me)
    ).all()
    return [r.user_b if r.user_a == me else r.user_a for r in rows]


def _usable(db: Session, user: Optional[models.User]) -> bool:
    """A friend we can still talk to: a student whose account is in good standing."""
    return bool(user and user.role == "student" and user.is_verified
                and account_block_reason(user, db) is None)


def _require_friend(db: Session, me: models.User, friend_id: str, allow_deleted: bool = False) -> models.User:
    a, b = _pair(me.id, friend_id)
    is_friend = db.get(models.Friendship, (a, b))
    friend = db.get(models.User, friend_id)
    if not is_friend:
        raise HTTPException(403, "You can only message people on your friends list.")
    if safety.is_blocked(db, me.id, friend_id):
        raise HTTPException(403, "You can't message this student.")
    if not _usable(db, friend):
        # A deleted student's chat can still be READ by the friend, just not replied to.
        if not (allow_deleted and friend and friend.role == "deleted"):
            raise HTTPException(404, "This user is no longer available.")
    return friend


def _msg_out(m: models.Message) -> dict:
    return {"id": m.id, "from": m.sender_id, "to": m.receiver_id,
            "type": m.type, "content": m.content, "ts": iso(m.created_at)}


def _chat_suspended_until(db: Session, user_id: str) -> Optional[dt.datetime]:
    pen = db.get(models.ChatPenalty, user_id)
    if pen and pen.suspended_until and pen.suspended_until > models.utcnow():
        return pen.suspended_until
    return None


def _friends_payload(db: Session, me: models.User) -> list:
    out = []
    hidden = safety.blocked_with(db, me.id)          # blocked either way: gone from the list, chat kept
    ids = set(_friend_ids(db, me.id)) - hidden
    if not ids:
        return []
    # Batch previews and unread counts instead of querying each friend separately.
    m = models.Message
    peer = case((m.sender_id == me.id, m.receiver_id), else_=m.sender_id)
    latest = db.query(func.max(m.id)).filter(or_(
        m.sender_id == me.id, m.receiver_id == me.id)).group_by(peer)
    previews = {other: msg for other, msg in db.query(peer, m).filter(m.id.in_(latest))}
    unread = dict(db.query(m.sender_id, func.count(m.id))
                  .join(models.UnreadMessage, models.UnreadMessage.message_id == m.id)
                  .filter(m.receiver_id == me.id).group_by(m.sender_id).all())
    for friend in db.query(models.User).filter(models.User.id.in_(ids)).order_by(models.User.id):
        fid = friend.id
        deleted = friend.role == "deleted"
        if not deleted and not _usable(db, friend):
            continue
        last = previews.get(fid)
        last_out = None
        if last:
            last_out = {
                "from": last.sender_id, "type": last.type, "ts": iso(last.created_at),
                "text": last.content[:80] if last.type == "text" else "",
            }
        out.append({**user_out(friend), "email": "", "deleted": deleted, "lastMessage": last_out,
                    "unreadCount": unread.get(fid, 0)})
    out.sort(key=lambda f: (f["lastMessage"] or {}).get("ts") or "", reverse=True)
    return out


def _messages(db: Session, me: str, friend_id: str, after: int) -> list:
    q = db.query(models.Message).filter(or_(
        and_(models.Message.sender_id == me, models.Message.receiver_id == friend_id),
        and_(models.Message.sender_id == friend_id, models.Message.receiver_id == me),
    ))
    if after > 0:
        rows = q.filter(models.Message.id > after).order_by(models.Message.id.asc()).limit(200).all()
    else:
        rows = list(reversed(q.order_by(models.Message.id.desc()).limit(HISTORY_LIMIT).all()))
    return [_msg_out(m) for m in rows]


# ------------------------------- friends -------------------------------

@router.get("/friends")
def list_friends(me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _friends_payload(db, me)


def _requests_payload(db: Session, me: models.User, include_study=False) -> dict:
    """Pending requests TO me (full cards) and the ids I have asked (pending or quietly declined:
    a declined request looks the same to its sender)."""
    hidden = safety.blocked_with(db, me.id)
    incoming = []
    rows = (db.query(models.FriendRequest)
            .filter(models.FriendRequest.receiver_id == me.id, models.FriendRequest.status == "pending")
            .order_by(models.FriendRequest.created_at.desc()).all())
    for r in rows:
        u = db.get(models.User, r.sender_id)
        if r.sender_id in hidden or not _usable(db, u):
            continue
        incoming.append({**user_out(u), "email": "", "ts": iso(r.created_at)})
    outgoing = [r.receiver_id for r in db.query(models.FriendRequest)
                .filter(models.FriendRequest.sender_id == me.id).all() if r.receiver_id not in hidden]
    if not include_study:
        return {"incoming": incoming, "outgoing": outgoing}
    invitations = (db.query(models.StudyRoom.starts, models.StudyRoom.minutes)
                   .join(models.RoomMember, models.RoomMember.room_id == models.StudyRoom.id)
                   .join(models.User, models.User.id == models.StudyRoom.host)
                   .filter(models.RoomMember.user_id == me.id, models.RoomMember.joined.is_(False),
                           models.User.status == "active", ~models.StudyRoom.host.in_(hidden)))
    now = models.utcnow()
    count = sum(1 for start, minutes in invitations
                if not start or start + dt.timedelta(minutes=minutes) > now)
    return {"incoming": incoming, "outgoing": outgoing, "studyInvites": count}


def _connect(db: Session, x: str, y: str):
    a, b = _pair(x, y)
    if not db.get(models.Friendship, (a, b)):
        db.add(models.Friendship(user_a=a, user_b=b))


@router.get("/friends/requests")
def list_requests(me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _requests_payload(db, me)


@router.post("/friends/{friend_id}")
def add_friend(friend_id: str, tasks: BackgroundTasks, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Send a friend request. (If they already asked me, this simply accepts.)"""
    if friend_id == me.id:
        raise HTTPException(400, "You can't add yourself.")
    friend = db.get(models.User, friend_id)
    if not _usable(db, friend) or safety.is_blocked(db, me.id, friend_id):
        raise HTTPException(404, "User not found.")      # same answer, so a block isn't revealed
    a, b = _pair(me.id, friend_id)
    if db.get(models.Friendship, (a, b)):
        return {"status": "friends", "message": f"You're already connected with {friend.name}."}

    # They already asked me: asking back means yes.
    theirs = db.get(models.FriendRequest, (friend_id, me.id))
    if theirs and theirs.status == "pending":
        _connect(db, me.id, friend_id)
        db.delete(theirs)
        db.commit()
        return {"status": "friends", "message": f"You're now connected with {friend.name}."}

    mine = db.get(models.FriendRequest, (me.id, friend_id))
    now = models.utcnow()
    if mine:
        if mine.status == "declined" and now - (mine.responded_at or mine.created_at) >= REREQUEST_AFTER:
            mine.status, mine.created_at, mine.responded_at = "pending", now, None
            db.commit()
            tasks.add_task(push.notify, me.id, [friend_id], "request")
        # still pending, or declined recently: same quiet answer, nothing changes
    else:
        pending = db.query(models.FriendRequest).filter(
            models.FriendRequest.sender_id == me.id, models.FriendRequest.status == "pending").count()
        if pending >= MAX_PENDING_OUT:
            raise HTTPException(429, f"You have {MAX_PENDING_OUT} requests waiting. Wait for answers before asking more people.")
        db.add(models.FriendRequest(sender_id=me.id, receiver_id=friend_id))
        db.commit()
        tasks.add_task(push.notify, me.id, [friend_id], "request")
    return {"status": "requested", "message": f"Request sent to {friend.name}."}


@router.post("/friends/requests/{sender_id}/accept")
def accept_request(sender_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    req = db.get(models.FriendRequest, (sender_id, me.id))
    sender = db.get(models.User, sender_id)
    if not req or req.status != "pending" or not _usable(db, sender) or safety.is_blocked(db, me.id, sender_id):
        raise HTTPException(404, "This request is no longer available.")
    _connect(db, me.id, sender_id)
    db.delete(req)
    db.commit()
    return {"message": f"You're now connected with {sender.name}."}


@router.post("/friends/requests/{sender_id}/decline")
def decline_request(sender_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    req = db.get(models.FriendRequest, (sender_id, me.id))
    if req and req.status == "pending":
        req.status, req.responded_at = "declined", models.utcnow()   # the sender is not told
        db.commit()
    return {"message": "Request declined."}


@router.delete("/friends/requests/{receiver_id}")
def cancel_request(receiver_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Withdraw a request I sent. A cancelled request leaves no trace, so I may ask again."""
    req = db.get(models.FriendRequest, (me.id, receiver_id))
    if req and req.status == "pending":
        db.delete(req)
        db.commit()
    return {"message": "Request cancelled."}


# -------------------------------- chat --------------------------------

@router.get("/chat/poll")
def poll(
    friend: Optional[str] = None,
    after: int = Query(default=0, ge=0),
    me: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One call refreshes everything the chat screen shows."""
    messages = []
    if friend:
        a, b = _pair(me.id, friend)
        if db.get(models.Friendship, (a, b)) and not safety.is_blocked(db, me.id, friend):
            messages = _messages(db, me.id, friend, after)
    until = _chat_suspended_until(db, me.id)
    return {"friends": _friends_payload(db, me), "messages": messages, "suspendedUntil": iso(until),
            "requests": _requests_payload(db, me, include_study=True)}


@router.get("/chat/{friend_id}/messages")
def history(friend_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_friend(db, me, friend_id, allow_deleted=True)
    return _messages(db, me.id, friend_id, 0)


@router.post("/chat/{friend_id}/read")
def mark_read(friend_id: str, through: int = Query(gt=0, le=2**63 - 1),
              me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_friend(db, me, friend_id, allow_deleted=True)
    received = db.query(models.Message.id).filter(
        models.Message.receiver_id == me.id, models.Message.sender_id == friend_id,
        models.Message.id <= through)
    db.query(models.UnreadMessage).filter(
        models.UnreadMessage.message_id.in_(received)).delete(synchronize_session=False)
    db.commit()
    return {"through": through}


def check_chat_access(db, me):
    until = _chat_suspended_until(db, me.id)
    if until:
        raise HTTPException(423, {"message": "You're temporarily suspended from chat.", "suspendedUntil": iso(until)})


def moderate_text(db, me, content):
    content = content.strip()
    if not content:
        raise HTTPException(422, "Message is empty.")
    if len(content) > MAX_TEXT:
        raise HTTPException(422, f"Message is too long (max {MAX_TEXT} characters).")
    if violates(content):
        pen = db.get(models.ChatPenalty, me.id) or models.ChatPenalty(user_id=me.id, violations=0)
        pen.violations += 1
        suspended_until = None
        if pen.violations >= STRIKES_BEFORE_SUSPENSION:
            pen.suspended_until = models.utcnow() + CHAT_SUSPENSION
            pen.violations = 0
            suspended_until = pen.suspended_until
        db.add(pen)
        db.commit()
        raise HTTPException(422, {
            "message": "Your message does not meet our system guidelines",
            "violation": True,
            "suspendedUntil": iso(suspended_until),
        })
    return content


@router.post("/chat/{friend_id}/messages")
def send(
    friend_id: str,
    p: SendIn,
    tasks: BackgroundTasks,
    me: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_friend(db, me, friend_id)

    check_chat_access(db, me)
    content = p.content
    if p.type == "text":
        content = moderate_text(db, me, content)
    elif p.type == "gif":
        if not content.startswith("data:image/") or len(content) > MAX_GIF:
            raise HTTPException(422, "Invalid sticker.")
    else:  # voice
        if not content.startswith("data:audio/") or len(content) > MAX_VOICE:
            raise HTTPException(422, "Voice message is too long or invalid (max about 30 seconds).")

    msg = models.Message(sender_id=me.id, receiver_id=friend_id, type=p.type, content=content)
    db.add(msg)
    db.flush()
    db.add(models.UnreadMessage(message_id=msg.id))
    db.commit()
    tasks.add_task(push.notify, me.id, [friend_id], "message")
    db.refresh(msg)
    return _msg_out(msg)
