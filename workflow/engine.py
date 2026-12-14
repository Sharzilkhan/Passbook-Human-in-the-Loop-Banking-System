"""Runtime for the workflow: owns the compiled graph and the checkpoint database."""
import sqlite3

from fastapi import HTTPException
from langgraph.checkpoint.sqlite import SqliteSaver

from core.config import APPROVAL_THRESHOLD, CHECKPOINT_DB
from core.database import get_conn
from workflow.graph import build_graph

_conn: sqlite3.Connection | None = None
_graph = None


def init_graph() -> None:
    global _conn, _graph
    _conn = sqlite3.connect(CHECKPOINT_DB, check_same_thread=False)
    _graph = build_graph(SqliteSaver(_conn))


def close_graph() -> None:
    global _conn, _graph
    if _conn is not None:
        _conn.close()
    _conn, _graph = None, None


def get_graph():
    if _graph is None:
        raise RuntimeError("Workflow not initialised (init_graph was not called)")
    return _graph


def thread_config(tx_id: str) -> dict:
    """Each transaction is its own LangGraph thread."""
    return {"configurable": {"thread_id": tx_id}}


def tx_view(tx_id: str) -> dict:
    """Transaction row + which human step (if any) it is waiting for."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM transactions WHERE id=?", (tx_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Transaction not found")
    snap = get_graph().get_state(thread_config(tx_id))
    pending = [i.value for t in snap.tasks for i in t.interrupts]
    return {**dict(row), "waiting_for": pending[0]["stage"] if pending else None,
            "approval_required": row["amount"] >= APPROVAL_THRESHOLD}
