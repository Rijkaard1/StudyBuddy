"""Block + report test (standard library only).
Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_safety.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8008
Then run:  python test_safety.py [base_url] [path_to_db_file]
"""
import json
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8008"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_safety.db"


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
    st, d = call("POST", "/auth/login", {"id": i, "password": pw}); assert st == 200, d; return d["access_token"]


def signup(i, name):
    call("POST", "/auth/signup", {"id": i, "name": name, "email": f"{i}@kbu.ac.th", "password": "secret1", "acceptedPrivacy": True})
    return call("POST", "/auth/verify", {"id": i, "code": "555555"})[1]["access_token"]


def send(tok, to, text, type_="text"):
    return call("POST", f"/chat/{to}/messages", {"type": type_, "content": text}, tok)


def friend_ids(tok): return [f["id"] for f in call("GET", "/friends", token=tok)[1]]
def search_ids(tok): return [u["id"] for u in call("GET", "/users", token=tok)[1]]


PLOY, NAT, MINT, BOOK, FAH, KONG = "6511000001", "6511000002", "6511000003", "6511000004", "6511000005", "6511000006"
ploy, nat, mint = login(PLOY), login(NAT), login(MINT)
adm = login("admintest", "testpass123")

# ================= blocking =================
befriend(ploy, NAT, nat, PLOY); befriend(ploy, MINT, mint, PLOY)
send(ploy, NAT, "hi Nat"); send(nat, PLOY, "hi Ploy"); send(ploy, MINT, "hi Mint")
check(call("POST", f"/blocks/{PLOY}", token=ploy)[0] == 400, "can't block yourself")
check(call("POST", "/blocks/nobody", token=ploy)[0] == 404, "unknown student -> 404")
check(call("POST", "/blocks/admintest", token=ploy)[0] == 404, "the admin can't be blocked")
check(call("POST", f"/blocks/{NAT}")[0] == 401, "blocking needs login")
check(call("POST", f"/blocks/{NAT}", token=ploy)[0] == 200, "Ploy blocks Nat")
check(call("POST", f"/blocks/{NAT}", token=ploy)[0] == 200, "blocking twice is harmless")
check(NAT not in friend_ids(ploy) and PLOY not in friend_ids(nat), "hidden from each other's friends lists")
check(NAT not in search_ids(ploy) and PLOY not in search_ids(nat), "hidden from each other's search")
check(MINT in friend_ids(ploy) and MINT in search_ids(nat), "other people are unaffected")
check(send(nat, PLOY, "can you see this?")[0] == 403 and send(ploy, NAT, "hello?")[0] == 403, "neither can message the other")
check(call("GET", f"/chat/{NAT}/messages", token=ploy)[0] == 403 and call("GET", f"/chat/{PLOY}/messages", token=nat)[0] == 403, "neither can read the chat while blocked")
check(call("GET", f"/chat/poll?friend={NAT}&after=0", token=ploy)[1]["messages"] == [], "polling returns nothing for a blocked chat")
check(call("POST", f"/friends/{PLOY}", token=nat)[0] == 404 and call("POST", f"/friends/{NAT}", token=ploy)[0] == 404, "can't (re)add each other, and the answer doesn't reveal a block")
b = call("GET", "/blocks", token=ploy)[1]
check([x["id"] for x in b] == [NAT] and call("GET", "/blocks", token=nat)[1] == [], "only the blocker sees the block in their list")
check(call("DELETE", f"/blocks/{NAT}", token=nat)[0] == 200 and call("GET", "/blocks", token=ploy)[1][0]["id"] == NAT, "the blocked person can't remove someone else's block")

# unblock restores everything, history intact
check(call("DELETE", f"/blocks/{NAT}", token=ploy)[0] == 200, "Ploy unblocks Nat")
check(call("DELETE", f"/blocks/{NAT}", token=ploy)[0] == 200, "unblocking twice is harmless")
check(NAT in friend_ids(ploy) and PLOY in friend_ids(nat) and NAT in search_ids(ploy), "everything comes back after unblocking")
check([m["content"] for m in call("GET", f"/chat/{NAT}/messages", token=ploy)[1]] == ["hi Nat", "hi Ploy"], "the old chat is intact (blocked messages were never stored)")
check(send(nat, PLOY, "back again")[0] == 200, "messaging works again")

# blocking from the other side hides both ways too
check(call("POST", f"/blocks/{PLOY}", token=nat)[0] == 200 and PLOY not in friend_ids(nat) and NAT not in friend_ids(ploy), "it works the same when the other person blocks")
call("DELETE", f"/blocks/{PLOY}", token=nat)

