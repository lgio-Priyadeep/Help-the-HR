"""Run once on a disposable, local-mode stack. Creates synthetic staff records."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import start


def create(employee, *args):
    result = start.compose("run", "--rm", "-T", "--no-deps", "-e","DISPOSABLE=yes","migrate", "python", "-m", "tests.fixture_account",
                           "create", employee, *args, capture=True)
    return result.strip().split()[-1]


class Client:
    def __init__(self, url, key):
        self.url = url
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        self.headers = {"Origin": url, "X-Staff-Action": "1", "X-Ticket-Action": "1",
                        "Content-Type": "application/json"}
        self.actor = self.call("/staff/login", {"key": key})["employee_id"]
        self.headers["X-Staff-Tab"] = self.response["X-Staff-Tab"]

    def call(self, path, body, expected=(200,)):
        req = Request(self.url + path, json.dumps(body).encode(), self.headers)
        try:
            reply = self.http.open(req, timeout=20)
        except HTTPError as error:
            reply = error
        with reply:
            self.response = reply.headers
            data = json.load(reply)
            assert reply.status in expected, (path, reply.status, data.get("detail"))
            return data

    def desk(self, action="dashboard", expected=(200,), **fields):
        body=dict(action=action,**fields)
        if action not in ("dashboard","history","start","resolve","read"):
            body["operation"]=str(uuid4())
            if action in ("withdraw","approve","decline") and "revision" not in body:
                body["revision"]=1
            preview=self.call("/staff/preview",body,(*expected,200))
            if "review" not in preview:
                return preview
            body["review"]=preview["review"]
        return self.call("/staff",body,expected)


def verify():
    config = json.loads(start.compose("config", "--format", "json", capture=True))
    app = config["services"]["app"]
    assert app["environment"]["MODEL_PROVIDER"] == "local"
    assert app["environment"]["TICKET_PROVIDER"] == "mock"
    url = "http://127.0.0.1:" + str(app["ports"][0]["published"])
    manager_key = create("E801")
    staff_key = create("E802", "--manager", "E801", "--days", "2")
    manager = Client(url, manager_key)
    staff = Client(url, staff_key)
    assert staff.actor == "E802" and manager.actor == "E801"
    view = staff.desk()
    assert view["remaining"] == 2 and view["manager"] == manager.actor
    assert not manager.desk()["requests"]
    staff.desk("submit", (422,), id=str(uuid4()), manager=manager.actor, starts="2030-02-30", ends="2030-02-30")
    today = date.fromisoformat(view["today"])
    days = [str(day) for i in range(10) if (day := today + timedelta(days=i)).weekday() < 5
            and day.year == today.year]

    def request(day):
        return dict(id=str(uuid4()), manager=manager.actor, starts=day, ends=day)

    if days:
        forms = [request(days[0]), request(days[0])]
        clients = [staff, Client(url, staff_key)]
        def submit(pair):
            client, form = pair
            return client.desk("submit", (200, 409), **form)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, zip(clients, forms)))
        assert sum(bool(row.get("saved")) for row in results) == 1
        view = staff.desk()
        assert view["reserved"] == 1 and view["remaining"] == 2 and len(view["requests"]) == 1
        item = view["requests"][0]["id"]
        assert manager.desk()["requests"][0]["id"] == item
        staff.desk("withdraw", id=item)
        assert staff.desk()["reserved"] == 0
        staff.desk("submit", **request(days[0]))
        item = staff.desk()["requests"][0]["id"]
        manager.desk("decline", id=item)
        assert staff.desk()["requests"][0]["state"] == "declined"
        staff.desk("submit", **request(days[0]))
        item = staff.desk()["requests"][0]["id"]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: c.desk("approve", (200, 409), id=item),
                                    [manager, Client(url, manager_key)]))
        assert sum(bool(row.get("saved")) for row in results) == 1
        assert Client(url, staff_key).desk()["remaining"] == 1
        answer = staff.call("/ask", {"question": "What is my leave balance?"})
        assert "1 day of annual leave" in answer["text"], answer["status"]
        if len(days) >= 3:
            staff.desk("submit", (409,), id=str(uuid4()), manager=manager.actor, starts=days[1], ends=days[2])
        print("Concurrent submission, withdrawal, decline, approval and MCP balance passed")
    else:
        print("No weekdays left in this UTC year. Skipped live decisions.")
    staff.call("/ask", {"question": "How do I connect to the company VPN?"})
    offer = staff.response["X-Ticket-Offer"]
    preview = staff.call("/tickets", dict(action="preview", offer=offer))
    receipt = preview["receipt"]
    result = staff.call("/tickets", dict(action="confirm", offer=offer, receipt=receipt))
    assert result["item"].startswith("MOCK-")
    assert Client(url, staff_key).desk("history")[0]["item"] == result["item"]
    assert not manager.desk("history")
    for action, progress in (("start", "working"), ("resolve", "resolved")):
        start.compose("run", "--rm", "-T", "--no-deps", "migrate", "python", "-m", "db.queue",
                      action, result["item"], capture=True)
        assert staff.desk("history")[0]["progress"] == progress
        assert staff.call("/tickets", dict(action="status", receipt=receipt))["progress"] == progress
    staff.call("/logout", {})
    print("Staff sign-in, mock ticket creation, history and sign-out passed")


if __name__ == "__main__":
    if sys.argv[1:] != ["--disposable"]:
        sys.exit("Use --disposable only in an isolated test project.")
    verify()
