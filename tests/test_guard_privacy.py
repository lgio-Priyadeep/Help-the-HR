"""Inspect application and MCP diagnostics in memory with synthetic data."""
import os
import unittest
from datetime import datetime
from unittest.mock import MagicMock, Mock, patch

from fastapi.testclient import TestClient
from langsmith import tracing_context

from app.graph import release
from app.main import app
from mcp_server.main import create_app
from tests.test_leave import OK, QUESTION, STAMP, YEAR


class GuardPrivacyTests(unittest.TestCase):
    def test_release_masks_metadata_and_filters_links(self):
        sensitive = "<em>E103@example.test</em> 202-555-0147 ABCDE1234F E103"
        answer = release("answered", sensitive, [
            {"label": sensitive, "version": "v1", "chunk_id": "E103@example.test",
             "link": "javascript:alert(1)"},
            {"link": "/policies//mfa-recovery/v1#reset"},
            {"label": "MFA Recovery", "link": "/policies/mfa-recovery/v1#reset"},
        ])
        self.assertEqual(answer.text, "<em>[redacted]</em> [redacted] [redacted] [employee]")
        self.assertEqual(answer.sources, [
            {"label": answer.text, "version": "v1", "chunk_id": "[redacted]"}, {},
            {"label": "MFA Recovery", "link": "/policies/mfa-recovery/v1#reset"},
        ])

    def test_app_diagnostics_and_trace_with_typed_and_transcript_inputs(self):
        typed = "Carnation typed fixture"
        transcript = "Jasmine transcript fixture"
        failure = "Hibiscus dependency failure"
        validation = "Lavender validation fixture"
        secret = "synthetic-tracing-credential"
        provider = Mock()
        provider.route.side_effect = [
            {"intent": "leave"}, {"intent": "refusal"}, TimeoutError(failure),
            {"intent": "leave"}, {"intent": "leave"},
        ]
        lookup = Mock(side_effect=[{"structuredContent": OK}, {"structuredContent": OK}, TimeoutError(failure)])
        # The ambient trace client represents an enabled exporter. The HTTP app
        # must suppress tracing before the graph sees the request's raw input.
        with (
            self.assertLogs(level="DEBUG") as logs,
            tracing_context(enabled=True, client=MagicMock()),
            patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": secret}),
            patch("langchain_core.tracers.langchain.LangChainTracer") as tracer,
            patch("app.main.create_providers", return_value=provider),
            patch("app.main.make_lookup", return_value=lookup),
            patch("app.main.voice.decode", return_value=object()),
            patch("app.main.voice.transcribe", return_value=transcript),
            TestClient(app) as client,
        ):
            client.post("/login").raise_for_status()
            first = client.post("/ask", json={"question": QUESTION}).json()
            self.assertIn("12 days", first["text"])
            self.assertEqual(first["sources"][0]["updated_at"], STAMP)
            refused = client.post("/ask", json={"question": typed}).json()
            self.assertEqual(refused["status"], "out_of_scope")
            self.assertEqual(refused["sources"], [])
            provider.route.assert_called_with(typed)
            voice = client.post("/voice", content=b"fixture").json()
            self.assertEqual(voice["status"], "unavailable")
            provider.route.assert_called_with(transcript)
            self.assertEqual(voice["sources"], [])
            self.assertEqual(client.post("/ask", json={"question": QUESTION}).json(), first)
            unavailable = client.post("/ask", json={"question": QUESTION}).json()
            self.assertEqual(unavailable["status"], "unavailable")
            self.assertIn("try again", unavailable["text"])
            self.assertEqual(unavailable["sources"], [])
            response = client.post("/ask", json={"question": {"text": validation}})
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json(), {"detail": "Invalid request."})
            lookup.assert_called_with("E102", "E102", YEAR)
            self.assertEqual(lookup.call_count, 3)
            self.assertEqual(provider.route.call_count, 5)
            tracer.assert_not_called()

        for value in (typed, transcript, failure, validation, secret, QUESTION, STAMP,
                      "12 days", "remaining_days", "E102"):
            self.assertFalse(any(value in line for line in logs.output), "Sensitive application log entry")

    def test_mcp_diagnostics_with_valid_and_malformed_requests(self):
        secret = "synthetic-mcp-credential"
        validation = "Daffodil malformed request fixture"
        failure = "Iris synthetic database failure"
        envelope = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
        arguments = {"actor": "E102", "target": "E102", "year": YEAR}
        headers = {"Accept": "application/json, text/event-stream",
                   "Authorization": "Bearer " + secret}
        with (
            patch.dict(os.environ, {"MCP_SERVICE_SECRET": secret}),
            self.assertLogs(level="DEBUG") as logs,
            patch("mcp_server.main.read_balance") as read,
            TestClient(create_app(), base_url="http://mcp:8001") as client,
        ):
            read.side_effect = [(12, datetime.fromisoformat(STAMP)), RuntimeError(failure)]
            body = {**envelope, "params": {"name": "get_leave_balance", "arguments": arguments}}
            ok = client.post("/mcp", headers=headers, json=body).json()["result"]["structuredContent"]
            self.assertEqual(ok, OK)
            error = client.post("/mcp", headers=headers, json=body).json()["result"]["structuredContent"]
            self.assertEqual(error, {"status": "error"})
            malformed = client.post("/mcp", headers=headers, json={**envelope, "method": {"data": validation}})
            self.assertIn("error", malformed.json())
            invalid_tool = {**body, "params": {**body["params"], "name": validation}}
            self.assertTrue(client.post("/mcp", headers=headers, json=invalid_tool).json()["result"]["isError"])
            self.assertEqual(read.call_count, 2)

        for value in (secret, validation, failure, STAMP, "remaining_days", "E102"):
            self.assertFalse(any(value in line for line in logs.output), "Sensitive MCP log entry")