# ================= reporting =================
check(call("POST", "/reports", {"targetId": NAT, "reason": "spam"})[0] == 401, "reporting needs login")
check(call("POST", "/reports", {"targetId": PLOY, "reason": "spam"}, ploy)[0] == 400, "can't report yourself")
check(call("POST", "/reports", {"targetId": "nobody", "reason": "spam"}, ploy)[0] == 404, "unknown student -> 404")
check(call("POST", "/reports", {"targetId": KONG, "reason": "spam"}, ploy)[0] == 403, "can only report someone you've chatted with (a friend)")
check(call("POST", "/reports", {"targetId": NAT, "reason": "rude"}, ploy)[0] == 422, "unknown reason rejected")
check(call("POST", "/reports", {"targetId": NAT, "reason": "spam", "note": "x" * 501}, ploy)[0] == 422, "very long note rejected")

for i in range(12):
    send(nat, PLOY, f"message number {i + 1}")
send(nat, PLOY, "data:image/svg+xml;utf8,%3Csvg%3E%3C/svg%3E", "gif")
send(ploy, NAT, "a" * 600)
st, r = call("POST", "/reports", {"targetId": NAT, "reason": "harassment", "note": "  keeps   sending  rude   stuff "}, ploy)
check(st == 200, "report filed")
check(call("POST", "/reports", {"targetId": NAT, "reason": "spam"}, ploy)[0] == 409, "a second open report on the same student is refused")

# admin sees it
check(call("GET", "/admin/reports", token=ploy)[0] == 403 and call("GET", "/admin/reports")[0] == 401, "only the admin can read reports")
d = call("GET", "/admin/reports", token=adm)[1]
rep = d["reports"][0]
check(d["openCount"] == 1 and rep["reporterName"] == "Ploy Sirisak" and rep["targetName"] == "Nat Anuwat" and rep["reason"] == "harassment"
      and rep["reasonLabel"] == "Bullying or harassment" and rep["note"] == "keeps sending rude stuff", "admin sees who reported whom, why, and the tidied note")
ev = rep["evidence"]
check(len(ev) == 10, "the last 10 messages are attached")
check(ev[-1]["fromReporter"] is True and len(ev[-1]["text"]) == 400, "...newest last, long text cut to 400 characters")
check(ev[-2]["text"] == "[sticker]" and ev[-2]["fromReporter"] is False, "...stickers shown as a placeholder, not the image data")
check(ev[0]["text"] == "message number 5" and ev[0]["fromReporter"] is False, "...older messages are left out")
check(call("GET", "/admin/users", token=adm)[1]["summary"]["reportsOpen"] == 1, "the user list summary shows 1 open report")

# reporting still works when the reporter has blocked the person
call("POST", f"/blocks/{MINT}", token=ploy)
check(call("POST", "/reports", {"targetId": MINT, "reason": "spam"}, ploy)[0] == 200, "you can report someone you've blocked")
call("DELETE", f"/blocks/{MINT}", token=ploy)
# a second student reports Nat -> 'other reporters' count
befriend(mint, NAT, nat, MINT); send(mint, NAT, "hello")
check(call("POST", "/reports", {"targetId": NAT, "reason": "spam"}, mint)[0] == 200, "another student reports Nat")
d = call("GET", "/admin/reports", token=adm)[1]
nat_reps = [x for x in d["reports"] if x["targetId"] == NAT]
check(len(nat_reps) == 2 and all(x["otherReporters"] == 1 for x in nat_reps), "admin sees that two different students reported Nat")

# daily limit: 5 reports per reporter per day
extra = [(f"65500000{n}", f"Extra {n}") for n in range(1, 4)]
tokens = {i: signup(i, n) for i, n in extra}
for i, _ in extra:
    befriend(ploy, i, tokens[i], PLOY); send(ploy, i, "hi")
for t in (KONG, FAH, BOOK):
    befriend(ploy, t, login(t), PLOY)
done = 2   # Nat + Mint so far
codes = []
for t in [x[0] for x in extra] + [KONG, FAH, BOOK]:
    st, _r = call("POST", "/reports", {"targetId": t, "reason": "other"}, ploy)
    codes.append(st)
check(codes.count(200) == 3 and codes.count(429) == 3, "after 5 reports in a day, more are refused (429)")

# ================= admin handles reports =================
reports = call("GET", "/admin/reports?status=all", token=adm)[1]["reports"]
other = next(x for x in reports if x["targetId"] == "655000001")
check(call("POST", f"/admin/reports/{other['id']}/handle", {"action": "dismiss"}, ploy)[0] == 403, "a student can't handle reports")
check(call("POST", f"/admin/reports/{other['id']}/handle", {"action": "explode"}, adm)[0] == 422, "unknown action rejected")
check(call("POST", "/admin/reports/99999/handle", {"action": "dismiss"}, adm)[0] == 404, "unknown report -> 404")
st, r = call("POST", f"/admin/reports/{other['id']}/handle", {"action": "dismiss"}, adm)
check(st == 200 and r["openCount"] == len(reports) - 1, "dismiss works and the open count drops")
check(call("POST", f"/admin/reports/{other['id']}/handle", {"action": "dismiss"}, adm)[0] == 400, "a report can only be handled once")
second = next(x for x in reports if x["targetId"] == "655000002")
check(call("POST", f"/admin/reports/{second['id']}/handle", {"action": "resolve"}, adm)[0] == 200, "mark resolved works")
statuses = {x["id"]: x["status"] for x in call("GET", "/admin/reports?status=handled", token=adm)[1]["reports"]}
check(statuses[other["id"]] == "dismissed" and statuses[second["id"]] == "resolved", "the handled filter shows dismissed and resolved reports")
check(all(x["status"] == "open" for x in call("GET", "/admin/reports", token=adm)[1]["reports"]), "the default filter shows only open reports")
check(call("GET", "/admin/reports?status=bogus", token=adm)[0] == 422, "unknown filter rejected")

