import asyncio
import os
import unittest
from unittest.mock import patch

import httpx
import psycopg
from fastapi.testclient import TestClient

from app.catalog import Catalog
from app.main import app
from app.providers import create_providers
from tests.policy_live import MONITOR, PARAPHRASE


class LocalTests(unittest.TestCase):
    def test_offline_index_and_evidence(self):
        provider = create_providers({"MODEL_PROVIDER": "local"})
        catalog = Catalog()
        passages = {k: v[-1] for k, v in catalog.docs.items()}
        with patch("httpx.post", side_effect=AssertionError("unexpected network request")):
            for question, key in catalog.queries + [(PARAPHRASE, catalog.ids[0])]:
                self.assertEqual(provider.route(question), {"intent": "policy"})
                self.assertEqual(provider.embed(question), provider.embed(passages[key], document=True))
                self.assertEqual(provider.select(question, passages), {"chunk_id": key, "quote": passages[key]})
            for question in (MONITOR, "How much annual leave do part-time staff get?"):
                self.assertFalse(provider.select(question, passages)["chunk_id"])
            self.assertEqual(provider.route("How many leave days do I have left?")["intent"], "leave")
            self.assertEqual(provider.route("What is for dinner?")["intent"], "refusal")

    def test_contextual_policy_matches(self):
        provider = create_providers({"MODEL_PROVIDER": "local"})
        catalog = Catalog()
        passages = {key: doc[-1] for key, doc in catalog.docs.items()}
        for text, slug in (("How do I connect to VPN using MFA?", "vpn-access"),
                           ("How do I reset MFA if I’m locked out?", "mfa-recovery"),
                           ("My email is [redacted]. How can I reset my MFA?", "mfa-recovery")):
            key = next(k for k in passages if k.startswith(slug))
            self.assertEqual(provider.embed(text), provider.embed(passages[key], document=True))
            self.assertEqual(provider.select(text, passages)["chunk_id"], key)
        for text in ("Can I connect to VPN without MFA?", "How do I reset MFA and access VPN?",
                     "How do I reset my VPN password?", "How do I reset MFA if I lost my laptop?"):
            self.assertFalse(provider.select(text, passages)["chunk_id"])

    def test_local_rejects_mixed_profiles(self):
        with self.assertRaises(ValueError):
            create_providers({"MODEL_PROVIDER": "local", "EMBEDDING_PROVIDER": "ollama"})

    def test_ollama_limits(self):
        provider = create_providers({"MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": "http://ollama:11434"})
        with patch("httpx.post", side_effect=httpx.ReadTimeout("test")) as post:
            with self.assertRaises(httpx.ReadTimeout):
                provider.route("my leave")
            self.assertLessEqual(post.call_args.kwargs["timeout"].read, 30)
            self.assertLessEqual(post.call_args.kwargs["json"]["options"]["num_predict"], 24)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"MODEL_PROVIDER": "local", "MCP_SERVICE_SECRET": "fixture",
                          "MODEL_NAME": "", "EMBEDDING_PROVIDER": "", "EMBEDDING_MODEL": ""}))
        self.enterContext(patch.dict(os.environ, TICKET_DB_PASSWORD=""))
        self.enterContext(patch("app.main.policy_connection"))
        self.publication = self.enterContext(patch("app.main.publication", return_value=(1, 0.0)))
        self.get = self.enterContext(patch("app.main.httpx.get"))
        self.get.return_value.status_code = 204
        self.client = self.enterContext(TestClient(app))

    def test_publication_and_leave_recovery(self):
        self.publication.return_value = (None, None)
        self.assertEqual(self.client.get("/health").status_code, 503)
        self.assertEqual(self.client.get("/live").status_code, 200)
        self.get.assert_not_called()
        self.publication.return_value = (1, 0.0)
        for code in (401, 503):
            self.get.return_value.status_code = code
            self.assertEqual(self.client.get("/health").status_code, 503)
        self.get.return_value.status_code = 204
        self.assertEqual(self.client.get("/health").json(), {"status": "ready"})

    def test_ollama_missing_or_offline(self):
        app.state.providers = create_providers({"MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": "http://test"})
        self.get.return_value.raise_for_status.return_value.json.return_value = {"models": []}
        self.assertEqual(self.client.get("/health").status_code, 503)
        self.get.side_effect = httpx.ConnectError("private detail")
        result = self.client.get("/health")
        self.assertEqual(result.status_code, 503)
        self.assertNotIn("private detail", result.text)

    def test_question_deadline(self):
        self.client.post("/login")
        with patch("app.main.QUESTION_SECONDS", 0.02), \
             patch("app.main.run_in_threadpool", lambda *args: asyncio.sleep(10)):
            result = self.client.post("/ask", json={"question": "my leave"})
        self.assertEqual(result.status_code, 504)
        self.assertNotIn("X-Ticket-Offer", result.headers)

    def test_ticket_readiness_tracks_enabled_database(self):
        with patch("app.tickets.connect", side_effect=psycopg.OperationalError("private detail")) as connect:
            self.assertEqual(self.client.get("/health").status_code, 200)
            connect.assert_not_called()
            with patch.dict(os.environ, TICKET_DB_PASSWORD="fixture"):
                failed = self.client.get("/health")
                self.assertEqual(failed.status_code, 503)
                self.assertEqual(failed.json()["detail"], "Ticket database unavailable")

    def test_citation_outage_is_retryable(self):
        with patch("app.main.policy_connection", side_effect=psycopg.OperationalError("private detail")):
            result = self.client.get("/policies/vpn-access/v1")
        self.assertEqual(result.status_code, 503)
        self.assertIn("retry-after", result.headers)
        self.assertNotIn("private detail", result.text)

    def test_login_on_another_port_preserves_original_session(self):
        ports = ["http://localhost:8012", "http://localhost:8013"]
        for host in ports:
            self.client.post(host + "/login").raise_for_status()
        self.assertEqual(len(app.state.sessions), 2)
        for host in ports:
            result = self.client.post(host + "/ask", json={"question": "Dinner?"})
            self.assertEqual(result.status_code, 200)
        self.client.post(ports[0] + "/login")
        self.assertEqual(len(app.state.sessions), 2)

    def test_login_reports_speech_availability(self):
        for present in (True, False):
            with patch("app.voice.available", return_value=present):
                result = self.client.post("/login")
                self.assertEqual(result.headers["X-Voice-Available"], str(int(present)))
                self.assertEqual(result.headers["cache-control"], "no-store")

    def test_session_lost_while_waiting_for_typed_worker(self):
        self.client.post("/login")

        async def expire(callback, *args):
            app.state.sessions.clear()
            return callback(*args)

        with patch("app.main.run_in_threadpool", side_effect=expire), patch("app.main.run_question") as graph:
            result = self.client.post("/ask", json={"question": "my leave"})
            self.assertEqual(result.status_code, 401)
            graph.assert_not_called()
