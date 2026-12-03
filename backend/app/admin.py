import datetime as dt
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import models, throttle
from .database import get_db
from .deps import account_block_reason, iso, require_admin

router = APIRouter(prefix="/admin", tags=["admin"])

ONLINE_WINDOW = dt.timedelta(minutes=5)   # "active now" if seen within this long


class SuspendIn(BaseModel):
    days: Optional[int] = Field(default=None, ge=1, le=3650)  # None = until lifted


def _row(u: models.User, now: dt.datetime, locked=None) -> dict:
    last = u.last_active_at
    until = (locked or {}).get(u.id)
    return {
        "id": u.id, "name": u.name, "email": u.email, "major": u.major,
        "avatar": u.avatar, "verified": u.is_verified,
        "status": u.status, "suspendedUntil": iso(u.suspended_until),
        "lastActiveAt": iso(last), "createdAt": iso(u.created_at),
        "online": bool(last and now - last <= ONLINE_WINDOW),
        "loginLocked": bool(until),                  # too many wrong passwords
        "lockedUntil": iso(until) if until else None,
    }


def _target(db: Session, admin: models.User, user_id: str) -> models.User:
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(404, "User not found.")
    if user.role == "admin" or user.id == admin.id:
        raise HTTPException(400, "Admin accounts can't be suspended or terminated.")
    return user


@router.get("/users")
def list_all_users(admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    now = models.utcnow()
    users = db.query(models.User).filter(models.User.role == "student").all()
    for u in users:                       # lift expired suspensions before reporting
        account_block_reason(u, db)
    locked = throttle.locked_accounts(db)
    rows = [_row(u, now, locked) for u in users]
    rows.sort(key=lambda r: (r["lastActiveAt"] or ""), reverse=True)
    return {
        "serverTime": iso(now),
        "summary": {
            "total": len(rows),
            "online": sum(r["online"] for r in rows),
            "suspended": sum(r["status"] == "suspended" for r in rows),
            "terminated": sum(r["status"] == "terminated" for r in rows),
            "locked": sum(r["loginLocked"] for r in rows),
        },
        "users": rows,
    }


@router.post("/users/{user_id}/suspend")
def suspend(user_id: str, p: SuspendIn, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, admin, user_id)
    if user.status == "terminated":
        raise HTTPException(400, "This user is already terminated.")
    user.status = "suspended"
    user.suspended_until = (models.utcnow() + dt.timedelta(days=p.days)) if p.days else None
    db.commit()
    return _row(user, models.utcnow())


@router.post("/users/{user_id}/reactivate")
def reactivate(user_id: str, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, admin, user_id)
    user.status, user.suspended_until = "active", None
    db.commit()
    return _row(user, models.utcnow())


@router.post("/users/{user_id}/terminate")
def terminate(user_id: str, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, admin, user_id)
    user.status, user.suspended_until = "terminated", None
    db.commit()
    return _row(user, models.utcnow())


@router.post("/users/{user_id}/unlock")
def unlock(user_id: str, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    """Clear the 'too many wrong passwords' lock on an account."""
    user = _target(db, admin, user_id)
    throttle.unlock_account(db, user.id)
    return _row(user, models.utcnow(), throttle.locked_accounts(db))
