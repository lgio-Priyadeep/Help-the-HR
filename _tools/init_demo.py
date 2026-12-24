"""Create a private, host-specific demo configuration once. No provider calls."""
import argparse
import os
from pathlib import Path
import secrets
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path.home() / "GoaifiedModels")
    parser.add_argument("--add-ticket-password", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    models = args.models.expanduser().resolve()
    target = repo / ".env"
    if args.add_ticket_password:
        if target.is_symlink() or not target.is_file():
            parser.error("Expected an existing private .env file")
        with target.open("r+b") as f:
            original = f.read()
            if re.search(rb"(?m)^\s*(?:export\s+)?TICKET_DB_PASSWORD\b", original):
                print("Existing ticket setting left unchanged")
                return
            f.write(b"\nTICKET_DB_PASSWORD=" + secrets.token_hex(32).encode() + b"\n")
        print("Added ticket password")
        return
    if target.exists():
        parser.error("Existing .env left unchanged")
    if models.is_relative_to(repo) or any(c in models.as_posix() for c in "'\r\n"):
        parser.error("Choose an external model path without quotes or line breaks")
    values = {"HELPDESK_MODELS": "'" + models.as_posix() + "'",
              "OLLAMA_BASE_URL": "http://ollama:11434"}
    for name in ("POSTGRES_PASSWORD", "MIGRATION_PASSWORD", "APP_DB_PASSWORD",
                 "MCP_DB_PASSWORD", "TICKET_DB_PASSWORD", "MCP_SERVICE_SECRET"):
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
        f.write("\n".join(lines) + "\n")
    print("Created .env. Add the selected provider key locally before live use.")


if __name__ == "__main__":
    main()
