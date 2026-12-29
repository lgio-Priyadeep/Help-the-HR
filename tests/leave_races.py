"""Clock-controlled independent database sessions in a disposable stack only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
import os
from fastapi import HTTPException
from app import workflow, leave_worker
from app.main import Submission, Decision, StaffEdit, DelegateEdit, RouteEdit, CalendarEdit
from tests.fixture_account import provision


def preview(actor, body):
    token = workflow.change(actor, body, lambda: None, actor, True)["review"]
    return actor, body.model_copy(update=dict(review=token))


def commit(item):
    actor, body = item
    return workflow.change(actor, body, lambda: None, actor)


def race(a, b, index):
    barrier = Barrier(2)

    def execute(item):
        if index < 12:
            barrier.wait(timeout=10)
        try:
            return commit(item)["saved"]
        except HTTPException as error:
            assert error.status_code in (404, 409), error
            return False

    if index < 12:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(execute, (a, b)))
    else:
        results = list(map(execute, (a, b) if index == 12 else (b, a)))
        assert results == [True, False], results
        if index == 13:
            results.reverse()
    assert sum(results) == 1, results
    return results[0]


def run():
    hr, first, second, delegate, owner = "E711", "E712", "E713", "E714", "E715"
    for code in (hr, first, second, delegate, owner):
        provision(code, first if code == owner else None, 20, hr=code in (hr, second))
    today = datetime.now(timezone.utc).date().replace(month=1, day=1)
    when = str(today + timedelta(days=7 + (-today.weekday()) % 7))

    def request(manager):
        return Submission(
            id=uuid4(),
            action="submit",
            operation=uuid4(),
            manager=manager,
            starts=when,
            ends=when,
            category="unpaid",
        )

    def decide(ident, actor, action="approve", rev=1):
        return preview(actor, Decision(action=action, id=ident, operation=uuid4(), revision=rev))

    with patch("app.workflow.today_utc", return_value=today):
        for i in range(14):
            row = next(
                r for r in workflow.dashboard(hr, include_team=True)["report"] if r["employee_id"] == owner
            )
            manager = row["manager"]
            change = StaffEdit(
                action="edit",
                operation=uuid4(),
                employee=owner,
                revision=row["revision"],
                year=today.year,
                previous=20,
                days=20,
                manager=first if manager == second else second,
            )
            req = request(manager)
            if race(preview(owner, req), preview(hr, change), i):
                commit(decide(req.id, owner, "withdraw"))
        manager = workflow.dashboard(owner)["manager"]
        other = hr
        commit(preview(second, RouteEdit(action="route", operation=uuid4(), employee=owner, second=other)))
        commit(
            preview(
                hr,
                DelegateEdit(
                    action="delegate",
                    operation=uuid4(),
                    employee=manager,
                    delegate=delegate,
                    starts=str(today),
                    ends=when,
                ),
            )
        )
        for i in range(14):
            req = request(manager)
            commit(preview(owner, req))
            race(decide(req.id, manager), decide(req.id, delegate), i)
            assert not workflow.dashboard(delegate)["requests"]
            assert workflow.dashboard(owner)["wallets"]["unpaid"]["held"] == 2
            # Race the second reviewer against withdrawal. A decline also releases all holds.
            race(decide(req.id, other, "decline", 2), decide(req.id, owner, "withdraw", 2), i)
            assert workflow.dashboard(owner)["wallets"]["unpaid"]["held"] == 0
        req = request(manager)
        draft = preview(owner, req)
        commit(
            preview(
                hr,
                CalendarEdit(
                    action="calendar", operation=uuid4(), weekdays=[0, 1, 2, 3, 4], overrides={when: False}
                ),
            )
        )
        with patch("app.workflow.today_utc", return_value=today + timedelta(days=1)):
            try:
                commit(draft)
                raise AssertionError("accepted holiday")
            except HTTPException as error:
                assert error.status_code in (409, 422)
        commit(
            preview(
                hr, CalendarEdit(action="calendar", operation=uuid4(), weekdays=[0, 1, 2, 3, 4], overrides={})
            )
        )
        commit(preview(owner, req))
        with workflow.connect() as db:
            for _ in range(2):
                leave_worker.maintain(db, owner, today, datetime.now(timezone.utc) + timedelta(days=2))
            assert (
                db.execute(
                    "SELECT count(*) n FROM leave_event WHERE kind='pending_reminder' AND case_id=%s",
                    (req.id,),
                ).fetchone()["n"]
                == 2
            )
        commit(decide(req.id, delegate))
        commit(decide(req.id, other, rev=2))
        with workflow.connect() as db:
            for _ in range(2):
                leave_worker.maintain(
                    db, owner, today.fromisoformat(when) - timedelta(days=1), datetime.now(timezone.utc)
                )
            assert (
                db.execute(
                    "SELECT count(*) n FROM leave_event WHERE kind='upcoming' AND case_id=%s", (req.id,)
                ).fetchone()["n"]
                == 1
            )
            assert (
                db.execute("SELECT count(*) n FROM leave_slot WHERE employee_id=%s", (owner,)).fetchone()["n"]
                == 2
            )
        assert workflow.dashboard(owner)["wallets"]["unpaid"]["spent"] == 2
    print(
        "PASS 36 races, 6 ordered conflicts, reviewer isolation, two steps, calendar and reminder deduplication"
    )


if __name__ == "__main__":
    if os.environ.get("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    run()
