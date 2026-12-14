"""Question board. Customers ask, the manager replies. Offensive words come back blurred."""
from fastapi import APIRouter, Depends, HTTPException

from core.database import get_conn
from core.logger import audit
from core.profanity import mask
from core.security import current_user, manager_only
from schemas import CommentIn

router = APIRouter(prefix="/comments", tags=["comments"])

MAX_PER_MINUTE = 10
_SELECT = "SELECT c.*, u.full_name, u.role FROM comments c JOIN users u ON u.id=c.user_id"


def _present(row, viewer) -> dict:
    """Shape a comment for the browser. Only managers ever receive the original text."""
    segments, flagged = mask(row["text"])
    is_mgr_author = row["role"] == "manager"
    first = (row["full_name"].split() or ["Customer"])[0]
    out = {
        "id": row["id"],
        "parent_id": row["parent_id"],
        "author": "Bank manager" if is_mgr_author else first,
        "author_role": row["role"],
        "mine": row["user_id"] == viewer["id"],
        "created_at": row["created_at"],
        "segments": segments,
        "flagged": flagged,
    }
    if viewer["role"] == "manager":
        out["original"] = row["text"]
    return out


def _check_rate_limit(conn, user_id: int) -> None:
    n = conn.execute(
        "SELECT COUNT(*) AS n FROM comments WHERE user_id=? AND created_at >= datetime('now','-1 minute')",
        (user_id,),
    ).fetchone()["n"]
    if n >= MAX_PER_MINUTE:
        raise HTTPException(429, f"Slow down: you can post up to {MAX_PER_MINUTE} messages a minute.")


@router.get("")
def list_comments(limit: int = 50, user=Depends(current_user)):
    limit = max(1, min(limit, 200))
    with get_conn() as conn:
        # Customers see only their own questions (with the manager's replies).
        # The manager sees every customer's questions.
        if user["role"] == "manager":
            tops = conn.execute(f"{_SELECT} WHERE c.parent_id IS NULL ORDER BY c.id DESC LIMIT ?", (limit,)).fetchall()
        else:
            tops = conn.execute(
                f"{_SELECT} WHERE c.parent_id IS NULL AND c.user_id=? ORDER BY c.id DESC LIMIT ?",
                (user["id"], limit)).fetchall()
        ids = [r["id"] for r in tops]
        replies = []
        if ids:
            marks = ",".join("?" * len(ids))
            replies = conn.execute(f"{_SELECT} WHERE c.parent_id IN ({marks}) ORDER BY c.id", ids).fetchall()
    by_parent: dict[int, list] = {}
    for r in replies:
        by_parent.setdefault(r["parent_id"], []).append(_present(r, user))
    return [{**_present(t, user), "replies": by_parent.get(t["id"], [])} for t in tops]


@router.post("", status_code=201)
def ask_question(body: CommentIn, user=Depends(current_user)):
    if user["role"] != "customer":
        raise HTTPException(403, "Managers reply to questions instead of posting new ones")
    with get_conn() as conn:
        _check_rate_limit(conn, user["id"])
        cid = conn.execute("INSERT INTO comments (user_id, text) VALUES (?, ?)", (user["id"], body.text)).lastrowid
        row = conn.execute(f"{_SELECT} WHERE c.id=?", (cid,)).fetchone()
    view = _present(row, user)
    audit(f"user:{user['id']}", "comment_posted", comment=cid, flagged=view["flagged"])
    return {**view, "replies": []}


@router.post("/{comment_id}/reply", status_code=201)
def reply(comment_id: int, body: CommentIn, manager=Depends(manager_only)):
    with get_conn() as conn:
        parent = conn.execute("SELECT id, parent_id FROM comments WHERE id=?", (comment_id,)).fetchone()
        if not parent:
            raise HTTPException(404, "Question not found")
        if parent["parent_id"] is not None:
            raise HTTPException(400, "Reply to the original question, not to a reply")
        _check_rate_limit(conn, manager["id"])
        cid = conn.execute(
            "INSERT INTO comments (user_id, parent_id, text) VALUES (?, ?, ?)",
            (manager["id"], comment_id, body.text),
        ).lastrowid
        row = conn.execute(f"{_SELECT} WHERE c.id=?", (cid,)).fetchone()
    audit(f"manager:{manager['id']}", "comment_reply", comment=cid, parent=comment_id)
    return _present(row, manager)


@router.delete("/{comment_id}")
def delete_comment(comment_id: int, manager=Depends(manager_only)):
    """Moderation: removes a question together with its replies."""
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM comments WHERE id=?", (comment_id,)).fetchone():
            raise HTTPException(404, "Comment not found")
        conn.execute("DELETE FROM comments WHERE id=? OR parent_id=?", (comment_id, comment_id))
    audit(f"manager:{manager['id']}", "comment_deleted", comment=comment_id)
    return {"deleted": comment_id}