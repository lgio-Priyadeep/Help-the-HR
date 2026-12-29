"""Transaction failures, December boundaries and deterministic worker catch-up."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
import os
from fastapi import HTTPException
from app import ledger, workflow, leave_worker
from app.main import Submission, PolicyEdit, Decision, Records
from tests.fixture_account import provision
from db.migrate import connect
from tests.leave_races import preview, commit


def run():
    manager, person = "E721", "E722"
    provision(manager, None, 20, hr=True)
    provision(person, manager, 20)
    year = datetime.now(timezone.utc).year
    today = date(year, 1, 1)
    when = str(today.replace(day=8 + (-today.weekday()) % 7))
    with patch("app.workflow.today_utc", return_value=today):
        req = Submission(
            action="submit",
            category="annual",
            operation=uuid4(),
            manager=manager,
            id=uuid4(),
            starts=when,
            ends=when,
        )
        token = preview(person, req)
        with patch("app.ledger.event", side_effect=RuntimeError("simulated failure")):
            try:
                commit(token)
                raise AssertionError("no fault")
            except RuntimeError:
                pass
        with workflow.connect() as db:
            for table in ("leave_case", "leave_slot", "leave_version"):
                assert not db.execute(f"SELECT id FROM {table} WHERE id=%s", (req.id,)).fetchone()
            assert not db.execute(
                "SELECT operation FROM leave_receipt WHERE operation=%s", (req.operation,)
            ).fetchone()
        commit(token)
        commit(token)
        for invalid in (token[1].model_copy(update={"category": "unpaid"}),):
            try:
                commit((person, invalid))
                raise AssertionError("reused operation")
            except HTTPException as exc:
                assert exc.status_code == 409
        commit(preview(manager, Decision(action="approve", id=req.id, revision=1, operation=uuid4())))
        for account, cap in ((manager, 0), (person, 10)):
            if account == manager:
                account = None
            commit(
                preview(
                    manager,
                    PolicyEdit(
                        action="policy",
                        employee=account,
                        operation=uuid4(),
                        year=year + 1,
                        annual=40,
                        casual=4,
                        sick=2,
                        earned=3,
                        cap=cap,
                        expiry="03-31",
                    ),
                )
            )
        with workflow.connect() as db:
            for i in range(55):
                ledger.event(db, None, person, "example", {"year": year})
        rows = workflow.records(person, Records(action="events", kind="example"))["items"]
        page = workflow.records(person, Records(action="events", kind="example", offset=50))["items"]
        assert len(rows) == 50 and len(page) == 5 and rows[-1]["id"] > page[0]["id"]
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        db.execute(
            "UPDATE leave_balance SET allocated_days=2.25 WHERE employee_id=%s AND leave_year=%s",
            (person, year),
        )
        db.execute(
            "INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days) VALUES(%s,%s,7,0)",
            (person, year + 1),
        )
    barrier = Barrier(2)

    def worker(_):
        barrier.wait(timeout=10)
        with workflow.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock_shared(4101,0)")
            db.execute("SELECT pg_advisory_xact_lock(4100,722)")
            leave_worker.rollover(db, person, date(year + 2, 1, 1))

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(worker, range(2)))
    with workflow.connect() as db:
        leave_worker.rollover(db, manager, date(year + 1, 1, 1))
        assert ledger.accounts(db, manager, date(year + 1, 1, 1), [])["carry"]["free"] == 0
        data = ledger.accounts(db, person, date(year + 1, 3, 31), [])
        assert data["annual"]["free"] == 14 and data["carry"]["free"] == 2
        assert data["earned"]["free"] == 3 and data["sick"]["free"] == 2 and data["casual"]["free"] == 4
        assert ledger.accounts(db, person, date(year + 1, 4, 1), [])["carry"]["free"] == 0
        assert ledger.accounts(db, person, date(year + 2, 1, 1), [])["carry"]["free"] == 0
        assert (
            db.execute(
                "SELECT count(*) n FROM leave_event WHERE subject=%s AND kind='carry'", (person,)
            ).fetchone()["n"]
            == 2
        )
        assert (
            db.execute(
                "SELECT count(*) n FROM leave_event WHERE subject=%s AND kind='carry_expiry'", (person,)
            ).fetchone()["n"]
            == 1
        )
    print(
        "PASS transaction rollback, operation replay, pagination, two workers, two-year recovery, explicit allocations and expiry"
    )


if __name__ == "__main__":
    if os.environ.get("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    run()
