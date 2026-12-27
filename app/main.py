import os
import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

import httpx
import psycopg
from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import voice, tickets
from app.deadline import question_budget
from app.graph import Answer, build_graph
from app.leave import make_lookup
from app.providers import create_providers
from app.catalog import Catalog
from app.policy import publication, snapshot

STATIC = Path(__file__).parent / "static"
SESSION_SECONDS = 1800
QUESTION_SECONDS = 45
VOICE_QUEUE_SECONDS = 15


@asynccontextmanager
async def lifespan(app):
    app.state.sessions = {}
    app.state.voice_slot = asyncio.Lock()
    app.state.providers = create_providers()
    app.state.catalog = Catalog()
    app.state.graph = build_graph(app.state.providers, policy_connection, make_lookup())
    tickets.configured()
    app.state.ticket_slots = asyncio.Semaphore(128)
    with ThreadPoolExecutor(max_workers=8) as pool:
        app.state.ticket_pool = pool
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
                           password=os.environ["APP_DB_PASSWORD"], connect_timeout=3,
                           options="-c statement_timeout=3000 -c default_transaction_read_only=on")


@app.get("/live")
def live():
    return {"status": "running"}


@app.get("/health")
def health():
    providers = app.state.providers
    stage = "Model service"
    try:
        if providers.provider == "ollama":
            url = providers.settings["ollama"].rstrip("/") + "/api/tags"
            tags = httpx.get(url, timeout=1).raise_for_status().json()["models"]
            if not any(m["name"] in (providers.model, providers.model + ":latest") for m in tags):
                raise ValueError("Chat model missing")
        model = providers.profile_model(timeout=1)
        stage = "Policy database"
        with policy_connection() as conn:
            conn.execute("SET LOCAL statement_timeout = 1500")
            _, cutoff = publication(conn, app.state.catalog, providers, model)
            if cutoff is None:
                raise HTTPException(503, "Policy index unavailable. Run the indexer.")
        stage = "Leave service"
        headers = {"Authorization": "Bearer " + os.environ["MCP_SERVICE_SECRET"].strip()}
        response = httpx.get("http://mcp:8001/health", headers=headers, timeout=2, trust_env=False)
        if response.status_code != 204:
            raise ValueError("MCP not ready")
        if os.getenv("TICKET_DB_PASSWORD"):
            stage = "Ticket database"
            with tickets.connect() as conn:
                conn.execute("SELECT destination_key, receipt, state FROM ticket_intent LIMIT 0")
                if os.getenv("TICKET_PROVIDER", "mock") == "mock":
                    conn.execute("SELECT reference FROM mock_ticket LIMIT 0")
    except (httpx.HTTPError, psycopg.Error, ValueError, KeyError, TypeError):
        raise HTTPException(503, stage + " unavailable") from None
    return {"status": "ready"}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={
        "Content-Security-Policy": "frame-ancestors 'none'",
        "Cache-Control": "no-store",
    })


@app.get("/policies/{slug}/{version}", response_class=HTMLResponse)
def policy(slug: str, version: str):
    try:
        with policy_connection() as conn:
            page = snapshot(conn, slug, version)
    except psycopg.Error:
        return HTMLResponse("<h1>Policy temporarily unavailable</h1><p>Please reload this page in a moment.</p>",
                            status_code=503, headers={"Retry-After": "5", "Cache-Control": "no-store"})
    if not page:
        raise HTTPException(404)
    return page


def session_cookie(request):
    # Cookies on the same host share a namespace across ports.
    port = request.url.port
    return f"demo_session_{port}" if port else "demo_session"


