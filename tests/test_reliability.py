import asyncio
import os
import unittest
from unittest.mock import patch

import httpx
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
