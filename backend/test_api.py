"""Smoke test using only the standard library.
Start the server first:  uvicorn app.main:app --port 8000
Then run:                python test_api.py [base_url]
(Creates one test account, 6599999999, so run it against a throwaway database.)"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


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


st, d = call("POST", "/auth/login", {"id": "6511000001", "password": "demo123"})
check(st == 200, "demo login"); tok = d["access_token"]
check(call("POST", "/auth/login", {"id": "6511000001", "password": "bad"})[0] == 401, "wrong password rejected")
check(len(call("GET", "/users", token=tok)[1]) >= 5, "user list")
check(call("GET", "/users")[0] == 401, "user list needs login")

s = {"id": "6599999999", "name": "New Kid", "email": "new@kbu.ac.th", "password": "secret1", "acceptedPrivacy": True}
check(call("POST", "/auth/signup", s)[0] == 200, "signup")
check(call("POST", "/auth/signup", {**s, "id": "6500000000"})[0] == 400, "duplicate email rejected")
check(call("POST", "/auth/login", {"id": s["id"], "password": "secret1"})[0] == 403, "unverified cannot log in")
check(call("POST", "/auth/verify", {"id": s["id"], "code": "000000"})[0] == 400, "wrong code rejected")
st, d = call("POST", "/auth/verify", {"id": s["id"], "code": "555555"})
check(st == 200, "verify with 555555"); tok2 = d["access_token"]
st, d = call("PUT", "/users/me/profile", {"gender": "Male", "major": "Law", "freeDays": ["Mon"], "classDays": ["Tue"]}, tok2)
check(st == 200 and d["major"] == "Law" and d["freeDays"] == ["Mon"], "profile saved")
check(call("POST", "/auth/signup", s)[0] == 400, "verified account cannot re-signup")
check(call("POST", "/auth/forgot/request", {"id": s["id"], "email": "wrong@x.com"})[0] == 404, "forgot: wrong email")
check(call("POST", "/auth/forgot/reset", {"id": s["id"], "code": "555555", "new_password": "newpass1"})[0] == 200, "forgot: reset")
check(call("POST", "/auth/login", {"id": s["id"], "password": "newpass1"})[0] == 200, "login with new password")
check(call("POST", "/auth/change-password/confirm", {"code": "555555", "new_password": "x"}, tok2)[0] == 422, "short password rejected")
print("ALL OK")
