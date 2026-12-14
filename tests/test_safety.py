"""Safety tests: no long lock hang, and execute() is safe to repeat.
Run from the project root:  python tests/test_safety.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tmp = tempfile.mkdtemp()
os.environ["BANK_DB"] = os.path.join(tmp, "bank.db")
os.environ["CHECKPOINT_DB"] = os.path.join(tmp, "checkpoints.db")
os.environ["BANK_LOG_DIR"] = os.path.join(tmp, "logs")

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from core.database import get_conn  # noqa: E402
from workflow.graph import execute  # noqa: E402


def H(t):
    return {"Authorization": f"Bearer {t}"}


with TestClient(app) as c:
    c.post("/register", json={"full_name": "Ravi K", "email": "ravi@x.com", "phone": "9999999999", "password": "secret1"})
    user = c.post("/login", json={"email": "ravi@x.com", "password": "secret1"}).json()["token"]
    mgr = c.post("/login", json={"email": "manager@bank.com", "password": "manager123"}).json()["token"]

    def big(kind, amt):
        t = c.post("/transactions", json={"type": kind, "amount": amt}, headers=H(user)).json()
        c.post(f"/transactions/{t['id']}/confirm", json={"approve": True}, headers=H(user))
        return t["id"]

    def approve(tid):
        return c.post(f"/manager/transactions/{tid}/decision", json={"approve": True}, headers=H(mgr))

    # 1) execute-time failure must be fast and must write its audit row
    d = big("deposit", 6000); assert approve(d).json()["status"] == "COMPLETED"
    w1, w2 = big("withdraw", 6000), big("withdraw", 6000)  # both pass validation
    assert approve(w1).json()["status"] == "COMPLETED"
    t0 = time.time()
    r = approve(w2).json()
    took = time.time() - t0
    assert r["status"] == "FAILED", r
    assert took < 3, f"too slow: {took:.1f}s"
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) n FROM audit_log WHERE event='tx_failed'").fetchone()["n"]
    assert n == 1, "failure audit row missing"
    print(f"failed withdrawal handled in {took:.2f}s, audit row saved")

    # 2) running execute twice must not apply twice
    t = c.post("/transactions", json={"type": "deposit", "amount": 100}, headers=H(user)).json()
    bal0 = c.get("/account", headers=H(user)).json()["balance"]
    with get_conn() as conn:
        uid = conn.execute("SELECT user_id FROM transactions WHERE id=?", (t["id"],)).fetchone()["user_id"]
    # t was auto-completed once already; replay it
    state = {"tx_id": t["id"], "user_id": uid, "tx_type": "deposit", "amount": 100.0}
    execute(state); execute(state)
    bal1 = c.get("/account", headers=H(user)).json()["balance"]
    assert bal1 == bal0, (bal0, bal1)
    print("replayed execute() did not change the balance")

print("ALL SAFETY TESTS PASSED")
