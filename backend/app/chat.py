import datetime as dt
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from . import models, safety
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
    for fid in _friend_ids(db, me.id):
        if fid in hidden:
            continue
        friend = db.get(models.User, fid)
        deleted = bool(friend and friend.role == "deleted")
        if not deleted and not _usable(db, friend):
            continue
        last = (
            db.query(models.Message)
            .filter(or_(
                and_(models.Message.sender_id == me.id, models.Message.receiver_id == fid),
                and_(models.Message.sender_id == fid, models.Message.receiver_id == me.id),
            ))
            .order_by(models.Message.id.desc()).first()
        )
        last_out = None
        if last:
            last_out = {
                "from": last.sender_id, "type": last.type, "ts": iso(last.created_at),
                "text": last.content[:80] if last.type == "text" else "",
            }
        out.append({**user_out(friend), "email": "", "deleted": deleted, "lastMessage": last_out})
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


@router.post("/friends/{friend_id}")
def add_friend(friend_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if friend_id == me.id:
        raise HTTPException(400, "You can't add yourself.")
    friend = db.get(models.User, friend_id)
    if not _usable(db, friend) or safety.is_blocked(db, me.id, friend_id):
        raise HTTPException(404, "User not found.")      # same answer, so a block isn't revealed
    a, b = _pair(me.id, friend_id)
    if not db.get(models.Friendship, (a, b)):
        db.add(models.Friendship(user_a=a, user_b=b))
        db.commit()
    return {"message": f"You're now connected with {friend.name}."}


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
    return {"friends": _friends_payload(db, me), "messages": messages, "suspendedUntil": iso(until)}


@router.get("/chat/{friend_id}/messages")
def history(friend_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_friend(db, me, friend_id, allow_deleted=True)
    return _messages(db, me.id, friend_id, 0)


@router.post("/chat/{friend_id}/messages")
def send(
    friend_id: str,
    p: SendIn,
    me: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_friend(db, me, friend_id)

    until = _chat_suspended_until(db, me.id)
    if until:
        raise HTTPException(423, {"message": "You're temporarily suspended from chat.", "suspendedUntil": iso(until)})

    content = p.content
    if p.type == "text":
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
    elif p.type == "gif":
        if not content.startswith("data:image/") or len(content) > MAX_GIF:
            raise HTTPException(422, "Invalid sticker.")
    else:  # voice
        if not content.startswith("data:audio/") or len(content) > MAX_VOICE:
            raise HTTPException(422, "Voice message is too long or invalid (max about 30 seconds).")

    msg = models.Message(sender_id=me.id, receiver_id=friend_id, type=p.type, content=content)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return _msg_out(msg)
