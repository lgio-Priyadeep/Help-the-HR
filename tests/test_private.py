"""Exercise the server boundary in-process and through its private endpoint."""
import os
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.leave import make_lookup
from app.main import app
from mcp_server.main import create_app

YEAR = datetime.now(timezone.utc).year


class PrivateServerTests(unittest.TestCase):
    def test_empty_secret(self):
        for value in ("", "  "):
            with patch.dict(os.environ, {"MCP_SERVICE_SECRET": value}):
                for factory in (create_app, make_lookup):
                    with self.assertRaisesRegex(ValueError, "Set MCP_SERVICE_SECRET"):
                        factory()
                with patch("app.main.create_providers"):
                    with self.assertRaisesRegex(ValueError, "Set MCP_SERVICE_SECRET"):
                        with TestClient(app):
                            self.fail("App started without an MCP credential")

    @patch("mcp_server.main.connection")
    def test_authorization_before_database(self, connection):
        execute = connection.return_value.__enter__.return_value.execute
        execute.return_value.fetchone.return_value = Decimal("12.5"), datetime.now(timezone.utc)
        with patch.dict(os.environ, {"MCP_SERVICE_SECRET": "test-only"}), \
                TestClient(create_app(), base_url="http://mcp:8001") as client:
            def invoke(actor="E102", target="E102", year=YEAR, auth="Bearer test-only"):
                headers = {"Accept": "application/json, text/event-stream"}
                if auth:
                    headers["Authorization"] = auth
                return client.post("/mcp", headers=headers, json={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "get_leave_balance", "arguments": {
                        "actor": actor, "target": target, "year": year}}})

            for auth in (None, "Bearer wrong"):
                self.assertEqual(invoke(auth=auth).status_code, 401)
            for kwargs in ({"target": "E103"}, {"actor": "E 102", "target": "E 102"},
                           {"year": YEAR-1}, {"year": str(YEAR)}, {"year": True}, {"year": float(YEAR)}):
                with self.subTest(fields=list(kwargs)):
                    result = invoke(**kwargs).json()["result"]
                    self.assertFalse(result.get("isError"))
                    self.assertEqual(result["structuredContent"], {"status": "denied"})
                    self.assertNotIn("12.5", str(result))
            connection.assert_not_called()
            execute.assert_not_called()
            result = invoke().json()["result"]
            self.assertEqual(result["structuredContent"]["remaining_days"], 12.5)
            connection.assert_called_once_with()
            execute.assert_called_once()
            query, params = execute.call_args.args
            self.assertIn("WHERE employee_id=%s AND leave_year=%s", query)
            self.assertEqual(params, ("E102", YEAR))
            execute.side_effect = RuntimeError("synthetic-private-marker")
            result = invoke().json()["result"]
            self.assertEqual(result["structuredContent"], {"status": "error"})
            self.assertNotIn("synthetic-private-marker", str(result))
