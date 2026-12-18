"""Check tags and one bounded synthetic response from the app network."""
import json
import os
import time

import httpx


def probe(client):
    models = client.get("/api/tags").raise_for_status().json()["models"]
    tags = {m["name"]: m["digest"] for m in models}
    for name in ("qwen3:4b", "nomic-embed-text:latest"):
        print(name, tags[name], flush=True)
    start = time.monotonic()
    result = client.post("/api/chat", json={
        "model": "qwen3:4b", "stream": False, "think": False,
        "messages": [{"role": "user", "content": 'Return the JSON object {"ok":true}'}],
        "format": {"type": "object", "properties": {"ok": {"type": "boolean"}},
                   "required": ["ok"]},
        "options": {"num_ctx": 2048, "num_predict": 16, "temperature": 0},
    }, timeout=150).raise_for_status().json()
    elapsed = time.monotonic() - start
    body = json.loads(result["message"]["content"])
    if (result["done"] is not True or not isinstance(body, dict) or body.get("ok") is not True
            or elapsed > 150 or not 0 < result["eval_count"] <= 16):
        raise ValueError("probe failed")
    print(f"Qwen ready in {elapsed:.2f}s including {result['load_duration']/1e9:.2f}s load")


if __name__ == "__main__":
    try:
        with httpx.Client(base_url=os.environ["OLLAMA_BASE_URL"], timeout=10) as client:
            probe(client)
    except Exception as exc:
        raise SystemExit(f"Ollama probe failed: {type(exc).__name__}") from None
