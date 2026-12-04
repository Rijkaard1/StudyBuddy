"""Friend requests test (standard library only).
Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_friends.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8010
Then run:  python test_friends.py [base_url] [path_to_db_file]
"""
import datetime as dt
import json
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_friends.db"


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


def sql(q, *args, write=False):
    con = sqlite3.connect(DB)
    try:
        rows = con.execute(q, args).fetchall()
        if write:
            con.commit()
        return rows
    finally:
        con.close()


def login(i, pw="demo123"):
    st, d = call("POST", "/auth/login", {"id": i, "password": pw}); assert st == 200, d; return d["access_token"]


def signup(i, name):
    call("POST", "/auth/signup", {"id": i, "name": name, "email": f"{i}@kbu.ac.th", "password": "secret1", "acceptedPrivacy": True})
    return call("POST", "/auth/verify", {"id": i, "code": "555555"})[1]["access_token"]


def ask(tok, to): return call("POST", f"/friends/{to}", token=tok)
def reqs(tok): return call("GET", "/friends/requests", token=tok)[1]
def friend_ids(tok): return [f["id"] for f in call("GET", "/friends", token=tok)[1]]
def send(tok, to, text): return call("POST", f"/chat/{to}/messages", {"type": "text", "content": text}, tok)


A, B, C, D, E = "6511000001", "6511000002", "6511000003", "6511000004", "6511000005"
ta, tb, tc, td, te = login(A), login(B), login(C), login(D), login(E)
adm = login("admintest", "testpass123")

# ---- sending a request does NOT connect anyone ----
st, r = ask(ta, B)
check(st == 200 and r["status"] == "requested", "asking someone sends a request")
check(friend_ids(ta) == [] and friend_ids(tb) == [], "...nobody is a friend yet")
check(send(ta, B, "hi")[0] == 403 and send(tb, A, "hi")[0] == 403, "...and neither can message the other")
check(call("GET", f"/chat/{A}/messages", token=tb)[0] == 403, "...or read a chat")
rb = reqs(tb)
check([x["id"] for x in rb["incoming"]] == [A] and rb["incoming"][0]["email"] == "", "the receiver sees the request (no email shown)")
check(reqs(ta)["outgoing"] == [B] and reqs(ta)["incoming"] == [], "the sender sees it as sent")
check([x["id"] for x in call("GET", "/chat/poll", token=tb)[1]["requests"]["incoming"]] == [A], "the chat poll carries requests too")
check(ask(ta, B)[1]["status"] == "requested" and len(sql("SELECT * FROM friend_requests")) == 1, "asking twice is harmless (one request)")
check(ask(ta, A)[0] == 400, "can't ask yourself")
check(ask(ta, "nobody")[0] == 404 and ask(ta, "admintest")[0] == 404, "unknown students and the admin -> 404")

# ---- accepting ----
check(call("POST", f"/friends/requests/{A}/accept", token=tc)[0] == 404, "someone else can't accept it")
check(call("POST", f"/friends/requests/{C}/accept", token=tb)[0] == 404, "no request from that student -> 404")
check(call("POST", f"/friends/requests/{A}/accept", token=ta)[0] == 404, "the sender can't accept their own request")
check(call("POST", f"/friends/requests/{A}/accept", token=tb)[0] == 200, "the receiver accepts")
check(friend_ids(ta) == [B] and friend_ids(tb) == [A], "now they are friends, both ways")
check(reqs(ta) == {"incoming": [], "outgoing": []} and reqs(tb) == {"incoming": [], "outgoing": []}, "the request is gone")
check(send(ta, B, "hi!")[0] == 200 and send(tb, A, "hello")[0] == 200, "and they can chat")
check(ask(tb, A)[1]["status"] == "friends", "asking an existing friend just says so")
check(call("POST", f"/friends/requests/{A}/accept", token=tb)[0] == 404, "accepting twice -> 404")

# ---- decline: quiet, with a cool-down ----
ask(tc, D)
check(call("POST", f"/friends/requests/{C}/decline", token=td)[0] == 200, "decline")
check(reqs(td)["incoming"] == [] and friend_ids(tc) == [], "declined: gone for the receiver, no friendship")
check(reqs(tc)["outgoing"] == [D], "the sender isn't told (it still looks 'requested')")
check(ask(tc, D)[1]["status"] == "requested" and reqs(td)["incoming"] == [], "asking again right away changes nothing for the receiver")
check(sql("SELECT status FROM friend_requests WHERE sender_id=? AND receiver_id=?", C, D) == [("declined",)], "...it stays declined")
old = (dt.datetime.utcnow() - dt.timedelta(days=8)).isoformat(sep=" ")
sql("UPDATE friend_requests SET responded_at=? WHERE sender_id=? AND receiver_id=?", old, C, D, write=True)
ask(tc, D)
check([x["id"] for x in reqs(td)["incoming"]] == [C], "after 7 days the student may ask again")
check(call("POST", f"/friends/requests/{C}/decline", token=td)[0] == 200 and call("POST", f"/friends/requests/{C}/decline", token=td)[0] == 200, "declining twice is harmless")

