from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from _tools.import_policy import ingest
from app.conversation import related
from app.handbook import Handbook
from app.main import app


class Documents(unittest.TestCase):
    def test_append_and_retain_previous_versions(self):
        source = "# Commute benefit\n\nHR\n\nbus pass|train pass\n\nAsk HR about a monthly travel pass."
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ingest(root, "handbook-commute", "v1", source)
            ingest(root, "handbook-commute", "v10", source.replace("monthly", "weekly"))
            book = Handbook(root)
            self.assertEqual(len(book.versions), 2)
            self.assertIn("weekly", book.find("bus pass").body)
            self.assertIn("monthly", book.versions[0].body)
            for slug, version, text in [
                ("handbook-commute", "v10", source),
                ("handbook-commute", "v2", source),
                ("handbook-other", "v1", source),
                ("handbook-other", "v1", "incomplete"),
            ]:
                with self.assertRaises(ValueError):
                    ingest(root, slug, version, text)
            self.assertEqual(len(Handbook(root).versions), 2)

    def test_optional_ollama_requires_the_exact_section(self):
        book = Handbook()
        doc = book.find("travel booking")
        model = Mock(provider="ollama")
        model.select.return_value = {"chunk_id": doc.key, "quote": doc.body}
        text = "could you explain business travel booking to me"
        self.assertEqual(related(text, book, model)["answer"].text, doc.body)
        model.select.return_value["quote"] = "Different content"
        self.assertEqual(related(text, book, model)["answer"].status, "insufficient_evidence")


class Practice(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, MODEL_PROVIDER="local", EMBEDDING_PROVIDER="",
                                     MCP_SERVICE_SECRET="test", TICKET_PROVIDER="mock"))
        self.client = self.enterContext(TestClient(app, base_url="http://localhost",
            headers={"Origin": "http://localhost", "X-Staff-Action": "1"}))
        for target in ("app.workflow.connect", "app.tickets.connect", "httpx.post"):
            self.enterContext(patch(target, side_effect=AssertionError("unexpected service call")))
        self.login("employee")

    def login(self, role):
        reply = self.client.post("/practice/login", json=dict(role=role)).raise_for_status()
        self.client.headers["X-Staff-Tab"] = reply.headers["X-Staff-Tab"]
        self.view = reply.json()["view"]

    def act(self, action, status=200, **fields):
        body = dict(action=action, revision=self.view["revision"], role=self.view["role"])
        result = self.client.post("/practice", json={**body, **fields})
        self.assertEqual(result.status_code, status, result.text)
        if status == 200:
            self.view = result.json()

    def ask(self, text):
        return self.client.post("/ask", json={"question": text}).raise_for_status().json()

    def test_all_reviewed_phrases_and_citations(self):
        for phrase, doc in Handbook().phrases.items():
            with self.subTest(phrase=phrase):
                result = self.ask(phrase + "?")
                self.assertEqual(result["text"], doc.body)
                self.assertEqual(result["sources"][0]["link"], doc.entry()["link"])

    def test_walkthrough_with_date_revision_and_replay(self):
        with patch("app.tour.today", return_value=date(2026, 12, 28)):
            self.assertIn("2027-01-01", self.ask("Can I take next Friday off?")["text"])
            answer = self.ask("Make it Thursday and Friday instead.")
            self.assertIn("2 working days", answer["text"])
            self.assertIn("10 available", self.ask("How many days would I have left?")["text"])
            self.act("view")
            self.assertFalse(self.view["submitted"])
            fields = dict(starts="2026-12-31", ends="2027-01-01")
            self.act("submit", **fields)
            self.act("submit", 409, revision=0, **fields)
            self.act("submit", 409, **fields)
            self.assertEqual(self.view["reserved"], 2)
            self.act("switch", role="manager")
            pending = self.view["requests"][-1]
            self.act("approve", id=pending["id"])
            self.act("approve", 409, id=pending["id"])
            self.act("switch", role="employee")
            self.assertEqual(self.view["remaining"], 10)
            self.assertIn("10 days", self.ask("My leave balance")["text"])

    def test_date_errors_and_no_commit_from_chat(self):
        with patch("app.tour.today", return_value=date(2026, 12, 28)):
            self.assertIn("2026-12-29", self.ask("Request leave on 2026-12-29")["text"])
            for text in ("Request leave on 2026-12-27", "Request leave on 2026-12-32",
                         "Can I take Saturday off?", "Request leave from 2026-12-29 through 2027-02-12"):
                self.assertEqual(self.ask(text)["status"], "clarify", text)
            self.act("view")
            self.assertEqual(self.view["requests"], [])
            self.act("submit", 422, starts="2026-12-33", ends="2026-12-33")

    def test_public_topics_and_context_lifetime(self):
        two = self.ask("When is payday and how do I download my payslip?")
        self.assertEqual(len(two["sources"]), 2)
        mixed = self.ask("When is payday and how do I connect to the company VPN?")
        self.assertEqual(len(mixed["sources"]), 2)
        partial = self.ask("When is payday and do we have a bonus?")
        self.assertEqual(partial["status"], "insufficient_evidence")
        self.assertEqual(len(partial["sources"]), 1)
        self.ask("How can I submit an expense claim?")
        self.assertIn("30 days", self.ask("What is the deadline?")["text"])
        self.assertEqual(self.ask("Who approves it?")["text"], "Your manager reviews each claim.")
        self.act("switch", role="hr")
        self.assertNotEqual(self.ask("Who approves it?")["status"], "answered")
        self.ask("How much is the learning budget?")
        self.ask("Start over")
        self.assertNotIn("500", self.ask("How much?")["text"])

    def test_direct_roles_and_fresh_session(self):
        self.login("manager")
        self.assertTrue(self.view["waiting"])
        self.act("decline", id=self.view["requests"][-1]["id"])
        self.login("hr")
        self.assertEqual(self.view["issues"][-1]["state"], "open")
        self.act("start", id="CASE-101")
        self.act("resolve", id="CASE-101")
        self.login("employee")
        self.assertFalse(self.view["opened"])
        self.assertEqual(self.view["remaining"], 12)
