"""Verify this commit in an isolated Compose project on a local Docker Desktop host."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=ROOT, capture=False):
    result = subprocess.run(args, cwd=cwd, check=True, encoding="utf-8",
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def engine(control):
    host = platform.system()
    if control:
        if host != "Linux":
            sys.exit("--linux-control requires a Linux host.")
    elif host not in ("Windows", "Darwin"):
        sys.exit("Desktop verification requires native Windows or macOS Python.")
    if os.environ.get("DOCKER_HOST"):
        sys.exit("Unset DOCKER_HOST and select the local Docker context.")
    endpoint = run("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", capture=True)
    if not endpoint.startswith(("unix:///", "npipe:////./pipe/")):
        sys.exit("Select a local Docker socket or named pipe.")
    info = json.loads(run("docker", "info", "--format", "{{json .}}", capture=True))
    if info["OSType"] != "linux":
        sys.exit("Switch Docker Desktop to Linux containers.")
    if not control and "docker desktop" not in info["OperatingSystem"].lower():
        sys.exit("The active engine does not identify itself as Docker Desktop.")
    label = "Linux control" if control else "Docker Desktop on " + ("macOS" if host == "Darwin" else host)
    print(label, platform.release(), platform.machine(), "engine", info["ServerVersion"],
          info["Architecture"], flush=True)
    run("docker", "compose", "version")
    return label


def verify(folder, models, port):
    def launch(*args):
        run(sys.executable, "-I", "start.py", *args, cwd=folder)

    def compose(*args, capture=False):
        return run("docker", "compose", "--env-file", ".env", "-f", "docker-compose.yml",
                   *args, cwd=folder, capture=capture)

    def execute(service, *args, capture=False):
        return compose("exec", "-T", service, "python", *args, capture=capture)

    def timestamp():
        return execute("mcp", "-c", "from tests.leave_live import timestamp; print(timestamp().isoformat())",
                       capture=True)

    def staff_snapshot():
        # Compare the synthetic records without reading sign-in keys or ticket receipts.
        return compose("exec", "-T", "db", "psql", "-U", "postgres", "-d", "helpdesk",
                       "-At", "-v", "ON_ERROR_STOP=1", "-c", """
            SELECT employee_id, manager, revision, is_hr FROM staff_account ORDER BY employee_id;
            SELECT * FROM leave_balance ORDER BY employee_id, leave_year;
            SELECT * FROM leave_request ORDER BY id;
            SELECT * FROM leave_case ORDER BY id;
            SELECT * FROM leave_version ORDER BY id,revision;
            SELECT * FROM leave_slot ORDER BY employee_id,slot;
            SELECT * FROM leave_wallet ORDER BY employee_id,leave_year,source;
            SELECT * FROM leave_event ORDER BY id;
            SELECT * FROM leave_rule ORDER BY id;
            SELECT * FROM leave_receipt ORDER BY actor,operation;
            SELECT * FROM staff_notice ORDER BY id;
            SELECT * FROM staff_audit ORDER BY id;
            SELECT * FROM staff_queue ORDER BY reference;
        """, capture=True)

    # The temporary checkout has no .env. Only clean up the project it creates.
    config = folder / ".env"
    if config.exists():
        sys.exit("Archive contains a private configuration.")
    marker = models / "whisper" / "desktop-check.txt"
    marker.parent.mkdir(parents=True)
    marker.write_text("host only", encoding="utf-8")
    try:
        launch("--models", str(models), "--port", str(port))
        app_id = compose("ps", "-q", "app", capture=True)
        mounts = json.loads(run("docker", "inspect", "--format", "{{json .Mounts}}", app_id, capture=True))
        speech = [m for m in mounts if m["Destination"] == "/speech"]
        if len(speech) != 1 or speech[0]["Type"] != "volume" or speech[0]["RW"]:
            sys.exit("Expected a read-only Docker volume for speech.")
        execute("app", "-c", "from pathlib import Path; assert not Path('/speech/desktop-check.txt').exists()")
        print("Speech volume is read-only and isolated from host files.", flush=True)
        execute("app", "-m", "unittest", "discover")
        execute("app", "-m", "tests.live")
        execute("mcp", "-m", "tests.private_live")
        execute("app", "-m", "tests.policy_live")
        stamp = timestamp()
        execute("app", "-m", "tests.acceptance_live", *map(str, range(11)), "--leave-timestamp", stamp)
        run(sys.executable, "-I", "_tools/check_staff.py", "--disposable", cwd=folder)
        run(sys.executable, "-I", "_tools/check_management.py", "--disposable", cwd=folder)
        before = staff_snapshot()
        if "E821" not in before or "resolved" not in before:
            sys.exit("Missing persistent staff fixtures.")
        compose("stop", "mcp")
        client = build_opener(ProxyHandler({}))
        url = f"http://127.0.0.1:{port}"
        try:
            with client.open(url + "/health", timeout=10):
                sys.exit("Readiness incorrectly passed during the leave outage.")
        except HTTPError as exc:
            if exc.code != 503 or exc.read().find(b"Leave service") < 0:
                raise
        with client.open(url + "/live", timeout=10) as response:
            if response.status != 200:
                sys.exit("Web process unavailable during the leave outage.")
        launch()
        launch("--stop")
        launch()
        if before != staff_snapshot():
            sys.exit("Staff data changed across restart.")
        print("Staff records, requests, balances, notifications, audit and queue survived restart.")
        if timestamp() != stamp:
            sys.exit("Leave data changed across restart.")
    finally:
        if config.is_file():
            name = config.read_text(encoding="utf-8").partition("\n")[0]
            if not re.fullmatch(r"COMPOSE_PROJECT_NAME=helpdesk-[0-9a-f]{12}", name):
                sys.exit("Refusing cleanup of an unidentified project.")
            compose("down", "-v", "--rmi", "local")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linux-control", action="store_true", help="Run the same checks on Linux only")
    args = parser.parse_args()
    label = engine(args.linux_control)
    revision = run("git", "rev-parse", "HEAD", capture=True)
    print("Testing committed revision", revision, flush=True)
    settings = {line.partition("=")[0] for line in
                (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if "=" in line}
    for key in list(os.environ):
        if key in settings or key.startswith("COMPOSE_"):
            del os.environ[key]
    with tempfile.TemporaryDirectory(prefix="Helpdesk QA ", dir=ROOT.parent) as tmp:
        archive = Path(tmp) / "source.zip"
        folder = Path(tmp) / "Fresh checkout"
        run("git", "archive", "--format=zip", "-o", archive, revision)
        with ZipFile(archive) as source:
            source.extractall(folder)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        verify(folder, Path(tmp) / "Model files", port)
    print("PASS", label, revision)


if __name__ == "__main__":
    main()
