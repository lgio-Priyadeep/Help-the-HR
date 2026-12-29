"""Staff self-service. Only explicit actions can change the leave ledger."""

from datetime import timedelta
from hashlib import sha256
import os
import time
import hmac
import json

from fastapi import HTTPException
import psycopg
from psycopg.rows import dict_row

from app import access, management, tickets, ledger


def connect(*,worker=False):
    key="WORKER_DB_PASSWORD" if worker else "WORKFLOW_DB_PASSWORD"
    if not os.getenv(key):
        raise HTTPException(503, "Staff accounts are disabled. Ask the operator to enable workflows.")
    db = psycopg.connect(
        host="db",
        dbname="helpdesk",
        user="lifecycle_worker" if worker else "workflow_writer",
        password=os.environ[key],
        connect_timeout=3,
        options="-c statement_timeout=4000 -c lock_timeout=2500",
        row_factory=dict_row,
    )
    try:
        if not db.execute("SELECT attendance_ready() AS ready").fetchone()["ready"]:
            raise psycopg.OperationalError("Attendance upgrade incomplete")
        db.commit()
        return db
    except Exception:
        db.close()
        raise


def authenticate(key):
    with connect() as db:
        account = db.execute(
            "SELECT * FROM life_login(%s)", (sha256(key.encode()).hexdigest(),)
        ).fetchone()
        if not account:
            raise HTTPException(401, "Check your sign-in key.")
        return account["employee_id"],account["epoch"]


def workdays(start, end, today):
    if start < today or end < start or end.year != today.year:
        raise HTTPException(422, "Choose dates from today through December 31 of this year (UTC).")
    days = sum((start + timedelta(days=i)).weekday() < 5 for i in range((end - start).days + 1))
    if not days:
        raise HTTPException(422, "Include at least one weekday.")
    return days


def current_day():
    with connect() as db:
        return today_utc(db)


def today_utc(db):
    return db.execute("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date AS today").fetchone()["today"]


