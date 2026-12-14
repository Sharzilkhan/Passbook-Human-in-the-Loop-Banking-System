"""GET /account, GET /config"""
from fastapi import APIRouter, Depends

from core.config import APPROVAL_THRESHOLD
from core.security import current_user

router = APIRouter(tags=["account"])


@router.get("/account")
def account(user=Depends(current_user)):
    return {k: user[k] for k in ("id", "full_name", "email", "phone", "address", "balance", "role")}


@router.get("/config", tags=["system"])
def public_config():
    """Public settings the frontend needs to explain the approval rule."""
    return {"approval_threshold": APPROVAL_THRESHOLD}
