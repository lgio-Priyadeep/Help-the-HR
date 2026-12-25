"""Run with the disposable migration service, never a demo database."""
import os
import unittest
from dataclasses import replace
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from app import tickets
from db.migrate import connect
from tests.test_tickets import Stub


class TicketRegression(unittest.TestCase):
    def setUp(self):
        if os.getenv("DISPOSABLE") != "yes":
            self.fail("Requires a disposable database")
        self.session = tickets.Session(tickets.opaque(), monotonic() + 900)
        self.token = tickets.opaque()
        self.provider = self.enterContext(patch("app.tickets.configured", return_value=None))

    def offer(self):
        handle = tickets.opaque()
        board = self.provider.return_value
        destination = board.destination if board else tickets.MOCK
        self.session.offers[handle] = tickets.Offer("monitor", destination, monotonic() + 600)
        return handle

    def act(self, action, offer, receipt=None, repeat=None):
        body = SimpleNamespace(action=action, offer=offer, receipt=receipt, repeat=repeat)
        return tickets.action(self.session, self.token, body, lambda: None)

    def row(self, receipt):
        with tickets.connect() as db:
            return db.execute("SELECT * FROM ticket_intent WHERE receipt=%s", (receipt,)).fetchone()

    def test_mock_reference(self):
        handle = self.offer()
        receipt = self.act("preview", handle)["receipt"]
        result = self.act("confirm", handle, receipt)
        row = self.row(receipt)
        self.assertTrue(result["item"].startswith("MOCK-"))
        self.assertNotIn(str(row["operation"]), result["item"])
        self.assertEqual(result, tickets.status(self.session.actor, receipt))
        self.assertEqual(result, self.act("confirm", handle, receipt))

    def test_title_collision(self):
        first = self.offer()
        preview = self.act("preview", first)
        self.act("cancel", first, preview["receipt"])
        replacement = self.offer()
        unique = tickets.title("monitor")
        with patch("app.tickets.title", side_effect=[preview["title"], unique]):
            retry = self.act("preview", replacement)
        self.assertEqual(retry["title"], unique)
        self.assertEqual(self.act("preview", replacement), retry)
        self.assertEqual(self.row(preview["receipt"])["state"], "cancelled")

    def test_repeated_collision_is_bounded(self):
        first = self.offer()
        preview = self.act("preview", first)
        self.act("cancel", first, preview["receipt"])
        handle = self.offer()
        with patch("app.tickets.title", return_value=preview["title"]) as create:
            with self.assertRaises(HTTPException) as error:
                self.act("preview", handle)
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(create.call_count, 3)
        self.assertEqual(self.act("preview", handle)["state"], "pending")

    def test_preview_expires_while_waiting(self):
        from concurrent.futures import ThreadPoolExecutor
        from time import sleep
        handle = self.offer()
        receipt = self.act("preview", handle)["receipt"]
        with connect("migrator", "MIGRATION_PASSWORD") as db:
            db.execute("UPDATE ticket_intent SET expires=clock_timestamp()+interval '0.5 second' WHERE receipt=%s",
                       (receipt,))
        with ThreadPoolExecutor(max_workers=1) as pool:
            with tickets.connect() as db:
                db.execute("SELECT * FROM ticket_intent WHERE receipt=%s FOR UPDATE", (receipt,))
                pending = pool.submit(self.act, "preview", handle)
                sleep(.7)
                self.assertFalse(pending.done())
            self.assertEqual(pending.result(), {"receipt": receipt, "state": "expired"})
        self.assertEqual(self.row(receipt)["state"], "expired")
        self.assertEqual(self.act("confirm", handle, receipt)["state"], "expired")
        self.assertEqual(self.act("preview", self.offer())["state"], "pending")

    def test_host_rename_keeps_unknown_block(self):
        stub = Stub()
        stub.lose = True
        self.provider.return_value = stub.board
        handle = self.offer()
        receipt = self.act("preview", handle)["receipt"]
        self.assertEqual(self.act("confirm", handle, receipt)["state"], "unknown")
        self.provider.return_value = replace(stub.board, host="renamed.monday.com")
        with self.assertRaises(HTTPException) as conflict:
            self.act("preview", self.offer())
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertEqual(len(stub.calls), 1)
        self.provider.return_value = replace(stub.board, board="6")
        self.assertEqual(self.act("preview", self.offer())["state"], "pending")

    def test_rename_preserves_repeat_choice(self):
        stub = Stub()
        self.provider.return_value = stub.board
        handle = self.offer()
        receipt = self.act("preview", handle)["receipt"]
        self.assertEqual(self.act("confirm", handle, receipt)["state"], "success")
        self.provider.return_value = replace(stub.board, host="renamed.monday.com")
        next_offer = self.offer()
        prior = self.act("preview", next_offer)
        self.assertEqual(prior["state"], "prior")
        self.assertEqual(self.act("preview", next_offer, repeat=prior["repeat"])["state"], "pending")

    def test_reconciliation_continues_after_bad_result(self):
        stub = Stub()
        stub.board = replace(stub.board, board=str(int.from_bytes(os.urandom(7), "big") + 1))
        self.provider.return_value = stub.board
        receipts = []
        with patch.object(type(stub.board), "verify", side_effect=ValueError("temporary")):
            for i in range(2):
                self.session.actor = tickets.opaque()
                handle = self.offer()
                receipt = self.act("preview", handle)["receipt"]
                self.assertEqual(self.act("confirm", handle, receipt)["state"], "unknown")
                receipts.append(receipt)
        verify = stub.board.verify
        bad = [True]

        def read(item, title):
            if bad:
                bad.pop()
                raise ValueError("bad read")
            return verify(item, title)

        with patch.object(type(stub.board), "verify", side_effect=read):
            outcomes = list(tickets.reconcile(stub.board))
        self.assertCountEqual(outcomes, ["operator review required", "verified"])
        self.assertCountEqual([self.row(r)["state"] for r in receipts], ["unknown", "success"])
        self.assertEqual(len(stub.calls), 2)


if __name__ == "__main__":
    unittest.main()
