"""Study room test (standard library only).
Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_rooms.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8011
Then run:  python test_rooms.py [base_url] [path_to_db_file]
"""
import datetime as dt
import json
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8011"
DB = sys.argv[2] if len(sys.argv) > 2 else "test_rooms.db"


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


A, B, C, D = ["651100000" + str(i) for i in range(1, 5)]
a, b, c, d = map(login, (A, B, C, D))
for uid, token in [(B, b), (C, c)]:
    assert call("POST", "/friends/" + uid, token=a)[0] == 200
    assert call("POST", f"/friends/requests/{A}/accept", token=token)[0] == 200

data = {"title": "Study group", "friends": [B, C]}
def create(**changes):
    return call("POST", "/rooms", {**data, **changes}, a)

def count(token):
    return call("GET", "/chat/poll", token=token)[1]["requests"]["studyInvites"]

now = dt.datetime.now(dt.timezone.utc)
start = (now + dt.timedelta(days=1)).astimezone(dt.timezone(dt.timedelta(hours=7)))
scheduled = dict(starts=start.isoformat(), minutes=60, place="Library")
check(call("GET", "/rooms")[0] == 401, "authentication required")
check(call("GET", "/rooms", token=login("admintest", "testpass123"))[0] == 403, "students only")
for invalid in [{"friends": []}, {"friends": [D]}, {"friends": [A]}, {"friends": [C, C]},
                {"title": "  "}, {"starts": start.isoformat()}, {"minutes": 5},
                {**scheduled, "starts": (now - dt.timedelta(days=1)).isoformat()},
                {**scheduled, "starts": start.replace(tzinfo=None).isoformat()}]:
    check(create(**invalid)[0] in (403, 422), "invalid invitation or schedule rejected")
rid = create(**scheduled)[1]["id"]
path = f"/rooms/{rid}"
check(count(b) == 1 and count(a) == 0, "pending invitation count")
invite = call("GET", "/rooms", token=b)[1][0]
check(not invite["joined"] and invite["place"] == "Library" and
      dt.datetime.fromisoformat(invite["starts"].replace("Z", "+00:00")) == start, "local time round trip")
check(call("GET", path, token=b)[0] == 404, "pending members cannot read")
check(call("POST", path+"/messages", {"content":"Hello"}, b)[0] == 404, "pending members cannot post")
check(call("POST", path+"/join", token=d)[0] == 404, "nonmember cannot join")
check(call("DELETE", path, token=d)[0] == 404, "nonmember cannot close")
sql("UPDATE study_rooms SET starts=? WHERE id=?", "2020-01-01 01:00:00", rid, write=True)
check(call("POST", path+"/join", token=b)[0] == 409 and count(b) == 0, "past invitation expires")
sql("UPDATE study_rooms SET starts=? WHERE id=?", start.astimezone(dt.timezone.utc).replace(tzinfo=None).isoformat(" "), rid, write=True)
check(call("POST", path+"/join", token=b)[0] == 200 and count(b) == 0, "join clears badge")
check(len(call("GET", path, token=b)[1]["members"]) == 2, "pending guests private")
check(len(call("GET", path, token=a)[1]["members"]) == 3, "host sees pending guests")
check(call("DELETE", path, token=c)[0] == 200 and count(c) == 0, "decline")
check(call("POST", path+"/join", token=c)[0] == 404, "declined invite cannot be reused")
check(call("POST", path+"/messages", {"content":"Bring notes"}, b)[0] == 200, "member sends")
check(call("GET", path, token=a)[1]["posts"][0]["text"] == "Bring notes", "host sees message")
check(call("DELETE", path, token=b)[0] == 200 and call("GET", path, token=b)[0] == 404, "leave revokes access")
check(call("DELETE", path, token=a)[0] == 200 and not sql("SELECT * FROM room_posts"), "closing removes history")
path = "/rooms/" + str(create()[1]["id"])
for token in [b,c]:
    check(call("POST", path+"/join", token=token)[0] == 200, "join ongoing room")
call("POST", path+"/messages", {"content":"Hello"}, b)
call("POST", "/blocks/"+B, token=c)
check(len(call("GET",path,token=c)[1]["members"]) == 2 and not call("GET",path,token=c)[1]["posts"], "blocked peers hidden")
call("POST", "/blocks/"+A, token=c)
check(call("GET",path,token=c)[0] == 404 and not call("GET","/rooms",token=c)[1], "blocked host unavailable")
check(create(friends=[C])[0] == 403, "cannot invite blocked friend")
for _ in range(3):
    check(call("POST", path+"/messages", {"content":"shit"}, b)[0] == 422, "moderation")
check(call("POST", path+"/messages", {"content":"ok"}, b)[0] == 423, "chat suspension")
check(call("POST","/users/me/delete",{"password":"demo123"}, b)[0] == 200, "delete guest")
check(call("GET",path,token=a)[1]["posts"][0]["name"] == "Deleted student", "anonymize guest")
check(call("POST","/users/me/delete",{"password":"demo123"}, a)[0] == 200, "delete host")
check(all(not sql("SELECT * FROM "+t) for t in ["room_posts","room_members","study_rooms"]), "clean up hosted rooms")
