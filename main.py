"""App entry point: creates the FastAPI app, plugs in the routers and serves the web frontend.

Run:  uvicorn main:app --reload
Open: http://127.0.0.1:8000/        (web app)
      http://127.0.0.1:8000/docs    (API explorer)
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from core.config import APPROVAL_THRESHOLD
from core.database import init_db
from core.logger import log
from routers import accounts, auth, comments, manager, transactions
from workflow.engine import close_graph, init_graph

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_graph()
    log.info("Bank API started (approval threshold = %.2f)", APPROVAL_THRESHOLD)
    yield
    close_graph()


app = FastAPI(title="Bank (FastAPI + LangGraph + SQLite)", lifespan=lifespan)

app.include_router(auth.router)
app.include_router(accounts.router)
app.include_router(transactions.router)
app.include_router(comments.router)
app.include_router(manager.router)


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/app/")


# the web frontend: plain HTML/CSS/JS, no build step
app.mount("/app", StaticFiles(directory=STATIC_DIR, html=True), name="app")
