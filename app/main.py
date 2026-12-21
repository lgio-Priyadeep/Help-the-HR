import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from app import voice
from app.graph import Answer, build_graph
from app.leave import make_lookup
from app.providers import create_providers
from app.policy import snapshot

STATIC = Path(__file__).parent / "static"
SESSION_SECONDS = 1800


@asynccontextmanager
async def lifespan(app):
    app.state.sessions = {}
    app.state.graph = build_graph(create_providers(), policy_connection, make_lookup())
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


@app.get("/policies/{slug}/{version}", response_class=HTMLResponse)
def policy(slug: str, version: str):
    with policy_connection() as conn:
        page = snapshot(conn, slug, version)
    if not page:
        raise HTTPException(404)
    return page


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


def active_session(request: Request):
    token = request.cookies.get("demo_session")
    sessions = request.app.state.sessions
    session = sessions.get(token)
    if not session or session[1] <= monotonic():
        sessions.pop(token, None)
        raise HTTPException(401, "Please sign in.")
    return session


async def session_actor(request: Request):
    return active_session(request)[0]


def run_question(question, actor):
    # Graph traces would contain both pre-redaction input and the employee answer.
    with tracing_context(enabled=False, parent=False):
        return app.state.graph.invoke({"actor": actor, "question": question})


@app.post("/ask")
def ask(body: Question, actor: str = Depends(session_actor)) -> Answer:
    return run_question(body.question, actor)["answer"]


@app.post("/voice")
async def spoken(request: Request):
    session = active_session(request)
    token = request.cookies.get("demo_session")
    sessions = request.app.state.sessions

    def require_same_session():
        if sessions.get(token) is not session or session[1] <= monotonic():
            raise HTTPException(401, "Please sign in.")

    def run_spoken_question(text):
        require_same_session()
        return run_question(text, session[0])

    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > voice.MAX_BYTES:
                raise HTTPException(413, "Audio exceeds 5 MiB. Please type your question.")
            data.extend(chunk)
            del chunk
        samples = await run_in_threadpool(voice.decode, data)
    finally:
        data.clear()
    try:
        text = await run_in_threadpool(voice.transcribe, samples)
    except Exception:
        require_same_session()
        raise HTTPException(503, "Transcription unavailable. Please type your question.") from None
    finally:
        del samples
    result = await run_in_threadpool(run_spoken_question, text)
    # Only a normalized, successfully masked graph input may appear on screen.
    return {**result["answer"].model_dump(), "transcript": result.get("text", "")}
