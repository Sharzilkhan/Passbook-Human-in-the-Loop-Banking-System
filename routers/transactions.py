"""Customer transaction endpoints: create, list, view, and step-1 confirmation."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from langgraph.types import Command

from core.database import get_conn
from core.logger import audit
from core.security import current_user
from schemas import ConfirmIn, TxIn
from workflow import graph as wf
from workflow.engine import get_graph, thread_config, tx_view

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.post("", status_code=201)
def create_transaction(body: TxIn, user=Depends(current_user)):
    if user["role"] != "customer":
        raise HTTPException(403, "Only customers can create transactions")
    tx_id = uuid.uuid4().hex
    with get_conn() as conn:
        conn.execute("INSERT INTO transactions (id,user_id,type,amount,status) VALUES (?,?,?,?,?)",
                     (tx_id, user["id"], body.type, body.amount, wf.VALIDATING))
    audit(f"user:{user['id']}", "tx_requested", tx=tx_id, type=body.type, amount=body.amount)
    get_graph().invoke(
        {"tx_id": tx_id, "user_id": user["id"], "tx_type": body.type, "amount": body.amount},
        thread_config(tx_id),
    )
    return tx_view(tx_id)


@router.get("")
def my_transactions(user=Depends(current_user)):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM transactions WHERE user_id=? ORDER BY created_at DESC, rowid DESC",
                            (user["id"],)).fetchall()
    return [dict(r) for r in rows]


@router.get("/{tx_id}")
def get_transaction(tx_id: str, user=Depends(current_user)):
    view = tx_view(tx_id)
    if user["role"] != "manager" and view["user_id"] != user["id"]:
        raise HTTPException(403, "Not your transaction")
    return view


@router.post("/{tx_id}/confirm")
def user_confirm(tx_id: str, body: ConfirmIn, user=Depends(current_user)):
    """Step 1 of approval: the customer confirms (or cancels) their own large transaction."""
    view = tx_view(tx_id)
    if view["user_id"] != user["id"]:
        raise HTTPException(403, "Not your transaction")
    if view["waiting_for"] != "user_confirmation":
        raise HTTPException(409, f"Transaction is not awaiting user confirmation (status {view['status']})")
    audit(f"user:{user['id']}", "user_decision", tx=tx_id, approve=body.approve)
    get_graph().invoke(Command(resume={"approve": body.approve}), thread_config(tx_id))
    return tx_view(tx_id)
