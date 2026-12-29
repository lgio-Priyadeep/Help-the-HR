"""One real onboarding, independent sessions, lost replies and clearance. Disposable local Compose only."""

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_staff import Client, create, start


def operator(cmd, e, *args, operation=None):
    return (
        start.compose(
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "migrate",
            "python",
            "-m",
            "db.accounts",
            cmd,
            e,
            "--reason",
            "verified",
            "--operation",
            operation or str(uuid4()),
            *args,
            capture=True,
        )
        .strip()
        .split()[-1]
    )


def view(client, page="people", **kw):
    return client.call("/staff", dict(action="people", page=page, **kw))["rows"]


def preview(c, cmd, expected=(200,), **kw):
    data = dict(action="lifecycle", command=cmd, fields=kw, operation=str(uuid4()))
    result = c.call("/staff/preview", data, expected)
    if "review" in result:
        return dict(data, review=result["review"])


def change(c, cmd, **kw):
    data = preview(c, cmd, **kw)
    for _ in range(2):
        assert c.call("/staff", data) == {"saved": True}
    return data["operation"]


def run():
    config = json.loads(start.compose("config", "--format", "json", capture=True))["services"]["app"]
    assert (
        config["environment"]["MODEL_PROVIDER"] == "local"
        and config["environment"]["TICKET_PROVIDER"] == "mock"
    )
    url = "http://127.0.0.1:" + str(config["ports"][0]["published"])
    h = Client(url, operator("bootstrap", "E930"))
    m = Client(url, create("E931"))
    n = Client(url, create("E932"))
    e = "E933"
    today = date.fromisoformat(h.desk()["today"])
    preview(m, "catalog", (403,), kind="department", code="DEV3", label="Engineering")
    for k, label in [("department", "Engineering"), ("designation", "Analyst")]:
        change(h, "catalog", kind=k, code="DEV3", label=label)
    fields = dict(
        employee=e,
        name="Taylor",
        manager=m.actor,
        department="DEV3",
        designation="DEV3",
        start=str(today),
        probation=2,
        days=20,
        equipment=True,
    )
    change(h, "hire", **fields)
    preview(h, "hire", (409,), **fields)
    preview(h, "ready", (409,), employee=e)
    preview(h, "archive", (409,), kind="department", code="DEV3")
    change(h, "complete", id=view(h, "tasks", employee=e)[0]["id"])
    change(h, "ready", employee=e)
    revision = str(view(h, employee=e)[0]["revision"])
    operation = str(uuid4())
    key = operator("activate", e, "--revision", revision, operation=operation)
    assert operator("activate", e, "--revision", revision, operation=operation) == "reissued."
    c = Client(url, key)
    assert c.desk()["remaining"] == 20 and len(view(c)) == 1
    assert len(view(m, employee=e)) == 1 and not view(n, employee=e)
    assert not view(m, "documents", employee=e)
    assert not view(c, "history", employee=h.actor)
    preview(h, "finish", (409,), employee=e)
    change(m, "complete", id=view(m, "tasks", employee=e)[0]["id"])
    correction = change(c, "correction", name="Taylor A")
    change(h, "correct", id=correction, choice="accept")
    assert view(c)[0]["profile"]["name"] == "Taylor A"
    stale = preview(h, "transfer", employee=e, manager=n.actor, department="DEV3", designation="DEV3")
    change(h, "catalog", kind="department", code="DEV3", label="Development")
    h.call("/staff", stale, (409,))
    revision = str(view(h, employee=e)[0]["revision"])
    new_key = operator("rotate", e, "--revision", revision)
    c.call("/staff", {"action": "dashboard"}, (401,))
    c.call("/ask", {"question": "my tasks"}, (401,))
    c = Client(url, new_key)
    print(
        "PASS reviewed activation, access scopes, task gating, lost replies, stale transfer and rotation",
        flush=True,
    )
    return h, m, n, c


