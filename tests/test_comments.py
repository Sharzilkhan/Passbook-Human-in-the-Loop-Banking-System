"""Tests for the word filter and the question board. Run from the project root:  python tests/test_comments.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

tmp = tempfile.mkdtemp()
os.environ["BANK_DB"] = os.path.join(tmp, "bank.db")
os.environ["CHECKPOINT_DB"] = os.path.join(tmp, "checkpoints.db")
os.environ["BANK_LOG_DIR"] = os.path.join(tmp, "logs")

from fastapi.testclient import TestClient  # noqa: E402
from core.profanity import mask  # noqa: E402
from main import app  # noqa: E402

# ---------------------------------------------------------------- word filter
SHOULD_BLUR = [
    "you are a fucking idiot", "sh!t happens", "f*ck this", "f.u.c.k", "FUUUCK off", "a55hole",
    "f u c k you", "bhenchod", "Fuck!", "what a bitch", "this is bullshit", "madarchod",
]
SHOULD_STAY = [
    "What is the class assignment? Please pass the assistant", "Scunthorpe is a town", "Deposit ₹5,000 and 5000 rupees",
    "as a customer I want to know", "Why was my withdrawal of 6000 rejected?", "***", "How long does approval take?",
    "Please assess my account", "I am an assassin of bad habits",
]
for text in SHOULD_BLUR:
    segs, flagged = mask(text)
    assert flagged and any(s["b"] for s in segs), f"should blur: {text!r}"
    assert all(set(s["t"]) == {"•"} for s in segs if s["b"]), "placeholder must not leak the word"
for text in SHOULD_STAY:
    segs, flagged = mask(text)
    assert not flagged and "".join(s["t"] for s in segs) == text, f"should stay: {text!r}"
segs, _ = mask("you are a fucking idiot")
assert "".join(s["t"] for s in segs) == "you are a ••••••• idiot"   # only the word is hidden, the rest reads normally
segs, _ = mask("Fuck!")
assert [s["t"] for s in segs] == ["••••", "!"]                       # punctuation is kept
print("word filter OK:", len(SHOULD_BLUR), "blurred,", len(SHOULD_STAY), "left alone")

# ---------------------------------------------------------------- question board API
def H(token):
    return {"Authorization": f"Bearer {token}"}


def register(c, name, email):
    assert c.post("/register", json={"full_name": name, "email": email, "phone": "9999999999",
                                     "password": "secret1"}).status_code == 201
    return c.post("/login", json={"email": email, "password": "secret1"}).json()["token"]


with TestClient(app) as c:
    asha = register(c, "Asha Verma", "asha@x.com")
    ravi = register(c, "Ravi Kumar", "ravi@x.com")
    mgr = c.post("/login", json={"email": "manager@bank.com", "password": "manager123"}).json()["token"]

    assert c.get("/comments").status_code == 401
    assert c.get("/config").json() == {"approval_threshold": 5000.0}

    # customer asks a clean question and one with a bad word
    q1 = c.post("/comments", json={"text": "How long does manager approval take?"}, headers=H(asha))
    assert q1.status_code == 201 and q1.json()["flagged"] is False
    q2 = c.post("/comments", json={"text": "This is bullshit, my deposit is stuck"}, headers=H(asha))
    assert q2.status_code == 201 and q2.json()["flagged"] is True
    q2_id = q2.json()["id"]

    # another customer does NOT see Asha's questions at all (privacy)
    seen = c.get("/comments", headers=H(ravi))
    assert seen.status_code == 200 and seen.json() == []
    assert "bullshit" not in seen.text.lower()
    # Asha sees her own question blurred, and never receives the original word
    own = c.get("/comments", headers=H(asha))
    raw = own.text.lower()
    assert "bullshit" not in raw and "original" not in raw
    flagged = [q for q in own.json() if q["id"] == q2_id][0]
    assert flagged["author"] == "Asha" and flagged["mine"] is True
    assert any(s["b"] for s in flagged["segments"])

    # the manager can read the original for moderation
    mview = [q for q in c.get("/comments", headers=H(mgr)).json() if q["id"] == q2_id][0]
    assert "bullshit" in mview["original"]

    # roles: customers cannot reply, managers cannot ask
    assert c.post(f"/comments/{q2_id}/reply", json={"text": "hello there"}, headers=H(asha)).status_code == 403
    assert c.post("/comments", json={"text": "hello there"}, headers=H(mgr)).status_code == 403

    # manager replies; reply is visible to customers, and replies to replies are refused
    r = c.post(f"/comments/{q2_id}/reply", json={"text": "Sorry about that. It is with a manager now."}, headers=H(mgr))
    assert r.status_code == 201
    assert c.post(f"/comments/{r.json()['id']}/reply", json={"text": "nested reply"}, headers=H(mgr)).status_code == 400
    assert c.post("/comments/9999/reply", json={"text": "nobody home"}, headers=H(mgr)).status_code == 404
    thread = [q for q in c.get("/comments", headers=H(asha)).json() if q["id"] == q2_id][0]
    assert len(thread["replies"]) == 1 and thread["replies"][0]["author"] == "Bank manager"
    assert thread["mine"] is True

    # validation
    assert c.post("/comments", json={"text": "x"}, headers=H(asha)).status_code == 422
    assert c.post("/comments", json={"text": "   "}, headers=H(asha)).status_code == 422
    assert c.post("/comments", json={"text": "a" * 501}, headers=H(asha)).status_code == 422

    # only a manager can delete; deleting a question removes its replies
    assert c.delete(f"/comments/{q2_id}", headers=H(asha)).status_code == 403
    assert c.delete(f"/comments/{q2_id}", headers=H(mgr)).status_code == 200
    assert all(q["id"] != q2_id for q in c.get("/comments", headers=H(asha)).json())
    assert c.delete(f"/comments/{q2_id}", headers=H(mgr)).status_code == 404

    # spam limit: 10 messages a minute (two are already used above)
    codes = [c.post("/comments", json={"text": f"question number {i}"}, headers=H(ravi)).status_code for i in range(11)]
    assert codes.count(201) == 10 and codes[-1] == 429, codes

    # sign out really ends the session
    assert c.post("/logout", headers=H(ravi)).status_code == 200
    assert c.get("/account", headers=H(ravi)).status_code == 401

    # the web app is served, and the old approval flow is untouched
    assert c.get("/app/", follow_redirects=False).status_code == 200
    assert c.get("/app/app.js").status_code == 200 and c.get("/app/styles.css").status_code == 200
    assert c.get("/", follow_redirects=False).headers["location"] == "/app/"
    audit = c.get("/manager/audit?limit=200", headers=H(mgr)).json()
    events = {a["event"] for a in audit}
    assert {"comment_posted", "comment_reply", "comment_deleted", "logout"} <= events, events
    assert "bullshit" not in str(audit).lower()      # offensive text is never written to the audit trail

print("question board OK")
print("ALL COMMENT TESTS PASSED")