"""Account deletion + privacy consent test (standard library only).
Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_delete.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8006
Then run:  python test_delete.py [base_url] [path_to_db_file]
"""
import json
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8006"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_delete.db"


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


def befriend(t1, id2, t2, id1):
    """Friend requests: t1 (id1) asks id2, then t2 (id2) accepts."""
    assert call("POST", f"/friends/{id2}", token=t1)[0] == 200
    assert call("POST", f"/friends/requests/{id1}/accept", token=t2)[0] == 200


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        sys.exit(1)


def sql(q, *a):
    con = sqlite3.connect(DB); rows = con.execute(q, a).fetchall(); con.commit(); con.close(); return rows


ME = {"id": "6588880001", "name": "Delete Me", "email": "delete.me@kbu.ac.th", "password": "secret1"}
FRIEND = "6511000002"

# ---- privacy consent at sign-up ----
st, r = call("POST", "/auth/signup", ME)
check(st == 422 and "privacy" in r["detail"].lower(), "sign-up is refused without accepting the privacy notice")
check(sql("SELECT COUNT(*) FROM users WHERE id=?", ME["id"])[0][0] == 0, "...and no account is created")
check(call("POST", "/auth/signup", {**ME, "acceptedPrivacy": False})[0] == 422, "an unticked box (false) is refused too")
st, r = call("POST", "/auth/signup", {**ME, "acceptedPrivacy": True})
check(st == 200, "sign-up works once accepted")
rec = sql("SELECT version, accepted_at FROM consents WHERE user_id=?", ME["id"])
check(len(rec) == 1 and rec[0][0] == "2026-12.5" and rec[0][1], "the acceptance (version + time) is recorded")
st, r = call("POST", "/auth/verify", {"id": ME["id"], "code": "555555"})
check(st == 200, "verify"); tok = r["access_token"]
call("PUT", "/users/me/profile", {"gender": "Male", "major": "Law", "subjects": ["Contracts"], "freeDays": ["Mon"], "classDays": ["Tue"], "avatar": "data:image/png;base64,iVBORw0KGgo="}, tok)

# ---- chat history with a friend ----
ft = call("POST", "/auth/login", {"id": FRIEND, "password": "demo123"})[1]["access_token"]
befriend(tok, FRIEND, ft, ME["id"])
call("POST", f"/chat/{FRIEND}/messages", {"type": "text", "content": "hello from me"}, tok)
call("POST", f"/chat/{ME['id']}/messages", {"type": "text", "content": "hello back"}, ft)
call("POST", f"/chat/{FRIEND}/messages", {"type": "text", "content": "see you friday"}, tok)
check(len(call("GET", f"/chat/{ME['id']}/messages", token=ft)[1]) == 3, "friend sees 3 messages before deletion")

# ---- the delete itself ----
check(call("POST", "/users/me/delete", {"password": "secret1"})[0] == 401, "deleting needs login")
st, r = call("POST", "/users/me/delete", {"password": "wrong"}, tok)
check(st == 401 and r["detail"]["attemptsLeft"] == 4 and r["detail"].get("wrongPassword"), "wrong password: refused, 4 attempts left")
check(call("GET", "/users/me", token=tok)[0] == 200, "...and the account still exists")
admin = call("POST", "/auth/login", {"id": "admintest", "password": "testpass123"})[1]["access_token"]
check(call("POST", "/users/me/delete", {"password": "testpass123"}, admin)[0] == 403, "an admin account can't be deleted this way")
st, r = call("POST", "/users/me/delete", {"password": "secret1"}, tok)
check(st == 200, "correct password: account deleted")
check(sql("SELECT COUNT(*) FROM login_throttle WHERE key LIKE ?", ME["id"] + "%")[0][0] == 0, "login-attempt counters removed (checked right after deleting)")

# ---- the person is gone ----
check(call("POST", "/auth/login", {"id": ME["id"], "password": "secret1"})[0] == 401, "can't log in any more")
check(call("GET", "/users/me", token=tok)[0] == 401, "the old login token stops working")
check(sql("SELECT COUNT(*) FROM users WHERE id=?", ME["id"])[0][0] == 0, "no row with the real Student ID remains")
check(sql("SELECT COUNT(*) FROM users WHERE email=?", ME["email"])[0][0] == 0, "the real email is gone")
ph = sql("SELECT id, name, email, major, gender, free_days, class_days, avatar, role, status, is_verified FROM users WHERE id LIKE 'deleted-%'")
check(len(ph) == 1 and ph[0][1] == "Deleted student" and ph[0][3:8] == ("", "", "", "", "") and ph[0][8] == "deleted" and not ph[0][10],
      "only an anonymous 'Deleted student' placeholder is left")
gone = "Delete Me delete.me Law 6588880001"
dump = json.dumps(sql("SELECT * FROM users")) + json.dumps(sql("SELECT * FROM friendships")) + json.dumps(sql("SELECT * FROM messages"))
check("6588880001" not in dump and "delete.me@kbu.ac.th" not in dump and "Delete Me" not in dump, "name, email and Student ID appear nowhere in users, friendships or messages")
check(sql("SELECT COUNT(*) FROM study_subjects")[0][0] == 0, "subjects erased")
check(sql("SELECT COUNT(*) FROM consents WHERE user_id=?", ME["id"])[0][0] == 0, "consent record removed")
check(sql("SELECT COUNT(*) FROM verification_codes WHERE user_id=?", ME["id"])[0][0] == 0, "verification codes removed")

# ---- what the friend sees ----
st, fl = call("GET", "/friends", token=ft)
dl = [f for f in fl if f.get("deleted")]
check(st == 200 and len(dl) == 1 and dl[0]["name"] == "Deleted student" and dl[0]["email"] == "" and dl[0]["avatar"] == "",
      "friend's list shows 'Deleted student' with no photo or email")
check(dl[0]["lastMessage"]["text"] == "see you friday", "...with the last message")
did = dl[0]["id"]
hist = call("GET", f"/chat/{did}/messages", token=ft)[1]
check([m["content"] for m in hist] == ["hello from me", "hello back", "see you friday"], "friend can still read the whole chat, in order")
check(hist[0]["from"] == did and hist[1]["from"] == FRIEND, "messages from the deleted student now point at the placeholder")
check(call("POST", f"/chat/{did}/messages", {"type": "text", "content": "hi?"}, ft)[0] == 404, "friend can't reply to a deleted student")
check(call("POST", f"/friends/{did}", token=ft)[0] == 404, "nobody can befriend the placeholder")
check(all(u["id"] != did for u in call("GET", "/users", token=ft)[1]), "placeholder is not in search results")
check(all(u["id"] != did for u in call("GET", "/admin/users", token=admin)[1]["users"]), "placeholder is not in the admin user list")
p = call("GET", f"/chat/poll?friend={did}&after=0", token=ft)[1]
check(len(p["messages"]) == 3 and any(f.get("deleted") for f in p["friends"]), "polling keeps working for a chat with a deleted student")

# ---- the ID and email can be used again ----
st, r = call("POST", "/auth/signup", {**ME, "acceptedPrivacy": True})
check(st == 200, "the same Student ID and email can sign up again")
st, r = call("POST", "/auth/verify", {"id": ME["id"], "code": "555555"})
tok2 = r["access_token"]
check(call("GET", f"/friends", token=tok2)[1] == [], "the new account starts with no friends and no old chats")
print("ALL OK")
