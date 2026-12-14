"""Authentication dependencies shared by all routers."""
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.database import get_conn

bearer_scheme = HTTPBearer(auto_error=False)  # makes the "Authorize" button appear in /docs


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)):
    token = creds.credentials.strip().strip('"') if creds else ""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", (token,)
        ).fetchone()
    if not row:
        raise HTTPException(401, "Invalid or missing token")
    return dict(row)


def manager_only(user=Depends(current_user)):
    if user["role"] != "manager":
        raise HTTPException(403, "Manager access required")
    return user