# ---- both ask each other = instant friends ----
ask(td, E)
check(ask(te, D)[1]["status"] == "friends" and D in friend_ids(te) and E in friend_ids(td), "if both ask each other they become friends")
check(sql("SELECT * FROM friend_requests WHERE sender_id IN (?,?) AND receiver_id IN (?,?)", D, E, D, E) == [], "...and the request is removed")

# ---- cancel ----
ask(ta, C)
check(call("DELETE", f"/friends/requests/{C}", token=ta)[0] == 200 and reqs(tc)["incoming"] == [] and reqs(ta)["outgoing"] == [], "the sender can cancel")
check(ask(ta, C)[1]["status"] == "requested" and reqs(tc)["incoming"][0]["id"] == A, "...and ask again at once")
check(call("DELETE", f"/friends/requests/{B}", token=ta)[0] == 200 and friend_ids(ta) == [B], "cancelling does nothing to an existing friend")

# ---- blocking ----
check(call("POST", f"/blocks/{A}", token=tc)[0] == 200, "C blocks A")
check(reqs(tc)["incoming"] == [] and sql("SELECT * FROM friend_requests WHERE sender_id=? AND receiver_id=?", A, C) == [], "blocking clears the pending request")
check(ask(ta, C)[0] == 404 and ask(tc, A)[0] == 404, "no requests either way while blocked (404, a block isn't revealed)")
call("DELETE", f"/blocks/{A}", token=tc)
ask(ta, C)
check(call("POST", f"/blocks/{C}", token=ta)[0] == 200 and reqs(ta)["outgoing"] == [], "the asker blocking the receiver clears it too")
call("DELETE", f"/blocks/{C}", token=ta)
# a request that arrives, and THEN the receiver is blocked by sender through a raw row: hidden in lists
ask(te, C)
sql("INSERT INTO blocks (blocker_id, blocked_id, created_at) VALUES (?,?,datetime('now'))", C, E, write=True)
check(reqs(tc)["incoming"] == [] and call("POST", f"/friends/requests/{E}/accept", token=tc)[0] == 404, "a blocked sender's request is hidden and can't be accepted")
sql("DELETE FROM blocks WHERE blocker_id=? AND blocked_id=?", C, E, write=True)

# ---- terminated senders ----
ask(td, C)
check(any(x["id"] == D for x in reqs(tc)["incoming"]), "D's request to C is visible")
check(call("POST", f"/admin/users/{D}/terminate", None, adm)[0] == 200, "admin terminates D")
check(all(x["id"] != D for x in reqs(tc)["incoming"]), "a terminated student's request disappears")
check(call("POST", f"/friends/requests/{D}/accept", token=tc)[0] == 404, "...and can't be accepted")

# ---- deleting an account removes its requests ----
GONE = "6577770001"
tg = signup(GONE, "Soon Gone")
ask(tg, B); ask(te, GONE)
check(sql("SELECT COUNT(*) FROM friend_requests WHERE sender_id=? OR receiver_id=?", GONE, GONE)[0][0] == 2, "two requests involve the new student")
check(call("POST", "/users/me/delete", {"password": "secret1"}, tg)[0] == 200, "the student deletes their account")
check(sql("SELECT COUNT(*) FROM friend_requests WHERE sender_id=? OR receiver_id=?", GONE, GONE)[0][0] == 0, "deleting the account removes its requests")

# ---- limit on waiting requests ----
S = signup("6577770002", "Spammer")
others = [(f"65888{n:05d}", f"Target {n}") for n in range(31)]
for i, n in others:
    signup(i, n)
codes = [ask(S, i)[0] for i, _ in others]
check(codes[:30] == [200] * 30 and codes[30] == 429, "at most 30 requests can wait at once")
call("DELETE", f"/friends/requests/{others[0][0]}", token=S)
check(ask(S, others[30][0])[0] == 200, "cancelling frees a slot")
print("ALL OK")
