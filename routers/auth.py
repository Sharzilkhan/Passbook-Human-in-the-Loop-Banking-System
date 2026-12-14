"""POST /register, POST /login"""
import secrets
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from core.database import get_conn
from core.logger import audit
from core.passwords import hash_password, verify_password
from core.security import bearer_scheme, current_user
from schemas import LoginIn, RegisterIn

router = APIRouter(tags=["auth"])


@router.post("/register", status_code=201)
def register(body: RegisterIn):
    salt = secrets.token_hex(16)
    try:
        with get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO users (full_name,email,phone,address,password_hash,salt) VALUES (?,?,?,?,?,?)",
                (body.full_name, body.email.lower(), body.phone, body.address,
                 hash_password(body.password, salt), salt),
            )
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "An account with this email already exists")
    audit(f"user:{uid}", "account_created", email=body.email)
    return {"message": "Account created", "user_id": uid}


@router.post("/login")
def login(body: LoginIn):
    with get_conn() as conn:
        u = conn.execute("SELECT * FROM users WHERE email=?", (body.email.lower(),)).fetchone()
        if not u or not verify_password(body.password, u["salt"], u["password_hash"]):
            audit("anonymous", "login_failed", email=body.email)
            raise HTTPException(401, "Wrong email or password")
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO sessions (token,user_id) VALUES (?,?)", (token, u["id"]))
    audit(f"user:{u['id']}", "login", role=u["role"])
    return {"token": token, "role": u["role"], "full_name": u["full_name"]}


@router.post("/logout")
def logout(creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), user=Depends(current_user)):
    """Ends this login: the token stops working immediately."""
    token = creds.credentials.strip().strip('"')
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    audit(f"user:{user['id']}", "logout")
    return {"message": "Signed out"}
