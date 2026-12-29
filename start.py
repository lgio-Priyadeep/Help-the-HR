"""Portable launcher for the loopback helpdesk. Requires Python 3.12 and Docker Compose."""
import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tarfile
from urllib.request import Request, build_opener, HTTPCookieProcessor, ProxyHandler

ROOT = Path(__file__).resolve().parent


def clean_environment():
    # Only the project's private .env may select services, credentials and ports.
    keys = {line.partition("=")[0] for line in
            (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if "=" in line}
    return {k: v for k, v in os.environ.items()
            if k not in keys and not k.startswith("COMPOSE_")}


def command(*args):
    return ["docker", "compose", "--env-file", ".env", "-f", "docker-compose.yml", *args]


def compose(*args, capture=False):
    result = subprocess.run(command(*args),
                            cwd=ROOT, env=clean_environment(), check=True, encoding="utf-8",
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout


# Systran/faster-whisper-small.en at d1d751a5f8271d482d14ca55d9e2deeebbae577f
WHISPER = {
    "config.json": "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    "model.bin": "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a",
}


def prepare_voice(folder):
    # The app sees only a read-only volume. Never hand Docker a host speech path.
    checks = "\n".join(f"{digest}  {name}" for name, digest in WHISPER.items())
    verify = f"printf '%s\\n' '{checks}' | sha256sum --check --status"
    if compose("exec", "-T", "app", "sh", "-c",
               f"if cd /speech/small.en 2>/dev/null && {verify}; then echo ready; fi",
               capture=True).strip() == "ready":
        print("Verified cached Whisper model.")
        return
    if not all((folder / name).is_file() and not (folder / name).is_symlink() for name in WHISPER):
        print("Text mode available. For voice, install the pinned Whisper files in", folder)
        return
    # Validate in a staging directory before making the model visible to the app.
    script = f"""set -eu
stage=$(mktemp -d /speech/.import.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
cd "$stage"
tar -xf -
{verify}
chmod 755 .
chmod 644 *
cd /speech
rm -rf small.en
mv "$stage" small.en
"""
    args = command("run", "--rm", "--no-deps", "-T", "speech-import", "sh", "-c", script)
    with subprocess.Popen(args, cwd=ROOT, env=clean_environment(), stdin=subprocess.PIPE) as proc:
        with proc.stdin, tarfile.open(fileobj=proc.stdin, mode="w|") as archive:
            for name in WHISPER:
                archive.add(folder / name, arcname=name, recursive=False)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, "speech-import")
    print("Imported and verified the pinned Whisper model.")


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


def check_docker():
    for args, hint in [
        (["compose", "version"], "Install the Docker Compose plugin."),
        (["info", "--format", "{{.OSType}}"], "Start Docker and check engine access."),
    ]:
        try:
            result = subprocess.run(["docker", *args], env=clean_environment(), capture_output=True,
                                    encoding="utf-8", errors="replace", timeout=20)
        except subprocess.TimeoutExpired:
            sys.exit("Docker did not respond within 20 seconds. " + hint)
        if result.returncode:
            sys.exit(hint)
        if args[0] == "info" and result.stdout.strip() != "linux":
            sys.exit("Switch Docker to Linux containers before starting the helpdesk.")


def first_port(requested):
    if requested is not None and not 1 <= requested <= 65535:
        sys.exit("Choose a port between 1 and 65535.")
    for port in ([requested] if requested is not None else range(8012, 8022)):
        with socket.socket() as probe:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    ports = str(requested) if requested is not None else "8012–8021"
    sys.exit(f"Loopback port {ports} unavailable. Retry with --port and a free port.")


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
        check_docker()
        port = first_port(args.port)
        if args.port is None and port != 8012:
            print(f"Port 8012 unavailable. Saving port {port} for this checkout.")
        init.extend(["--port", str(port)])
        if args.models is not None:
            init.extend(["--models", str(args.models.resolve())])
        subprocess.run(init, check=True)
    elif args.models is not None or args.port is not None:
        parser.error("Existing .env preserved. Edit APP_PORT or HELPDESK_MODELS there.")
    if args.stop:
        compose("--profile", "local-models", "--profile", "workflow", "stop")
        return

    # Parse in memory only. Expanded configuration contains secrets.
    config = json.loads(compose("--profile", "local-models", "config", "--format", "json", capture=True))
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
    if settings.get("WORKFLOW_DB_PASSWORD") and not config["services"]["migrate"]["environment"].get("WORKER_DB_PASSWORD"):
        sys.exit("Run python -I _tools/init_demo.py --enable-workflow to add the worker credential.")
    compose("--profile", "workflow", "stop", "leave-worker", "app", "mcp", "indexer")
    profiles = ["--profile", "workflow"] if settings.get("WORKFLOW_DB_PASSWORD") else []
    compose(*profiles, "up", "--build", "-d", "--wait", "--wait-timeout", "240")
    url = "http://127.0.0.1:" + str(app["ports"][0]["published"])
    check(url, provider == "local")
    root = Path(config["services"]["ollama"]["volumes"][0]["source"]).parent
    try:
        prepare_voice(root / "whisper" / "small.en")
    except (OSError, subprocess.CalledProcessError, tarfile.TarError):
        print("Voice setup failed. Check the four pinned Whisper files. Typed questions are available.")
    if not settings.get("WORKFLOW_DB_PASSWORD"):
        print("Staff workflows are disabled. For older checkouts, run the initializer with "
              "--enable-workflow and restart. See README.md for staff setup.")
    print("Open", url + "/")


if __name__ == "__main__":
    try:
        main()
    except FileNotFoundError:
        sys.exit("Install Docker with the Compose plugin and start the Linux engine.")
    except (subprocess.CalledProcessError, OSError) as exc:
        sys.exit(f"Startup command or connection failed ({type(exc).__name__}). Check Docker, APP_PORT, "
                 "and docker compose logs --tail 20 indexer app mcp. Your .env and database were preserved.")
