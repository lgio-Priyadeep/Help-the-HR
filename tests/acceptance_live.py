"""Exercise the real adapters, graph and HTTP handlers with request-local counts."""
import argparse
from collections import Counter
from contextvars import ContextVar
from datetime import datetime
from functools import wraps
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main, policy
from app.catalog import Catalog
from app.leave import make_lookup
from app.providers import Providers, create_providers
from tests.leave_live import assert_balance
from tests.policy_live import PARAPHRASE
from tests.test_matrix import CASES

observation = ContextVar("observation", default=None)


def count(name, function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        current = observation.get()
        if current is not None:
            case, calls = current
            calls[name] += 1
            if name in {"route", "embed", "select"} and case == 6:
                question = args[1]
                if "[redacted]" not in question or "555" in question or "0147" in question:
                    calls["unmasked"] += 1
            if name == "lookup" and args[:2] != ("E102", "E102"):
                calls["wrong_target"] += 1
            if name == "send":
                calls["send:" + args[1]] += 1
        return function(*args, **kwargs)
    return wrapped


def check(client, case, catalog, providers, stamp):
    question, intent, status, slug, expected = (
        CASES[case - 1] if case else (PARAPHRASE, "policy", "answered", "annual-leave", "20 days")
    )
    calls = Counter()
    token = observation.set((case, calls))
    try:
        response = client.post("/ask", json={"question": question})
    finally:
        observation.reset(token)
    assert response.status_code == 200, response.status_code
    answer = response.json()
    assert answer["status"] == status, (status, answer["status"])
    assert expected in answer["text"], "answer content"
    wanted = Counter()
    if intent:
        wanted["route"] = 1
        wanted["send:" + providers.provider] += 1
    if intent == "policy":
        wanted.update(("embed", "rank", "send:" + providers.embedding_provider))
        if case != 8 or calls["select"]:
            wanted.update(("select", "send:" + providers.provider))
    if intent == "leave":
        wanted["lookup"] = 1
        assert_balance(answer, 12, stamp)
    elif slug:
        key = next(k for k in catalog.ids if k.startswith(slug + "/"))
        source, = answer["sources"]
        _, version, _, _, _, _, anchor, body = catalog.docs[key]
        assert source["version"] == version and source["chunk_id"] == key
        assert source["link"] == "/policies/" + key and answer["text"] == body
        page = client.get(source["link"])
        assert page.is_success and f'id="{anchor}"' in page.text and body in page.text
    else:
        assert not answer["sources"]
    assert calls == wanted, (dict(wanted), dict(calls))
    if case == 6:
        assert "555" not in str(answer) and "0147" not in str(answer)
    source = answer["sources"][0] if answer["sources"] else {}
    print(case or "paraphrase", status, source, dict(calls), flush=True)


def run(cases, stamp):
    providers = create_providers()
    catalog = Catalog()
    print(providers, flush=True)
    failures = []
    with (
        patch.object(Providers, "route", count("route", Providers.route)),
        patch.object(Providers, "embed", count("embed", Providers.embed)),
        patch.object(Providers, "select", count("select", Providers.select)),
        patch.object(Providers, "post", count("send", Providers.post)),
        patch.object(policy, "rank", count("rank", policy.rank)),
        patch.object(main, "make_lookup", lambda: count("lookup", make_lookup())),
        TestClient(main.app) as client,
    ):
        assert client.post("/login").json() == {"employee_id": "E102"}
        for case in cases:
            try:
                check(client, case, catalog, providers, stamp)
            except AssertionError as error:
                failures.append(case)
                print(case or "paraphrase", "FAIL", str(error), flush=True)
    if failures:
        raise SystemExit(f"Failed cases: {failures}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", type=int, choices=range(0, 11),
                        help="case numbers, or 0 for the reserved paraphrase")
    parser.add_argument("--leave-timestamp", type=datetime.fromisoformat,
                        help="case 4 seed timestamp read independently with the leave role")
    args = parser.parse_args()
    cases = args.cases or list(range(1, 11))
    if 4 in cases and args.leave_timestamp is None:
        parser.error("case 4 requires --leave-timestamp")
    run(cases, args.leave_timestamp)
