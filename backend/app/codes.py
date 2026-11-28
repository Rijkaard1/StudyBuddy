"""One-time verification codes: random, hashed in the database, short-lived,
rate-limited, and limited to a few guesses."""
import datetime as dt
import hmac
import hashlib
import logging
import os
import secrets

from fastapi import HTTPException
from sqlalchemy.orm import Session

from . import emailer, models, security

log = logging.getLogger("studybuddy.codes")

CODE_TTL_MIN = 10
RESEND_COOLDOWN = dt.timedelta(seconds=float(os.getenv("CODE_RESEND_COOLDOWN_SECONDS", "30")))  # env override is for tests
MAX_PER_HOUR = 6
MAX_ATTEMPTS = 5

REASONS = {
    "signup": "verifying your account",
    "reset": "resetting your password",
    "change": "changing your password",
}


def _hash(user_id: str, purpose: str, code: str) -> str:
    msg = f"{user_id}|{purpose}|{code}".encode()
    return hmac.new(security.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def issue(db: Session, user: models.User, purpose: str) -> dict:
    """Create a code and email it. Returns extra info for the API response."""
    now = models.utcnow()
    recent = (
        db.query(models.VerificationCode)
        .filter(models.VerificationCode.user_id == user.id, models.VerificationCode.purpose == purpose)
        .order_by(models.VerificationCode.id.desc())
        .limit(MAX_PER_HOUR)
        .all()
    )
    if recent and now - recent[0].created_at < RESEND_COOLDOWN:
        raise HTTPException(429, "Please wait a few seconds before requesting another code.")
    if len([r for r in recent if now - r.created_at < dt.timedelta(hours=1)]) >= MAX_PER_HOUR:
        raise HTTPException(429, "Too many codes requested. Please try again in an hour.")

    if emailer.fallback_allowed():
        # Local development without an email service: fixed demo code, nothing sent.
        db.query(models.VerificationCode).filter_by(user_id=user.id, purpose=purpose, used=False).update({"used": True})
        db.commit()
        return {"devHint": security.DEMO_CODE}

    if not emailer.configured():
        log.error("Email service is not configured; cannot send verification codes.")
        raise HTTPException(503, "Email sending isn't set up on the server yet.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    db.query(models.VerificationCode).filter_by(user_id=user.id, purpose=purpose, used=False).update({"used": True})
    row = models.VerificationCode(
        user_id=user.id, purpose=purpose, code_hash=_hash(user.id, purpose, code),
        expires_at=now + dt.timedelta(minutes=CODE_TTL_MIN), created_at=now,
    )
    db.add(row)
    db.commit()
    try:
        emailer.send_code_email(user.email, user.name, code, REASONS[purpose], CODE_TTL_MIN)
    except emailer.EmailError as e:
        log.error("Sending code email failed: %s", e)
        row.used = True
        db.commit()
        raise HTTPException(502, "We couldn't send the email right now. Please try again in a moment.")
    return {}


def check(db: Session, user: models.User, purpose: str, code: str) -> None:
    """Raise HTTPException unless `code` is the user's current valid code."""
    code = (code or "").strip()
    if emailer.fallback_allowed():
        if hmac.compare_digest(code, security.DEMO_CODE):
            return
        raise HTTPException(400, "Incorrect code. Please try again.")

    now = models.utcnow()
    row = (
        db.query(models.VerificationCode)
        .filter_by(user_id=user.id, purpose=purpose, used=False)
        .order_by(models.VerificationCode.id.desc())
        .first()
    )
    if not row or row.expires_at < now:
        raise HTTPException(400, "This code has expired. Please request a new one.")
    if row.attempts >= MAX_ATTEMPTS:
        row.used = True
        db.commit()
        raise HTTPException(429, "Too many wrong attempts. Please request a new code.")

    row.attempts += 1
    if not hmac.compare_digest(row.code_hash, _hash(user.id, purpose, code)):
        db.commit()
        left = MAX_ATTEMPTS - row.attempts
        raise HTTPException(400, f"Incorrect code. {left} attempt{'s' if left != 1 else ''} left.")
    row.used = True
    db.commit()
