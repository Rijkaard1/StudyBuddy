import datetime as dt

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from . import models, security
from .database import get_db


def iso(value):
    """UTC datetime -> ISO string with a Z suffix (or None)."""
    return value.isoformat() + "Z" if value else None


def user_out(u: models.User) -> dict:
    split = lambda s: [d for d in (s or "").split(",") if d]
    return {
        "id": u.id, "name": u.name, "email": u.email,
        "subjects": u.study.subjects if u.study else [],
        "major": u.major, "gender": u.gender,
        "freeDays": split(u.free_days), "classDays": split(u.class_days),
        "avatar": u.avatar, "verified": u.is_verified, "role": u.role,
    }


def account_block_reason(user: models.User, db: Session):
    """Return a message if this account may not use the app, else None.
    Expired suspensions are lifted automatically."""
    if user.status == "terminated":
        return "This account has been terminated. Please contact support."
    if user.status == "suspended":
        until = user.suspended_until
        if until is None:
            return "This account is suspended. Please contact support."
        if until > models.utcnow():
            return f"This account is suspended until {until.strftime('%d %b %Y, %H:%M')} UTC."
        user.status, user.suspended_until = "active", None
        db.commit()
    return None


def get_current_user(
    authorization: str = Header(default=""), db: Session = Depends(get_db)
) -> models.User:
    token = authorization.removeprefix("Bearer ").strip()
    user_id = security.decode_token(token) if token else None
    user = db.get(models.User, user_id) if user_id else None
    if not user or not user.is_verified:
        raise HTTPException(401, "Please log in again.")

    reason = account_block_reason(user, db)
    if reason:
        raise HTTPException(401, reason)

    # Record activity (throttled to once a minute) for the admin panel.
    now = models.utcnow()
    if not user.last_active_at or (now - user.last_active_at) > dt.timedelta(seconds=60):
        user.last_active_at = now
        db.commit()
    return user


def require_admin(user: models.User = Depends(get_current_user)) -> models.User:
    if user.role != "admin":
        raise HTTPException(403, "Admins only.")
    return user
