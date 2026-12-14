# Passbook: FastAPI + LangGraph + SQLite, with a web frontend

A small banking app where big money moves need two human approvals. Deposits and withdrawals of ₹5,000 or more wait for the **customer to confirm**, then a **manager to approve**. Built with FastAPI, LangGraph (conditional routing, interrupts, checkpointing) and SQLite.

## Demo

https://github.com/user-attachments/assets/00f47a09-7d9f-4ece-bffc-26ea5fef74ee

| Sign in | Customer dashboard |
|---|---|
| ![Sign in](docs/screenshots/01-sign-in.png) | ![Customer dashboard](docs/screenshots/02-customer-dashboard.png) |

## Run
```bash
pip install -r requirements.txt
python -m uvicorn main:app --reload   # run from this folder
```
- Web app: http://127.0.0.1:8000/
- API explorer: http://127.0.0.1:8000/docs (click **Authorize** and paste your login token)

Tests (they use a temporary database, not yours):
```bash
python tests/test_flow.py          # approval flow
python tests/test_comments.py      # word blurring + question board + sign-out
python tests/test_safety.py        # no lock hang, safe to repeat a balance update
```

## What you can do
**Customer** (create an account on the sign-in page)
- Deposit or withdraw. Under ₹5,000 it completes straight away.
- ₹5,000 or more: the ledger shows **Confirm / Cancel request**. After you confirm, a manager must approve it. A progress line and a stamp show where it is.
- Ask questions on the board. You only see your own questions and the manager's replies. Offensive words are blurred.

**Manager** (seeded: `manager@bank.com` / `manager123`, change with `MANAGER_EMAIL`, `MANAGER_PASSWORD`)
- Approve or reject confirmed requests, with an optional note.
- Reply to or delete questions. For moderation, a manager can use **Show original** on a message with blurred words.
- Read the audit trail.

## Word blurring
`core/profanity.py` finds offensive words and the API returns them as same-length placeholders (••••). The real word is never sent to customers; only managers receive the original text. Disguises such as `sh!t`, `f*ck`, `f.u.c.k`, `fuuuck`, `f u c k` are caught, and normal words like "class" or "assistant" are not. To change what is blurred, edit the `WORDS` set at the top of that file.

## Structure
```
main.py                 app, routers, serves the web app at /app
schemas.py              request models
static/                 the web frontend (index.html, styles.css, app.js), no build step
core/
  config.py             settings (threshold, db paths, manager login) via env vars
  database.py           SQLite connection, schema, seeding
  passwords.py          password hashing
  security.py           login-token check (current_user, manager_only)
  profanity.py          word filter used by the question board
  logger.py             logs/bank.log + audit_log table
routers/
  auth.py               POST /register, /login, /logout
  accounts.py           GET  /account, /config
  transactions.py       POST/GET /transactions, POST /transactions/{id}/confirm
  comments.py           GET/POST /comments, POST /comments/{id}/reply, DELETE /comments/{id}
  manager.py            GET /manager/pending, POST /manager/transactions/{id}/decision, GET /manager/audit
workflow/
  graph.py              LangGraph nodes, conditional routing, interrupts
  engine.py             compiled graph + SQLite checkpointer + transaction view
tests/
```
Created at runtime: `bank.db` (data), `checkpoints.db` (LangGraph state), `logs/bank.log`.

**Demo only:** the manager login above is a default for local testing. Change it with the env vars before using this anywhere real.

## Approval flow
1. `POST /transactions` with `{"type": "deposit" | "withdraw", "amount": N}`
   - amount < 5000: executed automatically
   - amount >= 5000: pauses for **user confirmation**, then **manager approval**
2. `POST /transactions/{id}/confirm` `{"approve": true}` (customer)
3. `GET /manager/pending`, then `POST /manager/transactions/{id}/decision` `{"approve": true, "note": "..."}` (manager)

Threshold: env `APPROVAL_THRESHOLD` (default 5000). Each transaction is its own LangGraph thread saved in `checkpoints.db`, so a pending approval survives a server restart.

## Notes
- The page loads two fonts from Google Fonts. Without internet it falls back to system fonts and still works.
- Question text is stored as written and filtered every time it is read, so changes to the word list apply to old messages too.
- Each customer can post up to 10 messages a minute.