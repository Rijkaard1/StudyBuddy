"""Admin smoke test (standard library only).
Start the server with a THROWAWAY database and test admin credentials:
  set DATABASE_URL=sqlite:///./test_admin.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8001
Then run:  python test_admin.py [base_url]
"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8001"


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


st, d = call("POST", "/auth/login", {"id": "admintest", "password": "testpass123"})
check(st == 200 and d["user"]["role"] == "admin", "admin login"); admin = d["access_token"]
st, s = call("POST", "/auth/login", {"id": "6511000002", "password": "demo123"})
check(st == 200, "student login"); student = s["access_token"]

check(call("GET", "/admin/users", token=student)[0] == 403, "student cannot open admin API")
check(call("GET", "/admin/users")[0] == 401, "anonymous cannot open admin API")

st, d = call("GET", "/admin/users", token=admin)
check(st == 200 and d["summary"]["total"] == 6, "admin sees 6 students")
check(all(u["id"] != "admintest" for u in d["users"]), "admin not listed as a user")
nat = next(u for u in d["users"] if u["id"] == "6511000002")
check(nat["online"] and nat["lastActiveAt"], "Nat shows as online with a last-active time")
check(d["summary"]["online"] >= 1, "online count")
check(all(u["id"] != "admintest" for u in call("GET", "/users", token=student)[1]), "admin hidden from student search")

# suspend for 1 day
st, r = call("POST", "/admin/users/6511000002/suspend", {"days": 1}, admin)
check(st == 200 and r["status"] == "suspended" and r["suspendedUntil"], "suspend 1 day")
check(call("GET", "/users/me", token=student)[0] == 401, "suspended user's token stops working")
st, r = call("POST", "/auth/login", {"id": "6511000002", "password": "demo123"})
check(st == 403 and "suspended until" in r["detail"], "suspended user cannot log in")

# reactivate
check(call("POST", "/admin/users/6511000002/reactivate", None, admin)[0] == 200, "reactivate")
st, r = call("POST", "/auth/login", {"id": "6511000002", "password": "demo123"})
check(st == 200, "reactivated user can log in again")

# indefinite suspend, then terminate
st, r = call("POST", "/admin/users/6511000002/suspend", {"days": None}, admin)
check(st == 200 and r["suspendedUntil"] is None, "suspend until lifted")
st, r = call("POST", "/admin/users/6511000002/terminate", None, admin)
check(st == 200 and r["status"] == "terminated", "terminate")
st, r = call("POST", "/auth/login", {"id": "6511000002", "password": "demo123"})
check(st == 403 and "terminated" in r["detail"], "terminated user cannot log in")
check(call("POST", "/admin/users/6511000002/suspend", {"days": 1}, admin)[0] == 400, "cannot suspend a terminated user")
st, d = call("GET", "/admin/users", token=admin)
check(d["summary"]["terminated"] == 1, "summary counts terminated")

# protections
check(call("POST", "/admin/users/admintest/terminate", None, admin)[0] == 400, "admin cannot terminate self")
check(call("POST", "/admin/users/nobody/terminate", None, admin)[0] == 404, "unknown user -> 404")
check(call("POST", "/admin/users/6511000003/suspend", {"days": 0}, admin)[0] == 422, "invalid duration rejected")
check(call("POST", "/admin/users/6511000003/suspend", {"days": 1}, student)[0] in (401, 403), "student cannot suspend")
# wrong admin password
check(call("POST", "/auth/login", {"id": "admintest", "password": "wrong"})[0] == 401, "wrong admin password rejected")
print("ALL OK")