# suspend from a report: handles ALL open reports about that student
nat_open = [x for x in call("GET", "/admin/reports", token=adm)[1]["reports"] if x["targetId"] == NAT]
check(len(nat_open) == 2, "two open reports about Nat before acting")
st, r = call("POST", f"/admin/reports/{nat_open[0]['id']}/handle", {"action": "suspend", "days": 7}, adm)
check(st == 200 and call("GET", "/users/me", token=nat)[0] == 401, "suspending from a report suspends the student")
check(not [x for x in call("GET", "/admin/reports", token=adm)[1]["reports"] if x["targetId"] == NAT], "...and closes every open report about them")
log = call("GET", "/admin/activity?group=admin&limit=10", token=adm)[1]["entries"]
check(any(e["action"] == "suspend" and e["targetId"] == NAT and "report #" in e["details"] and "7 days" in e["details"] for e in log), "the activity log says it came from a report")
check(any(e["action"] in ("report_dismiss", "report_resolve") for e in log), "dismiss / resolve are logged too")
call("POST", f"/admin/users/{NAT}/reactivate", None, adm)

# terminate from a report
king = next(x for x in call("GET", "/admin/reports?status=all", token=adm)[1]["reports"] if x["targetId"] == "655000003")
check(call("POST", f"/admin/reports/{king['id']}/handle", {"action": "terminate"}, adm)[0] == 200
      and call("POST", "/auth/login", {"id": "655000003", "password": "secret1"})[0] == 403, "terminating from a report works")

# ================= deleting people cleans up =================
nat = login(NAT)
call("POST", f"/blocks/{MINT}", token=nat)
call("POST", "/reports", {"targetId": MINT, "reason": "spam"}, nat)         # Nat reports Mint
check(sql("SELECT COUNT(*) FROM reports WHERE target_id=?", MINT)[0][0] >= 2, "(Mint has reports about her)")
check(call("POST", f"/admin/users/{MINT}/delete", {"confirmId": MINT}, adm)[0] == 200, "admin deletes Mint")
check(sql("SELECT COUNT(*) FROM reports WHERE target_id=?", MINT)[0][0] == 0, "reports ABOUT a deleted student are removed")
check(sql("SELECT COUNT(*) FROM blocks WHERE blocker_id=? OR blocked_id=?", MINT, MINT)[0][0] == 0, "their blocks are removed")
check(sql("SELECT COUNT(*) FROM reports WHERE reporter_id=?", MINT)[0][0] == 0, "(Mint's own reports were re-pointed)")
ploy_reports = sql("SELECT COUNT(*) FROM reports WHERE reporter_id=?", PLOY)[0][0]
check(call("POST", "/users/me/delete", {"password": "demo123"}, ploy)[0] == 200, "Ploy deletes her own account")
check(sql("SELECT COUNT(*) FROM reports WHERE reporter_id=?", PLOY)[0][0] == 0 and sql("SELECT COUNT(*) FROM reports WHERE reporter_id LIKE 'deleted-%'")[0][0] >= ploy_reports,
      "reports she filed stay, now from an anonymous 'Deleted student'")
rows = call("GET", "/admin/reports?status=all", token=adm)[1]["reports"]
check(any(x["reporterName"] == "Deleted student" for x in rows) and "Ploy" not in json.dumps([x["reporterName"] for x in rows]), "the admin sees 'Deleted student', not her name")

# ================= one-year retention =================
sql("INSERT INTO reports (reporter_id, target_id, reason, note, evidence, status, created_at) VALUES ('x','y','spam','old','[]','resolved',datetime('now','-400 days'))")
sql("INSERT INTO reports (reporter_id, target_id, reason, note, evidence, status, created_at) VALUES ('x','y','spam','recent','[]','resolved',datetime('now','-200 days'))")
call("GET", "/admin/activity", token=adm)
check(sql("SELECT COUNT(*) FROM reports WHERE note='old'")[0][0] == 0 and sql("SELECT COUNT(*) FROM reports WHERE note='recent'")[0][0] == 1, "reports older than a year are removed, newer ones kept")
print("ALL OK")
