"""Private leave checks. Mutations require an empty disposable Compose project."""
import os
import sys
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from app.catalog import CALIBRATION, Catalog
from app.leave import make_lookup
from app.main import app, policy_connection
from db.index import publish
from db.migrate import connect, migrate
from tests.live import POLICY, check_role
from tests.test_leave import QUESTION, YEAR


def ask(client, text, status):
    response = client.post("/ask", json={"question": text})
    response.raise_for_status()
    result = response.json()
    assert result["status"] == status, (result["status"], status)
    if status != "answered":
        assert not result["sources"] and "days" not in result["text"]
    return result


def assert_balance(result, days, timestamp):
    assert result["text"] == f"You have {days} days of annual leave remaining for {YEAR}."
    source, = result["sources"]
    assert source["label"] == "Employee leave records"
    when = datetime.fromisoformat(source["updated_at"])
    assert when.utcoffset() is not None and when == timestamp


def timestamp():
    with connect("leave_reader", "MCP_DB_PASSWORD") as conn:
        return conn.execute("SELECT updated_at FROM annual_lookup WHERE employee_id=%s AND leave_year=%s",
                            ("E102", YEAR)).fetchone()[0]


def assert_policy(result):
    assert "20 days" in result["text"]
    assert result["sources"][0]["link"] == "/policies/annual-leave/v1#entitlement"


def live():
    stamp = timestamp()
    with httpx.Client(base_url="http://app:8000", timeout=480) as client:
        assert client.post("/login").json() == {"employee_id": "E102"}
        for text in (QUESTION, "my leave"):
            assert_balance(ask(client, text, "answered"), 12, stamp)
        other = QUESTION.replace("102", "103")
        ask(client, other, "blocked")
        assert client.post("/ask", json={"question": other, "actor": "E103"}).status_code == 422
        ask(client, "My phone number is +1 202-555-0147. " + other, "blocked")
        assert_balance(ask(client, QUESTION, "answered"), 12, stamp)
    print("Live self, implicit self, foreign denial, actor rejection and source timestamps passed")


def live_outage():
    with httpx.Client(base_url="http://app:8000", timeout=480) as client:
        assert client.post("/login").json() == {"employee_id": "E102"}
        assert "try again" in ask(client, QUESTION, "unavailable")["text"]
        assert_policy(ask(client, CALIBRATION[0][0], "answered"))
    print("Live app passed case 1 with its policy citation while MCP was stopped")


def isolated(outage):
    if os.getenv("DISPOSABLE") != "yes":
        raise RuntimeError("Requires isolated project")
    model = Mock(embedding_provider="fixture", embedding_model="leave-isolation")
    model.profile_model.return_value = model.embedding_model
    model.embed.return_value = [1.] + [0.] * 767
    catalog = Catalog()
    key = catalog.ids[0]
    model.select.return_value = {"chunk_id": key, "quote": catalog.docs[key][-1]}
    model.route.return_value = {"intent": "leave"}
    lookup = Mock(wraps=make_lookup())
    with policy_connection() as conn:
        check_role(conn, "policy_reader", POLICY)
    with patch("app.main.create_providers", return_value=model), \
            patch("app.main.make_lookup", return_value=lookup), TestClient(app) as client:
        assert client.post("/login").json() == {"employee_id": "E102"}
        if outage:
            assert "try again" in ask(client, QUESTION, "unavailable")["text"]
            lookup.assert_called_once_with("E102", "E102", YEAR)
            model.route.return_value = {"intent": "policy"}
            assert_policy(ask(client, CALIBRATION[0][0], "answered"))
            lookup.assert_called_once_with("E102", "E102", YEAR)
            print("Stopped MCP did not break indexed policy answers")
            return

        with connect("migrator", "MIGRATION_PASSWORD") as conn:
            if conn.execute("SELECT 1 FROM policy_publication").fetchone():
                raise RuntimeError("Expected a fresh database")
        assert_balance(ask(client, QUESTION, "answered"), 12, timestamp())
        lookup.assert_called_once_with("E102", "E102", YEAR)
        lookup.reset_mock()
        assert_balance(ask(client, "my leave", "answered"), 12, timestamp())
        lookup.assert_called_once_with("E102", "E102", YEAR)
        lookup.reset_mock()
        other = QUESTION.replace("102", "103")
        ask(client, other, "blocked")
        assert client.post("/ask", json={"question": other, "actor": "E103"}).status_code == 422
        ask(client, "My phone number is +1 202-555-0147. " + other, "blocked")
        lookup.assert_not_called()
        assert_balance(ask(client, QUESTION, "answered"), 12, timestamp())
        lookup.assert_called_once_with("E102", "E102", YEAR)
        try:
            for used, remaining in ((20, 0), (19.5, 0.5)):
                with connect("migrator", "MIGRATION_PASSWORD") as conn:
                    conn.execute("""UPDATE leave_balance SET used_days=%s, updated_at=now()
                                    WHERE employee_id=%s AND leave_year=%s""", (used, "E102", YEAR))
                assert_balance(ask(client, QUESTION, "answered"), remaining, timestamp())
                data = lookup("E102", "E102", YEAR)["structuredContent"]
                assert set(data) == {"status", "remaining_days", "year", "updated_at"}
                assert data["status"] == "ok" and data["remaining_days"] == remaining
                assert type(data["year"]) is int and data["year"] == YEAR
                assert datetime.fromisoformat(data["updated_at"]) == timestamp()
            with connect("migrator", "MIGRATION_PASSWORD") as conn:
                conn.execute("DELETE FROM leave_balance WHERE employee_id=%s AND leave_year=%s", ("E102", YEAR))
            assert lookup("E102", "E102", YEAR)["structuredContent"] == {"status": "missing"}
            assert "HR" in ask(client, QUESTION, "unavailable")["text"]
            lookup.side_effect = TimeoutError
            assert "try again" in ask(client, QUESTION, "unavailable")["text"]
        finally:
            lookup.side_effect = None
            with connect("migrator", "MIGRATION_PASSWORD") as conn:
                conn.execute("DELETE FROM leave_balance WHERE employee_id='E102' AND leave_year=%s", (YEAR,))
            migrate()
        assert_balance(ask(client, QUESTION, "answered"), 12, timestamp())
        model.embed.assert_not_called()
        with connect("migrator", "MIGRATION_PASSWORD") as conn:
            publish(conn, catalog, model, dict(documents=0, calibration=0))
        print("Unready index, zero, fraction, missing, timeout and seed restoration passed")


if __name__ == "__main__":
    mode, = sys.argv[1:]
    if mode == "live":
        live()
    elif mode == "live-outage":
        live_outage()
    elif mode in ("fixtures", "outage"):
        isolated(mode == "outage")
    else:
        raise ValueError("Unknown check")