_SECRET = os.urandom(32)


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def change(actor, body, check, tab, preview=False,epoch=None):
    with connect() as db:
        admin = body.action in ("edit", "calendar", "route", "delegate", "policy", "allocate")
        access.lock(db,admin)
        def authorized():
            check()
            if epoch is not None:
                access.verify(db,actor,epoch)
        authorized()
        if body.action in ("read", "start", "resolve"):
            ledger.require(not preview, "No preview available.", 422)
            management.manage(db, actor, body, today_utc(db))
            authorized()
            return {"saved": True}
        ledger.require(preview or body.review, "Review the action before confirming.", 422)
        admin = body.action in ("edit", "calendar", "route", "delegate", "policy", "allocate")
        if admin:
            db.execute("SELECT pg_advisory_xact_lock(4101,0)")
            ledger.require(
                db.execute("SELECT 1 FROM staff_account WHERE employee_id=%s AND is_hr", (actor,)).fetchone(),
                "HR access required.",
                403,
            )
            employee = getattr(body, "employee", None) or actor
        else:
            db.execute("SELECT pg_advisory_xact_lock_shared(4101,0)")
            employee = actor
            if body.action != "submit":
                found = db.execute("SELECT employee_id FROM leave_case WHERE id=%s", (body.id,)).fetchone()
                ledger.require(found, "Request unavailable.", 404)
                employee = found["employee_id"]
        db.execute("SELECT pg_advisory_xact_lock(4100,%s)", (int(employee[1:]),))
        authorized()
        today = today_utc(db)
        payload = body.model_dump(mode="json", exclude={"review"})
        fingerprint = digest(payload)
        prior = db.execute(
            "SELECT fingerprint FROM leave_receipt WHERE actor=%s AND operation=%s", (actor, body.operation)
        ).fetchone()
        if prior:
            ledger.require(not preview)
            ledger.require(prior["fingerprint"] == fingerprint)
            return {"saved": True}
        ledger.require(ledger.ready(db, employee, today), "Annual setup pending. Contact your operator.", 503)
        config = ledger.rules(db, today)
        if admin:
            from app import leave_admin

            for target in (getattr(body,"employee",None),getattr(body,"second",None),getattr(body,"delegate",None),getattr(body,"manager",None)):
                if target: ledger.require(access.eligible(db,target),"Choose current staff.")
            summary, context = leave_admin.prepare(db, actor, body, today, config)
        else:
            prepared = ledger.prepare(db, actor, employee, body, today, config)
            old, new, balances, eligible, recipients = prepared
            if body.action in ("submit","approve","reschedule","cancel"):
                access.routing(db,employee,old["proposal"] if body.action=="approve" else new["proposal"], existing=body.action=="approve")
            doc = new["proposal"] or old["proposal"]
            summary = dict(
                employee=employee,
                category=new["category"],
                action=body.action,
                result=new["state"],
                proposal=doc,
                original=old["approved"],
                reviewers=recipients,
            )
            context = prepared
        now = int(time.time())
        stamp = now if preview else int(body.review.split(".")[0]) if body.review else 0
        message = digest([actor, tab, today, stamp, payload, context, config])
        token = f"{stamp}." + hmac.digest(_SECRET, message.encode(), "sha256").hex()
        if preview:
            return dict(review=token, summary=summary)
        ledger.require(
            0 <= now - stamp < 300 and hmac.compare_digest(token, body.review or ""),
            "Review expired or details changed. Refresh before confirming.",
        )
        ledger.expire(db, employee, today)
        if admin:
            leave_admin.apply(db, actor, body, today, summary)
        else:
            ledger.apply(db, actor, body, today, prepared)
        db.execute("INSERT INTO leave_receipt VALUES(%s,%s,%s)", (actor, body.operation, fingerprint))
        authorized()
        ledger.require(today_utc(db) == today, "The date changed. Refresh before continuing.")
        return {"saved": True}


def dashboard(actor, *, include_team=False):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        today = today_utc(db)
        account = db.execute(
            "SELECT manager,is_hr FROM staff_account WHERE employee_id=%s", (actor,)
        ).fetchone()
        config = ledger.rules(db, today)
        rows = db.execute(
            """SELECT *,employee_id IN
            (SELECT employee_id FROM staff_account WHERE manager=%s) AS direct
            FROM lifecycle_leave WHERE employee_id=%s OR
            (state!='pending' AND display->'route'->>0=%s AND employee_id IN
                (SELECT employee_id FROM staff_account WHERE manager=%s)) OR
            (deadline>%s AND (proposal->'route'->>step=%s OR proposal->'route'->>step=ANY(%s::text[])))
            ORDER BY created DESC""",
            (actor, actor, actor, actor, today, actor, list(config.get("delegate", {}))),
        ).fetchall()
        requests = []
        for raw in rows:
            r = ledger.effective(raw, today)
            if r["employee_id"] in config.get("_inactive",{}):continue
            if (
                actor != r["employee_id"]
                and actor not in ledger.reviewers(r, config, today)
                and not (r["direct"] and r["state"] != "pending" and r["display"]["route"][0] == actor)
            ):
                continue
            doc = r["proposal"] or r["approved"] or r["display"]
            if not doc or not doc["starts"].startswith(str(today.year)):
                continue
            requests.append(
                dict(
                    id=r["id"],
                    revision=r["revision"],
                    employee_id=r["employee_id"],
                    state=r["state"],
                    starts=doc["starts"],
                    ends=doc["ends"],
                    days=len(doc["slots"]) / 2,
                    slots=doc["slots"],
                    category=r["category"],
                    kind=doc["kind"],
                    step=r["step"],
                    manager=doc["route"][r["step"]] if r["proposal"] else doc["route"][0],
                    created=r["created"],
                    decided=r["decided"],
                    original=r["approved"],
                )
            )
        pending_setup = not ledger.ready(db, actor, today)
        wallets = ledger.accounts(db, actor, today, ledger.cases(db, actor, today))
        annual, carry = wallets["annual"], wallets["carry"]
        held = (annual["held"] + carry["held"]) / 2
        remaining = (
            None
            if annual.get("missing")
            else float(annual["granted"] - annual["spent"] + carry["granted"] - carry["spent"]) / 2
        )
        extra = (
            management.overview(
                db, actor, today, account["is_hr"], config.get("calendar", {}).get("*", {}).get("version", 0)
            )
            if include_team
            else {}
        )
        if account["is_hr"] and include_team:
            extra["rules"] = {k:v for k,v in config.items() if not k.startswith("_")}
        stamp = db.execute("SELECT clock_timestamp() stamp").fetchone()["stamp"].isoformat()
        return dict(
            **extra,
            today=today,
            as_of=stamp,
            pending_setup=pending_setup,
            requests=requests,
            reserved=held,
            remaining=remaining,
            manager=account["manager"],
            wallets=wallets,
            calendar_rule=config.get("calendar", {}).get("*", {}),
        )


