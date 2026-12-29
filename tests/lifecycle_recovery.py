"""Isolated clock scenarios and independent account reconciliation. No application clock override."""

import os
from datetime import date, timedelta
from unittest.mock import patch
from uuid import uuid4

from psycopg.types.json import Jsonb

from app import departure, leave_worker, ledger, lifecycle_worker, workflow
from app.main import Decision, Reschedule, Submission
from tests.fixture_account import provision
from tests.lifecycle_races import client, commit, db, fixture, prepare


def command(c, cmd, **kw):
    body = prepare(c, cmd, **kw)
    result = commit(c, body)
    assert result == 200, (cmd, result)
    return body["operation"]


def replay_leave(e, manager, hr, clock):
    def reviewed(actor, body):
        token = workflow.change(actor, body, lambda: None, actor, True)["review"]
        workflow.change(actor, body.model_copy(update={"review": token}), lambda: None, actor)

    year = clock.year
    with db() as conn:
        conn.execute("UPDATE leave_wallet SET leave_year=%s WHERE employee_id=%s", (year - 1, e))
        conn.execute("UPDATE leave_balance SET leave_year=%s WHERE employee_id=%s", (year - 1, e))
        departure.reset_rule(conn, "policy", e, dict(leave_worker.DEFAULT, year=year), date(year, 1, 1))
        for _ in range(2):
            leave_worker.rollover(conn, e, date(year, 1, 1))
    with patch.object(workflow, "today_utc", return_value=clock):
        ident = uuid4()
        fields = dict(id=ident, manager=manager, first="AM", last="AM")
        reviewed(
            e,
            Submission(
                **fields, operation=uuid4(), action="submit", starts="2030-01-14", ends="2030-01-14"
            ),
        )
        reviewed(manager, Decision(id=ident, operation=uuid4(), action="approve", revision=1))
        reviewed(
            e,
            Reschedule(
                **fields,
                operation=uuid4(),
                action="reschedule",
                revision=2,
                starts="2030-01-15",
                ends="2030-01-15",
            ),
        )
        with db() as conn:
            assert (
                conn.execute(
                    "SELECT spent FROM leave_wallet WHERE employee_id=%s AND source='carry' AND leave_year=%s",
                    (e, year),
                ).fetchone()["spent"]
                == 1
            )
            p = departure.person(conn, e)
            p["settle"] = date(2030, 1, 12)
            departure.put(conn, "exit", str(uuid4()), e)
            departure.settle_subject(conn, e, p, p["settle"], hr, str(uuid4()))
            row = conn.execute("SELECT * FROM lifecycle_leave WHERE id=%s", (ident,)).fetchone()
            assert row["state"] == "cancelled" and row["display"]["starts"] == "2030-01-14"
            assert not conn.execute("SELECT 1 FROM leave_slot WHERE id=%s", (ident,)).fetchone()
            assert (
                conn.execute("SELECT count(*) n FROM leave_version WHERE id=%s", (ident,)).fetchone()["n"]
                == 5
            )
            assert (
                conn.execute(
                    "SELECT granted-spent n FROM leave_wallet WHERE employee_id=%s AND source='carry' AND leave_year=%s",
                    (e, year),
                ).fetchone()["n"]
                == 10
            )
            assert (
                conn.execute(
                    "SELECT allocated_days-used_days n FROM leave_balance WHERE leave_year=%s AND employee_id=%s",
                    (year, e),
                ).fetchone()["n"]
                == 20
            )
            conn.rollback()


