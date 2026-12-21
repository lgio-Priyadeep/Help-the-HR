"""Exercise the Gemini adapter with synthetic responses and a disposable database."""

import argparse
import json
import os
from collections import Counter
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.catalog import CALIBRATION, Catalog
from app.guards import normalize
from app.main import app
from app.providers import BASE, create_providers
from tests.policy_db import build, writer
from tests.policy_live import MONITOR, PARAPHRASE, check

FIXTURE_KEY = "gemini-test-only"
EMBEDDING_MODEL = "gemini-embedding-fixture-v1"


def run(ollama_url=None):
    if os.environ.get("DISPOSABLE") != "yes":
        raise RuntimeError("Requires a fresh disposable Compose project")
    with writer() as conn:
        if conn.execute("SELECT 1 FROM policy_document LIMIT 1").fetchone():
            raise RuntimeError("Requires an empty policy database")

    providers = create_providers({
        "MODEL_PROVIDER": "ollama" if ollama_url else "gemini",
        "OLLAMA_BASE_URL": ollama_url or "",
        "EMBEDDING_PROVIDER": "gemini",
        "GEMINI_API_KEY": FIXTURE_KEY,
        "EMBEDDING_MODEL": EMBEDDING_MODEL,
    })
    catalog = Catalog()
    annual_leave = catalog.queries[0][1]
    cases = [(question, key) for (question, _), (_, key) in zip(CALIBRATION, catalog.queries)]
    cases += [(MONITOR, None), (PARAPHRASE, annual_leave)]
    question_keys = {normalize(question, "E102")["text"]: key for question, key in cases}
    if ollama_url:
        cases = cases[:1]
    document_keys = {doc[-1]: key for key, doc in catalog.docs.items()}
    dimensions = {key: index for index, key in enumerate(catalog.ids)}
    calls = Counter()

    def respond(request):
        assert request.method == "POST"
        assert request.headers["x-goog-api-key"] == FIXTURE_KEY
        body = json.loads(request.content)
        if str(request.url) == f"{BASE['gemini']}/{EMBEDDING_MODEL}:embedContent":
            assert body["outputDimensionality"] == 768
            calls["embedding"] += 1
            text = body["content"]["parts"][0]["text"]
            key = document_keys[text] if text in document_keys else question_keys[text] or annual_leave
            values = [0.0] * 768
            values[dimensions[key]] = 1.0
            return httpx.Response(200, json={"embedding": {"values": values}})

        assert not ollama_url, "Mixed mode mocks Gemini embeddings only"
        assert str(request.url) == f"{BASE['gemini']}/{providers.model}:generateContent"
        config = body["generationConfig"]
        assert config["responseMimeType"] == "application/json"
        schema = config["responseJsonSchema"]
        text = body["contents"][0]["parts"][0]["text"]
        payload = json.loads(text.rsplit("\n", 1)[-1])
        if schema["required"] == ["intent"]:
            assert payload in question_keys
            calls["routing"] += 1
            result = {"intent": "policy"}
        else:
            assert schema["required"] == ["chunk_id", "quote"]
            calls["selection"] += 1
            key = question_keys[payload["question"]]
            quote = payload["passages"][key] if key else ""
            result = {"chunk_id": key or "", "quote": quote}
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": json.dumps(result)}]}}],
        })

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as fixture,
        httpx.Client(trust_env=False) as live,
        patch("app.main.create_providers", return_value=providers),
    ):
        def post(url, **kwargs):
            if ollama_url and url == f"{ollama_url.rstrip('/')}/api/chat":
                schema = kwargs["json"]["format"]
                assert kwargs["json"]["model"] == "qwen3:4b"
                required = schema["required"]
                assert required in (["intent"], ["chunk_id", "quote"])
                response = live.post(url, **kwargs)
                response.raise_for_status()
                calls["routing" if required == ["intent"] else "selection"] += 1
                return response
            return fixture.post(url, **kwargs)

        with patch("app.providers.httpx.post", new=post):
            verify(catalog, providers, calls, cases)

    if ollama_url:
        assert calls == {"routing": 1, "embedding": 8, "selection": 1}
        print(f"Live Qwen routing and selection: 1 call each. Mocked Gemini embeddings: {calls['embedding']}")
    mode = "mixed-provider" if ollama_url else "Gemini fixture"
    print(f"Passed {len(cases)} {mode} test case(s) with zero Google API requests")


def verify(catalog, providers, calls, cases):
    cutoff = build(catalog, providers, 3, 4)
    assert calls == {"embedding": 7}
    assert build(catalog, providers, 0, 0) == cutoff
    assert calls == {"embedding": 7}
    with TestClient(app) as client:
        assert client.post("/login").is_success
        for question, key in cases:
            check(client, question, key, catalog)
    assert calls["routing"] == len(cases)
    assert calls["selection"] >= sum(key is not None for _, key in cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed", action="store_true", help="Use live Qwen for routing and selection")
    args = parser.parse_args()
    ollama_url = os.environ.get("OLLAMA_BASE_URL", "").strip() if args.mixed else None
    if args.mixed and (not ollama_url or httpx.URL(ollama_url).scheme != "http"):
        parser.error("--mixed requires an HTTP OLLAMA_BASE_URL for the local Ollama server")
    run(ollama_url)
