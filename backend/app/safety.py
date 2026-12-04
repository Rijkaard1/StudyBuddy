"""Blocking and reporting other students."""
import datetime as dt
import json
from typing import Literal, Set

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from . import models
from .database import get_db
from .deps import get_current_user

router = APIRouter()

REASONS = ("spam", "harassment", "inappropriate", "fake", "other")
MAX_REPORTS_PER_DAY = 5
EVIDENCE_MESSAGES = 10


# ------------------------------- helpers (also used by chat / routes) -------------------------------

def blocked_with(db: Session, me: str) -> Set[str]:
    """IDs that are hidden from `me`: people I blocked AND people who blocked me."""
    rows = db.query(models.Block).filter(
        or_(models.Block.blocker_id == me, models.Block.blocked_id == me)).all()
    return {r.blocked_id if r.blocker_id == me else r.blocker_id for r in rows}


def is_blocked(db: Session, a: str, b: str) -> bool:
    return db.query(models.Block).filter(or_(
        and_(models.Block.blocker_id == a, models.Block.blocked_id == b),
        and_(models.Block.blocker_id == b, models.Block.blocked_id == a),
    )).first() is not None


def _student(db: Session, user_id: str) -> models.User:
    u = db.get(models.User, user_id)
    if not u or u.role != "student" or not u.is_verified:
        raise HTTPException(404, "Student not found.")
    return u


# ------------------------------- blocking -------------------------------

@router.get("/blocks")
def my_blocks(me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(models.Block).filter(models.Block.blocker_id == me.id).order_by(models.Block.created_at.desc()).all()
    out = []
    for r in rows:
        u = db.get(models.User, r.blocked_id)
        if u:
            out.append({"id": u.id, "name": u.name, "major": u.major, "avatar": u.avatar})
    return out


@router.post("/blocks/{user_id}")
def block(user_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user_id == me.id:
        raise HTTPException(400, "You can't block yourself.")
    target = _student(db, user_id)
    if not db.get(models.Block, (me.id, target.id)):
        db.add(models.Block(blocker_id=me.id, blocked_id=target.id))
    # Requests between the two go away (blocking someone also clears what they asked of you).
    db.query(models.FriendRequest).filter(or_(
        and_(models.FriendRequest.sender_id == me.id, models.FriendRequest.receiver_id == target.id),
        and_(models.FriendRequest.sender_id == target.id, models.FriendRequest.receiver_id == me.id),
    )).delete(synchronize_session=False)
    db.commit()
    return {"message": f"You blocked {target.name}."}


@router.delete("/blocks/{user_id}")
def unblock(user_id: str, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(models.Block, (me.id, user_id))
    if row:
        db.delete(row)
        db.commit()
    return {"message": "Unblocked."}


# ------------------------------- reporting -------------------------------

class ReportIn(BaseModel):
    targetId: str
    reason: Literal["spam", "harassment", "inappropriate", "fake", "other"]
    note: str = ""


def _evidence(db: Session, me: str, other: str) -> str:
    rows = (
        db.query(models.Message)
        .filter(or_(
            and_(models.Message.sender_id == me, models.Message.receiver_id == other),
            and_(models.Message.sender_id == other, models.Message.receiver_id == me),
        ))
        .order_by(models.Message.id.desc()).limit(EVIDENCE_MESSAGES).all()
    )
    out = []
    for m in reversed(rows):
        text = m.content[:400] if m.type == "text" else ("[sticker]" if m.type == "gif" else "[voice message]")
        out.append({"fromReporter": m.sender_id == me, "type": m.type, "text": text,
                    "at": m.created_at.isoformat() + "Z"})
    return json.dumps(out)


@router.post("/reports")
def file_report(p: ReportIn, me: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if p.targetId == me.id:
        raise HTTPException(400, "You can't report yourself.")
    target = _student(db, p.targetId)
    lo, hi = (me.id, target.id) if me.id < target.id else (target.id, me.id)
    if not db.get(models.Friendship, (lo, hi)):
        raise HTTPException(403, "You can only report students you have chatted with.")

    note = " ".join(p.note.split())
    if len(note) > 500:
        raise HTTPException(422, "Please keep the note under 500 characters.")
    if db.query(models.Report).filter(models.Report.reporter_id == me.id, models.Report.target_id == target.id,
                                      models.Report.status == "open").first():
        raise HTTPException(409, "You already reported this student. The administrator will look at it.")
    day_ago = models.utcnow() - dt.timedelta(days=1)
    if db.query(models.Report).filter(models.Report.reporter_id == me.id, models.Report.created_at > day_ago).count() >= MAX_REPORTS_PER_DAY:
        raise HTTPException(429, "You've sent several reports today. Please try again tomorrow.")

    db.add(models.Report(reporter_id=me.id, target_id=target.id, reason=p.reason, note=note,
                         evidence=_evidence(db, me.id, target.id)))
    db.commit()
    return {"message": "Report sent. The administrator will look at it."}
