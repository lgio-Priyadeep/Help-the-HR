"""Attendance is derived from immutable staff events and current approved leave."""

from datetime import date, datetime, timedelta, timezone
import hmac
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import access, ledger, workflow
from app.ledger import require

Employee = Annotated[str, Field(pattern=r"^E[0-9]{3}$")]
Day = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
Half = Literal["AM", "PM"]
Revision = Annotated[int, Field(ge=0, le=2**63-1)]
Command = Literal["submit", "correct", "withdraw", "approve", "reject", "record", "clear"]
SELF = ("submit", "correct", "withdraw")
REVIEW = ("approve", "reject")
HR = ("record", "clear")
HALVES = ("AM", "PM")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Cursor(Input):
    subject: Employee
    date: Day
    half: Half

    @model_validator(mode="after")
    def valid_date(self):
        date.fromisoformat(self.date)
        return self


class Queue(Input):
    action: Literal["attendance_queue"]
    cursor: Cursor | None = None


class View(Input):
    action: Literal["attendance_view"]
    subject: Employee
    start: Day
    end: Day
    cursor: Annotated[int, Field(gt=0, le=2**63-1)] | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if not 0 <= (date.fromisoformat(self.end) - date.fromisoformat(self.start)).days < 31:
            raise ValueError("Choose up to 31 days")
        return self


