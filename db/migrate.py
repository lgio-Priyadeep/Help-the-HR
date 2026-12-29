import os
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).parent


def connect(role, password_var):
    return psycopg.connect(host="db", dbname="helpdesk", user=role,
                           password=os.environ[password_var], connect_timeout=5)


def migrate():
    ticket = os.getenv("TICKET_DB_PASSWORD")
    if ticket and ticket in [os.environ[k] for k in (
            "POSTGRES_PASSWORD", "MIGRATION_PASSWORD", "APP_DB_PASSWORD", "MCP_DB_PASSWORD")]:
        raise ValueError("Ticket credentials must be distinct")
    with connect("postgres", "POSTGRES_PASSWORD") as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        roles = [("migrator", "MIGRATION_PASSWORD"),
                          ("policy_reader", "APP_DB_PASSWORD"),
                          ("leave_reader", "MCP_DB_PASSWORD")]
        if os.getenv("WORKFLOW_DB_PASSWORD"):
            if os.environ["WORKFLOW_DB_PASSWORD"] in [ticket, *(os.environ[k] for _, k in roles),
                                                    os.environ["POSTGRES_PASSWORD"]]:
                raise ValueError("Workflow credentials must be distinct")
            roles.append(("workflow_writer", "WORKFLOW_DB_PASSWORD"))
            worker = os.getenv("WORKER_DB_PASSWORD")
            if not worker or worker in [ticket, *(os.environ[k] for _, k in roles), os.environ["POSTGRES_PASSWORD"]]:
                raise ValueError("Set a distinct worker password with --enable-workflow")
            roles.append(("lifecycle_worker","WORKER_DB_PASSWORD"))
        if ticket:
            roles.append(("ticket_writer", "TICKET_DB_PASSWORD"))
        for unused in {"workflow_writer","lifecycle_worker","ticket_writer"} - {r for r,_ in roles}:
            if conn.execute("SELECT FROM pg_roles WHERE rolname=%s",(unused,)).fetchone() is not None:
                conn.execute(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(unused)))
        for role, key in roles:
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            command = "ALTER" if exists else "CREATE"
            conn.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                sql.SQL(command), sql.Identifier(role), sql.Literal(os.environ[key])))
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        conn.execute("GRANT CREATE ON SCHEMA public TO migrator")

    with connect("migrator", "MIGRATION_PASSWORD") as conn:
        conn.execute("SELECT pg_advisory_xact_lock(4102,0)")
        conn.execute("SELECT pg_advisory_xact_lock(4101,0)")
        conn.execute((ROOT / "001_foundation.sql").read_text())
        conn.execute((ROOT / "002_policy.sql").read_text())
        if ticket:
            conn.execute((ROOT / "003_ticket.sql").read_text())
        conn.execute((ROOT / "seed.sql").read_text())
        if os.getenv("WORKFLOW_DB_PASSWORD"):
            conn.execute((ROOT / "004_workflow.sql").read_text())
            conn.execute((ROOT / "005_management.sql").read_text())
            if ticket:
                conn.execute((ROOT / "006_staff_queue.sql").read_text())
            conn.execute((ROOT / "007_leave.sql").read_text())
        elif not conn.execute("SELECT to_regclass('leave_install')").fetchone()[0]:
            conn.execute("""CREATE OR REPLACE VIEW annual_lookup AS SELECT employee_id,leave_year,
                allocated_days-used_days AS remaining,updated_at FROM leave_balance""")
            conn.execute("GRANT SELECT ON annual_lookup TO leave_reader")

        if os.getenv("WORKFLOW_DB_PASSWORD") or conn.execute("SELECT coalesce(to_regclass('life_person'),to_regclass('lifecycle_install'))").fetchone()[0]:
            conn.execute((ROOT / "008_lifecycle.sql").read_text())
        enabled = bool(os.getenv("WORKFLOW_DB_PASSWORD"))
        if enabled or conn.execute("""SELECT coalesce(to_regclass('attendance_install'),
                to_regclass('attendance_event'),to_regclass('attendance_event_id_seq'),
                to_regclass('attendance_latest'),to_regprocedure('attendance_ready()')::oid)""").fetchone()[0]:
            conn.execute("SELECT set_config('helpdesk.attendance',%s,true)", ("on" if enabled else "off",))
            conn.execute((ROOT / "009_attendance.sql").read_text())


if __name__ == "__main__":
    migrate()
