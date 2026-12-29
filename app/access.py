"""Staff authority must be read after acquiring the lifecycle lock."""

import psycopg
from fastapi import HTTPException


def lock(db, exclusive=False):
    db.execute(
        "SELECT pg_advisory_xact_lock(4101,0)"
        if exclusive
        else "SELECT pg_advisory_xact_lock_shared(4101,0)"
    )


def verify(db, actor, epoch):
    if not db.execute("SELECT 1 FROM life_access(%s,%s) ok WHERE ok", (actor, epoch)).fetchone():
        raise HTTPException(401, "Staff access changed. Sign in again.")


def check(session):
    if session.epoch is None:
        return
    from app.workflow import connect

    try:
        with connect() as db:
            lock(db)
            verify(db, session.actor, session.epoch)
    except psycopg.Error:
        raise HTTPException(503, "Cannot verify staff access.") from None


def eligible(db, employee):
    return bool(
        db.execute(
            "SELECT 1 FROM life_person WHERE employee_id=%s AND status='active'", (employee,)
        ).fetchone()
    )


def routing(db, employee, proposal, existing=False):
    from app.ledger import require

    if not proposal:
        return
    if not existing:
        require(all(eligible(db, e) for e in proposal["route"]), "HR must update the review route.")
    p = db.execute("SELECT settle,status FROM life_person WHERE employee_id=%s", (employee,)).fetchone()
    require(
        p
        and p["status"] in ("active", "scheduled")
        and (not p["settle"] or all(x[:10] < str(p["settle"]) for x in proposal["slots"])),
        "These dates are outside the employment period.",
    )
