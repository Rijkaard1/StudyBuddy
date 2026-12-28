"""Invite-only study sessions and ongoing group rooms."""
import datetime as dt
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy.orm import Session

from . import chat, safety, push
from .database import get_db
from .deps import get_current_user, iso
from .models import RoomMember, RoomPost, StudyRoom, User, utcnow

router = APIRouter(prefix="/rooms")


class RoomIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    friends: list[str] = Field(min_length=1, max_length=11)
    starts: Optional[AwareDatetime] = None
    minutes: Optional[int] = Field(default=None, ge=15, le=480)
    place: str = Field(default="", max_length=120)


class PostIn(BaseModel):
    content: str


def student(me: User = Depends(get_current_user)):
    if me.role != "student":
        raise HTTPException(403, "Study rooms are for students.")
    return me


def remove_rooms(db, ids):
    # Explicit deletes also work with SQLite foreign-key enforcement disabled.
    if ids:
        for model in (RoomPost, RoomMember):
            db.query(model).filter(model.room_id.in_(ids)).delete(synchronize_session=False)
        db.query(StudyRoom).filter(StudyRoom.id.in_(ids)).delete(synchronize_session=False)


def access(db, me, rid, *, invitation=False):
    member = db.get(RoomMember, (rid, me.id))
    room = db.get(StudyRoom, rid)
    if (not room or not member or not (invitation or member.joined)
            or safety.is_blocked(db, me.id, room.host)
            or not chat._usable(db, db.get(User, room.host))):
        raise HTTPException(404, "This room is no longer available.")
    return room, member


def finished(room):
    return room.starts and room.starts + dt.timedelta(minutes=room.minutes) <= utcnow()


@router.post("")
def create(data: RoomIn, tasks: BackgroundTasks, me: User = Depends(student), db: Session = Depends(get_db)):
    chat.check_chat_access(db, me)
    title, place = data.title.strip(), data.place.strip()
    if "\x00" in title + place:
        raise HTTPException(422, "Invalid topic or meeting place.")
    if not title or me.id in data.friends or len(set(data.friends)) != len(data.friends):
        raise HTTPException(422, "Enter a title and choose distinct friends.")
    starts = None
    if data.starts:
        try:
            starts = data.starts.astimezone(dt.timezone.utc).replace(tzinfo=None)
            starts + dt.timedelta(minutes=data.minutes or 0)
        except OverflowError:
            raise HTTPException(422, "Choose a valid date.")
        if starts <= utcnow() or not data.minutes or not place:
            raise HTTPException(422, "Choose a future time, duration and meeting place.")
    elif data.minutes or place:
        raise HTTPException(422, "Add a start time for a scheduled session.")
    for fid in data.friends:
        chat._require_friend(db, me, fid)
    chat.moderate_text(db, me, title)
    if place:
        chat.moderate_text(db, me, place)
    room = StudyRoom(host=me.id, title=title, starts=starts, minutes=data.minutes, place=place)
    db.add(room)
    db.flush()
    rid = room.id
    db.add(RoomMember(room_id=rid, user_id=me.id, joined=True))
    db.add_all(RoomMember(room_id=rid, user_id=fid) for fid in data.friends)
    db.commit()
    tasks.add_task(push.notify, me.id, data.friends, "invitation")
    return {"id": rid}


@router.get("")
def rooms(me: User = Depends(student), db: Session = Depends(get_db)):
    hidden = safety.blocked_with(db, me.id)
    rows = (db.query(StudyRoom, RoomMember, User)
            .join(RoomMember, StudyRoom.id == RoomMember.room_id)
            .join(User, User.id == StudyRoom.host)
            .filter(RoomMember.user_id == me.id)
            .order_by(StudyRoom.id.desc()).all())
    return [{"id": room.id, "title": room.title, "host": host.name,
             "hosting": room.host == me.id, "joined": membership.joined,
             "starts": iso(room.starts), "minutes": room.minutes, "place": room.place}
            for room, membership, host in rows
            if host.id not in hidden and chat._usable(db, host)]


@router.post("/{rid}/join")
def join(rid: int, me: User = Depends(student), db: Session = Depends(get_db)):
    room, member = access(db, me, rid, invitation=True)
    if finished(room):
        raise HTTPException(409, "This session has ended.")
    member.joined = True
    db.commit()
    return {"id": rid}


@router.delete("/{rid}")
def leave(rid: int, me: User = Depends(student), db: Session = Depends(get_db)):
    room, member = access(db, me, rid, invitation=True)
    if room.host == me.id:
        remove_rooms(db, [rid])
    else:
        db.delete(member)
    db.commit()
    return {"id": rid}


@router.get("/{rid}")
def detail(rid: int, me: User = Depends(student), db: Session = Depends(get_db)):
    room, _ = access(db, me, rid)
    hidden = safety.blocked_with(db, me.id)
    people = (db.query(User.id, User.name, RoomMember.joined)
              .join(RoomMember, User.id == RoomMember.user_id)
              .filter(RoomMember.room_id == rid, User.status == "active")
              .order_by(User.name).all())
    posts = (db.query(RoomPost, User.name)
             .join(User, User.id == RoomPost.sender)
             .filter(RoomPost.room_id == rid, ~RoomPost.sender.in_(hidden))
             .order_by(RoomPost.id.desc()).limit(chat.HISTORY_LIMIT).all())
    return {"members": [{"name": name, "host": uid == room.host, "joined": joined}
                        for uid, name, joined in people
                        if uid not in hidden and (joined or me.id == room.host)],
            "posts": [{"id": p.id, "name": name, "mine": p.sender == me.id,
                       "text": p.content, "ts": iso(p.created_at)} for p, name in reversed(posts)]}


@router.post("/{rid}/messages")
def post(rid: int, data: PostIn, tasks: BackgroundTasks, me: User = Depends(student), db: Session = Depends(get_db)):
    room, _ = access(db, me, rid)
    if "\x00" in data.content:
        raise HTTPException(422, "Invalid message.")
    chat.check_chat_access(db, me)
    content = chat.moderate_text(db, me, data.content)
    db.add(RoomPost(room_id=rid, sender=me.id, content=content))
    hidden = safety.blocked_with(db, room.host)
    recipients = [uid for uid, in db.query(RoomMember.user_id).filter_by(room_id=rid, joined=True)
                  if uid not in hidden]
    db.commit()
    tasks.add_task(push.notify, me.id, recipients, "room")
    return {"sent": True}