def boundary():
    # Force time passage by backdating the schedule solely on the isolated test database.
    hr = client(fixture("E250", None, 20, True))
    other = client(fixture("E251", None, 20, True))
    m = "E252"
    e = "E253"
    key = fixture(m, None, 20)
    staff = fixture(e, m, 20)
    fixture("E254", None, 20)
    with db() as conn:
        today = workflow.today_utc(conn)
        later = str(today + timedelta(days=2))
        case = uuid4()
        doc = dict(
            route=[m, "E251"],
            base=1,
            carry=0,
            slots=[later + "AM"],
            starts=later,
            ends=later,
            calendar=0,
            kind="submit",
            first="AM",
            last="AM",
        )
        conn.execute(
            """INSERT INTO leave_case(id,employee_id,category,state,step,signer,proposal,deadline)
         VALUES(%s,%s,'unpaid','pending',1,%s,%s,%s)""",
            (case, e, m, Jsonb(doc), later),
        )
        conn.execute("INSERT INTO leave_slot VALUES(%s,%s,%s)", (e, later + "AM", case))
        departure.reset_rule(conn, "route", e, dict(second="E251"), today)
        departure.reset_rule(
            conn, "delegate", m, dict(delegate="E254", starts=str(today), ends=later), today
        )
    command(hr, "schedule", employee=m, cutoff=later, reason="departure")
    session = client(key)
    with db() as conn:
        conn.execute(
            "UPDATE life_person SET cutoff=clock_timestamp()-interval '1 second',settle=%s WHERE employee_id=%s",
            (today, m),
        )
    for path, body in (
        ("/staff", {"action": "dashboard"}),
        ("/staff", {"action": "people"}),
        ("/ask", {"question": "my tasks"}),
    ):
        assert session.post(path, json=body).status_code == 401
    assert session.post("/staff/login", json={"key": key}).status_code == 401
    assert session.post("/voice", content=b"").status_code == 401
    command(hr, "catch_up", employee=m)
    command(hr, "settle", employee=m)
    command(hr, "reroute", employee=e, manager="E254", second="E251")
    command(hr, "close", employee=m)
    with db() as conn:
        row = conn.execute("SELECT * FROM leave_case WHERE id=%s", (case,)).fetchone()
        assert row["step"] == 0 and row["signer"] is None and row["proposal"]["route"] == ["E254", "E251"]
        assert row["proposal"]["slots"] == doc["slots"] and row["revision"] == 2
        assert conn.execute("SELECT 1 FROM leave_slot WHERE id=%s", (case,)).fetchone()
        assert not ledger.rules(conn, today)["delegate"][m].get("delegate")
    # New owner receives a reminder only once after a missed sweep. Verify failure rollback.
    task = command(
        hr,
        "task",
        employee=e,
        owner=e,
        due=str(today - timedelta(days=3)),
        label="Training",
        dependency="",
        optional=False,
    )
    with db() as conn:
        for _ in range(2):
            lifecycle_worker.reminders(conn, e, today)
        assert (
            conn.execute(
                "SELECT count(*) n FROM life_event WHERE operation LIKE %s", ("task/" + task + "/%/" + e,)
            ).fetchone()["n"]
            == 1
        )
    fixture("E257", None, 20)
    command(hr, "schedule", employee="E257", cutoff=later, reason="departure")
    with db() as conn:
        conn.execute(
            "UPDATE life_person SET cutoff=clock_timestamp()-interval '1 second', settle=%s WHERE employee_id='E257'",
            (today,),
        )
    for _ in range(2):
        assert lifecycle_worker.run() == 0
    with db() as conn:
        assert departure.person(conn, "E257")["status"] == "blocked"
        assert (
            conn.execute(
                "SELECT count(*) n FROM life_event WHERE subject='E257' AND action='blocked'"
            ).fetchone()["n"]
            == 1
        )
    tag = "LOST-1"
    command(hr, "register", code=tag, label="Phone", condition="good")
    custody = command(hr, "issue", employee=e, code=tag, due=later)
    command(client(staff), "dispute", id=custody, reason="missing")
    command(hr, "writeoff", id=custody, reason="missing")
    assert (
        hr.post(
            "/staff/preview",
            json=dict(
                action="lifecycle",
                operation=str(uuid4()),
                command="authorize_loss",
                fields=dict(id=custody),
            ),
        ).status_code
        == 409
    )
    command(other, "authorize_loss", id=custody)
    with db() as conn:
        assert departure.life.item(conn, "asset", tag)["state"] == "retired"
    print(
        "PASS worker-independent cutoff, paused two-step routing, delegate removal, missed reminders and independent write-off"
    )


def split():
    e = "E255"
    fixture(e, None, 20)
    with db() as conn:
        today = workflow.today_utc(conn)
        year = today.year
        first = f"{year}-02-28"
        last = f"{year}-03-01"
        slots = [first + "PM", last + "AM", last + "PM"]
        conn.execute(
            "INSERT INTO leave_wallet(employee_id,leave_year,source,granted,spent,expires) VALUES(%s,%s,'carry',4,2,%s)",
            (e, year, last),
        )
        conn.execute("UPDATE leave_balance SET used_days=3.75 WHERE employee_id=%s", (e,))
        conn.execute("UPDATE leave_wallet SET spent=3 WHERE employee_id=%s AND source='unpaid'", (e,))
        for category, carry in (("annual", 2), ("unpaid", 0)):
            ident = uuid4()
            approved = dict(
                route=["E250"],
                base=3 - carry,
                carry=carry,
                slots=slots,
                starts=first,
                ends=last,
                first="PM",
                last="PM",
                calendar=0,
                kind="submit",
            )
            row = conn.execute(
                """INSERT INTO leave_case(id,employee_id,category,state,approved)
             VALUES(%s,%s,%s,'approved',%s) RETURNING *""",
                (ident, e, category, Jsonb(approved)),
            ).fetchone()
            with conn.transaction(force_rollback=True):
                departure.trim(conn, row, date(year, 3, 1), "E250", str(uuid4()))
                assert (
                    conn.execute("SELECT slot FROM leave_slot WHERE id=%s", (ident,)).fetchone()["slot"]
                    == first + "PM"
                )
                if carry:
                    assert (
                        str(
                            conn.execute(
                                "SELECT used_days n FROM leave_balance WHERE employee_id=%s", (e,)
                            ).fetchone()["n"]
                        )
                        == "3.25"
                    )
                assert (
                    conn.execute(
                        "SELECT spent FROM leave_wallet WHERE employee_id=%s AND source=%s",
                        (e, "carry" if carry else "unpaid"),
                    ).fetchone()["spent"]
                    == 1
                )
        conn.rollback()
    print("PASS crossing carry, fractional annual base and unpaid partial adjustment")


if __name__ == "__main__":
    if os.getenv("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    boundary()
    split()
    provision("E256", "E254", 20)
    replay_leave("E256", "E254", "E250", date(2030, 1, 8))
    print("PASS year boundary, one carry debit, pending amendment, exact refund and cancelled display")
