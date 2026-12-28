"""Staff self-service. Only explicit actions can change the leave ledger."""
from datetime import date, timedelta
from hashlib import sha256
import os

from fastapi import HTTPException
import psycopg
from psycopg.rows import dict_row

from app import management, tickets


def connect():
    if not os.getenv("WORKFLOW_DB_PASSWORD"):
        raise HTTPException(503, "Staff accounts are disabled. Ask the operator to enable workflows.")
    return psycopg.connect(host="db", dbname="helpdesk", user="workflow_writer",
                            password=os.environ["WORKFLOW_DB_PASSWORD"], connect_timeout=3,
                            options="-c statement_timeout=4000 -c lock_timeout=2500", row_factory=dict_row)


def authenticate(key):
    with connect() as db:
        account = db.execute("SELECT employee_id FROM staff_account WHERE key_digest=%s",
                             (sha256(key.encode()).hexdigest(),)).fetchone()
        if not account:
            raise HTTPException(401, "Check your sign-in key.")
        return account["employee_id"]


def workdays(start, end, today):
    if start < today or end < start or end.year != today.year:
        raise HTTPException(422, "Choose dates from today through December 31 of this year (UTC).")
    days = sum((start + timedelta(days=i)).weekday() < 5 for i in range((end - start).days + 1))
    if not days:
        raise HTTPException(422, "Include at least one weekday.")
    return days


def today_utc(db):
    return db.execute("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date AS today").fetchone()["today"]


def change(actor, body, check):
    # Serialize all decisions and submissions for an employee, including concurrent tabs.
    with connect() as db:
        if body.action in ("edit", "read", "start", "resolve"):
            today = today_utc(db)
            management.manage(db, actor, body, today)
            check()
            if today != today_utc(db):
                raise HTTPException(409, "The date changed. Refresh before continuing.")
            return
        if body.action == "submit":
            employee = actor
        else:
            field = "employee_id" if body.action == "withdraw" else "manager"
            row = db.execute(f"SELECT employee_id FROM leave_request WHERE id=%s AND {field}=%s",
                             (body.id, actor)).fetchone()
            if not row:
                raise HTTPException(404, "Request unavailable.")
            employee = row["employee_id"]
        db.execute("SELECT pg_advisory_xact_lock(4100, %s)", (int(employee[1:]),))
        today = today_utc(db)
        check()
        if body.action == "submit":
            start, end = date.fromisoformat(body.starts), date.fromisoformat(body.ends)
            days = workdays(start, end, today)
            manager = db.execute("SELECT manager FROM staff_account WHERE employee_id=%s",
                                 (actor,)).fetchone()["manager"]
            if manager != body.manager:
                raise HTTPException(409, "Approving manager changed. Refresh and review before submitting.")
            if db.execute("SELECT 1 FROM leave_request WHERE id=%s", (body.id,)).fetchone():
                raise HTTPException(409, "Already submitted. Refresh your requests.")
            balance = db.execute("""SELECT allocated_days-used_days AS remaining FROM leave_balance
                WHERE employee_id=%s AND leave_year=%s FOR UPDATE""", (actor, today.year)).fetchone()
            active = db.execute("""SELECT state,days,starts,ends FROM leave_request WHERE employee_id=%s
                AND (state='approved' OR (state='pending' AND starts >= %s)) AND ends >= %s""",
                                (actor, today, today)).fetchall()
            if any(r["starts"] <= end and start <= r["ends"] for r in active):
                raise HTTPException(409, "These dates overlap an approved or pending request.")
            if not balance or days + sum(r["days"] for r in active if r["state"] == "pending") > balance["remaining"]:
                raise HTTPException(409, "Insufficient annual leave after pending requests.")
            db.execute("""INSERT INTO leave_request(id,employee_id,manager,starts,ends,days)
                VALUES (%s,%s,%s,%s,%s,%s)""", (body.id, actor, manager, start, end, days))
            management.notify(db, manager, f"{actor} requested leave · {start} to {end}.")
        else:
            request = db.execute("SELECT * FROM leave_request WHERE id=%s FOR UPDATE", (body.id,)).fetchone()
            if request["state"] != "pending" or request["starts"] < today:
                raise HTTPException(409, "Request already decided or expired. Refresh your requests.")
            state = {"approve": "approved", "decline": "declined", "withdraw": "withdrawn"}[body.action]
            if state == "approved":
                if not db.execute("""UPDATE leave_balance SET used_days=used_days+%s, updated_at=clock_timestamp()
                    WHERE employee_id=%s AND leave_year=%s AND allocated_days-used_days >= %s""",
                                  (request["days"], employee, today.year, request["days"])).rowcount:
                    raise HTTPException(409, "Insufficient remaining balance. Refresh your requests.")
            db.execute("UPDATE leave_request SET state=%s, decided=clock_timestamp() WHERE id=%s",
                       (state, body.id))
            recipient = request["manager"] if state == "withdrawn" else employee
            management.notify(db, recipient, f"{employee} · Leave {state} · {request['starts']} to {request['ends']}.")
        check()
        if today_utc(db) != today:
            raise HTTPException(409, "The date changed. Refresh before continuing.")


def dashboard(actor, *, include_team=False):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        today = today_utc(db)
        account = db.execute("""SELECT manager,is_hr,allocated_days-used_days AS remaining FROM staff_account
            LEFT JOIN leave_balance b ON b.employee_id=staff_account.employee_id AND b.leave_year=%s
            WHERE staff_account.employee_id=%s""", (today.year, actor)).fetchone()
        rows = db.execute("""SELECT id, employee_id, manager, starts, ends, days, created, decided,
            CASE WHEN state='pending' AND starts < %s THEN 'expired' ELSE state END AS state
            FROM leave_request WHERE (employee_id=%s OR (manager=%s AND employee_id IN
                (SELECT employee_id FROM staff_account WHERE manager=%s)))
            AND extract(year FROM starts)=%s ORDER BY created DESC""",
                          (today, actor, actor, actor, today.year)).fetchall()
        reserved = sum(r["days"] for r in rows if r["employee_id"] == actor and r["state"] == "pending")
        extra = management.overview(db, actor, today, account["is_hr"]) if include_team else {}
        return dict(**extra, today=today, requests=rows, reserved=reserved, manager=account and account["manager"],
                    remaining=account and account["remaining"])


def history(actor):
    if not os.getenv("TICKET_DB_PASSWORD"):
        return []
    with tickets.connect() as db:
        rows = db.execute("""SELECT t.*, m.progress, m.updated, expires<=clock_timestamp() AS overdue
            FROM ticket_intent t LEFT JOIN mock_ticket m USING(operation)
            WHERE actor=%s ORDER BY coalesce(m.updated,t.changed) DESC LIMIT 50""", (actor,)).fetchall()
        board = tickets.configured()
        for row in rows:
            if row["state"] == "pending" and row["overdue"]:
                row["state"] = "expired"
        return [dict(tickets.result(row, board), title=tickets.TEMPLATES.get(row["topic"], "Support"),
                     changed=row["updated"] or row["changed"]) for row in rows]
