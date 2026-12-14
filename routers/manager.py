"""Manager-only endpoints: pending list, step-2 decision, audit trail."""
from fastapi import APIRouter, Depends, HTTPException
from langgraph.types import Command

from core.database import get_conn
from core.logger import audit
from core.security import manager_only
from schemas import DecisionIn
from workflow import graph as wf
from workflow.engine import get_graph, thread_config, tx_view

# every route below requires the manager role
router = APIRouter(prefix="/manager", tags=["manager"], dependencies=[Depends(manager_only)])


@router.get("/pending")
def manager_pending():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT t.*, u.full_name, u.email FROM transactions t JOIN users u ON u.id=t.user_id "
            "WHERE t.status=? ORDER BY t.created_at, t.rowid", (wf.AWAITING_MANAGER,)).fetchall()
    return [dict(r) for r in rows]


@router.post("/transactions/{tx_id}/decision")
def manager_decision(tx_id: str, body: DecisionIn, manager=Depends(manager_only)):
    """Step 2 of approval: manager approves or rejects after the user has confirmed."""
    view = tx_view(tx_id)
    if view["waiting_for"] != "manager_approval":
        raise HTTPException(409, f"Transaction is not awaiting manager approval (status {view['status']})")
    audit(f"manager:{manager['id']}", "manager_decision", tx=tx_id, approve=body.approve, note=body.note)
    get_graph().invoke(
        Command(resume={"approve": body.approve, "manager_id": manager["id"], "note": body.note}),
        thread_config(tx_id),
    )
    return tx_view(tx_id)


@router.get("/audit")
def audit_trail(limit: int = 100):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
