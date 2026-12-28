"""Chat and friends smoke test (standard library only).
Start the server with a THROWAWAY database and a test admin:
  set DATABASE_URL=sqlite:///./test_chat.db
  set ADMIN_ID=admintest
  set ADMIN_PASSWORD=testpass123
  uvicorn app.main:app --port 8002
Then run:  python test_chat.py [base_url]
"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8002"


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


def login(i, pw):
    st, d = call("POST", "/auth/login", {"id": i, "password": pw})
    assert st == 200, (i, d)
    return d["access_token"]


A, B, C, ADMIN = "6511000001", "6511000002", "6511000003", "admintest"
ta, tb, tc, tadmin = login(A, "demo123"), login(B, "demo123"), login(C, "demo123"), login(ADMIN, "testpass123")


def send(token, to, type_, content):
    return call("POST", f"/chat/{to}/messages", {"type": type_, "content": content}, token)


# --- friends ---
check(call("GET", "/friends", token=ta)[1] == [], "no friends at first")
check(call("POST", f"/friends/{A}", token=ta)[0] == 400, "cannot add yourself")
check(call("POST", "/friends/nobody", token=ta)[0] == 404, "unknown user -> 404")
check(call("POST", f"/friends/{ADMIN}", token=ta)[0] == 404, "cannot add the admin")
befriend(ta, B, tb, A)
check(call("POST", f"/friends/{B}", token=ta)[1]["status"] == "friends", "adding an existing friend is harmless")
fa, fb = call("GET", "/friends", token=ta)[1], call("GET", "/friends", token=tb)[1]
check([f["id"] for f in fa] == [B] and [f["id"] for f in fb] == [A], "friendship is mutual")
check(fa[0]["email"] == "", "friend email not exposed")

# --- messaging ---
check(send(ta, C, "text", "hi")[0] == 403, "cannot message a non-friend")
check(call("GET", f"/chat/{C}/messages", token=ta)[0] == 403, "cannot read a non-friend chat")
st, m1 = send(ta, B, "text", "Hi Nat! Study on Friday?")
check(st == 200 and m1["from"] == A and m1["to"] == B and m1["type"] == "text", "send text")
st, m2 = send(tb, A, "text", "Sure!")
check(st == 200, "reply")
hist = call("GET", f"/chat/{B}/messages", token=ta)[1]
check([m["content"] for m in hist] == ["Hi Nat! Study on Friday?", "Sure!"], "history is stored, in order")
check(len(call("GET", f"/chat/{A}/messages", token=tb)[1]) == 2, "both sides see the same chat")
check(call("GET", "/friends", token=ta)[1][0]["lastMessage"]["text"] == "Sure!", "friends list shows last message")

# --- polling ---
p = call("GET", f"/chat/poll?friend={B}&after={m1['id']}", token=ta)[1]
check([m["content"] for m in p["messages"]] == ["Sure!"], "poll returns only messages after the given id")
check(call("GET", f"/chat/poll?friend={B}&after={m2['id']}", token=ta)[1]["messages"] == [], "poll with nothing new is empty")
check(call("GET", "/chat/poll", token=ta)[1]["suspendedUntil"] is None, "poll without a friend works")

def unread(token):
    return call("GET", "/chat/poll", token=token)[1]["friends"][0]["unreadCount"]


check(unread(ta) == unread(tb) == 1, "history and polls do not mark incoming messages read")
check(call("POST", f"/chat/{A}/read?through={m1['id']}", token=tc)[0] == 403, "non-friend cannot acknowledge")
send(tb, A, "text", "Bring notes")
for _ in range(2):
    check(call("POST", f"/chat/{B}/read?through={m2['id']}", token=ta)[0] == 200, "read is idempotent")
check(unread(login(A, "demo123")) == 1 and unread(tb) == 1, "later arrivals and other inboxes stay unread across logins")
check(call("POST", f"/chat/{A}/read?through={m1['id']}", token=tb)[0] == 200 and unread(tb) == 0, "badge clears")

# --- content types and limits ---
check(send(ta, B, "text", "   ")[0] == 422, "empty text rejected")
check(send(ta, B, "text", "x" * 2001)[0] == 422, "too-long text rejected")
check(send(ta, B, "gif", "data:image/svg+xml;utf8,%3Csvg%3E%3C/svg%3E")[0] == 200, "sticker accepted")
check(send(ta, B, "gif", "http://evil.example/x.gif")[0] == 422, "non-data sticker rejected")
check(send(ta, B, "voice", "data:audio/webm;base64,AAAA")[0] == 200, "voice accepted")
check(send(ta, B, "voice", "data:audio/webm;base64," + "A" * 460_000)[0] == 422, "oversized voice rejected")
check(send(ta, B, "voice", "data:text/html;base64,AAAA")[0] == 422, "non-audio voice rejected")
check(call("POST", f"/chat/{B}/messages", {"type": "file", "content": "x"}, ta)[0] == 422, "unknown type rejected")

# --- moderation: 3 strikes -> 30 min chat suspension ---
before = len(call("GET", f"/chat/{B}/messages", token=ta)[1])
for i in (1, 2):
    st, r = send(ta, B, "text", "you are a bitch")
    check(st == 422 and r["detail"]["violation"] and r["detail"]["suspendedUntil"] is None, f"strike {i} blocked")
st, r = send(ta, B, "text", "what a shit day")
check(st == 422 and r["detail"]["suspendedUntil"], "third strike suspends chat")
st, r = send(ta, B, "text", "polite message")
check(st == 423 and r["detail"]["suspendedUntil"], "suspended user cannot send")
check(call("GET", f"/chat/poll?friend={B}", token=ta)[1]["suspendedUntil"], "poll reports the suspension")
check(len(call("GET", f"/chat/{B}/messages", token=ta)[1]) == before, "blocked messages were not stored")
check(send(tb, A, "text", "still can reply")[0] == 200, "other user is unaffected")

# --- admin actions affect chat ---
befriend(tb, C, tc, B)
check(call("POST", f"/admin/users/{C}/terminate", None, tadmin)[0] == 200, "admin terminates C")
check(all(f["id"] != C for f in call("GET", "/friends", token=tb)[1]), "terminated friend disappears from friends list")
check(send(tb, C, "text", "hello?")[0] == 404, "cannot message a terminated user")
check(call("POST", f"/friends/{C}", token=tb)[0] == 404, "cannot add a terminated user")
print("ALL OK")
