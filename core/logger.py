"""Logging: rotating log file + console + audit trail in SQLite."""
import json
import logging
import os
from logging.handlers import RotatingFileHandler

from core.config import LOG_DIR
from core.database import get_conn

os.makedirs(LOG_DIR, exist_ok=True)

_FMT = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")


def get_logger(name: str = "bank") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)

    file_handler = RotatingFileHandler(
        os.path.join(LOG_DIR, "bank.log"), maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(_FMT)
    console = logging.StreamHandler()
    console.setFormatter(_FMT)

    logger.addHandler(file_handler)
    logger.addHandler(console)
    logger.propagate = False
    return logger


log = get_logger()


def audit(actor: str, event: str, **details) -> None:
    """Write to the log file AND to the audit_log table."""
    log.info("AUDIT actor=%s event=%s details=%s", actor, event, json.dumps(details, default=str))
    try:
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO audit_log (actor, event, details) VALUES (?, ?, ?)",
                (actor, event, json.dumps(details, default=str)),
            )
    except Exception:  # never let logging break a transaction
        log.exception("failed to write audit row")