class Change(Cursor):
    action: Literal["attendance"]
    command: Command
    operation: Annotated[str, Field(pattern=r"^[a-f0-9-]{36}$")]
    revision: Revision
    review: Annotated[str, Field(pattern=r"^[0-9]{1,12}\.[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def valid_operation(self):
        if str(UUID(self.operation)) != self.operation:
            raise ValueError("Invalid operation")
        return self


def clock(db):
    return db.execute("SELECT clock_timestamp() AS now").fetchone()["now"].astimezone(timezone.utc)


def eligible(person, day, half, now):
    start = datetime.combine(day, datetime.min.time(), timezone.utc)
    if half == "PM":
        start += timedelta(hours=12)
    if start < person["installed"] or start >= now:
        return False
    if person["start_day"] and day < person["start_day"]:
        return False
    if person["activated"] and start < person["activated"]:
        return False
    end = start + timedelta(hours=12)
    return end <= now and (person["cutoff"] is None or end <= person["cutoff"])


def calendar_for(rules, day):
    for rule in rules:
        if rule["effective"] <= day:
            return rule["id"], ledger.working_day(day, rule["settings"])
    return None, ledger.working_day(day, {})


def transition(accepted, pending, command, covered):
    if pending is not None:
        if command in ("withdraw", "reject"):
            return accepted, None
        if command == "approve" and not (covered and pending):
            return pending, None
    elif accepted:
        if command == "correct":
            return True, False
        if command == "clear":
            return False, None
    elif not covered:
        if command == "submit":
            return False, True
        if command == "record":
            return True, None
    raise HTTPException(409, "Attendance or leave changed. Refresh and review again.")


def role(actor, person, now):
    if person["employee_id"] == actor["employee_id"]:
        return SELF
    if actor["is_hr"]:
        return REVIEW + HR
    if (person["manager"] == actor["employee_id"] and
            (not person["cutoff"] or now < person["cutoff"])):
        return REVIEW
    return ()


def person(db, employee):
    row = db.execute("""SELECT p.*,a.manager,a.revision AS staff_revision,a.is_hr,i.installed
        FROM life_person p JOIN staff_account a USING(employee_id) CROSS JOIN attendance_install i
        WHERE p.employee_id=%s AND p.status IN ('active','scheduled','blocked','closed')""",
        (employee,)).fetchone()
    require(row and employee not in ("E102", "E103"), "Record unavailable.", 404)
    return row


def authorize(db, session, body, check, now):
    check()
    access.verify(db, session.actor, session.epoch)
    actor = person(db, session.actor)
    if isinstance(body, Queue):
        if not actor["is_hr"]:
            require(db.execute("""SELECT 1 FROM staff_account a JOIN life_person p USING(employee_id)
                WHERE a.manager=%s AND life_access(p.employee_id,p.epoch) LIMIT 1""",
                (session.actor,)).fetchone(), "Reviewer access required.", 403)
        return actor, None, None
    subject = person(db, body.subject)
    allowed = role(actor, subject, now)
    require(allowed, "Record unavailable.", 404)
    if isinstance(body, Change):
        require(body.command in allowed, "Action unavailable.", 403)
    return actor, subject, allowed


def coverage(db, subject, today):
    return {slot: [str(case["id"]), case["revision"]]
            for case in ledger.cases(db, subject, today)
            for slot in (case["approved"] or {}).get("slots", [])}


def calendars(db):
    return db.execute("""SELECT effective,id,settings FROM leave_rule
        WHERE kind='calendar' AND subject='*' ORDER BY effective DESC,id DESC""").fetchall()


def state(day, half, event, calendar_id, leave, allowed):
    accepted = event["accepted"] if event else False
    pending = event["pending"] if event else None
    covered = str(day) + half in leave
    commands = []
    for command in allowed:
        try:
            transition(accepted, pending, command, covered)
        except HTTPException:
            continue
        commands.append(command)
    return dict(date=str(day), half=half, calendar_id=calendar_id, accepted=accepted,
                pending=pending, revision=event["id"] if event else 0, covered=covered,
                conflict=accepted and covered, worked=int(accepted and not covered), commands=commands)


def view(db, body, subject, allowed, now):
    start, end = date.fromisoformat(body.start), date.fromisoformat(body.end)
    keys = (body.subject, start, end)
    latest = db.execute("""SELECT DISTINCT ON(service_day,half) service_day,half,id,accepted,pending
        FROM attendance_event WHERE subject=%s AND service_day BETWEEN %s AND %s
        ORDER BY service_day,half,id DESC""", keys)
    events = {(row["service_day"], row["half"]): row for row in latest}
    leave = coverage(db, body.subject, now.date())
    rules = calendars(db)
    halves = []
    for offset in range((end-start).days+1):
        day = start + timedelta(days=offset)
        calendar_id, open_day = calendar_for(rules, day)
        for half in HALVES:
            if open_day and eligible(subject, day, half, now):
                halves.append(state(day, half, events.get((day, half)), calendar_id, leave, allowed))
    history = db.execute("""SELECT id,actor,service_day,half,command,accepted,pending,created,calendar_id
        FROM attendance_event WHERE subject=%s AND service_day BETWEEN %s AND %s
        AND (%s::bigint IS NULL OR id<%s) ORDER BY id DESC LIMIT 51""",
        (*keys, body.cursor, body.cursor)).fetchall()
    return dict(halves=halves, worked=sum(item["worked"] for item in halves),
                history=history[:50], cursor=history[49]["id"] if len(history)>50 else None)


def queue(db, body, actor, now):
    after = body.cursor
    rows = db.execute("""WITH latest AS (
        SELECT DISTINCT ON(subject,service_day,half) subject,service_day,half,id,accepted,pending
        FROM attendance_event WHERE (subject,service_day,half)>(%s,%s,%s)
        ORDER BY subject,service_day,half,id DESC)
        SELECT l.* FROM latest l JOIN staff_account a ON a.employee_id=l.subject
        JOIN life_person p ON p.employee_id=l.subject
        WHERE l.pending IS NOT NULL AND l.subject<>%s
        AND (%s OR (a.manager=%s AND life_access(p.employee_id,p.epoch)))
        ORDER BY l.subject,l.service_day,l.half LIMIT 51""",
        (after.subject if after else "", after.date if after else date.min, after.half if after else "",
         actor["employee_id"], actor["is_hr"], actor["employee_id"])).fetchall()
    items = []
    leaves = {}
    rules = calendars(db)
    for row in rows[:50]:
        employee = row["subject"]
        if employee not in leaves:
            leaves[employee] = coverage(db, employee, now.date())
        day = row["service_day"]
        item = state(day, row["half"], row, calendar_for(rules, day)[0], leaves[employee], REVIEW)
        items.append(dict(subject=employee, **item))
    cursor = {k: items[-1][k] for k in ("subject","date","half")} if len(rows)>50 else None
    return dict(items=items, cursor=cursor)


def change(db, body, session, actor, subject, allowed, now, preview):
    require(("review" not in body.model_fields_set) if preview else bool(body.review),
            "Review before confirming.", 422)
    fingerprint = workflow.digest(body.model_dump())
    prior = db.execute("SELECT fingerprint FROM attendance_event WHERE actor=%s AND operation=%s",
                       (session.actor, body.operation)).fetchone()
    if prior:
        require(not preview and hmac.compare_digest(fingerprint, prior["fingerprint"]))
        return {"saved": True, "replayed": True}
    day = date.fromisoformat(body.date)
    calendar_id, open_day = calendar_for(calendars(db), day)
    require(open_day and eligible(subject, day, body.half, now), "Choose a completed working half.")
    event = db.execute("""SELECT id,accepted,pending FROM attendance_event
        WHERE subject=%s AND service_day=%s AND half=%s ORDER BY id DESC LIMIT 1""",
        (body.subject, day, body.half)).fetchone()
    leave = coverage(db, body.subject, now.date())
    before = state(day, body.half, event, calendar_id, leave, allowed)
    require(before["revision"] == body.revision)
    accepted, pending = transition(before["accepted"], before["pending"], body.command, before["covered"])
    after = state(day, body.half, dict(id=body.revision, accepted=accepted, pending=pending),
                  calendar_id, leave, allowed)
    after.pop("revision")
    summary = dict(subject=body.subject, command=body.command, before=before, after=after)
    stamp = int(now.timestamp()) if preview else int(body.review.split(".")[0])
    message = workflow.digest([body.model_dump(exclude={"review"}), session.actor, session.epoch,
                               session.tab, now.date(), stamp, actor, subject, summary,
                               leave.get(body.date + body.half)])
    review = f"{stamp}." + hmac.digest(workflow._SECRET, message.encode(), "sha256").hex()
    if preview:
        return dict(review=review, summary=summary)
    require(0 <= int(now.timestamp())-stamp < 300 and hmac.compare_digest(review, body.review),
            "Review expired or changed. Refresh.")
    db.execute("""INSERT INTO attendance_event(subject,service_day,half,actor,operation,fingerprint,
        command,accepted,pending,calendar_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (body.subject, day, body.half, session.actor, body.operation, fingerprint,
         body.command, accepted, pending, calendar_id))
    return {"saved": True}


def handle(session, body, check, preview):
    require(not preview or isinstance(body, Change), "Select a command to review.", 422)
    with workflow.connect() as db:
        access.lock(db, not isinstance(body, View))
        if not isinstance(body, Queue):
            db.execute("SELECT pg_advisory_xact_lock(4100,%s)", (int(body.subject[1:]),))
        now = clock(db)
        actor, subject, allowed = authorize(db, session, body, check, now)
        if isinstance(body, Queue):
            data = queue(db, body, actor, now)
        elif isinstance(body, View):
            data = view(db, body, subject, allowed, now)
        else:
            data = change(db, body, session, actor, subject, allowed, now, preview)
        final = clock(db)
        require(final.date() == now.date())
        authorize(db, session, body, check, final)
        if isinstance(body, Queue):
            # A scheduled cutoff can pass while assembling the page.
            if not actor["is_hr"]:
                for item in data["items"]:
                    require(role(actor, person(db, item["subject"]), final), "Record unavailable.", 404)
        if isinstance(body, Change) and not preview and not data.pop("replayed", False):
            require(0 <= int(final.timestamp()) - int(body.review.split(".")[0]) < 300)
        check()
        return data
