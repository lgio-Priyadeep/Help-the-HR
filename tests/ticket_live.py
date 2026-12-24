"""Disposable PostgreSQL + real HTTP concurrency, simulated model and board."""
import asyncio
import os
import sys
from unittest.mock import Mock, patch

import httpx
import uvicorn

from app import tickets
from app.main import app
from tests.test_tickets import Stub
from tests.policy_live import MONITOR
from tests.test_voice import audio


async def check(stub):
    url = "http://127.0.0.1:8000"
    async with httpx.AsyncClient(base_url=url, headers={"Origin": url, "X-Ticket-Action": "1"},
                                 timeout=30, trust_env=False) as c:
        await c.post("/login")

        async def post(action, **fields):
            r = await c.post("/tickets", json=dict(action=action, **fields))
            assert r.status_code == 200, (r.status_code, r.text)
            return r.json()

        async def offer(voice=False):
            r = await c.post("/voice", content=audio()) if voice else await c.post("/ask", json={"question": MONITOR})
            return r.headers["x-ticket-offer"]

        async def review(voice=False):
            handle = await offer(voice)
            row = await post("preview", offer=handle)
            if row["state"] == "prior":
                row = await post("preview", offer=handle, repeat=row["repeat"])
            assert row["state"] == "pending"
            return dict(offer=handle, receipt=row["receipt"]), row["title"]

        # Two simultaneous previews of one offer must return a single receipt.
        handle = await offer()
        a, b = await asyncio.gather(*(post("preview", offer=handle) for _ in range(2)))
        assert a == b and a["state"] == "pending"
        first = dict(offer=handle, receipt=a["receipt"])
        assert (await post("cancel", **first))["state"] == "cancelled"
        assert (await post("confirm", **first))["state"] == "cancelled"
        fields, title = await review(True)
        with patch("app.tickets.connect", side_effect=ConnectionError):
            assert (await c.post("/tickets", json={"action": "confirm", **fields})).status_code == 503
            assert await offer() and await offer(True)
        with patch("app.tickets.configured", return_value=None if stub else Stub().board):
            assert (await c.post("/tickets", json={"action": "confirm", **fields})).status_code == 409
        bad = await c.post("/tickets", json={**fields, "action": "confirm", "receipt": tickets.opaque()})
        assert bad.status_code == 409
        results = await asyncio.gather(*(c.post("/tickets", json={"action": "confirm", **fields})
                                         for _ in range(100)))
        assert all(r.status_code == 200 for r in results)
        assert any(r.status_code == 200 and r.json()["state"] == "success" for r in results)
        assert (await post("cancel", **fields))["state"] == "success"
        await c.post("/login")
        assert (await c.post("/tickets", json={"action": "confirm", **fields})).status_code == 409
        stored = await post("status", receipt=fields["receipt"])
        assert stored["state"] == "success"
        with tickets.connect() as db:
            row = db.execute("SELECT * FROM ticket_intent WHERE receipt=%s", (fields["receipt"],)).fetchone()
            assert row["state"] == "success" and row["title"] == title
            if stub:
                assert stub.calls == [str(row["operation"])] and stub.items == {stored["item"]: title}
            else:
                assert db.execute("SELECT title FROM mock_ticket WHERE reference=%s", (stored["item"],)).fetchall() == [{"title": title}]
        print("100 confirmations,", sum(r.status_code == 200 for r in results), "accepted, one verified creation")
        fields, _ = await review()
        with tickets.connect() as db:
            # Acquire the row long enough to verify normal waiting and cancellation.
            db.execute("SELECT * FROM ticket_intent WHERE receipt=%s FOR UPDATE", (fields["receipt"],))
            cancel = asyncio.create_task(post("cancel", **fields))
            await asyncio.sleep(.05)
            assert not cancel.done()
        assert (await cancel)["state"] == "cancelled"
        assert (await post("confirm", **fields))["state"] == "cancelled"
        if stub:
            stub.lose = True
            fields, _ = await review()
            assert (await post("confirm", **fields))["state"] == "unknown"
            assert (await post("confirm", **fields))["state"] == "unknown"
            assert list(tickets.reconcile(stub.board)) == ["operator review required"]
            handle = await offer()
            assert (await c.post("/tickets", json={"action": "preview", "offer": handle})).status_code == 409
            assert len(stub.calls) == 2
            print("Lost mutation response protected against replay and new offer")


async def main():
    stub = Stub()
    model = Mock()
    model.route.return_value = {"intent": "policy"}
    with patch("app.main.create_providers", return_value=model), patch("app.policy.retrieve", return_value={}), \
            patch("app.voice.transcribe", return_value=MONITOR), patch("app.tickets.configured", return_value=None) as provider:
        server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8000, access_log=False))
        if "serve" in sys.argv:
            await server.serve()
            return
        task = asyncio.create_task(server.serve())
        try:
            while not server.started:
                if task.done():
                    raise RuntimeError("server failed")
                await asyncio.sleep(.05)
            await check(None)
            provider.return_value = stub.board
            await check(stub)
        finally:
            server.should_exit = True
            await task


if __name__ == "__main__":
    assert os.environ.get("DISPOSABLE") == "yes" and os.environ.get("TICKET_PROVIDER") == "mock"
    asyncio.run(main())
