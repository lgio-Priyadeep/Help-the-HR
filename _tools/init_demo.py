"""Create a private, host-specific demo configuration once. No provider calls."""
import argparse
import os
from pathlib import Path
import secrets
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path.home() / "GoaifiedModels")
    parser.add_argument("--local", action="store_true", help="Use the offline catalog provider")
    parser.add_argument("--port", type=int, default=8012)
    parser.add_argument("--add-ticket-password", action="store_true")
    parser.add_argument("--enable-workflow", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    models = args.models.expanduser().resolve()
    target = repo / ".env"
    if args.add_ticket_password or args.enable_workflow:
        name = b"WORKFLOW_DB_PASSWORD" if args.enable_workflow else b"TICKET_DB_PASSWORD"
        if target.is_symlink() or not target.is_file():
            parser.error("Expected an existing private .env file")
        with target.open("r+b") as f:
            original = f.read()
            for setting in ([name,b"WORKER_DB_PASSWORD"] if args.enable_workflow else [name]):
                if not re.search(rb"(?m)^\s*(?:export\s+)?" + setting + rb"\b",original):
                    f.write(b"\n"+setting+b"="+secrets.token_hex(32).encode()+b"\n")
                    print("Added",setting.decode())
        return
    if target.exists():
        parser.error("Existing .env left unchanged")
    if models.is_relative_to(repo) or any(c in models.as_posix() for c in "'\r\n"):
        parser.error("Choose an external model path without quotes or line breaks")
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    values = {"APP_PORT": str(args.port), "HELPDESK_MODELS": "'" + models.as_posix() + "'",
              "OLLAMA_BASE_URL": "http://ollama:11434"}
    if args.local:
        values["MODEL_PROVIDER"] = "local"
    for name in ("POSTGRES_PASSWORD", "MIGRATION_PASSWORD", "APP_DB_PASSWORD",
                 "MCP_DB_PASSWORD", "TICKET_DB_PASSWORD", "WORKFLOW_DB_PASSWORD", "WORKER_DB_PASSWORD", "MCP_SERVICE_SECRET"):
        values[name] = secrets.token_hex(32)
    lines = (repo / ".env.example").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        name = line.partition("=")[0]
        if name in values:
            lines[i] = name + "=" + values.pop(name)
    if values:
        parser.error("Configuration template is incomplete")
    for subdir in ("ollama", "whisper"):
        (models / subdir).mkdir(parents=True, exist_ok=True)
    with open(target, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        if args.local:
            f.write("COMPOSE_PROJECT_NAME=helpdesk-" + secrets.token_hex(6) + "\n")
        f.write("\n".join(lines) + "\n")
    print("Created .env for local use." if args.local else "Created .env. Add the selected provider key locally before live use.")


if __name__ == "__main__":
    main()
