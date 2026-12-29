"""Real role and feature toggles in a new isolated database."""

import os
from unittest.mock import patch

import psycopg

from db.migrate import connect, migrate


def main():
    if os.environ.get("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    with connect("postgres", "POSTGRES_PASSWORD") as db:
        assert db.execute("select to_regclass('employee')").fetchone() == (None,)
    original = dict(os.environ)
    installed = False
    for staff, ticket in [
        (False, False),
        (False, True),
        (True, False),
        (True, True),
        (False, False),
        (False, True),
        (True, False),
        (True, True),
    ]:
        with patch.dict(
            os.environ,
            WORKFLOW_DB_PASSWORD=original["WORKFLOW_DB_PASSWORD"] if staff else "",
            TICKET_DB_PASSWORD=original["TICKET_DB_PASSWORD"] if ticket else "",
        ):
            migrate()
            migrate()
        installed |= staff
        with connect("postgres", "POSTGRES_PASSWORD") as db:
            assert db.execute("select to_regclass('lifecycle_install') IS NOT NULL").fetchone() == (
                installed,
            )
            for role, enabled in [
                ("ticket_writer", ticket),
                ("workflow_writer", staff),
                ("lifecycle_worker", staff),
            ]:
                flags = db.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
                assert bool(flags and flags[0]) == enabled
        with connect("leave_reader", "MCP_DB_PASSWORD") as db:
            assert db.execute(
                "SELECT remaining FROM annual_lookup WHERE employee_id='E102'"
            ).fetchone() == (12,)
            assert db.execute(
                "SELECT has_any_column_privilege('leave_reader','leave_balance','SELECT')"
            ).fetchone() == (not installed,)
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        try:
            with db.transaction():
                db.execute("INSERT INTO employee VALUES('E911')")
                db.execute("INSERT INTO staff_account(employee_id,key_digest) VALUES('E911','test')")
        except psycopg.errors.ForeignKeyViolation:
            pass
        else:
            raise AssertionError("legacy create accepted")
    print("PASS eight feature configurations, login flags, MCP scope and legacy create rejection")


if __name__ == "__main__":
    main()
