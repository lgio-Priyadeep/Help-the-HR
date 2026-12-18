"""Run inside the started app container. Uses its real API and policy connection."""
from datetime import datetime, timezone

import httpx
import psycopg
from psycopg import sql

POLICY = {"policy_document", "policy_chunk", "embedding_profile", "policy_embedding", "policy_publication"}


def check_role(conn, role, allowed):
    conn.autocommit = True
    assert conn.execute("SELECT current_user").fetchone() == (role,)
    assert not conn.execute("""
        SELECT rolname FROM pg_roles
        WHERE (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
               OR rolname <> current_user)
          AND pg_has_role(current_user, oid, 'MEMBER')
    """).fetchall()
    assert not conn.execute("SELECT has_schema_privilege('public','CREATE')").fetchone()[0]
    tables = conn.execute("""
        SELECT c.relname, pg_get_userbyid(c.relowner),
               has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
               has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES'),
               has_any_column_privilege(c.oid, 'SELECT')
        FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND relkind = 'r'
    """).fetchall()
    assert POLICY | {"employee", "leave_balance"} <= {r[0] for r in tables}
    for table, owner, writes, column_writes, reads in tables:
        assert owner != role and not writes and not column_writes, table
        assert reads == (table in allowed), table
        try:
            conn.execute(sql.SQL("SELECT * FROM {} LIMIT 0").format(sql.Identifier(table)))
        except psycopg.errors.InsufficientPrivilege:
            assert table not in allowed, table
        else:
            assert table in allowed, table
    print(role, "verified read scope and no writes on", len(tables), "tables")


def check_seeds_and_mcp_role():
    from db.migrate import connect, migrate

    def snapshot():
        with connect("migrator", "MIGRATION_PASSWORD") as conn:
            employees = conn.execute("SELECT employee_id FROM employee ORDER BY employee_id").fetchall()
            assert employees == [("E102",), ("E103",)]
            rows = conn.execute("""
                SELECT employee_id, allocated_days, used_days, allocated_days-used_days, updated_at
                FROM leave_balance WHERE leave_year = %s ORDER BY employee_id
            """, (datetime.now(timezone.utc).year,)).fetchall()
            assert rows[0][:4] == ("E102", 20, 8, 12) and rows[0][4] is not None
            return rows

    migrate()
    first = snapshot()
    migrate()
    assert first == snapshot()
    print("Two seed runs agree including timestamps and 12 remaining days")
    with connect("leave_reader", "MCP_DB_PASSWORD") as conn:
        check_role(conn, "leave_reader", {"leave_balance"})


def check_app():
    from app.main import policy_connection

    with policy_connection() as conn:
        check_role(conn, "policy_reader", POLICY)
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=450) as client:
        assert client.get("/health").json() == {"status": "ready"}
        body = {"question": "my leave"}
        assert client.post("/ask", json=body).status_code == 401
        client.cookies.set("demo_session", "unknown")
        assert client.post("/ask", json=body).status_code == 401
        client.cookies.clear()
        login = client.post("/login", json={"employee_id": "E103"})
        assert login.json() == {"employee_id": "E102"}
        assert "HttpOnly" in login.headers["set-cookie"]
        assert client.post("/ask", json=body).json()["status"] in ("unavailable", "answered")
        assert client.post("/ask", json={**body, "actor": "E103"}).status_code == 422
        assert client.post("/ask", json={"question": "phase02-log-probe@example.test",
                                        "extra": "phase02-log-probe"}).status_code == 422
        denied = client.post("/ask", json={"question": "How much leave does E103 have left?"})
        assert denied.json()["status"] == "blocked" and denied.json()["sources"] == []
    print("Health, session enforcement, fixed identity and authorization passed")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["db"]:
        check_seeds_and_mcp_role()
    else:
        check_app()
