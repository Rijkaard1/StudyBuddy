"""Admin delete-user + activity log test (standard library only).
Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_activity.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8007
Then run:  python test_activity.py [base_url] [path_to_db_file]
"""
import json
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8007"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_activity.db"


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


def login(i, pw="demo123"):
    return call("POST", "/auth/login", {"id": i, "password": pw})


def log(tok, qs=""):
    return call("GET", "/admin/activity" + qs, token=tok)[1]


A = "admintest"
st, d = login(A, "wrong"); st2, d2 = login(A, "wrong")
st, d = login(A, "testpass123"); adm = d["access_token"]
entries = log(adm)["entries"]
check(entries[0]["action"] == "admin_login" and entries[0]["actorName"] == "Admin" and "from " in entries[0]["details"], "admin sign-in is logged (with where from)")
check(sum(e["action"] == "admin_login_failed" for e in entries) == 2, "failed admin sign-ins are logged too")

# --- admin actions are logged ---
NAT, MINT, KONG = "6511000002", "6511000003", "6511000006"
call("POST", f"/admin/users/{NAT}/suspend", {"days": 7}, adm)
call("POST", f"/admin/users/{NAT}/reactivate", None, adm)
call("POST", f"/admin/users/{MINT}/suspend", {"days": None}, adm)
call("POST", f"/admin/users/{MINT}/terminate", None, adm)
call("POST", f"/admin/users/{NAT}/unlock", None, adm)
e = log(adm)["entries"]
acts = [(x["action"], x["targetId"], x["details"]) for x in e[:5]]
check(acts[0][0] == "unlock" and acts[1][0] == "terminate" and acts[2][0] == "suspend" and acts[2][2] == "until lifted"
      and acts[3][0] == "reactivate" and acts[4][0] == "suspend" and acts[4][2] == "7 days", "suspend / reactivate / terminate / unlock are logged, newest first, with details")
check(e[4]["actorId"] == A and e[4]["targetName"] == "Nat Anuwat", "each entry says who did it and to whom")
check(call("POST", f"/admin/users/{NAT}/suspend", {"days": 1}, adm)[0] == 200 and log(adm)["entries"][0]["details"] == "1 day", "singular '1 day'")
call("POST", f"/admin/users/{NAT}/reactivate", None, adm)

# --- lockouts are logged ---
for _ in range(5):
    login(KONG, "wrong")
e = log(adm)["entries"][0]
check(e["action"] == "locked_out" and e["targetId"] == KONG and "5 min" in e["details"] and e["actorId"] is None, "a student lockout is logged")
n_before = len(log(adm)["entries"])
for _ in range(6):
    login("0000000000", "x")
check(len(log(adm)["entries"]) == n_before, "made-up IDs don't flood the log")

# --- filters and paging ---
check(all(x["action"] in ("suspend", "reactivate", "terminate", "unlock", "delete_user") for x in log(adm, "?group=admin")["entries"]), "filter: admin actions")
check(all(x["action"].startswith("admin_login") for x in log(adm, "?group=signins")["entries"]), "filter: sign-ins")
check(all(x["action"] in ("locked_out", "self_delete") for x in log(adm, "?group=security")["entries"]), "filter: security events")
check(call("GET", "/admin/activity?group=bogus", token=adm)[0] == 422, "unknown filter rejected")
p1 = log(adm, "?limit=3"); p2 = log(adm, f"?limit=3&before={p1['entries'][-1]['id']}")
check(len(p1["entries"]) == 3 and p1["hasMore"] and p2["entries"][0]["id"] < p1["entries"][-1]["id"], "paging: 'load more' continues where it stopped")

# --- who may see the log ---
st_tok = login("6511000004")[1]["access_token"]
check(call("GET", "/admin/activity", token=st_tok)[0] == 403, "students can't read the log")
check(call("GET", "/admin/activity")[0] == 401, "neither can anonymous visitors")

# --- admin deletes a student ---
VICTIM = {"id": "6566660001", "name": "Spam Account", "email": "spam.account@kbu.ac.th", "password": "secret1", "acceptedPrivacy": True}
call("POST", "/auth/signup", VICTIM); vt = call("POST", "/auth/verify", {"id": VICTIM["id"], "code": "555555"})[1]["access_token"]
nt = login(NAT)[1]["access_token"]
befriend(vt, NAT, nt, VICTIM["id"])
call("POST", f"/chat/{NAT}/messages", {"type": "text", "content": "buy my stuff"}, vt)
call("POST", f"/admin/users/{VICTIM['id']}/suspend", {"days": 3}, adm)       # an earlier log entry about the victim
call("POST", f"/admin/users/{VICTIM['id']}/unlock", None, adm)
call("POST", f"/admin/users/{VICTIM['id']}/reactivate", None, adm)
check(any(x["targetName"] == "Spam Account" for x in log(adm)["entries"]), "before deleting, the log names the student")

