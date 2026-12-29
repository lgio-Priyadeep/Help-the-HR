import asyncio
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal
import secrets
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from uuid import UUID
from time import monotonic

import httpx
import psycopg
from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langsmith import tracing_context
from pydantic import field_validator, BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import attendance, documents, lifecycle, access, conversation, guides, tour, voice, tickets, workflow
from app.handbook import Handbook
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
    app.state.scans=asyncio.Semaphore(2)
    app.state.providers = create_providers()
    app.state.catalog = Catalog()
    app.state.handbook = Handbook()
    app.state.graph = build_graph(app.state.providers, policy_connection, make_lookup())
    tickets.configured()
    if os.getenv("WORKFLOW_DB_PASSWORD"):
        with workflow.connect():
            pass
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
        if os.getenv("WORKFLOW_DB_PASSWORD"):
            stage = "Staff database"
            with workflow.connect() as conn:
                if not conn.execute("SELECT version FROM lifecycle_install WHERE version=5").fetchone() or conn.execute("SELECT 1 FROM staff_account s LEFT JOIN life_person p USING(employee_id) WHERE p.employee_id IS NULL LIMIT 1").fetchone():
                    raise ValueError("Lifecycle upgrade incomplete")
                conn.execute("SELECT employee_id,manager,is_hr,revision FROM staff_account LIMIT 0")
                conn.execute("SELECT id,state FROM leave_display LIMIT 0")
                conn.execute("SELECT id,seen FROM staff_notice LIMIT 0")
                conn.execute("SELECT id FROM staff_audit LIMIT 0")
                if os.getenv("TICKET_DB_PASSWORD") and os.getenv("TICKET_PROVIDER", "mock") == "mock":
                    conn.execute("SELECT reference FROM staff_queue LIMIT 0")
        if os.getenv("TICKET_DB_PASSWORD"):
            stage = "Ticket database"
            with tickets.connect() as conn:
                conn.execute("SELECT destination_key, receipt, state FROM ticket_intent LIMIT 0")
                if os.getenv("TICKET_PROVIDER", "mock") == "mock":
                    conn.execute("SELECT reference, progress, updated FROM mock_ticket LIMIT 0")
    except (httpx.HTTPError, psycopg.Error, ValueError, KeyError, TypeError):
        raise HTTPException(503, stage + " unavailable") from None
    return {"status": "ready"}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={
        "Content-Security-Policy": "frame-ancestors 'none'",
        "Cache-Control": "no-store",
    })


@app.get("/policies")
def library():
    # Same public material as the citation pages. Keep browsing independent of inference.
    return [{"title": title, "domain": domain, "version": version, "section": anchor.capitalize(),
             "body": body, "link": f"/policies/{key}"}
            for key, (_, version, title, domain, _, _, anchor, body) in app.state.catalog.docs.items()] + [
                 doc.entry() for doc in app.state.handbook.live.values()] + list(guides.entries())


@app.get("/policies/{slug}/{version}", response_class=HTMLResponse)
def policy(slug: str, version: str):
    if version in ("v1","v2") and slug in guides.GUIDES:
        return guides.snapshot(slug,version)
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
    return await begin_session(request, response, "E102")


