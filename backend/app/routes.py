from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from . import account, activity, codes, models, safety, schemas, security, throttle
from .netutil import client_ip
from .database import get_db
from .deps import account_block_reason, get_current_user, user_out

router = APIRouter()


def _token_response(user: models.User, db: Session):
    user.last_active_at = models.utcnow()
    db.commit()
    return {"access_token": security.create_token(user.id), "user": user_out(user)}


# ------------------------------- Auth -------------------------------

PRIVACY_VERSION = "2026-12.3"      # bump when privacy.html changes in a way people should re-accept


@router.post("/auth/signup")
def signup(p: schemas.SignupIn, db: Session = Depends(get_db)):
    if not p.acceptedPrivacy:
        raise HTTPException(422, "Please read and accept the privacy notice to create an account.")
    existing = db.get(models.User, p.id)
    if existing and existing.is_verified:
        raise HTTPException(400, "An account with this Student ID already exists.")
    email_owner = db.query(models.User).filter(models.User.email == p.email).first()
    if email_owner and email_owner.id != p.id:
        raise HTTPException(400, "An account with this email already exists.")

    # An unverified signup can be retried: it simply overwrites the pending row.
    user = existing or models.User(id=p.id)
    user.name, user.email = p.name, p.email
    user.password_hash = security.hash_password(p.password)
    user.is_verified = False
    db.add(user)
    consent = db.get(models.Consent, p.id) or models.Consent(user_id=p.id)
    consent.version, consent.accepted_at = PRIVACY_VERSION, models.utcnow()
    db.add(consent)
    db.commit()
    extra = codes.issue(db, user, "signup")
    return {"message": f"Verification code sent to {p.email}", **extra}


@router.post("/auth/resend")
def resend(p: schemas.IdIn, db: Session = Depends(get_db)):
    user = db.get(models.User, p.id)
    if not user:
        raise HTTPException(404, "Account not found.")
    if user.is_verified:
        raise HTTPException(400, "This account is already verified. Please log in.")
    extra = codes.issue(db, user, "signup")
    return {"message": f"A new code was sent to {user.email}", **extra}


@router.post("/auth/verify")
def verify(p: schemas.VerifyIn, db: Session = Depends(get_db)):
    user = db.get(models.User, p.id)
    if not user:
        raise HTTPException(404, "Account not found.")
    if user.is_verified:
        raise HTTPException(400, "This account is already verified. Please log in.")
    codes.check(db, user, "signup", p.code)
    user.is_verified = True
    return _token_response(user, db)


