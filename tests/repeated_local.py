"""Paced, read-only question checks for the running local demo. No ticket actions."""
import argparse
from collections import Counter
from statistics import median, quantiles
from time import monotonic, sleep

import httpx

from app.providers import create_providers


CASES = (
    ("My leave please", "answered", "Employee leave records"),
    ("How do I sign into the VPN?", "answered", "VPN Access"),
    ("What is for dinner?", "out_of_scope", None),
    ("How can I reset MFA after changing phones?", "answered", "MFA Recovery"),
    ("My leave next year", "clarify", None),
    ("How many annual leave days do full-time employees get?", "answered", "Annual Leave"),
    ("Does the company reimburse a second home-office monitor?", "insufficient_evidence", None),
    ("What is my personal leave balance?", "clarify", None),
)


def check(rounds):
    providers = create_providers()
    if providers.provider != "local" or providers.embedding_provider != "local":
        raise SystemExit("Requires local routing and embeddings")
    durations = []
    results = Counter()
    start = monotonic()
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=15, trust_env=False) as client:
        for cycle in range(rounds):
            if cycle % 10 == 0:
                client.post("/login").raise_for_status()
            assert client.get("/health").raise_for_status().json() == {"status": "ready"}
            for index, (text, status, label) in enumerate(CASES):
                before = monotonic()
                response = client.post("/ask", json={"question": text}).raise_for_status()
                durations.append(monotonic() - before)
                data = response.json()
                assert data["status"] == status, (cycle, index, data["status"])
                if label:
                    source, = data["sources"]
                    assert source["label"].startswith(label), (cycle, index)
                    if "link" in source:
                        assert data["text"] in client.get(source["link"]).raise_for_status().text
                    else:
                        assert label == "Employee leave records" and source["updated_at"]
                else:
                    assert not data["sources"]
                results[status] += 1
                sleep(max(0, 1 - (monotonic() - before)))
            if (cycle + 1) % 5 == 0:
                print("Rounds completed", cycle + 1, flush=True)
    print(results, "elapsed seconds", round(monotonic() - start, 1))
    print("Question latency in ms (median, p95, max)",
          [round(t * 1000) for t in (median(durations), quantiles(durations, n=20)[18], max(durations))])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=30, choices=range(1, 61), metavar="1..60")
    check(parser.parse_args().rounds)