@app.post("/login")
async def login(request: Request, response: Response):
    sessions = request.app.state.sessions
    now = monotonic()
    for key, session in list(sessions.items()):
        if session.expiry <= now and not session.lock.locked():
            sessions.pop(key, None)
    old = request.cookies.get(session_cookie(request))
    previous = sessions.get(old)
    if previous:
        def invalidate():
            with previous.lock:
                sessions.pop(old, None)
        await run_in_threadpool(invalidate)
    token = secrets.token_urlsafe(32)
    sessions[token] = tickets.Session("E102", monotonic() + SESSION_SECONDS)
    response.set_cookie(session_cookie(request), token, max_age=SESSION_SECONDS,
                        httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Voice-Available"] = "1" if voice.available() else "0"
    return {"employee_id": "E102"}


def active_session(request: Request):
    token = request.cookies.get(session_cookie(request))
    sessions = request.app.state.sessions
    session = sessions.get(token)
    if not session or session[1] <= monotonic():
        if session and not session.lock.locked():
            sessions.pop(token, None)
        raise HTTPException(401, "Please sign in.")
    return session


def finish(request, session, response, result):
    if active_session(request) is not session:
        raise HTTPException(401, "Please sign in.")
    response.headers["Cache-Control"] = "no-store"
    tickets.issue(session, result.get("ticket_topic"), response)


def run_question(question, actor):
    # Graph traces would contain both pre-redaction input and the employee answer.
    with tracing_context(enabled=False, parent=False):
        return app.state.graph.invoke({"actor": actor, "question": question})


async def bounded_question(callback, *args):
    try:
        async with asyncio.timeout(QUESTION_SECONDS):
            with question_budget(QUESTION_SECONDS):
                return await run_in_threadpool(callback, *args)
    except TimeoutError:
        raise HTTPException(504, "The question timed out. Try again or check the model service.") from None


@app.post("/ask")
async def ask(request: Request, response: Response, body: Question) -> Answer:
    session = active_session(request)

    def run_typed_question():
        if active_session(request) is not session:
            raise HTTPException(401, "Please sign in.")
        return run_question(body.question, session.actor)

    result = await bounded_question(run_typed_question)
    finish(request, session, response, result)
    return result["answer"]


@app.post("/voice")
async def spoken(request: Request, response: Response):
    session = active_session(request)
    token = request.cookies.get(session_cookie(request))
    sessions = request.app.state.sessions

    def require_same_session():
        if sessions.get(token) is not session or session[1] <= monotonic():
            raise HTTPException(401, "Please sign in.")

    def run_spoken_question(text):
        require_same_session()
        if text is None:  # Conflicting or unresolved spoken employee reference.
            return run_question("", session[0])
        if not text.strip():
            raise HTTPException(422, "No speech detected. Check your microphone and record again, or type your question.")
        return run_question(text, session[0])

    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > voice.MAX_BYTES:
                raise HTTPException(413, "Audio exceeds 5 MiB. Please type your question.")
            data.extend(chunk)
            del chunk
        require_same_session()
        samples = await run_in_threadpool(voice.decode, data)
    finally:
        data.clear()

    def transcribe_if_active():
        require_same_session()
        return voice.transcribe(samples)

    # Whisper runs serially. Queue outside the shared worker pool so typed
    # questions can still run, and discard stale recordings before inference.
    slot = request.app.state.voice_slot
    try:
        require_same_session()
        await asyncio.wait_for(slot.acquire(), timeout=VOICE_QUEUE_SECONDS)
        try:
            text = await run_in_threadpool(transcribe_if_active)
        finally:
            slot.release()
    except Exception:
        require_same_session()
        raise HTTPException(503, "Transcription unavailable. Please type your question.") from None
    finally:
        del samples
    result = await bounded_question(run_spoken_question, text)
    finish(request, session, response, result)
    # Only a normalized, successfully masked graph input may appear on screen.
    return {**result["answer"].model_dump(), "transcript": voice.display_transcript(result)}


Handle = Annotated[str, Field(strict=True, pattern=r"^[a-zA-Z0-9_-]{43}$")]


class TicketAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Preview(TicketAction):
    action: Literal["preview"]
    offer: Handle
    repeat: Handle | None = None


class Change(TicketAction):
    action: Literal["confirm", "cancel"]
    offer: Handle
    receipt: Handle


class Status(TicketAction):
    action: Literal["status"]
    receipt: Handle


@app.post("/tickets")
async def ticket(request: Request, body: Annotated[Preview | Change | Status, Body(discriminator="action")]):
    session = active_session(request)
    host = request.headers.get("host", "")
    if (not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", host)
            or request.headers.get("origin") != f"{request.url.scheme}://{host}"
            or request.headers.get("x-ticket-action") != "1"
            or request.headers.get("content-type", "").split(";")[0] != "application/json"):
        raise HTTPException(403, "Use the local helpdesk.")
    token = request.cookies[session_cookie(request)]

    def check():
        if active_session(request) is not session:
            raise HTTPException(401, "Please sign in.")

    state = request.app.state
    if state.ticket_slots.locked() or not os.getenv("TICKET_DB_PASSWORD"):
        raise HTTPException(503, "Ticket service unavailable. Check status before retrying.")
    await state.ticket_slots.acquire()
    task = asyncio.get_running_loop().run_in_executor(state.ticket_pool, tickets.action, session, token, body, check)
    task.add_done_callback(lambda _: state.ticket_slots.release())
    try:
        data = await asyncio.shield(task)
        check()
        return JSONResponse(data, headers={"Cache-Control": "no-store"})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Ticket service unavailable. Check status before retrying.") from None
