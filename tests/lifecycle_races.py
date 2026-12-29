"""Independent staff sessions and PostgreSQL connections. Only on an isolated fixture project."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from threading import Barrier
from time import monotonic
from uuid import uuid4

import httpx
from fastapi import HTTPException
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app import access, leave_worker, lifecycle_worker, workflow
from app import lifecycle as life
from db.accounts import provision
from db.migrate import connect
from tests.fixture_account import provision as fixture


def db():
    conn = connect("migrator", "MIGRATION_PASSWORD")
    conn.row_factory = dict_row
    return conn


def client(key):
    c = httpx.Client(
        base_url="http://app:8000",
        timeout=15,
        trust_env=False,
        headers={
            "Host": "127.0.0.1:8000",
            "Origin": "http://127.0.0.1:8000",
            "X-Staff-Action": "1",
            "X-Ticket-Action": "1",
        },
    )
    response = c.post("/staff/login", json=dict(key=key))
    response.raise_for_status()
    c.headers["X-Staff-Tab"] = response.headers["X-Staff-Tab"]
    return c


def prepare(c, command, **fields):
    body = dict(action="lifecycle", command=command, fields=fields, operation=str(uuid4()))
    result = c.post("/staff/preview", json=body)
    assert result.status_code == 200, (command, result.status_code, result.text[:150])
    return {**body, "review": result.json()["review"]}


def commit(c, body):
    return c.post("/staff", json=body).status_code


def pair(i, a, b):
    barrier = Barrier(2)

    def execute(fn):
        barrier.wait(timeout=10)
        return fn()

    if i == 20:
        return [a(), b()]
    if i == 21:
        return [b(), a()][::-1]
    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(execute, [a, b]))


def compete(i, c1, c2, p, q):
    result = pair(i, lambda: commit(c1, p), lambda: commit(c2, q))
    assert sorted(result) == [200, 409], (p["command"], result)
    return (p, q)[result.index(200)]


def check(i):
    user = f"E{600 + i}"

    def activate():
        try:
            return provision(user, operation=uuid4(), revision=1)
        except (ValueError, HTTPException):
            return None

    with db() as conn:
        conn.execute("INSERT INTO employee VALUES(%s)", (user,))
        conn.execute(
            """INSERT INTO life_person(employee_id,status,start_day,profile) VALUES(%s,'ready',%s,%s)""",
            (
                user,
                today,
                Jsonb(
                    dict(
                        department="CONTEND",
                        designation="CONTEND",
                        manager="E271",
                        probation=1,
                        days=20,
                        equipment=False,
                    )
                ),
            ),
        )
        life.put(conn, "hire", str(uuid4()), user, "E270", template=1, approved="E270", approved_on=str(today))
    keys = pair(i, activate, activate)
    assert sum(bool(x) for x in keys) == 1
    c = client(next(x for x in keys if x))
    with db() as conn:
        assert (
            conn.execute("SELECT count(*) n FROM leave_wallet WHERE employee_id=%s", (user,)).fetchone()[
                "n"
            ]
            == 4
        )
        case = life.open_case(conn, user, "probation")
        doc = life.open_case(conn, user, "document")
        tag = "DEVICE-" + str(i)
        life.put(conn, "asset", tag, label="Laptop")
        life.update(conn, life.item(conn, "asset", tag), state="available")
        task_id = str(uuid4())
        life.task(conn, task_id, user, user, "Today", today)
    issue = dict(code=tag, due=str(today + timedelta(days=1)))
    compete(
        i, h, j, prepare(h, "issue", employee=user, **issue), prepare(j, "issue", employee="E272", **issue)
    )
    with db() as conn:
        assert (
            conn.execute(
                "SELECT count(*) n FROM life_item WHERE data->>'tag'=%s AND state='open'", (tag,)
            ).fetchone()["n"]
            == 1
        )
    assert commit(m, prepare(m, "recommend", id=case["id"], advice="confirm")) == 200
    winner = compete(
        i,
        h,
        j,
        prepare(h, "decide", id=case["id"], outcome="confirm", extension=0, reason="verified"),
        prepare(j, "decide", id=case["id"], outcome="extend", extension=1, reason="other"),
    )
    with db() as conn:
        assert life.item(conn, "probation", case["id"])["data"]["outcome"] == winner["fields"]["outcome"]

    def stage(c):
        res = c.post(
            "/staff/documents/stage",
            content=png,
            headers={"Content-Type": "image/png", "X-Requirement": doc["id"]},
        )
        assert res.status_code == 200, res.status_code
        return prepare(c, "publish", id=doc["id"], expiry="", **res.json())

    compete(i, h, j, stage(h), stage(j))

    def remind():
        with workflow.connect(worker=True) as conn:
            access.lock(conn, True)
            lifecycle_worker.reminders(conn, user, today)

    pair(i, remind, remind)

    def rollover():
        with workflow.connect(worker=True) as conn:
            access.lock(conn)
            conn.execute("SELECT pg_advisory_xact_lock(4100,%s)", (int(user[1:]),))
            leave_worker.rollover(conn, user, date(today.year + 1, 1, 1))

    pair(i, rollover, rollover)
    with db() as conn:
        assert (
            conn.execute(
                "SELECT count(*) n FROM life_blob WHERE requirement=%s AND version IS NOT NULL",
                (doc["id"],),
            ).fetchone()["n"]
            == 1
        )
        assert (
            conn.execute(
                "SELECT count(*) n FROM life_event WHERE operation=%s", (f"task/{task_id}/1/due/{user}",)
            ).fetchone()["n"]
            == 1
        )
        assert (
            conn.execute(
                "SELECT count(*) n FROM leave_event WHERE once_key=%s", (f"grant/{user}/{today.year + 1}",)
            ).fetchone()["n"]
            == 1
        )
    left, right = f"E{625 + i}", f"E{650 + i}"
    for e in (left, right):
        fixture(e, None, 20)
    cat = dict(department="CONTEND", designation="CONTEND")
    compete(
        i,
        h,
        j,
        prepare(h, "transfer", employee=left, manager=right, **cat),
        prepare(j, "transfer", employee=right, manager=left, **cat),
    )
    # Race a ticket confirmation against the cutoff. Only the prior winner can persist.
    offer = c.post("/ask", json={"question": "How do I connect to the company VPN?"}).headers[
        "X-Ticket-Offer"
    ]
    receipt = c.post("/tickets", json=dict(action="preview", offer=offer)).json()["receipt"]
    command = prepare(h, "disable", employee=user, reason="departure")

    def ticket():
        return c.post("/tickets", json=dict(action="confirm", offer=offer, receipt=receipt)).status_code

    result = pair(i, ticket, lambda: commit(h, command))
    assert result[1] == 200 and result[0] in (200, 401, 409), result
    assert ticket() == 401
    c.close()
    with db() as conn:
        assert (
            conn.execute(
                "SELECT count(*) n FROM staff_account WHERE employee_id=ANY(%s) AND manager IS NOT NULL",
                ([left, right],),
            ).fetchone()["n"]
            == 1
        )
        tickets = conn.execute(
            """SELECT t.state,t.changed<=p.cutoff timely FROM ticket_intent t JOIN life_person p
            ON p.employee_id=t.actor WHERE actor=%s""",
            (user,),
        ).fetchall()
        assert len(tickets) == 1 and (
            tickets[0]["state"] == "expired" or (tickets[0]["state"] == "success" and tickets[0]["timely"])
        ), tickets
    # A concurrent task completion must not survive a prior exit.
    key = fixture(f"E{675 + i}", None, 20)
    with closing(client(key)) as other:
        target = f"E{675 + i}"
        tid = str(uuid4())
        with db() as conn:
            life.task(conn, tid, target, target, "Confirm", today)
        task_body = prepare(other, "complete", id=tid)
        leave_body = prepare(j, "disable", employee=target, reason="departure")
        rc = pair(i, lambda: commit(other, task_body), lambda: commit(j, leave_body))
        # A changed blocker list must invalidate a pending disable preview.
        if rc[1] == 409:
            assert (
                rc[0] == 200
                and commit(j, prepare(j, "disable", employee=target, reason="departure")) == 200
            )
        else:
            assert rc[1] == 200 and rc[0] == 401, rc
        assert commit(other, task_body) == 401


if __name__ == "__main__":
    if os.getenv("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    from io import BytesIO

    from PIL import Image

    b = BytesIO()
    Image.new("RGB", (1, 1)).save(b, format="PNG")
    png = b.getvalue()
    with db() as conn:
        today = life.day(conn)
        for kind in ("department", "designation"):
            life.put(conn, kind, "CONTEND", label="Fixture")
    h = client(fixture("E270", None, 20, True))
    j = client(fixture("E273", None, 20, True))
    m = client(fixture("E271", None, 20))
    fixture("E272", None, 20)
    started = monotonic()
    for i in range(22):
        check(i)
    print(
        "PASS 20 contended and both ordered executions for nine pairs", round(monotonic() - started, 1), "s"
    )
