import datetime as dt
import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import account, activity, models, throttle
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
            "reportsOpen": db.query(models.Report).filter(models.Report.status == "open").count(),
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
    activity.record(db, "suspend", admin, user, f"{p.days} day{'s' if p.days != 1 else ''}" if p.days else "until lifted")
    return _row(user, models.utcnow())


@router.post("/users/{user_id}/reactivate")
def reactivate(user_id: str, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, admin, user_id)
    user.status, user.suspended_until = "active", None
    db.commit()
    activity.record(db, "reactivate", admin, user)
    return _row(user, models.utcnow())


@router.post("/users/{user_id}/terminate")
def terminate(user_id: str, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, admin, user_id)
    user.status, user.suspended_until = "terminated", None
    db.commit()
    activity.record(db, "terminate", admin, user)
    return _row(user, models.utcnow())


@router.post("/users/{user_id}/unlock")
def unlock(user_id: str, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    """Clear the 'too many wrong passwords' lock on an account."""
    user = _target(db, admin, user_id)
    throttle.unlock_account(db, user.id)
    activity.record(db, "unlock", admin, user)
    return _row(user, models.utcnow(), throttle.locked_accounts(db))


class DeleteUserIn(BaseModel):
    confirmId: str


@router.post("/users/{user_id}/delete")
def delete_user(user_id: str, p: DeleteUserIn, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    """Delete a student's account (same as the student deleting it themselves: chats stay as 'Deleted student')."""
    user = _target(db, admin, user_id)
    if p.confirmId.strip() != user.id:
        raise HTTPException(400, "Type the student's ID exactly to confirm.")
    placeholder = account.erase_account(db, user)
    # Only the anonymous placeholder is logged, so the deleted student's details really are gone.
    activity.record(db, "delete_user", admin, (placeholder, "Deleted student"), "Deleted by an admin")
    return {"message": "Account deleted."}


ACTION_GROUPS = {
    "admin": ["suspend", "reactivate", "terminate", "unlock", "delete_user", "report_dismiss", "report_resolve"],
    "signins": ["admin_login", "admin_login_failed"],
    "security": ["locked_out", "self_delete"],
}


@router.get("/activity")
def activity_log(
    group: Optional[str] = None,
    before: int = 0,
    limit: int = 50,
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Newest first. `before` = id of the oldest entry already shown, to load more."""
    activity.purge_old(db)
    limit = max(1, min(limit, 200))
    q = db.query(models.ActivityLog)
    if group:
        if group not in ACTION_GROUPS:
            raise HTTPException(422, "Unknown filter.")
        q = q.filter(models.ActivityLog.action.in_(ACTION_GROUPS[group]))
    if before > 0:
        q = q.filter(models.ActivityLog.id < before)
    rows = q.order_by(models.ActivityLog.id.desc()).limit(limit + 1).all()
    return {
        "entries": [{
            "id": r.id, "at": iso(r.created_at), "action": r.action,
            "actorId": r.actor_id, "actorName": r.actor_name,
            "targetId": r.target_id, "targetName": r.target_name, "details": r.details,
        } for r in rows[:limit]],
        "hasMore": len(rows) > limit,
        "retentionDays": activity.RETENTION.days,
    }


# ------------------------------- reports from students -------------------------------

REASON_LABELS = {"spam": "Spam", "harassment": "Bullying or harassment", "inappropriate": "Inappropriate content",
                 "fake": "Fake account", "other": "Other"}


class HandleReportIn(BaseModel):
    action: Literal["dismiss", "resolve", "suspend", "terminate"]
    days: Optional[int] = Field(default=None, ge=1, le=3650)


def _report_row(r: models.Report, db: Session) -> dict:
    reporter, target = db.get(models.User, r.reporter_id), db.get(models.User, r.target_id)
    others = db.query(models.Report.reporter_id).filter(
        models.Report.target_id == r.target_id, models.Report.status == "open",
        models.Report.reporter_id != r.reporter_id).distinct().count()
    return {
        "id": r.id, "at": iso(r.created_at), "status": r.status, "handledAt": iso(r.handled_at),
        "reason": r.reason, "reasonLabel": REASON_LABELS.get(r.reason, r.reason), "note": r.note,
        "reporterId": r.reporter_id, "reporterName": reporter.name if reporter else "Deleted student",
        "targetId": r.target_id, "targetName": target.name if target else "Deleted student",
        "targetStatus": target.status if target else "deleted",
        "otherReporters": others,                     # different students with an open report on the same person
        "evidence": json.loads(r.evidence or "[]"),
    }


@router.get("/reports")
def list_reports(
    status: str = "open",
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(models.Report)
    if status == "open":
        q = q.filter(models.Report.status == "open")
    elif status == "handled":
        q = q.filter(models.Report.status != "open")
    elif status != "all":
        raise HTTPException(422, "Unknown filter.")
    rows = q.order_by(models.Report.id.desc()).limit(200).all()
    return {
        "reports": [_report_row(r, db) for r in rows],
        "openCount": db.query(models.Report).filter(models.Report.status == "open").count(),
    }


@router.post("/reports/{report_id}/handle")
def handle_report(report_id: int, p: HandleReportIn, admin: models.User = Depends(require_admin), db: Session = Depends(get_db)):
    rep = db.get(models.Report, report_id)
    if not rep:
        raise HTTPException(404, "Report not found.")
    if rep.status != "open":
        raise HTTPException(400, "This report has already been handled.")
    target = db.get(models.User, rep.target_id)
    label = f"report #{rep.id}: {REASON_LABELS.get(rep.reason, rep.reason)}"
    now = models.utcnow()

    if p.action in ("suspend", "terminate"):
        if not target or target.role != "student":
            raise HTTPException(400, "This student no longer exists.")
        if target.status == "terminated":
            raise HTTPException(400, "This student is already terminated.")
        if p.action == "suspend":
            target.status = "suspended"
            target.suspended_until = (now + dt.timedelta(days=p.days)) if p.days else None
            detail = (f"{p.days} day{'s' if p.days != 1 else ''}" if p.days else "until lifted") + f" (from {label})"
        else:
            target.status, target.suspended_until = "terminated", None
            detail = f"from {label}"
        # Everything open about this student is dealt with by this action.
        for r in db.query(models.Report).filter(models.Report.target_id == rep.target_id, models.Report.status == "open").all():
            r.status, r.handled_at, r.handled_by = "resolved", now, admin.id
        db.commit()
        activity.record(db, p.action, admin, target, detail)
    else:
        rep.status = "dismissed" if p.action == "dismiss" else "resolved"
        rep.handled_at, rep.handled_by = now, admin.id
        db.commit()
        activity.record(db, "report_dismiss" if p.action == "dismiss" else "report_resolve", admin, target, label)
    return {"message": "Report handled.", "openCount": db.query(models.Report).filter(models.Report.status == "open").count()}
