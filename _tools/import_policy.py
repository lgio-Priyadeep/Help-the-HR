"""Validate a reviewed Markdown file and append an immutable handbook version."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import shutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.handbook import Handbook, parse


def ingest(root, slug, version, text):
    parse(slug, version, text)
    old = Handbook(root).live.get(slug)
    if old and int(version[1:]) <= int(old.version[1:]):
        raise ValueError("Choose a higher version. Existing citations must stay intact.")
    with TemporaryDirectory() as tmp:
        test = Path(tmp) / "policies"
        shutil.copytree(root, test)
        (test / slug).mkdir(exist_ok=True)
        (test / slug / (version + ".md")).write_text(text, encoding="utf-8")
        Handbook(test)
    (root / slug).mkdir(exist_ok=True)
    with (root / slug / (version + ".md")).open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("version")
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        ingest(ROOT / "policies", args.slug, args.version, args.source.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Added a version. Rebuild with start.py to publish it.")
