"""Exercise persistent HR operations once per disposable local database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_staff import Client, create, start


def verify():
    app = json.loads(start.compose("config", "--format", "json", capture=True))["services"]["app"]
    assert app["environment"]["MODEL_PROVIDER"] == "local"
    assert app["environment"]["TICKET_PROVIDER"] == "mock"
    url = "http://127.0.0.1:" + str(app["ports"][0]["published"])
    hr_key = create("E821", "--hr")
    hr = Client(url, hr_key)
    other = Client(url, hr_key)
    manager_key=create("E822")
    manager = Client(url,manager_key)
    employee = Client(url, create("E823", "--manager", "E822"))
    new_key = create("E824")
    new = Client(url, new_key)
    today = date.fromisoformat(hr.desk()["today"])

    def edit(code="E823"):
        row = next(r for r in hr.desk()["report"] if r["employee_id"] == code)
        return dict(employee=code, year=today.year, manager=row["manager"], revision=row["revision"],
                    previous=row["allocated_days"], days=row["allocated_days"])

    def race(action, fields):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: c.desk(action, (200, 409), **fields), [hr, other]))
        assert sum(bool(row.get("saved")) for row in results) == 1, results

    assert not employee.desk()["hr"] and "report" not in employee.desk()
    assert "queue" not in manager.desk() and "audit" not in manager.desk()
    assert [r["employee_id"] for r in manager.desk()["report"]] == ["E823"]
    assert "allocated_days" not in manager.desk()["report"][0]
    change = dict(edit(), days=4)
    manager.desk("edit", (403,), **change)
    hr.desk("edit", (403,), **dict(edit("E821"), days=1))
    hr.desk("edit", (409,), **dict(edit("E822"), manager="E823"))
    hr.desk("edit", (409,), **dict(change, year=today.year-1))
    hr.desk("edit", (422,), **dict(change, days=True))
    race("edit", change)
    assert employee.desk()["remaining"] == 4
    assert employee.desk()["unread"] == 1
    notice = employee.desk()["notices"][0]["id"]
    manager.desk("read", (404,), notice=notice)
    employee.desk("read", notice=notice)
    assert employee.desk()["unread"] == 0
    print("Role scopes, reporting chain, concurrent edits and notification ownership passed")
    day = today + timedelta(days=7-today.weekday() if today.weekday() >= 5 else 0)
    if day.year == today.year:
        ident = str(uuid4())
        employee.desk("submit", manager=manager.actor, id=ident, starts=str(day), ends=str(day))
        assert manager.desk()["unread"] == 1
        assert manager.desk()["calendar"] == [dict(employee_id="E823", starts=str(day),
                                                   ends=str(day), days=1, status="pending",slots=[str(day)+"AM",str(day)+"PM"])]
        assert manager.desk()["report"][0]["pending_days"] == 1
        hr.desk("edit", (409,), **dict(edit(), days=0))
        hr.desk("edit", (409,), **dict(edit(), manager="E824"))
        manager.desk("approve", id=ident)
        hr.desk("edit", (409,), **dict(edit(), days=0))
        hr.desk("edit", **dict(edit(), manager="E824", days=7))
        manager.desk(expected=(401,))
        new.desk(expected=(401,))
        new = Client(url, new_key)
        manager = Client(url, manager_key)
        assert employee.desk()["remaining"] == 6 and employee.desk()["manager"] == "E824"
        assert not manager.desk()["requests"] and "calendar" not in manager.desk()
        assert new.desk()["calendar"][0]["status"] == "approved"
        assert new.desk()["report"][0]["approved_days"] == 1
        stale = employee.desk("submit", (409,), manager=manager.actor, id=str(uuid4()),
                              starts=str(day), ends=str(day))
        assert "manager changed" in stale["detail"]
        assert len(employee.desk()["requests"]) == 1
        print("Calendar, report totals, reallocation, manager transfer and stale submission passed")
    else:
        print("No weekdays left in the UTC year. Skipped leave decisions.")
    employee.call("/ask", {"question": "How do I connect to the company VPN?"})
    offer = employee.response["X-Ticket-Offer"]
    receipt = employee.call("/tickets", dict(action="preview", offer=offer))["receipt"]
    result = employee.call("/tickets", dict(action="confirm", offer=offer, receipt=receipt))
    ref = result["item"]
    ticket = next(t for t in hr.desk()["queue"] if t["reference"] == ref)
    assert ticket["actor"] == employee.actor and ticket["progress"] == "open"
    assert "receipt" not in ticket
    manager.desk("start", (403,), reference=ref)
    hr.desk("resolve", (409,), reference=ref)
    for action, expected in [("start", "working"), ("resolve", "resolved")]:
        race(action, dict(reference=ref))
        assert employee.desk("history")[0]["progress"] == expected
        assert expected in employee.desk()["notices"][0]["message"]
    final = Client(url, hr_key).desk()
    assert not any(t["reference"] == ref for t in final["queue"])
    assert len([r for r in final["audit"] if ref in r["message"]]) == 2
    print("Local ticket queue, notifications and audit after fresh sign-in passed")


if __name__ == "__main__":
    if sys.argv[1:] != ["--disposable"]:
        sys.exit("Use --disposable only in an isolated test project.")
    verify()
