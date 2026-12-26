"""Exercise the host launcher without requiring Docker or changing the checkout."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
for script in (root / "tests").glob("*.sh"):
    if b"\r" in script.read_bytes():
        sys.exit(f"Unexpected CRLF in {script.name}")

with tempfile.TemporaryDirectory() as temp:
    repo = Path(temp) / "Help the HR"
    models = Path(temp) / "User Models"
    (repo / "_tools").mkdir(parents=True)
    for file in ("_tools/init_demo.py", ".env.example", "start.py"):
        shutil.copyfile(root / file, repo / file)
    cmd = [sys.executable, "-I", str(repo / "_tools/init_demo.py"), "--local",
           "--models", str(models), "--port", "18912"]
    subprocess.run(cmd, check=True)
    target = repo / ".env"
    original = target.read_bytes()
    values = dict(line.split("=", 1) for line in target.read_text(encoding="utf-8").splitlines()
                  if line and not line.startswith("#"))
    assert values["HELPDESK_MODELS"] == "'" + models.resolve().as_posix() + "'"
    assert values["APP_PORT"] == "18912" and values["MODEL_PROVIDER"] == "local"
    assert values["COMPOSE_PROJECT_NAME"].startswith("helpdesk-")
    assert all((models / subdir).is_dir() for subdir in ("ollama", "whisper"))
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert target.read_bytes() == original
    if os.name == "posix":
        assert not target.stat().st_mode & 0o077
    sys.path.insert(0, str(repo))
    import start
    os.environ.update(COMPOSE_PROJECT_NAME="other", APP_PORT="1234", MODEL_PROVIDER="ollama")
    assert not {"APP_PORT", "MODEL_PROVIDER", "COMPOSE_PROJECT_NAME"} & start.clean_environment().keys()
print("Host setup and line endings passed")
