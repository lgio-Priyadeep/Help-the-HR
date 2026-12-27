"""Exercise one complete local session without changing the server clock or creating tickets."""
from time import monotonic, sleep

import httpx

from app.providers import create_providers
from tests.repeated_local import CASES


def check():
    providers = create_providers()
    if (providers.provider, providers.embedding_provider) != ("local", "local"):
        raise SystemExit("Use only with local providers")
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=15, trust_env=False) as client:
        assert client.get("/health").raise_for_status().json() == {"status": "ready"}
        start = monotonic()
        login = client.post("/login").raise_for_status()
        assert "max-age=1800" in login.headers["set-cookie"].lower()
        print("Session started", flush=True)
        for i, offset in enumerate([*range(0, 1800, 15), 1795, 1805]):
            sleep(max(0, start + offset - monotonic()))
            text, expected, source = CASES[i % len(CASES)]
            response = client.post("/ask", json={"question": text})
            if offset > 1800:
                assert response.status_code == 401 and "sources" not in response.json()
                print("Sign-in required after expiry", flush=True)
                break
            data = response.raise_for_status().json()
            assert data["status"] == expected, (offset, data["status"])
            assert len(data["sources"]) == int(source is not None)
            if source:
                assert data["sources"][0]["label"].startswith(source)
            if i % 20 == 0:
                assert client.get("/health").raise_for_status().json() == {"status": "ready"}
                print("Passed through second", offset, flush=True)
        client.post("/login").raise_for_status()
        result = client.post("/ask", json={"question": "My leave"}).raise_for_status().json()
        assert result["status"] == "answered" and result["sources"][0]["label"] == "Employee leave records"
        print("PASS 121 questions, session expiry and recovery", round(monotonic() - start, 1))


if __name__ == "__main__":
    check()
