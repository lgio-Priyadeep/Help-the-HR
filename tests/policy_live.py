"""Run in app after publication. Pass 'mixed' for the routing-only switch."""
import argparse
from time import sleep

import httpx

from app.catalog import CALIBRATION, Catalog
from app.providers import create_providers
from app.handbook import Handbook

PARAPHRASE = "How many days of annual leave do full-time staff get each year?"
MONITOR = "Does the company reimburse a second home-office monitor?"


def check(client, question, key, catalog):
    answer = client.post("/ask", json={"question": question}).json()
    print(answer["status"], [s["chunk_id"] for s in answer["sources"]])
    if not key:
        assert answer["status"] == "insufficient_evidence" and "HR" in answer["text"]
        assert not answer["sources"]
        return
    assert answer["status"] == "answered"
    source, = answer["sources"]
    _, version, _, _, _, _, anchor, body = catalog.docs[key]
    assert source["chunk_id"] == key and source["version"] == version
    assert answer["text"] == body and source["link"] == "/policies/" + key
    page = client.get(source["link"])
    assert page.is_success and f'id="{anchor}"' in page.text and body in page.text
    if key.startswith("annual-leave"):
        assert "20 days" in body


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", nargs="?", choices=["mixed"])
    parser.add_argument("--pause", type=int, default=0,
                        help="seconds to wait between questions for a hosted rate limit")
    args = parser.parse_args()
    if args.pause < 0:
        parser.error("--pause must be nonnegative")
    catalog = Catalog()
    print(create_providers(), catalog.digest)
    cases = [(q, key) for (q, _), (_, key) in zip(
        CALIBRATION, catalog.queries)]
    cases += [(MONITOR, None), (PARAPHRASE, cases[0][1])]
    failures = []
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=1300) as client:
        entries = client.get("/policies").raise_for_status().json()
        guides = [item for item in entries if item["domain"] == "Guide"]
        assert len(guides) == 5
        for guide in guides:
            assert guide["body"] in client.get(guide["link"]).raise_for_status().text
        entries = [item for item in entries if item["domain"] != "Guide"]
        docs = list(Handbook().live.values())
        assert len(docs) >= 27
        assert [item["link"] for item in entries] == [f"/policies/{key}" for key in catalog.ids + [d.key for d in docs]]
        for doc in docs:
            from html import escape
            assert escape(doc.body) in client.get(doc.entry()["link"]).raise_for_status().text
        for item, key in zip(entries, catalog.ids):
            assert item["body"] == catalog.docs[key][-1]
            assert client.get(item["link"]).is_success
        assert client.post("/login").is_success
        for i, case in enumerate(cases[:1] if args.profile == "mixed" else cases):
            if i and args.pause:
                sleep(args.pause)
            try:
                check(client, *case, catalog)
            except AssertionError:
                failures.append(i + 1)
    assert not failures, failures
