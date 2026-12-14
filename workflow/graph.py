"""LangGraph workflow for a deposit / withdrawal.

            +----------+   invalid   +--------+
 START ---> | validate | ----------> | reject | ---> END
            +----------+             +--------+
                 | amount < threshold            ^        ^
                 |----------------------> execute |        |
                 | amount >= threshold       ^    |        |
                 v                           |    |        |
         mark_pending_user                   |    |        |
                 v                           |    |        |
         user_confirm  (interrupt #1) -- no --> cancel -> END
                 | yes                       |
                 v                           |
         mark_pending_manager                |
                 v                           |
         manager_approval (interrupt #2) -- no --> reject
                 | yes ------------------------+

Every node transition is checkpointed in SQLite (thread_id = transaction id), so the
process can stop between the user and manager steps and resume later.
"""
from typing import Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from core.config import APPROVAL_THRESHOLD
from core.database import get_conn
from core.logger import audit, log

# transaction statuses
VALIDATING = "VALIDATING"
AWAITING_USER = "AWAITING_USER_CONFIRMATION"
AWAITING_MANAGER = "AWAITING_MANAGER_APPROVAL"
COMPLETED = "COMPLETED"
REJECTED = "REJECTED"
CANCELLED = "CANCELLED"
FAILED = "FAILED"


class TxState(TypedDict, total=False):
    tx_id: str
    user_id: int
    tx_type: str          # deposit | withdraw
    amount: float
    status: str
    reason: Optional[str]
    user_approved: bool
    manager_approved: bool
    manager_id: Optional[int]
    manager_note: Optional[str]


def _set_status(tx_id: str, status: str, reason: str | None = None, **extra) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE transactions SET status=?, reason=COALESCE(?,reason), "
            "manager_id=COALESCE(?,manager_id), manager_note=COALESCE(?,manager_note), "
            "updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (status, reason, extra.get("manager_id"), extra.get("manager_note"), tx_id),
        )


# ---------------------------------------------------------------- nodes
def validate(state: TxState) -> TxState:
    tx_id, amount = state["tx_id"], state["amount"]
    if amount <= 0:
        return {"status": REJECTED, "reason": "Amount must be positive"}
    if state["tx_type"] == "withdraw":
        with get_conn() as conn:
            bal = conn.execute("SELECT balance FROM users WHERE id=?", (state["user_id"],)).fetchone()["balance"]
        if amount > bal:
            return {"status": REJECTED, "reason": f"Insufficient balance (available {bal:.2f})"}
    log.info("tx=%s validated type=%s amount=%.2f", tx_id, state["tx_type"], amount)
    return {"status": VALIDATING}


def mark_pending_user(state: TxState) -> TxState:
    _set_status(state["tx_id"], AWAITING_USER)
    audit(f"user:{state['user_id']}", "approval_required", tx=state["tx_id"], amount=state["amount"],
          threshold=APPROVAL_THRESHOLD)
    return {"status": AWAITING_USER}


def user_confirm(state: TxState) -> TxState:
    # Graph pauses here (checkpointed) until resumed with Command(resume={"approve": bool})
    answer = interrupt({
        "stage": "user_confirmation",
        "message": f"Confirm {state['tx_type']} of {state['amount']:.2f}?",
    })
    return {"user_approved": bool(answer.get("approve"))}


def mark_pending_manager(state: TxState) -> TxState:
    _set_status(state["tx_id"], AWAITING_MANAGER)
    audit(f"user:{state['user_id']}", "user_confirmed", tx=state["tx_id"])
    return {"status": AWAITING_MANAGER}


def manager_approval(state: TxState) -> TxState:
    answer = interrupt({
        "stage": "manager_approval",
        "message": f"Approve {state['tx_type']} of {state['amount']:.2f} for user {state['user_id']}?",
    })
    return {
        "manager_approved": bool(answer.get("approve")),
        "manager_id": answer.get("manager_id"),
        "manager_note": answer.get("note"),
    }