async def begin_session(request, response, actor, practice=None, epoch=None):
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
    tab = secrets.token_urlsafe(24) if actor != "E102" else ""
    sessions[token] = tickets.Session(actor, monotonic() + SESSION_SECONDS, tab=tab, tour=practice,epoch=epoch)
    if tab:
        response.headers["X-Staff-Tab"] = tab
    response.set_cookie(session_cookie(request), token, max_age=SESSION_SECONDS,
                        httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Voice-Available"] = "1" if voice.available() else "0"
    return {"employee_id": actor}


def active_session(request: Request):
    token = request.cookies.get(session_cookie(request))
    sessions = request.app.state.sessions
    session = sessions.get(token)
    if not session or session[1] <= monotonic():
        if session and not session.lock.locked():
            sessions.pop(token, None)
        raise HTTPException(401, "Please sign in.")
    if request.headers.get("x-staff-tab", "") != session.tab:
        raise HTTPException(401, "Sign in again in this tab.")
    return session


async def staff_access(session):
    if session.epoch is not None:
        await run_in_threadpool(access.check,session)


def finish(request, session, response, result, turn):
    if active_session(request) is not session:
        raise HTTPException(401, "Please sign in.")
    response.headers["Cache-Control"] = "no-store"
    if session.epoch is not None and turn!=session.turn:raise HTTPException(409,"Please ask again.")
    if turn == session.turn:
        session.context = result.get("context", {})
    elif session.tour:
        raise HTTPException(409, "The practice view changed. Ask again.")
    if session.tour is None:
        tickets.issue(session, result.get("ticket_topic"), response)


def converse(question, session):
    try:
        result = conversation.respond(question, session, app.state.handbook, app.state.catalog, run_question,
                                      app.state.providers)
    except psycopg.Error:
        raise HTTPException(503, "Could not verify leave records. Please refresh.") from None
    return result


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
    await staff_access(session)

    session.turn += 1
    turn = session.turn

    def run_typed_question():
        if active_session(request) is not session:
            raise HTTPException(401, "Please sign in.")
        access.check(session)
        return converse(body.question, session)

    result = await bounded_question(run_typed_question)
    await staff_access(session)
    finish(request, session, response, result, turn)
    return result["answer"]


@app.post("/voice")
async def spoken(request: Request, response: Response):
    session = active_session(request)
    await staff_access(session)
    token = request.cookies.get(session_cookie(request))
    sessions = request.app.state.sessions

    session.turn += 1
    turn = session.turn

    def require_same_session():
        if sessions.get(token) is not session or session[1] <= monotonic():
            raise HTTPException(401, "Please sign in.")

    def run_spoken_question(text):
        require_same_session()
        if text is None:  # Conflicting or unresolved spoken employee reference.
            return run_question("", session[0])
        if not text.strip():
            raise HTTPException(422, "No speech detected. Check your microphone and record again, or type your question.")
        access.check(session)
        return converse(text, session)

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
        access.check(session)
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
    await staff_access(session)
    finish(request, session, response, result, turn)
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
    await staff_access(session)
    if session.tour:
        raise HTTPException(403, "Use practice tickets.")
    require_local(request, "x-ticket-action")
    token = request.cookies[session_cookie(request)]

    def check():
        if active_session(request) is not session:
            raise HTTPException(401, "Please sign in.")

    return await handle_ticket(request, session, token, body, check)


def require_local(request, header, content_type="application/json"):
    host = request.headers.get("host", "")
    if (not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", host)
            or request.headers.get("origin") != f"{request.url.scheme}://{host}"
            or request.headers.get(header) != "1"
            or request.headers.get("content-type", "").split(";")[0] != content_type):
        raise HTTPException(403, "Use the local helpdesk.")


async def handle_ticket(request, session, token, body, check):
    state = request.app.state
    if state.ticket_slots.locked() or not os.getenv("TICKET_DB_PASSWORD"):
        raise HTTPException(503, "Ticket service unavailable. Check status before retrying.")
    await state.ticket_slots.acquire()
    task = asyncio.get_running_loop().run_in_executor(state.ticket_pool, tickets.action, session, token, body, check)
    task.add_done_callback(lambda _: state.ticket_slots.release())
    try:
        data = await asyncio.shield(task)
        check()
        await staff_access(session)
        return JSONResponse(data, headers={"Cache-Control": "no-store"})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Ticket service unavailable. Check status before retrying.") from None


class StaffLogin(TicketAction):
    key: Handle


@app.post("/staff/login")
async def staff_login(request: Request, response: Response, body: StaffLogin):
    require_local(request, "x-staff-action")
    try:
        (actor, epoch) = await run_in_threadpool(workflow.authenticate, body.key)
    except psycopg.Error:
        raise HTTPException(503, "Staff sign-in temporarily unavailable.") from None
    await run_in_threadpool(access.check,tickets.Session(actor,0,epoch=epoch))
    return await begin_session(request,response,actor,epoch=epoch)


@app.post("/logout")
async def logout(request: Request, response: Response):
    require_local(request, "x-staff-action")
    session = active_session(request)
    token = request.cookies[session_cookie(request)]

    def end():
        with session.lock:
            request.app.state.sessions.pop(token, None)

    await run_in_threadpool(end)
    response.delete_cookie(session_cookie(request))
    return {"signed_out": True}


class Records(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["inbox","events"]
    offset: Annotated[int,Field(ge=0,le=10000000)]=0
    subject: Annotated[str,Field(pattern=r"^E[0-9]{3}$")] | None=None
    kind: Annotated[str,Field(pattern=r"^[a-z_]{1,30}$")] | None=None
    case_id: UUID | None=None
    day: date | None=None


class View(TicketAction):
    action: Literal["dashboard", "history"]


EmployeeCode = Annotated[str, Field(pattern=r"^E[0-9]{3}$")]


class Reviewed(TicketAction):
    operation: UUID
    review: Annotated[str, Field(pattern=r"^[0-9]{1,12}\.[0-9a-f]{64}$")] | None = None

    @field_validator("operation", "id", mode="before", check_fields=False)
    @classmethod
    def to_uuid(cls,value):
        return UUID(value) if isinstance(value,str) else value


class Dates(Reviewed):
    manager: EmployeeCode
    id: UUID
    starts: Annotated[str,Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    ends: Annotated[str,Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    first: Literal['AM','PM']='AM'
    last: Literal['AM','PM']='PM'


class Submission(Dates):
    action: Literal["submit"]
    category: Literal["annual","casual","earned","sick","unpaid"]="annual"


class Reschedule(Dates):
    action: Literal["reschedule"]
    revision: int


class Cancellation(Reviewed):
    action: Literal["cancel"]
    manager: EmployeeCode
    id: UUID
    revision: int


class Decision(Reviewed):
    action: Literal["approve","decline","withdraw"]
    id: UUID
    revision: int


Units = Annotated[int,Field(ge=0,le=732)]


class AllocationEdit(Reviewed):
    action: Literal["allocate"]
    employee: EmployeeCode
    category: Literal["annual","casual","earned","sick"]
    units: Units
    reason: Literal["correction","entitlement","onboarding"]


class CalendarEdit(Reviewed):
    action: Literal["calendar"]
    weekdays: Annotated[list[Annotated[int,Field(ge=0,le=6)]],Field(min_length=1,max_length=7)]
    overrides: Annotated[dict[str,bool],Field(max_length=366)]


class RouteEdit(Reviewed):
    action: Literal["route"]
    employee: EmployeeCode
    second: EmployeeCode | None


class DelegateEdit(Reviewed):
    action: Literal["delegate"]
    employee: EmployeeCode
    delegate: EmployeeCode | None
    starts: str
    ends: str


class PolicyEdit(Reviewed):
    action: Literal["policy"]
    employee: EmployeeCode | None
    year: int
    annual: Units
    casual: Units
    sick: Units
    earned: Units
    cap: Units
    expiry: Annotated[str,Field(pattern=r"^[0-9]{2}-[0-9]{2}$")]


Allocation = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class StaffEdit(Reviewed):
    action: Literal["edit"]
    employee: EmployeeCode
    manager: EmployeeCode | None
    year: Annotated[int, Field(ge=1, le=9999)]
    revision: Annotated[int, Field(ge=0, le=2147483646)]
    previous: Allocation | None
    days: Allocation

    @field_validator("days")
    @classmethod
    def valid_change(cls,value,info):
        if value != info.data.get("previous") and (value>366 or value*2!=int(value*2)):
            raise ValueError("Choose up to 366 days in half-day increments.")
        return value


class MarkRead(TicketAction):
    action: Literal["read"]
    notice: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,17}$")]


class QueueAction(TicketAction):
    action: Literal["start", "resolve"]
    reference: Annotated[str, Field(pattern=r"^MOCK-R[a-q]{32}$")]


@app.post("/staff/preview")
@app.post("/staff")
def staff(request: Request, response: Response,
          body: Annotated[attendance.View | attendance.Queue | attendance.Change | lifecycle.Command | lifecycle.People | View | Records | Submission | Reschedule | Cancellation | Decision | AllocationEdit | CalendarEdit | DelegateEdit | RouteEdit | PolicyEdit | StaffEdit | MarkRead | QueueAction, Body(discriminator="action")]):
    require_local(request, "x-staff-action")
    session = active_session(request)
    if not session.tab or session.tour:
        raise HTTPException(403, "Sign in with a staff account.")
    response.headers["Cache-Control"] = "no-store"

    def check():
        if active_session(request) is not session:
            raise HTTPException(401, "Sign in again.")

    try:
        with session.lock:
            check()
            access.check(session)
            if request.url.path=="/staff/preview" and body.action in ("read","start","resolve","people","history","dashboard","events","inbox"):
                raise HTTPException(422,"Select a command to review.")
            if isinstance(body, (attendance.View, attendance.Queue, attendance.Change)):
                preview = request.url.path == "/staff/preview"
                data = attendance.handle(session, body, check, preview)
                if isinstance(body, attendance.Change) and not preview:
                    session.turn += 1
                    session.context = {}
                return data
            elif body.action=="people":
                data=lifecycle.view(session,body)
            elif body.action=="lifecycle":
                preview=request.url.path=="/staff/preview"
                data=lifecycle.change(session,body,check,preview)
                if not preview:
                    session.turn+=1
                    session.context={}
            elif body.action in ("events","inbox"):
                data = workflow.records(session.actor,body)
            elif body.action == "history":
                data = workflow.history(session.actor)
            elif body.action == "dashboard":
                data = workflow.dashboard(session.actor, include_team=True)
            else:
                if body.action in ("submit","reschedule"):
                    try:
                        date.fromisoformat(body.starts)
                        date.fromisoformat(body.ends)
                    except ValueError:
                        raise HTTPException(422, "Choose valid calendar dates.") from None
                preview = request.url.path == "/staff/preview"
                data = workflow.change(session.actor, body, check, session.tab, preview,session.epoch)
                if not preview:
                    session.turn += 1
                    session.context = {}
            check()
            access.check(session)
            return data
    except psycopg.errors.LockNotAvailable:
        if isinstance(body, (attendance.View, attendance.Queue, attendance.Change)):
            raise HTTPException(503, "Records busy. Refresh and retry.") from None
        raise HTTPException(409,"Records changed. Refresh and review.") from None
    except psycopg.IntegrityError:
        raise HTTPException(409,"Records changed. Refresh and review.") from None
    except psycopg.Error:
        raise HTTPException(503, "Service unavailable. Refresh your records before retrying.") from None


@app.post("/practice/login")
async def practice_login(request: Request, response: Response, body: tour.Select):
    require_local(request, "x-staff-action")
    practice = tour.Tour(body.role)
    result = await begin_session(request, response, "sample", practice)
    return dict(result, view=practice.view())


@app.post("/practice")
async def practice_action(request: Request, response: Response, body: tour.Action):
    require_local(request, "x-staff-action")
    session = active_session(request)
    if session.tour is None:
        raise HTTPException(403, "Start a practice session.")
    response.headers["Cache-Control"] = "no-store"
    view = session.tour.apply(body)
    if body.action != "view":
        session.turn += 1
        session.context = {}
    return view


@app.get("/setup")
def setup():
    return JSONResponse(dict(policies=len(app.state.handbook.live) + len(app.state.catalog.ids),
                             provider=app.state.providers.provider, voice=voice.available(),
                             staff=bool(os.getenv("WORKFLOW_DB_PASSWORD")),
                             tickets="disabled" if not os.getenv("TICKET_DB_PASSWORD") else
                             "local" if os.getenv("TICKET_PROVIDER", "mock") == "mock" else "external"),
                        headers={"Cache-Control": "no-store"})


@app.exception_handler(psycopg.Error)
async def lifecycle_failure(request,exc):
    if isinstance(exc,(psycopg.IntegrityError,psycopg.errors.LockNotAvailable)):
        return JSONResponse({"detail":"Records changed. Refresh and review."},409)
    return JSONResponse({"detail":"Records unavailable. Refresh before retrying."},503)

def doc_session(request,content):
    if content=="image/png" and request.headers.get("content-type","").split(";")[0]!=content:
        raise HTTPException(415,"Upload a PNG.")
    require_local(request,"x-staff-action",content)
    session=active_session(request)
    if session.epoch is None:raise HTTPException(403,"Staff only.")
    def check():
        if active_session(request) is not session:raise HTTPException(401,"Sign in again.")
    return session,check

@app.post("/staff/documents/stage")
async def document_stage(request:Request,response:Response):
    response.headers["Cache-Control"]="no-store"
    session,check=doc_session(request,"image/png")
    try:ident=UUID(request.headers.get("x-requirement",""))
    except ValueError:raise HTTPException(422,"Select a requirement.") from None
    if app.state.scans.locked():raise HTTPException(503,"Scan service busy.")
    async with app.state.scans:
        rev=await run_in_threadpool(documents.check_stage,session,ident)
        content=bytearray()
        async for chunk in request.stream():
            if len(content)+len(chunk)>documents.LIMIT:raise HTTPException(413,"Maximum 5 MiB.")
            content.extend(chunk)
        check()
        return await run_in_threadpool(documents.stage,session,ident,rev,content,check)

class Download(TicketAction):
    id:str
    version:Annotated[int,Field(ge=1,le=2147483647)]

@app.post("/staff/documents/download")
def document_download(request:Request,body:Download):
    session,check=doc_session(request,"application/json")
    try:ident=UUID(body.id)
    except ValueError:raise HTTPException(422,"Select a requirement.") from None
    with session.lock:return documents.download(session,ident,body.version,check)
