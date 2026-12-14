"""All settings in one place (override with environment variables)."""
import os

DB_PATH = os.getenv("BANK_DB", "bank.db")
CHECKPOINT_DB = os.getenv("CHECKPOINT_DB", "checkpoints.db")
LOG_DIR = os.getenv("BANK_LOG_DIR", "logs")

# Deposits / withdrawals at or above this amount need user + manager approval
APPROVAL_THRESHOLD = float(os.getenv("APPROVAL_THRESHOLD", "5000"))

# Seeded manager account (created on first start)
MANAGER_EMAIL = os.getenv("MANAGER_EMAIL", "manager@bank.com")
MANAGER_PASSWORD = os.getenv("MANAGER_PASSWORD", "manager123")
