"""Synthetic leave transactions, exclusively in the disposable harness."""

from datetime import datetime, timezone
from types import SimpleNamespace as Body
from uuid import uuid4
from app import ledger, workflow
from tests.fixture_account import provision
from mcp_server.main import read_balance


def run():
    provision("E701", None, 20)
    provision("E702", "E701", 2)
    today = datetime.now(timezone.utc).date().replace(month=1, day=1)
    day = str(today.replace(day=8 + (-today.weekday()) % 7))
    ident = uuid4()

    def change(actor, action, revision, **fields):
        body = Body(id=ident, operation=uuid4(), revision=revision, action=action, **fields)
        with workflow.connect() as db:
            args = ledger.prepare(db, actor, "E702", body, today, {})
            ledger.apply(db, actor, body, today, args)

    change(
        "E702", "submit", 0, category="annual", starts=day, ends=day, manager="E701", first="AM", last="AM"
    )
    change("E701", "approve", 1)
    assert read_balance("E702", today.year)[0] == 1.5
    change("E702", "reschedule", 2, starts=day, ends=day, manager="E701", first="AM", last="PM")
    change("E701", "decline", 3)
    assert read_balance("E702", today.year)[0] == 1.5
    change("E702", "cancel", 4, manager="E701")
    change("E701", "approve", 5)
    assert read_balance("E702", today.year)[0] == 2
    with workflow.connect() as db:
        assert not db.execute("SELECT * FROM leave_slot WHERE id=%s", (ident,)).fetchall()
        assert len(db.execute("SELECT * FROM leave_version WHERE id=%s", (ident,)).fetchall()) == 6
    from app.main import Submission, Decision, AllocationEdit
    from app import leave_worker
    from unittest.mock import patch

    provision("E703", None, 20, hr=True)

    def reviewed(actor, body):
        review = workflow.change(actor, body, lambda: None, "tab", True)
        signed = body.model_copy(update={"review": review["review"]})
        for _ in range(2):
            assert workflow.change(actor, signed, lambda: None, "tab") == {"saved": True}

    with patch("app.workflow.today_utc", return_value=today):
        reviewed(
            "E703",
            AllocationEdit(
                action="allocate",
                employee="E702",
                category="sick",
                units=1,
                reason="correction",
                operation=uuid4(),
            ),
        )
        req = Submission(
            action="submit",
            id=uuid4(),
            manager="E701",
            operation=uuid4(),
            category="sick",
            starts=day,
            ends=day,
            last="AM",
        )
        reviewed("E702", req)
        assert workflow.dashboard("E701", include_team=True)["calendar"][0]["days"] == 0.5
        reviewed("E701", Decision(action="approve", revision=1, id=req.id, operation=uuid4()))
        assert workflow.dashboard("E702")["wallets"]["sick"]["free"] == 0
        assert workflow.dashboard("E702")["remaining"] == 2
        with workflow.connect() as db:
            for _ in range(2):
                leave_worker.maintain(
                    db, "E702", today.replace(year=today.year + 1), datetime.now(timezone.utc)
                )
            assert (
                db.execute(
                    "SELECT granted FROM leave_wallet WHERE employee_id='E702' AND source='carry'"
                ).fetchone()["granted"]
                == 4
            )
    print("PASS reviews, retries, typed balances, reports and rollover")
    print("PASS half-day, amendment, decline, cancellation, MCP, slots and versions")


if __name__ == "__main__":
    import os

    if os.environ.get("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    run()
