"""Login attempt limit test (standard library only).

Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_throttle.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8004
Then run:  python test_throttle.py [base_url] [path_to_db_file]
"""
import json
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8004"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_throttle.db"


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        sys.exit(1)


def login(i, pw):
    return call("POST", "/auth/login", {"id": i, "password": pw})


def expire_locks():
    con = sqlite3.connect(DB)
    con.execute("UPDATE login_throttle SET locked_until='2000-01-01 00:00:00' WHERE locked_until IS NOT NULL")
    con.commit(); con.close()


A, B = "6511000001", "6511000002"

# ---- warning messages count down ----
for expected in (4, 3, 2, 1):
    st, r = login(A, "wrong")
    check(st == 401 and r["detail"]["attemptsLeft"] == expected and f"{expected} attempt" in r["detail"]["message"],
          f"wrong password #{5 - expected}: {expected} attempt(s) left")

# ---- the 5th wrong try locks ----
st, r = login(A, "wrong")
check(st == 429 and 295 <= r["detail"]["retryAfter"] <= 300, "5th wrong try locks for about 5 minutes")
check("Try again in" in r["detail"]["message"], "locked message says how long to wait")
st, r = login(A, "demo123")
check(st == 429, "even the CORRECT password is refused while locked")

# ---- other accounts are not affected ----
st, r = login(B, "demo123")
check(st == 200, "another account can still log in from the same IP")

# ---- unknown IDs behave the same (no way to tell which accounts exist) ----
for i in range(4):
    st, r = login("0000000000", "x")
    check(st == 401 and r["detail"]["attemptsLeft"] == 4 - i, f"unknown id: same warning ({4 - i} left)")
check(login("0000000000", "x")[0] == 429, "unknown id locks too")

# ---- lock ends, counters reset, correct login works ----
expire_locks()
st, r = login(A, "demo123")
check(st == 200, "after the lock ends the correct password works")
st, r = login(A, "wrong")
check(st == 401 and r["detail"]["attemptsLeft"] == 4, "a correct login reset the counter")

# ---- repeat locks get longer ----
for _ in range(3):
    login(A, "wrong")
st, r = login(A, "wrong")           # 5th since the success -> lock #1 of a fresh row (counters were cleared)
check(st == 429 and r["detail"]["retryAfter"] <= 300, "first lock of a fresh counter is 5 minutes")
expire_locks()
for _ in range(4):
    login(A, "wrong")
st, r = login(A, "wrong")
check(st == 429 and 595 <= r["detail"]["retryAfter"] <= 600, "second lock is longer (10 minutes)")

# ---- admin can see locked users and unlock ----
st, d = login("admintest", "testpass123")
check(st == 200, "admin login"); adm = d["access_token"]
st, d = call("GET", "/admin/users", token=adm)
row = next(u for u in d["users"] if u["id"] == A)
check(row["loginLocked"] and row["lockedUntil"] and d["summary"]["locked"] >= 1, "admin sees the account as locked")
tok = login(B, "demo123")[1]["access_token"]
check(call("POST", f"/admin/users/{A}/unlock", None, tok)[0] == 403, "a student cannot unlock accounts")
st, r = call("POST", f"/admin/users/{A}/unlock", None, adm)
check(st == 200 and not r["loginLocked"], "admin unlocks the account")
check(login(A, "demo123")[0] == 200, "unlocked user can log in right away")
check(call("POST", "/admin/users/nobody/unlock", None, adm)[0] == 404, "unlock unknown user -> 404")
st, d = call("GET", "/admin/users", token=adm)
check(next(u for u in d["users"] if u["id"] == A)["loginLocked"] is False, "dashboard no longer shows the lock")

# ---- one IP spraying many accounts gets blocked (15 wrong tries in total) ----
expire_locks()
con = sqlite3.connect(DB); con.execute("DELETE FROM login_throttle"); con.commit(); con.close()
ids = [f"65110000{n:02d}" for n in range(10, 30)]
blocked_at = None
for n, i in enumerate(ids, start=1):
    st, r = login(i, "x")
    if st == 429:
        blocked_at = n
        break
check(blocked_at == 15, f"the IP is blocked on its 15th wrong try (blocked at {blocked_at})")
check(login(B, "demo123")[0] == 429, "a blocked IP can't log in, even with a correct password")
print("ALL OK")
