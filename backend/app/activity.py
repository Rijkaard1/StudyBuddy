"""Activity log: a record of admin actions and security events, shown on the admin page.

Entries are kept for one year (RETENTION) and then removed automatically.
When a student account is deleted, their name and Student ID are scrubbed from
the log too (see account.erase_account), so deleting really removes them.
"""
import datetime as dt
from typing import Optional, Tuple, Union

from sqlalchemy.orm import Session

from . import models

RETENTION = dt.timedelta(days=365)

Who = Union[models.User, Tuple[str, str], None]


def _ref(who: Who) -> Tuple[Optional[str], str]:
    if who is None:
        return None, ""
    if isinstance(who, tuple):
        return who
    return who.id, who.name


def record(db: Session, action: str, actor: Who = None, target: Who = None, details: str = "") -> None:
    actor_id, actor_name = _ref(actor)
    target_id, target_name = _ref(target)
    db.add(models.ActivityLog(
        actor_id=actor_id, actor_name=actor_name, action=action,
        target_id=target_id, target_name=target_name, details=details[:200],
    ))
    db.commit()


def purge_old(db: Session) -> int:
    cutoff = models.utcnow() - RETENTION
    n = db.query(models.ActivityLog).filter(models.ActivityLog.created_at < cutoff).delete(synchronize_session=False)
    db.query(models.Report).filter(models.Report.created_at < cutoff).delete(synchronize_session=False)
    db.commit()
    return n