def history(actor):
    if not os.getenv("TICKET_DB_PASSWORD"):
        return []
    with tickets.connect() as db:
        rows = db.execute(
            """SELECT t.*, m.progress, m.updated, expires<=clock_timestamp() AS overdue
            FROM ticket_intent t LEFT JOIN mock_ticket m USING(operation)
            WHERE actor=%s ORDER BY coalesce(m.updated,t.changed) DESC LIMIT 50""",
            (actor,),
        ).fetchall()
        board = tickets.configured()
        for row in rows:
            if row["state"] == "pending" and row["overdue"]:
                row["state"] = "expired"
        return [
            dict(
                tickets.result(row, board),
                title=tickets.TEMPLATES.get(row["topic"], "Support"),
                changed=row["updated"] or row["changed"],
            )
            for row in rows
        ]


def records(actor, body):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if body.action == "inbox":
            return dict(
                items=db.execute(
                    """SELECT id::text id,created,message,seen FROM staff_notice
                WHERE recipient=%s ORDER BY seen,created DESC,staff_notice.id DESC LIMIT 50 OFFSET %s""",
                    (actor, body.offset),
                ).fetchall()
            )
        hr = db.execute("SELECT is_hr FROM staff_account WHERE employee_id=%s", (actor,)).fetchone()["is_hr"]
        reviewer = False
        if body.case_id and not hr:
            case = db.execute("SELECT * FROM leave_case WHERE id=%s", (body.case_id,)).fetchone()
            today = today_utc(db)
            reviewer = bool(case and actor in ledger.reviewers(case, ledger.rules(db, today), today))
            ledger.require(reviewer or (case and case["employee_id"] == actor), "Request unavailable.", 404)
        if body.subject and body.subject != actor and not hr:
            raise HTTPException(403, "HR access required.")
        filters = []
        values = []
        for field, value in [
            ("subject", body.subject if hr or reviewer else actor),
            ("kind", body.kind),
            ("case_id", body.case_id),
        ]:
            if value:
                filters.append(field + "=%s")
                values.append(value)
        if body.day:
            filters.append("(created AT TIME ZONE 'UTC')::date=%s")
            values.append(body.day)
        clause = " AND ".join(filters) or "true"
        rows = db.execute(
            f"""SELECT id,actor,subject,kind,created,case_id,details FROM leave_event
            WHERE {clause} ORDER BY id DESC LIMIT 50 OFFSET %s""",
            (*values, body.offset),
        ).fetchall()
        if not hr:
            rows = [
                dict(
                    r,
                    details={
                        k: v
                        for k, v in r["details"].items()
                        if k in ("category", "state", "revision", "step", "year", "units", "days")
                    },
                )
                for r in rows
            ]
        return dict(items=rows)
