"""Run in app after publication. Pass 'mixed' for the routing-only switch."""
import sys

import httpx

from app.catalog import CALIBRATION, Catalog
from app.providers import create_providers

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
    catalog = Catalog()
    print(create_providers(), catalog.digest)
    cases = [(q, key) for (q, _), (_, key) in zip(
        CALIBRATION, catalog.queries)]
    cases += [(MONITOR, None), (PARAPHRASE, cases[0][1])]
    failures = []
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=1300) as client:
        assert client.post("/login").is_success
        for i, case in enumerate(cases[:1] if "mixed" in sys.argv else cases):
            try:
                check(client, *case, catalog)
            except AssertionError:
                failures.append(i + 1)
    assert not failures, failures
