"""Profile editing test (standard library only).
Start the server with a THROWAWAY database:
  set DATABASE_URL=sqlite:///./test_profile.db
  uvicorn app.main:app --port 8005
Then run:  python test_profile.py [base_url]
"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8005"
PHOTO = "data:image/png;base64,iVBORw0KGgo="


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


def login(i):
    st, d = call("POST", "/auth/login", {"id": i, "password": "demo123"})
    assert st == 200, d
    return d["access_token"]


me, other = "6511000005", "6511000006"
t, t2 = login(me), login(other)
base = {"gender": "Female", "major": "Computer Science", "freeDays": ["Mon", "Tue"], "classDays": ["Fri"]}

st, r = call("PUT", "/users/me/profile", base, t)
check(st == 200 and r["name"] == "Fah Warisara", "saving without a name keeps the current name (setup mode)")

check(r["subjects"] == [], "existing students start with no subjects")
subjects = ["  Data   Science ", "data science", "LAW101", "ภาษาไทย"]
expected = ["Data Science", "LAW101", "ภาษาไทย"]
st, r = call("PUT", "/users/me/profile", {**base, "subjects": subjects}, t)
check(st == 200 and r["subjects"] == expected, "normalize and deduplicate subject names")
check(call("PUT", "/users/me/profile", base, t)[1]["subjects"] == expected, "legacy edit preserves subjects")
check(any(u["id"] == me and u["subjects"] == expected for u in call("GET", "/users", token=t2)[1]),
      "directory exposes subjects to classmates")
for invalid in [[" "], ["a,b"], ["a" * 61], list("123456789")]:
    check(call("PUT", "/users/me/profile", {**base, "subjects": invalid}, t)[0] == 422, "invalid subject list rejected")
check(call("GET", "/users/me", token=t)[1]["subjects"] == expected, "invalid edits preserve saved subjects")
check(call("PUT", "/users/me/profile", {**base, "subjects": ["CS101"]}, t)[1]["subjects"] == ["CS101"], "replace subjects")
check(call("PUT", "/users/me/profile", {**base, "subjects": []}, t)[1]["subjects"] == [], "clear subjects")

# --- name ---
st, r = call("PUT", "/users/me/profile", {**base, "name": "  Fah   W.  Edited "}, t)
check(st == 200 and r["name"] == "Fah W. Edited", "name changes, extra spaces tidied")
check(call("GET", "/users/me", token=t)[1]["name"] == "Fah W. Edited", "new name is saved")
others = call("GET", "/users", token=t2)[1]
check(any(u["id"] == me and u["name"] == "Fah W. Edited" for u in others), "other students see the new name")
check(call("PUT", "/users/me/profile", {**base, "name": "   "}, t)[0] == 422, "blank name rejected")
check(call("PUT", "/users/me/profile", {**base, "name": "x" * 121}, t)[0] == 422, "very long name rejected")
check(call("GET", "/users/me", token=t)[1]["name"] == "Fah W. Edited", "a rejected edit changes nothing")
check(call("GET", "/users/me", token=t)[1]["id"] == me, "student ID can't change")

# --- other fields ---
st, r = call("PUT", "/users/me/profile", {"gender": "Prefer not to say", "major": " Law ", "freeDays": ["Sat", "Sun"], "classDays": []}, t)
check(st == 200 and r["major"] == "Law" and r["freeDays"] == ["Sat", "Sun"] and r["classDays"] == [] and r["gender"] == "Prefer not to say",
      "major, gender and days update (days can be emptied)")
check(call("PUT", "/users/me/profile", {**base, "major": "m" * 121}, t)[0] == 422, "very long major rejected")

# --- photo ---
st, r = call("PUT", "/users/me/profile", {**base, "avatar": PHOTO}, t)
check(st == 200 and r["avatar"] == PHOTO, "photo can be set")
st, r = call("PUT", "/users/me/profile", {**base, "major": "Nursing"}, t)
check(r["avatar"] == PHOTO and r["major"] == "Nursing", "saving without a photo KEEPS the existing photo")
check(call("PUT", "/users/me/profile", {**base, "avatar": "http://evil.example/x.png"}, t)[0] == 422, "non-image photo rejected")
check(call("PUT", "/users/me/profile", {**base, "avatar": "data:image/png;base64," + "A" * 600_001}, t)[0] == 422, "oversized photo rejected")
check(call("GET", "/users/me", token=t)[1]["avatar"] == PHOTO, "failed photo uploads don't wipe the photo")
st, r = call("PUT", "/users/me/profile", {**base, "removeAvatar": True}, t)
check(st == 200 and r["avatar"] == "", "remove photo clears it")
check(call("GET", "/users/me", token=t)[1]["avatar"] == "", "the photo stays removed")
st, r = call("PUT", "/users/me/profile", {**base, "avatar": PHOTO, "removeAvatar": True}, t)
check(r["avatar"] == PHOTO, "a new photo wins if both are sent")

# --- safety ---
check(call("PUT", "/users/me/profile", base)[0] == 401, "editing needs login")
others = call("GET", "/users", token=t2)[1]
check(all("email" in u and u["email"] == "" for u in others), "other students' emails stay hidden")
print("ALL OK")
