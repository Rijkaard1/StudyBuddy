import datetime as dt

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from . import models, security
from .database import get_db


def user_out(u: models.User) -> dict:
    split = lambda s: [d for d in (s or "").split(",") if d]
    return {
        "id": u.id, "name": u.name, "email": u.email,
        "major": u.major, "gender": u.gender,
        "freeDays": split(u.free_days), "classDays": split(u.class_days),
        "avatar": u.avatar, "verified": u.is_verified, "role": u.role,
    }


def get_current_user(
    authorization: str = Header(default=""), db: Session = Depends(get_db)
) -> models.User:
    token = authorization.removeprefix("Bearer ").strip()
    user_id = security.decode_token(token) if token else None
    user = db.get(models.User, user_id) if user_id else None
    if not user or not user.is_verified:
        raise HTTPException(401, "Please log in again.")

    # Record activity (throttled to once a minute) for the admin panel.
    now = models.utcnow()
    if not user.last_active_at or (now - user.last_active_at) > dt.timedelta(seconds=60):
        user.last_active_at = now
        db.commit()
    return user