def execute(state: TxState) -> TxState:
    """Apply the balance change atomically and safely to repeat.

    - Everything (check, balance, status) happens in ONE write transaction.
    - The audit entry is written AFTER that transaction ends, so it never
      waits for our own write lock (this was a 30-second 'database is locked' hang).
    - If this transaction was already finished, running it again changes nothing
      (so a replay after a crash cannot credit or debit twice).
    """
    tx_id, uid, amount = state["tx_id"], state["user_id"], state["amount"]
    audit_args = None
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status, reason FROM transactions WHERE id=?", (tx_id,)).fetchone()
        if row and row["status"] in (COMPLETED, FAILED):
            return {"status": row["status"], "reason": row["reason"]}  # already done: no-op

        bal = conn.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone()["balance"]
        if state["tx_type"] == "withdraw" and amount > bal:  # balance changed while waiting
            reason = "Insufficient balance at execution time"
            conn.execute(
                "UPDATE transactions SET status=?, reason=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (FAILED, reason, tx_id),
            )
            result = {"status": FAILED, "reason": reason}
            audit_args = ("tx_failed", dict(tx=tx_id, reason="insufficient balance"))
        else:
            new_bal = bal - amount if state["tx_type"] == "withdraw" else bal + amount
            conn.execute("UPDATE users SET balance=? WHERE id=?", (new_bal, uid))
            conn.execute(
                "UPDATE transactions SET status=?, manager_id=COALESCE(?,manager_id), "
                "manager_note=COALESCE(?,manager_note), updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (COMPLETED, state.get("manager_id"), state.get("manager_note"), tx_id),
            )
            result = {"status": COMPLETED}
            audit_args = ("tx_completed", dict(tx=tx_id, type=state["tx_type"], amount=amount, new_balance=new_bal))
    audit(f"user:{uid}", audit_args[0], **audit_args[1])  # after commit, lock released
    return result


def reject(state: TxState) -> TxState:
    reason = state.get("reason") or state.get("manager_note") or "Rejected by manager"
    _set_status(state["tx_id"], REJECTED, reason, manager_id=state.get("manager_id"),
                manager_note=state.get("manager_note"))
    audit(f"user:{state['user_id']}", "tx_rejected", tx=state["tx_id"], reason=reason)
    return {"status": REJECTED, "reason": reason}


def cancel(state: TxState) -> TxState:
    _set_status(state["tx_id"], CANCELLED, "Cancelled by user")
    audit(f"user:{state['user_id']}", "tx_cancelled", tx=state["tx_id"])
    return {"status": CANCELLED, "reason": "Cancelled by user"}


# ---------------------------------------------------------------- conditional routing
def route_after_validate(state: TxState) -> str:
    if state.get("status") == REJECTED:
        return "reject"
    if state["amount"] >= APPROVAL_THRESHOLD:
        return "needs_approval"
    return "auto_approve"


def route_after_user(state: TxState) -> str:
    return "confirmed" if state.get("user_approved") else "declined"


def route_after_manager(state: TxState) -> str:
    return "approved" if state.get("manager_approved") else "denied"


def build_graph(checkpointer):
    g = StateGraph(TxState)
    for name, fn in [
        ("validate", validate), ("mark_pending_user", mark_pending_user), ("user_confirm", user_confirm),
        ("mark_pending_manager", mark_pending_manager), ("manager_approval", manager_approval),
        ("execute", execute), ("reject", reject), ("cancel", cancel),
    ]:
        g.add_node(name, fn)

    g.add_edge(START, "validate")
    g.add_conditional_edges("validate", route_after_validate, {
        "reject": "reject", "needs_approval": "mark_pending_user", "auto_approve": "execute"})
    g.add_edge("mark_pending_user", "user_confirm")
    g.add_conditional_edges("user_confirm", route_after_user, {
        "confirmed": "mark_pending_manager", "declined": "cancel"})
    g.add_edge("mark_pending_manager", "manager_approval")
    g.add_conditional_edges("manager_approval", route_after_manager, {
        "approved": "execute", "denied": "reject"})
    for end_node in ("execute", "reject", "cancel"):
        g.add_edge(end_node, END)

    return g.compile(checkpointer=checkpointer)
