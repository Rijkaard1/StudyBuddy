"""Email verification test. Uses a fake Brevo server, so no real email is sent.

Start the backend with a THROWAWAY database and the fake email service:
  set DATABASE_URL=sqlite:///./test_email.db
  set BREVO_API_KEY=fake
  set MAIL_FROM=sender@example.com
  set BREVO_API_URL=http://127.0.0.1:9100/mail
  set CODE_RESEND_COOLDOWN_SECONDS=2
  uvicorn app.main:app --port 8003
Then run:  python test_email.py [base_url] [path_to_db_file]
"""
import json
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8003"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_email.db"

inbox = []          # emails received by the fake Brevo server
FAIL_FOR = "fail@kbu.ac.th"


class FakeBrevo(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        to = body["to"][0]["email"]
        if to == FAIL_FOR:
            self.send_response(500); self.end_headers(); return
        assert self.headers["api-key"] == "fake"
        inbox.append({"to": to, "subject": body["subject"], "text": body["textContent"],
                      "sender": body["sender"]["email"]})
        self.send_response(201); self.end_headers(); self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 9100), FakeBrevo)
threading.Thread(target=srv.serve_forever, daemon=True).start()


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


def last_code(to):
    mails = [m for m in inbox if m["to"] == to]
    return re.search(r"is (\d{6})", mails[-1]["text"]).group(1)


def wrong(code):
    return "000000" if code != "000000" else "111111"


S = {"id": "6577777777", "name": "Mail Tester", "email": "mail.tester@kbu.ac.th", "password": "secret1", "acceptedPrivacy": True}

# ---- signup ----
st, r = call("POST", "/auth/signup", S)
check(st == 200 and "devHint" not in r, "signup succeeds and never reveals a code")
check(len(inbox) == 1 and inbox[0]["to"] == S["email"], "one email sent to the signup address")
check(inbox[0]["sender"] == "sender@example.com", "email uses the configured sender")
code = last_code(S["email"])
check(call("POST", "/auth/signup", S)[0] == 429, "immediate second request is rate limited")
time.sleep(2.2)

# ---- wrong guesses ----
st, r = call("POST", "/auth/verify", {"id": S["id"], "code": "555555"})
check(st == 400, "the old fixed code 555555 no longer works")
for i in range(4):
    call("POST", "/auth/verify", {"id": S["id"], "code": wrong(code)})
st, r = call("POST", "/auth/verify", {"id": S["id"], "code": code})
check(st == 429, "after 5 wrong guesses even the right code is refused")
check(call("POST", "/auth/login", {"id": S["id"], "password": S["password"]})[0] == 403, "still unverified")

# ---- resend, then verify ----
time.sleep(2.2)
st, r = call("POST", "/auth/resend", {"id": S["id"]})
check(st == 200 and len(inbox) == 2, "resend sends a fresh email")
new = last_code(S["email"])
st, r = call("POST", "/auth/verify", {"id": S["id"], "code": new})
check(st == 200 and r["access_token"], "new code verifies the account")
tok = r["access_token"]
check(call("POST", "/auth/verify", {"id": S["id"], "code": new})[0] == 400, "a verified account can't be verified again")

# ---- expiry (age the code in the database) ----
time.sleep(2.2)
call("POST", "/auth/forgot/request", {"id": S["id"], "email": S["email"]})
c1 = last_code(S["email"])
con = sqlite3.connect(DB); con.execute("UPDATE verification_codes SET expires_at='2000-01-01 00:00:00' WHERE purpose='reset'"); con.commit(); con.close()
st, r = call("POST", "/auth/forgot/reset", {"id": S["id"], "code": c1, "new_password": "newpass1"})
check(st == 400 and "expired" in r["detail"], "expired code is rejected")

# ---- forgot password ----
time.sleep(2.2)
check(call("POST", "/auth/forgot/request", {"id": S["id"], "email": "other@kbu.ac.th"})[0] == 404, "wrong email gets no code")
n = len(inbox)
check(call("POST", "/auth/forgot/request", {"id": S["id"], "email": S["email"]})[0] == 200 and len(inbox) == n + 1, "reset email sent")
c2 = last_code(S["email"])
check(call("POST", "/auth/forgot/reset", {"id": S["id"], "code": c2, "new_password": "newpass1"})[0] == 200, "password reset with emailed code")
check(call("POST", "/auth/forgot/reset", {"id": S["id"], "code": c2, "new_password": "again123"})[0] == 400, "a code can only be used once")
check(call("POST", "/auth/login", {"id": S["id"], "password": "newpass1"})[0] == 200, "login with the new password")
check(call("POST", "/auth/login", {"id": S["id"], "password": "secret1"})[0] == 401, "old password no longer works")

# ---- signup code can't be used for other purposes ----
time.sleep(2.2)
call("POST", "/auth/change-password/request", token=tok)
cc = last_code(S["email"])
check(call("POST", "/auth/forgot/reset", {"id": S["id"], "code": cc, "new_password": "hack1234"})[0] == 400, "a change-password code can't reset a password")

# ---- change password ----
check(call("POST", "/auth/change-password/confirm", {"code": cc, "new_password": "changed1"}, tok)[0] == 200, "change password with emailed code")
check(call("POST", "/auth/login", {"id": S["id"], "password": "changed1"})[0] == 200, "login after change")

# ---- email provider failure ----
st, r = call("POST", "/auth/signup", {"id": "6566666666", "name": "Fail", "email": FAIL_FOR, "password": "secret1", "acceptedPrivacy": True})
check(st == 502 and "couldn't send" in r["detail"], "email provider failure gives a clear 502, not a crash")

# ---- the database stores only hashes ----
con = sqlite3.connect(DB)
stored = [row[0] for row in con.execute("SELECT code_hash FROM verification_codes")]
con.close()
check(stored and all(len(h) == 64 and not h.isdigit() for h in stored), "only hashed codes are stored")
print("ALL OK")
