"""Unit test for the rules that need many different IP addresses.
Runs in-process on a throwaway SQLite file:  python test_throttle_unit.py
"""
import os
import sys

os.environ["DATABASE_URL"] = "sqlite:///./test_throttle_unit.db"

from app import models, throttle                      # noqa: E402
from app.database import Base, SessionLocal, engine   # noqa: E402

Base.metadata.create_all(bind=engine)
db = SessionLocal()


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        sys.exit(1)


# 20 wrong tries from 20 DIFFERENT ips lock the account itself (a spread-out attack)
for n in range(19):
    throttle.register_failure(db, "6500000001", f"10.0.0.{n}")
check(throttle.seconds_locked(db, "6500000001", "10.9.9.9") == 0, "19 spread-out failures: not locked yet")
res = throttle.register_failure(db, "6500000001", "10.0.0.99")
check(res["locked"] == 300, "the 20th failure from yet another IP locks the account for 5 minutes")
check(throttle.seconds_locked(db, "6500000001", "172.16.0.1") > 0, "...for everyone, from any IP")
check("6500000001" in throttle.locked_accounts(db), "it shows up in the admin's locked list")

# a victim isn't locked out by a stranger's few guesses from another IP
for _ in range(4):
    throttle.register_failure(db, "6500000002", "9.9.9.9")
check(throttle.seconds_locked(db, "6500000002", "1.2.3.4") == 0, "4 guesses from a stranger don't lock the real owner out")
res = throttle.register_failure(db, "6500000002", "9.9.9.9")
check(res["locked"] == 300 and throttle.seconds_locked(db, "6500000002", "1.2.3.4") == 0,
      "the stranger's IP+account pair is locked, the owner (other IP) is not")

# failures older than the window are forgotten
row = db.get(models.LoginThrottle, ("pair", "6500000003|5.5.5.5"))
for _ in range(3):
    throttle.register_failure(db, "6500000003", "5.5.5.5")
row = db.get(models.LoginThrottle, ("pair", "6500000003|5.5.5.5"))
row.last_fail_at = models.utcnow() - throttle.WINDOW - throttle.dt.timedelta(minutes=1)
db.commit()
res = throttle.register_failure(db, "6500000003", "5.5.5.5")
check(res["attemptsLeft"] == 4, "old mistakes are forgotten after 15 minutes")

# unlock clears account + pair counters
throttle.unlock_account(db, "6500000001")
check(throttle.seconds_locked(db, "6500000001", "172.16.0.1") == 0, "unlock removes the account lock")
# the visitor's IP is read from the RIGHT of X-Forwarded-For (the left side can be faked)
from app.netutil import client_ip                                   # noqa: E402


class FakeReq:
    def __init__(self, xff=None, host="10.1.1.1"):
        self.headers = {"x-forwarded-for": xff} if xff else {}
        self.client = type("C", (), {"host": host})()


# exactly what the live Render server sent us: visitor, Cloudflare, internal
check(client_ip(FakeReq("202.176.124.48, 104.23.160.253, 10.194.69.114")) == "202.176.124.48", "real Render header -> the visitor")
check(client_ip(FakeReq("1.2.3.4, 5.6.7.8,202.176.124.48, 104.23.160.148, 10.198.176.22")) == "202.176.124.48", "a forged start of the list is ignored")
check(client_ip(FakeReq("202.176.124.48, 104.23.160.253, 10.1.1.1, 10.2.2.2")) == "202.176.124.48", "extra internal hops don't matter")
check(client_ip(FakeReq("6.6.6.6, 104.9.9.9")) == "6.6.6.6", "no internal hop at the end still works")
check(client_ip(FakeReq(None, "192.0.2.5")) == "192.0.2.5", "no header: falls back to the connection address")
check(client_ip(FakeReq("10.9.9.9", "192.0.2.5")) == "192.0.2.5", "only internal addresses: falls back safely")
os.environ["TRUSTED_PUBLIC_PROXIES"] = "0"
check(client_ip(FakeReq("93.184.216.34, 10.0.0.1")) == "93.184.216.34", "no CDN configured: the last public entry is the visitor")
os.environ["TRUSTED_PUBLIC_PROXIES"] = "2"
check(client_ip(FakeReq("93.184.216.34, 104.1.1.1, 104.2.2.2, 10.0.0.1")) == "93.184.216.34", "two CDN layers can be skipped")
del os.environ["TRUSTED_PUBLIC_PROXIES"]

db.close()
engine.dispose()
os.remove("test_throttle_unit.db")
print("ALL OK")