def resources(h, m, n, c):
    import struct
    import zlib
    from urllib.error import HTTPError
    from urllib.request import Request

    def chunk(k, b):
        return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b))

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"tEXt", b"Comment\x00PRIVATE_SENTINEL")
        + chunk(b"IDAT", zlib.compress(bytes(4)))
        + chunk(b"IEND", b"")
    )
    e = c.actor
    ident = view(c, "documents")[0]["id"]

    def send(client, data, expected=200):
        request = Request(
            client.url + "/staff/documents/stage",
            data,
            {**client.headers, "X-Requirement": ident, "Content-Type": "image/png"},
        )
        try:
            response = client.http.open(request)
        except HTTPError as exc:
            response = exc
        with response:
            assert response.status == expected, response.status
            return json.load(response)

    send(m, png, 404)
    send(h, b"bad", 422)
    send(h, b"x" * (5 * 1024 * 1024 + 1), 413)
    staged = send(h, png)
    change(h, "publish", id=ident, expiry="", **staged)

    def fetch(client, v):
        request = Request(
            client.url + "/staff/documents/download",
            json.dumps(dict(id=ident, version=v)).encode(),
            client.headers,
        )
        try:
            response = client.http.open(request)
        except HTTPError as exc:
            return exc.code
        with response:
            content = response.read()
            assert content.startswith(b"\x89PNG") and b"PRIVATE_SENTINEL" not in content
            return response.status

    assert fetch(c, 1) == 200 and fetch(m, 1) == 404
    old = preview(c, "acknowledge", id=ident)
    change(h, "publish", id=ident, expiry="", **send(h, png))
    c.call("/staff", old, (409,))
    change(h, "purge", id=ident, version=1, reason="replacement")
    assert fetch(c, 1) == 404 and fetch(c, 2) == 200
    change(c, "acknowledge", id=ident)
    change(h, "register", code="LT8", label="Laptop", condition="good")
    custody = change(
        h,
        "issue",
        code="LT8",
        employee=e,
        due=str(date.fromisoformat(h.desk()["today"]) + timedelta(days=30)),
    )
    change(c, "receive", id=custody)
    change(h, "finish", employee=e)
    r = next(x for x in view(m, "cases", employee=e) if x["kind"] == "probation")
    change(m, "recommend", id=r["id"], advice="extend")
    change(h, "decide", id=r["id"], outcome="extend", extension=7, reason="other")
    r = next(x for x in view(m, "cases", employee=e) if x["kind"] == "probation" and x["state"] == "open")
    change(m, "recommend", id=r["id"], advice="confirm")
    change(h, "decide", id=r["id"], outcome="confirm", extension=0, reason="verified")
    print("PASS sanitized PNG, replacement, purge, equipment, mandatory tasks and probation", flush=True)
    return custody


def exit_check(h, m, n, c, custody):
    e = c.actor
    today = date.fromisoformat(h.desk()["today"])
    day = next(
        (
            today + timedelta(days=i)
            for i in range(1, 5)
            if (today + timedelta(days=i)).weekday() < 5 and (today + timedelta(days=i)).year == today.year
        ),
        None,
    )
    if day:
        ident = str(uuid4())
        c.desk("submit", manager=m.actor, id=ident, starts=str(day), ends=str(day), last="AM")
        m.desk("approve", id=ident)
        assert c.desk()["remaining"] == 19.5
    change(h, "schedule", employee=e, cutoff=str(today + timedelta(days=1)), reason="departure")
    c.desk(expected=(401,))
    change(h, "disable", employee=e, reason="departure")
    change(h, "settle", employee=e)
    preview(h, "close", (409,), employee=e)
    change(h, "inspect", id=custody, condition="good")
    blockers = h.call("/staff", dict(action="people", page="blockers", employee=e))
    assert not any(blockers.values()), blockers
    change(h, "close", employee=e)
    assert view(h, employee=e)[0]["status"] == "closed"
    print("PASS scheduled revocation, immediate exit, leave and equipment clearance")


if __name__ == "__main__":
    if sys.argv[1:] != ["--disposable"]:
        raise SystemExit("Pass --disposable on a fresh fixture stack")
    users = run()
    exit_check(*users, resources(*users))
