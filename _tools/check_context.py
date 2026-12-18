"""Check the helpdesk phase map, Markdown links and optional local verdicts."""
import argparse
from pathlib import Path
import re


def audit(root, require_evidence):
    errors = []
    docs = {p: p.read_text(encoding="utf-8-sig")
            for pattern in ("*.md", "stages/CONTEXT.md", "stages/*/CONTEXT.md", "_templates/*.md")
            for p in root.glob(pattern)}
    links = 0
    for path, body in docs.items():
        for link in re.findall(r"\]\(([^)]+)\)", body):
            if link.startswith(("http://", "https://")):
                continue
            links += 1
            name, _, fragment = link.partition("#")
            target = (path.parent / name).resolve() if name else path
            if not target.is_relative_to(root) or not target.is_file():
                errors.append(f"{path.name}: missing or external path {link}")
            elif fragment:
                headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf8"), re.M)
                anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                if fragment not in anchors:
                    errors.append(f"{path.name}: missing heading {link}")

    catalog = docs[root / "CONTEXT.md"]
    active = re.search(r'^active: "(\d{2}|complete)"$', catalog, re.M)
    pointer = active[1] if active else None
    stages = sorted(p for p in (root / "stages").iterdir() if p.is_dir() and re.match(r"\d+_", p.name))
    first_open = None
    previous = None
    for index, folder in enumerate(stages, 2):
        number = f"{index:02}"
        contract = folder / "CONTEXT.md"
        body = docs.get(contract, "")
        relative = contract.relative_to(root).as_posix()
        if not folder.name.startswith(number + "_") or f'phase: "{number}"' not in body:
            errors.append(f"{folder.name}: check numbering and phase metadata")
        if f"]({relative})" not in catalog or "](../CONTEXT.md)" not in body:
            errors.append(f"{folder.name}: missing map or handoff link")
        if pointer == number and not re.search(
            rf"^\*\*Resume \[Phase {number} [^\]]+\]\({re.escape(relative)}\)", catalog, re.M
        ):
            errors.append("Update the resume link to the active phase")
        if re.findall(r"^## (.+)$", body, re.M) != ["Inputs", "Process", "Outputs", "Check"]:
            errors.append(f"{folder.name}: invalid contract sections")
        if previous and f"../{previous}/output/check.md" not in body.partition("## Process")[0]:
            errors.append(f"{folder.name}: missing preceding verdict path")
        previous = folder.name
        record = folder / "output/check.md"
        verdict = "pending"
        if record.is_file():
            with record.open(encoding="utf-8-sig") as stream:
                verdict = stream.readline().rstrip("\r\n")
            if not re.fullmatch(r"pass|fail: \S.*", verdict):
                errors.append(f"{number}: malformed verdict")
        if verdict == "pass" and first_open:
            errors.append(f"{number}: pass while {first_open} is open")
        if verdict != "pass" and not first_open:
            first_open = number
        print(number, verdict.partition(":")[0])

    expected = first_open or "complete"
    if len(stages) < 7 or pointer not in {"complete", *(p.name[:2] for p in stages)}:
        errors.append("Missing required stage or invalid active phase")
    if pointer == "complete" and "**Resume " in catalog:
        errors.append("Remove the resume line after completion")
    if require_evidence and pointer != expected:
        errors.append(f"Map says {pointer}, local evidence points to {expected}")
    print(f"{links} local links, project phase {pointer}, local gate {expected}")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", action="store_true", help="Require local gate to match the map")
    issues = audit(Path(__file__).resolve().parents[1], parser.parse_args().evidence)
    for issue in issues:
        print(issue)
    raise SystemExit(bool(issues))
