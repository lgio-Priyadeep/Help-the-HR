"""Private, stateless MCP service for current-year annual leave."""
import asyncio
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Any

import psycopg
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import Response


def connection():
    return psycopg.connect(host="db", dbname="helpdesk", user="leave_reader",
                           password=os.environ["MCP_DB_PASSWORD"], connect_timeout=3,
                           options="-c statement_timeout=2500 -c default_transaction_read_only=on")


def read_balance(actor, year):
    with connection() as conn:
        return conn.execute("""SELECT allocated_days-used_days, updated_at
                               FROM leave_balance WHERE employee_id=%s AND leave_year=%s""",
                            (actor, year)).fetchone()


def get_leave_balance(actor: str, target: str, year: Any) -> dict[str, Any]:
    """Return a current-year annual leave balance for the authenticated employee."""
    if (not re.fullmatch(r"E[0-9]{3}", actor) or actor != target
            or type(year) is not int or year != datetime.now(timezone.utc).year):
        return {"status": "denied"}
    try:
        row = read_balance(actor, year)
        if row is None:
            return {"status": "missing"}
        days, updated = row
        return {"status": "ok", "remaining_days": float(days), "year": year,
                "updated_at": updated.isoformat()}
    except Exception:
        return {"status": "error"}


def create_app():
    secret = os.environ.get("MCP_SERVICE_SECRET", "").strip()
    if not secret:
        raise ValueError("Set MCP_SERVICE_SECRET")
    expected = ("Bearer " + secret).encode()
    # The protocol library can log raw validation data and caller-supplied tool names.
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    server = FastMCP("Employee leave", stateless_http=True, json_response=True,
                     log_level="ERROR", transport_security=TransportSecuritySettings(
                         enable_dns_rebinding_protection=True,
                         allowed_hosts=["mcp:8001", "127.0.0.1:8001"]))
    server.tool()(get_leave_balance)
    transport = server.streamable_http_app()

    def database_ready():
        with connection() as conn:
            return conn.execute(
                "SELECT 1 FROM leave_balance WHERE employee_id=%s AND leave_year=%s",
                ("E102", datetime.now(timezone.utc).year)).fetchone() is not None

    async def authenticated(scope, receive, send):
        if scope["type"] == "http":
            headers = [v for k, v in scope["headers"] if k == b"authorization"]
            if len(headers) != 1 or not secrets.compare_digest(headers[0], expected):
                return await Response(status_code=401)(scope, receive, send)
            if scope["path"] == "/health":
                try:
                    available = await asyncio.to_thread(database_ready)
                except psycopg.Error:
                    available = False
                return await Response(status_code=204 if available else 503)(scope, receive, send)
        await transport(scope, receive, send)

    return authenticated
