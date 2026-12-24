"""Run only in a new project via tests/ticket_isolated.sh."""
import os
from unittest.mock import patch

from db.migrate import connect, migrate


def read(statement, args=()):
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        return db.execute(statement, args).fetchall()


def upgrade():
    with patch.dict(os.environ, TICKET_DB_PASSWORD=""):
        migrate()
        assert read("SELECT to_regclass('ticket_intent')") == [(None,)]
    changed = read("""UPDATE leave_balance SET used_days=19.5 WHERE employee_id='E102'
                       RETURNING used_days,updated_at""")
    assert len(changed) == 1
    migrate()
    migrate()
    assert read("SELECT used_days,updated_at FROM leave_balance WHERE employee_id='E102'") == changed
    read("UPDATE leave_balance SET used_days=8 WHERE employee_id='E102' RETURNING used_days")
    print("Legacy seed, upgrade and repeated migration preserved nonstandard balance and timestamp")


def restart():
    from app.tickets import status
    receipts = read("SELECT actor,receipt,state FROM ticket_intent")
    assert any(state == "unknown" for _, _, state in receipts)
    assert read("SELECT count(*) FROM mock_ticket") == [(1,)]
    migrate()
    for actor, handle, state in receipts:
        assert status(actor, handle)["state"] == state
    print("Restart and migration retained receipts and unresolved intent")
    crash_points()


def crash_points():
    from app import tickets
    from tests.test_tickets import Stub
    stub = Stub()
    old = read("SELECT operation FROM ticket_intent WHERE state='unknown'")[0][0]
    # Keep the previous uncertain operation isolated from the simulated crashes.
    for number, (started, item, expected) in enumerate([
            (False, None, "rejected"), (True, None, "unknown"), (True, "72", "success")]):
        title = tickets.title("monitor")
        if item:
            stub.items[item] = title
        receipt = tickets.opaque()
        read("""INSERT INTO ticket_intent(actor,topic,destination,offer,operation,owner_session,
                    title,receipt,generation,state,expires,changed,dispatch_started,item)
                VALUES ('E102',%s,%s,%s,gen_random_uuid(),'fixture',%s,%s,1,'sending',
                    now()-interval '1 day',now()-interval '1 day',%s,%s) RETURNING operation""",
             (f"fixture-{number}", stub.board.destination, tickets.opaque(), title, receipt, started, item))
        list(tickets.reconcile(stub.board))
        assert tickets.status("E102", receipt)["state"] == expected
        assert not stub.calls
    assert read("SELECT state FROM ticket_intent WHERE operation=%s", (old,)) == [("unknown",)]
    read("""UPDATE ticket_intent SET expires=now()-interval '1 minute',state='pending'
             WHERE offer=(SELECT offer FROM ticket_intent WHERE state='cancelled' AND
             destination='Local mock helpdesk' LIMIT 1) RETURNING receipt""")
    expired = read("SELECT receipt FROM ticket_intent WHERE state='pending'")[0][0]
    assert tickets.status("E102", expired)["state"] == "expired"
    assert read("SELECT state FROM ticket_intent WHERE receipt=%s", (expired,)) == [("pending",)]
    print("Pre-send, reserved and known-item recovery passed. Expiry projection stayed read-only.")


if __name__ == "__main__":
    import sys
    if os.getenv("DISPOSABLE") != "yes":
        raise SystemExit("Expected isolated project")
    {"upgrade": upgrade, "restart": restart}[sys.argv[1]]()
