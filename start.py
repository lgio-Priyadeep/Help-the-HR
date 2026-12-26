"""Portable launcher for the loopback helpdesk. Requires Python 3.12 and Docker Compose."""
import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, build_opener, HTTPCookieProcessor, ProxyHandler

ROOT = Path(__file__).resolve().parent


def clean_environment():
    # Only the project's private .env may select services, credentials and ports.
    keys = {line.partition("=")[0] for line in
            (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if "=" in line}
    return {k: v for k, v in os.environ.items()
            if k not in keys and not k.startswith("COMPOSE_")}


def compose(*args, capture=False):
    result = subprocess.run(["docker", "compose", "--env-file", ".env", "-f", "docker-compose.yml", *args],
                            cwd=ROOT, env=clean_environment(), check=True, encoding="utf-8",
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout


def check(url, local):
    client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = Request(url + path, data=body, headers={"Content-Type": "application/json"})
        with client.open(req, timeout=15) as response:
            return json.load(response)

    if request("/health") != {"status": "ready"}:
        sys.exit("Dependency check failed.")
    if local:
        if request("/login", {}).get("employee_id") != "E102":
            sys.exit("Sign-in failed.")
        for question, label in (("How do I connect to the company VPN?", "vpn-access/v1#connection"),
                                ("What is my leave balance?", "Employee leave records")):
            answer = request("/ask", {"question": question})
            if answer.get("status") != "answered" or not any(
                    label in (s.get("chunk_id"), s.get("label")) for s in answer["sources"]):
                sys.exit("Local self-test failed for " + label)
        print("Local sign-in, policy citation and private leave lookup passed.")
    else:
        print("Dependencies ready. No paid inference probe was sent.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, help="First run only. Default 8012.")
    parser.add_argument("--models", type=Path, help="First run only. External model directory.")
    parser.add_argument("--stop", action="store_true", help="Stop this project and keep its database.")
    args = parser.parse_args()
    if not (ROOT / ".env").is_file():
        if args.stop:
            sys.exit("No .env for this checkout.")
        init = [sys.executable, "-I", str(ROOT / "_tools/init_demo.py"), "--local"]
        if args.port is not None:
            init.extend(["--port", str(args.port)])
        if args.models is not None:
            init.extend(["--models", str(args.models.resolve())])
        subprocess.run(init, check=True)
    elif args.models is not None or args.port is not None:
        parser.error("Existing .env preserved. Edit APP_PORT or HELPDESK_MODELS there.")
    if args.stop:
        compose("--profile", "local-models", "stop")
        return

    # Parse in memory only. Expanded configuration contains secrets.
    config = json.loads(compose("config", "--format", "json", capture=True))
    app = config["services"]["app"]
    settings = app["environment"]
    provider = settings["MODEL_PROVIDER"]
    embedder = settings["EMBEDDING_PROVIDER"] or provider
    for name in {provider, embedder} - {"local", "ollama"}:
        key = name.upper() + "_API_KEY"
        if not (settings.get(key) or "").strip():
            sys.exit(f"Set {key} in .env or choose MODEL_PROVIDER=local with blank overrides.")
    if "ollama" in (provider, embedder) and settings["OLLAMA_BASE_URL"].rstrip("/") == "http://ollama:11434":
        compose("up", "-d", "--wait", "--wait-timeout", "90", "ollama")
        models = {row.split()[0] for row in compose("exec", "-T", "ollama", "ollama", "list",
                                                     capture=True).splitlines()[1:] if row.strip()}
        for service, model in ((embedder, settings["EMBEDDING_MODEL"] or "nomic-embed-text"),
                               (provider, settings["MODEL_NAME"] or "qwen3:4b")):
            if service == "ollama" and not {model, model + ":latest"} & models:
                sys.exit(f"Missing model. Run docker compose exec -T ollama ollama pull {model} and restart.")
    compose("up", "--build", "-d", "--wait", "--wait-timeout", "240")
    url = "http://127.0.0.1:" + str(app["ports"][0]["published"])
    check(url, provider == "local")
    voice = Path(app["volumes"][0]["source"]) / "small.en"
    if not all((voice / f).is_file() for f in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")):
        print("Text mode available. For voice, install Whisper files in", voice)
    print("Open", url + "/")


if __name__ == "__main__":
    try:
        main()
    except FileNotFoundError:
        sys.exit("Install Docker with the Compose plugin and start the Linux engine.")
    except (subprocess.CalledProcessError, OSError) as exc:
        sys.exit(f"Startup command or connection failed ({type(exc).__name__}). Check Docker, APP_PORT, "
                 "and docker compose logs --tail 20 indexer app mcp. Your .env and database were preserved.")
