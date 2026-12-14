"""End-to-end test. Run from the project root:  python tests/test_flow.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

tmp = tempfile.mkdtemp()
os.environ["BANK_DB"] = os.path.join(tmp, "bank.db")
os.environ["CHECKPOINT_DB"] = os.path.join(tmp, "checkpoints.db")
os.environ["BANK_LOG_DIR"] = os.path.join(tmp, "logs")

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402


def H(token):
    return {"Authorization": f"Bearer {token}"}


with TestClient(app) as c:
    # register + login (data persisted in SQLite)
    r = c.post("/register", json={"full_name": "Asha Verma", "email": "asha@x.com",
                                  "phone": "9999999999", "address": "Kota", "password": "secret1"})
    assert r.status_code == 201, r.text
    assert c.post("/register", json={"full_name": "Asha Verma", "email": "asha@x.com",
                                     "phone": "9999999999", "password": "secret1"}).status_code == 409
    assert c.post("/login", json={"email": "asha@x.com", "password": "bad"}).status_code == 401
    user = c.post("/login", json={"email": "asha@x.com", "password": "secret1"}).json()["token"]
    mgr = c.post("/login", json={"email": "manager@bank.com", "password": "manager123"}).json()["token"]

    # no token -> 401
    assert c.get("/account").status_code == 401

    # small deposit -> auto approved (conditional routing: no human needed)
    t = c.post("/transactions", json={"type": "deposit", "amount": 1000}, headers=H(user)).json()
    assert t["status"] == "COMPLETED" and t["waiting_for"] is None, t

    # large deposit -> user confirm -> manager approve
    t = c.post("/transactions", json={"type": "deposit", "amount": 5000}, headers=H(user)).json()
    assert t["status"] == "AWAITING_USER_CONFIRMATION" and t["waiting_for"] == "user_confirmation", t
    tx = t["id"]
    # manager cannot skip the user step
    assert c.post(f"/manager/transactions/{tx}/decision", json={"approve": True}, headers=H(mgr)).status_code == 409
    t = c.post(f"/transactions/{tx}/confirm", json={"approve": True}, headers=H(user)).json()
    assert t["status"] == "AWAITING_MANAGER_APPROVAL", t
    assert len(c.get("/manager/pending", headers=H(mgr)).json()) == 1
    # a customer cannot act as manager
    assert c.post(f"/manager/transactions/{tx}/decision", json={"approve": True}, headers=H(user)).status_code == 403
    assert c.get("/manager/pending", headers=H(user)).status_code == 403
    t = c.post(f"/manager/transactions/{tx}/decision", json={"approve": True, "note": "ok"}, headers=H(mgr)).json()
    assert t["status"] == "COMPLETED", t
    assert c.get("/account", headers=H(user)).json()["balance"] == 6000

    # large withdrawal rejected by manager -> balance unchanged
    t = c.post("/transactions", json={"type": "withdraw", "amount": 5000}, headers=H(user)).json()
    c.post(f"/transactions/{t['id']}/confirm", json={"approve": True}, headers=H(user))
    t = c.post(f"/manager/transactions/{t['id']}/decision", json={"approve": False, "note": "suspicious"},
               headers=H(mgr)).json()
    assert t["status"] == "REJECTED", t
    assert c.get("/account", headers=H(user)).json()["balance"] == 6000

    # user cancels at step 1
    t = c.post("/transactions", json={"type": "withdraw", "amount": 5000}, headers=H(user)).json()
    t = c.post(f"/transactions/{t['id']}/confirm", json={"approve": False}, headers=H(user)).json()
    assert t["status"] == "CANCELLED", t

    # overdraft rejected at validation
    t = c.post("/transactions", json={"type": "withdraw", "amount": 99999}, headers=H(user)).json()
    assert t["status"] == "REJECTED" and "Insufficient" in t["reason"], t

    # history + login again -> same account and data
    assert len(c.get("/transactions", headers=H(user)).json()) == 5
    user2 = c.post("/login", json={"email": "asha@x.com", "password": "secret1"}).json()["token"]
    assert c.get("/account", headers=H(user2)).json()["balance"] == 6000
    assert len(c.get("/manager/audit", headers=H(mgr)).json()) > 10

print("ALL TESTS PASSED")
print("log file:", os.path.join(tmp, "logs", "bank.log"))