def _fmt_wait(seconds: int) -> str:
    m, s = divmod(seconds, 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


@router.post("/auth/login")
def login(p: schemas.LoginIn, request: Request, db: Session = Depends(get_db)):
    account = p.id.strip()
    ip = client_ip(request)

    # Refuse before even looking at the password, so a lock can't be used to test guesses.
    wait = throttle.seconds_locked(db, account, ip)
    if wait:
        raise HTTPException(429, {"message": f"Too many attempts. Try again in {_fmt_wait(wait)}.", "retryAfter": wait})

    user = db.get(models.User, account)
    if not user or not security.verify_password(p.password, user.password_hash):
        res = throttle.register_failure(db, account, ip)
        if user and user.role == "admin":
            activity.record(db, "admin_login_failed", user, None, f"wrong password from {ip}")
        if res["locked"]:
            if user:
                activity.record(db, "locked_out", None, user, f"locked {res['locked'] // 60} min after too many wrong passwords")
            raise HTTPException(429, {"message": f"Too many attempts. Try again in {_fmt_wait(res['locked'])}.",
                                      "retryAfter": res["locked"]})
        left = res["attemptsLeft"]
        raise HTTPException(401, {"message": f"Incorrect Student ID or password. {left} attempt{'s' if left != 1 else ''} left.",
                                  "attemptsLeft": left})
    throttle.register_success(db, account, ip)
    if user.role == "admin":
        activity.record(db, "admin_login", user, None, f"from {ip}")
    if not user.is_verified:
        raise HTTPException(403, "This account has not been verified yet. Please sign up again.")
    reason = account_block_reason(user, db)
    if reason:
        raise HTTPException(403, reason)
    return _token_response(user, db)


@router.post("/auth/forgot/request")
def forgot_request(p: schemas.ForgotRequestIn, db: Session = Depends(get_db)):
    user = db.get(models.User, p.id.strip())
    if not user or user.email.lower() != p.email.strip().lower():
        raise HTTPException(404, "We couldn't match that Student ID with that email.")
    if not user.is_verified or user.role != "student":
        raise HTTPException(404, "We couldn't match that Student ID with that email.")
    extra = codes.issue(db, user, "reset")
    return {"message": f"Verification code sent to {user.email}", **extra}


@router.post("/auth/forgot/reset")
def forgot_reset(p: schemas.ForgotResetIn, db: Session = Depends(get_db)):
    user = db.get(models.User, p.id)
    if not user:
        raise HTTPException(404, "Account not found.")
    codes.check(db, user, "reset", p.code)
    user.password_hash = security.hash_password(p.new_password)
    db.commit()
    return {"message": "Password updated."}


@router.post("/auth/change-password/request")
def change_password_request(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    extra = codes.issue(db, user, "change")
    return {"message": f"Verification code sent to {user.email}", **extra}


@router.post("/auth/change-password/confirm")
def change_password_confirm(
    p: schemas.ChangePasswordIn,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    codes.check(db, user, "change", p.code)
    user.password_hash = security.hash_password(p.new_password)
    db.commit()
    return {"message": "Password updated."}


# ------------------------------- Users -------------------------------

@router.get("/users/me")
def me(user: models.User = Depends(get_current_user)):
    return user_out(user)


@router.put("/users/me/profile")
def update_profile(
    p: schemas.ProfileIn,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user.gender = p.gender.strip()
    user.major = p.major.strip()
    if p.subjects is not None:
        if not p.subjects:
            user.study = None
        elif user.study:
            user.study.subjects = p.subjects
        else:
            user.study = models.StudySubjects(subjects=p.subjects)
    user.free_days = ",".join(d.strip() for d in p.freeDays if d.strip())
    user.class_days = ",".join(d.strip() for d in p.classDays if d.strip())
    if p.name:
        user.name = p.name
    if p.avatar:
        user.avatar = p.avatar
    elif p.removeAvatar:
        user.avatar = ""
    db.commit()
    return user_out(user)


@router.get("/users")
def list_users(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(models.User)
        .filter(
            models.User.id != user.id,
            models.User.is_verified == True,  # noqa: E712
            models.User.role == "student",
            models.User.status == "active",
        )
        .filter(~models.User.id.in_(safety.blocked_with(db, user.id) or {""}))
        .order_by(models.User.name)
        .all()
    )
    # Never expose other students' emails.
    return [{**user_out(u), "email": ""} for u in rows]


@router.post("/users/me/delete")
def delete_my_account(
    p: schemas.DeleteAccountIn,
    request: Request,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Permanently delete the logged-in student's account (password required)."""
    if user.role != "student":
        raise HTTPException(403, "This account can't be deleted here.")
    ip = client_ip(request)

    # The password check shares the login limits, so this can't be used to guess passwords.
    wait = throttle.seconds_locked(db, user.id, ip)
    if wait:
        raise HTTPException(429, {"message": f"Too many attempts. Try again in {_fmt_wait(wait)}.", "retryAfter": wait})
    if not security.verify_password(p.password, user.password_hash):
        res = throttle.register_failure(db, user.id, ip)
        if res["locked"]:
            raise HTTPException(429, {"message": f"Too many attempts. Try again in {_fmt_wait(res['locked'])}.",
                                      "retryAfter": res["locked"]})
        left = res["attemptsLeft"]
        raise HTTPException(401, {"message": f"Incorrect password. {left} attempt{'s' if left != 1 else ''} left.",
                                  "attemptsLeft": left, "wrongPassword": True})
    placeholder = account.erase_account(db, user)
    activity.record(db, "self_delete", (placeholder, "Deleted student"), (placeholder, "Deleted student"),
                    "Student deleted their own account")
    return {"message": "Your account has been deleted."}
