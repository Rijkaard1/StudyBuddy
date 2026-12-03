"""Login attempt limiting.

Three counters are kept, so one stranger can't lock a student out, and one
attacker can't try unlimited passwords:

  pair  (account + IP)   5 wrong tries  -> that person is locked out for that account
  ip    (any account)   15 wrong tries  -> that IP is locked out (stops spraying many accounts)
  acct  (any IP)        20 wrong tries  -> the account is locked for everyone (stops spread-out attacks)

A lock lasts 5 minutes and doubles each time it triggers again (10, 20, 40, up to 60).
A correct login clears the pair and account counters. Admins can unlock an account early.
"""
import datetime as dt
import os

from sqlalchemy.orm import Session

from . import models

WINDOW = dt.timedelta(minutes=15)          # failures older than this are forgotten
LOCKOUT_MEMORY = dt.timedelta(hours=24)    # how long repeat locks keep getting longer
BASE_LOCK = dt.timedelta(minutes=5)
MAX_LOCK = dt.timedelta(minutes=60)

LIMITS = {
    "pair": int(os.getenv("THROTTLE_PAIR_MAX", "5")),
    "ip": int(os.getenv("THROTTLE_IP_MAX", "15")),
    "acct": int(os.getenv("THROTTLE_ACCT_MAX", "20")),
}


def _key(kind: str, account: str, ip: str) -> str:
    account = account[:64]
    return {"pair": f"{account}|{ip}", "ip": ip, "acct": account}[kind]


def _get(db: Session, kind: str, key: str, create: bool = False):
    row = db.get(models.LoginThrottle, (kind, key))
    if row is None and create:
        row = models.LoginThrottle(kind=kind, key=key, fails=0, lockouts=0)
        db.add(row)
    return row


def seconds_locked(db: Session, account: str, ip: str) -> int:
    """Seconds until the caller may try again (0 = not locked)."""
    now = models.utcnow()
    left = 0
    for kind in ("pair", "ip", "acct"):
        row = _get(db, kind, _key(kind, account, ip))
        if row and row.locked_until and row.locked_until > now:
            left = max(left, int((row.locked_until - now).total_seconds()) + 1)
    return left


def register_failure(db: Session, account: str, ip: str) -> dict:
    """Record a wrong password. Returns {locked: seconds or 0, attemptsLeft: int}."""
    now = models.utcnow()
    result = {"locked": 0, "attemptsLeft": LIMITS["pair"]}
    for kind in ("pair", "ip", "acct"):
        row = _get(db, kind, _key(kind, account, ip), create=True)
        if row.last_fail_at and now - row.last_fail_at > WINDOW:
            row.fails = 0
        if row.last_fail_at and now - row.last_fail_at > LOCKOUT_MEMORY:
            row.lockouts = 0
        row.fails += 1
        row.last_fail_at = now
        if row.fails >= LIMITS[kind]:
            row.lockouts += 1
            lock = min(BASE_LOCK * (2 ** (row.lockouts - 1)), MAX_LOCK)
            row.locked_until = now + lock
            row.fails = 0
            result["locked"] = max(result["locked"], int(lock.total_seconds()))
        if kind == "pair":
            result["attemptsLeft"] = max(0, LIMITS["pair"] - row.fails)
    _cleanup(db, now)
    db.commit()
    return result


def register_success(db: Session, account: str, ip: str) -> None:
    """A correct login forgets this person's mistakes (the IP counter keeps running)."""
    for kind in ("pair", "acct"):
        row = _get(db, kind, _key(kind, account, ip))
        if row:
            db.delete(row)
    db.commit()


def unlock_account(db: Session, account: str) -> None:
    """Admin: clear the account's counters and every pair counter for it."""
    acct = _get(db, "acct", account[:64])
    if acct:
        db.delete(acct)
    for row in db.query(models.LoginThrottle).filter(
        models.LoginThrottle.kind == "pair", models.LoginThrottle.key.like(account[:64] + "|%")
    ).all():
        db.delete(row)
    db.commit()


def locked_accounts(db: Session) -> dict:
    """{account_id: locked_until} for accounts that are locked right now (any kind)."""
    now = models.utcnow()
    out = {}
    for row in db.query(models.LoginThrottle).filter(
        models.LoginThrottle.kind.in_(["acct", "pair"]), models.LoginThrottle.locked_until > now
    ).all():
        account = row.key.split("|", 1)[0]
        if account not in out or row.locked_until > out[account]:
            out[account] = row.locked_until
    return out


def _cleanup(db: Session, now: dt.datetime) -> None:
    """Drop old rows so attackers can't make the table grow forever."""
    cutoff = now - LOCKOUT_MEMORY
    db.query(models.LoginThrottle).filter(
        models.LoginThrottle.last_fail_at < cutoff,
        (models.LoginThrottle.locked_until.is_(None)) | (models.LoginThrottle.locked_until < now),
    ).delete(synchronize_session=False)
