"""SQLite connection helper, schema and first-run seeding."""
import secrets
import sqlite3

from core.config import DB_PATH, MANAGER_EMAIL, MANAGER_PASSWORD
from core.passwords import hash_password


class _Conn:
    """Use as `with get_conn() as conn:` -> commits on success, rolls back on error, always closes."""

    def __init__(self):
        self.conn = sqlite3.connect(DB_PATH, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")

    def __enter__(self):
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.conn.commit()
        else:
            self.conn.rollback()
        self.conn.close()
        return False


def get_conn() -> _Conn:
    return _Conn()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    phone         TEXT NOT NULL,
    address       TEXT,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'customer',   -- customer | manager
    balance       REAL NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS transactions (
    id           TEXT PRIMARY KEY,                    -- also the LangGraph thread_id
    user_id      INTEGER NOT NULL REFERENCES users(id),
    type         TEXT NOT NULL,                       -- deposit | withdraw
    amount       REAL NOT NULL,
    status       TEXT NOT NULL,
    reason       TEXT,
    manager_id   INTEGER,
    manager_note TEXT,
    created_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    parent_id  INTEGER REFERENCES comments(id) ON DELETE CASCADE,   -- NULL = question, else a reply
    text       TEXT NOT NULL,                                       -- original text, filtered on read
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor   TEXT NOT NULL,
    event   TEXT NOT NULL,
    details TEXT
);
"""


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        if not conn.execute("SELECT 1 FROM users WHERE email=?", (MANAGER_EMAIL,)).fetchone():
            salt = secrets.token_hex(16)
            conn.execute(
                "INSERT INTO users (full_name,email,phone,password_hash,salt,role) VALUES (?,?,?,?,?,'manager')",
                ("Bank Manager", MANAGER_EMAIL, "0000000000", hash_password(MANAGER_PASSWORD, salt), salt),
            )
