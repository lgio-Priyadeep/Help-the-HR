import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from app.graph import Answer, build_graph
from app.providers import create_providers

STATIC = Path(__file__).parent / "static"
SESSION_SECONDS = 1800


@asynccontextmanager
async def lifespan(app):
    app.state.sessions = {}
    app.state.graph = build_graph(create_providers())
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse({"detail": "Invalid request."}, status_code=422)


def policy_connection():
    return psycopg.connect(host="db", dbname="helpdesk", user="policy_reader",
                           password=os.environ["APP_DB_PASSWORD"], connect_timeout=3)


@app.get("/health")
def health():
    try:
        with policy_connection() as conn:
            conn.execute("SELECT 1 FROM policy_document LIMIT 1")
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None
    return {"status": "ready"}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.post("/login")
async def login(request: Request, response: Response):
    sessions = request.app.state.sessions
    now = monotonic()
    for key, (_, expiry) in list(sessions.items()):
        if expiry <= now:
            del sessions[key]
    sessions.pop(request.cookies.get("demo_session"), None)
    token = secrets.token_urlsafe(32)
    sessions[token] = ("E102", now + SESSION_SECONDS)
    response.set_cookie("demo_session", token, max_age=SESSION_SECONDS,
                        httponly=True, samesite="strict")
    return {"employee_id": "E102"}


async def session_actor(request: Request):
    token = request.cookies.get("demo_session")
    sessions = request.app.state.sessions
    session = sessions.get(token)
    if not session or session[1] <= monotonic():
        sessions.pop(token, None)
        raise HTTPException(401, "Please sign in.")
    return session[0]


@app.post("/ask")
def ask(body: Question, actor: str = Depends(session_actor)) -> Answer:
    return app.state.graph.invoke({"actor": actor, "question": body.question})["answer"]