check(call("POST", f"/admin/users/{VICTIM['id']}/delete", {"confirmId": "wrong"}, adm)[0] == 400, "wrong confirmation: nothing deleted")
check(call("POST", f"/admin/users/{VICTIM['id']}/delete", {"confirmId": VICTIM["id"]}, st_tok)[0] == 403, "a student can't delete anyone")
check(call("POST", f"/admin/users/{A}/delete", {"confirmId": A}, adm)[0] == 400, "the admin account can't be deleted")
check(call("POST", "/admin/users/nobody/delete", {"confirmId": "nobody"}, adm)[0] == 404, "unknown student -> 404")
check(call("GET", "/users/me", token=vt)[0] == 200, "still exists after the failed attempts")
st, r = call("POST", f"/admin/users/{VICTIM['id']}/delete", {"confirmId": f" {VICTIM['id']} "}, adm)
check(st == 200, "typing the exact ID deletes the student")
check(login(VICTIM["id"], "secret1")[0] == 401 and call("GET", "/users/me", token=vt)[0] == 401, "they can't log in and their token is dead")
check(all(u["id"] != VICTIM["id"] for u in call("GET", "/admin/users", token=adm)[1]["users"]), "gone from the admin list")
fl = [f for f in call("GET", "/friends", token=nt)[1] if f.get("deleted")]
check(len(fl) == 1 and fl[0]["name"] == "Deleted student", "the friend still sees the chat as 'Deleted student' (messages kept)")
check([m["content"] for m in call("GET", f"/chat/{fl[0]['id']}/messages", token=nt)[1]] == ["buy my stuff"], "...with the message still readable")

# --- the log is scrubbed ---
e = log(adm)["entries"]
check(e[0]["action"] == "delete_user" and e[0]["targetName"] == "Deleted student" and e[0]["targetId"].startswith("deleted-") and e[0]["actorId"] == A,
      "the deletion is logged, naming only the anonymous placeholder")
dump = json.dumps(sql("SELECT * FROM activity_log"))
check(VICTIM["id"] not in dump and "Spam Account" not in dump and "spam.account" not in dump, "no trace of the real ID or name anywhere in the log")
check(all(x["targetName"] == "Deleted student" for x in e if x["targetId"] and x["targetId"].startswith("deleted-")), "earlier entries about them were scrubbed too")
check(sum(1 for x in e if x["targetId"] == e[0]["targetId"]) >= 3, "...but they still exist (suspend, unlock, delete), now about the placeholder")

# --- a student deleting themselves is logged and scrubbed ---
ME = {"id": "6566660002", "name": "Self Deleter", "email": "self.deleter@kbu.ac.th", "password": "secret1", "acceptedPrivacy": True}
call("POST", "/auth/signup", ME); mt = call("POST", "/auth/verify", {"id": ME["id"], "code": "555555"})[1]["access_token"]
for _ in range(5):
    login(ME["id"], "wrong")                                                  # locked_out entry naming them
check(any(x["action"] == "locked_out" and x["targetName"] == "Self Deleter" for x in log(adm)["entries"]), "lockout names the student while the account exists")
call("POST", f"/admin/users/{ME['id']}/unlock", None, adm)
sql("DELETE FROM login_throttle")      # this test made ~18 wrong tries from one IP, which locks that IP (by design)
check(call("POST", "/users/me/delete", {"password": "secret1"}, mt)[0] == 200, "student deletes their own account")
e = log(adm)["entries"]
check(e[0]["action"] == "self_delete" and e[0]["targetName"] == "Deleted student" and e[0]["actorName"] == "Deleted student", "self-deletion is logged anonymously")
dump = json.dumps(sql("SELECT * FROM activity_log"))
check(ME["id"] not in dump and "Self Deleter" not in dump, "their name and ID were scrubbed from older entries")

# --- one-year retention ---
sql("INSERT INTO activity_log (created_at, actor_id, actor_name, action, target_id, target_name, details) VALUES (datetime('now','-400 days'),'x','Old Admin','suspend','y','Old Target','old')")
sql("INSERT INTO activity_log (created_at, actor_id, actor_name, action, target_id, target_name, details) VALUES (datetime('now','-300 days'),'x','Recent Admin','suspend','y','Recent Target','ok')")
check(sql("SELECT COUNT(*) FROM activity_log WHERE actor_name='Old Admin'")[0][0] == 1, "(an old entry exists before cleanup)")
r = log(adm)
names = [x["actorName"] for x in r["entries"]]
check("Old Admin" not in names and sql("SELECT COUNT(*) FROM activity_log WHERE actor_name='Old Admin'")[0][0] == 0, "entries older than a year are removed")
check(sql("SELECT COUNT(*) FROM activity_log WHERE actor_name='Recent Admin'")[0][0] == 1 and r["retentionDays"] == 365, "entries within a year are kept")
print("ALL OK")
