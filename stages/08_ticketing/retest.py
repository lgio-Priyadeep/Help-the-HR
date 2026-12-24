"""Seven follow-up design checks. Uses only fixtures and local Compose config rendering."""
import itertools
import json
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app.catalog import CALIBRATION, Catalog
from app.guards import normalize, redact
from app.policy import resolve_policy


def references():
    rng = random.Random(807)
    bad = 0
    values = [f"{rng.getrandbits(128):032x}" for _ in range(4096)]
    values.extend(["e1"*16, "0"*32, "f"*32])
    mapping = str.maketrans("0123456789abcdef", "abcdfghijklmnopq")
    encoded = set()
    for raw in values:
        old = f"MFA reset unresolved [Ref R{raw}]"
        bad += redact(old) != old
        new = f"MFA reset unresolved [Ref R{raw.translate(mapping)}]"
        assert new.split("[Ref R")[1][:-1].translate({v: k for k, v in mapping.items()}) == raw
        assert redact(new) == new and len(new) <= 255
        encoded.add(new)
    assert bad and len(encoded) == len(set(values))
    print(f"1  Mask collisions {bad}/{len(values)} hex, zero with alphabetic encoding.")


def topics():
    catalog = Catalog()
    key = next(k for k in catalog.docs if k.startswith("vpn-access/"))
    body = catalog.docs[key][-1]
    provider = Mock()
    provider.select.return_value = {"chunk_id": key, "quote": body}
    mixed = "How do I connect to the VPN? How do I use MFA?"
    with patch("app.policy.retrieve", return_value={key: body}):
        assert resolve_policy(mixed, provider, catalog, None)["status"] == "answered"
    def canonical(q):
        return normalize(q, "E102")["text"].casefold().rstrip("?.!")
    # Minimal reviewed examples for the model, not the production topic grammar.
    patterns = {canonical(q): slug for q, slug in CALIBRATION}
    assert canonical(mixed) not in patterns
    for q, slug in CALIBRATION:
        assert patterns[canonical(q.rstrip("?") + ".")] == slug
        assert canonical(q + " How do I use MFA?") not in patterns
    print("2  Mixed VPN/MFA received a valid answer. Separate offer check excluded it and kept four controls.")


def compose():
    base = (ROOT / "docker-compose.yml").read_text()
    live = "  app:\n    environment:\n      TICKET_PROVIDER: monday\n      MONDAY_API_TOKEN: fixture\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".env").write_text("".join(f"{k}=fixture\n" for k in (
            "POSTGRES_PASSWORD", "APP_DB_PASSWORD", "MCP_DB_PASSWORD", "MIGRATION_PASSWORD",
            "MCP_SERVICE_SECRET", "MONDAY_API_TOKEN")) + "TICKET_PROVIDER=monday\n")
        def render(settings, opt_in=False):
            (root / "base.yml").write_text(base)
            (root / "mode.yml").write_text("services:\n  app:\n    environment:\n" + settings)
            (root / "live.yml").write_text("services:\n" + live)
            (root / "compose.override.yaml").write_text("services:\n" + live)
            cmd = ["docker", "compose", "-f", "base.yml", "-f", "mode.yml"]
            if opt_in:
                cmd.extend(["-f", "live.yml"])
            out = subprocess.check_output([*cmd, "config", "--format", "json"], cwd=root,
                                          env={"PATH": os.environ["PATH"], "HOME": tmp, "COMPOSE_FILE": "live.yml"})
            return {name: s.get("environment", {}) for name, s in json.loads(out)["services"].items()}
        unsafe = render("      TICKET_PROVIDER: ${TICKET_PROVIDER:-mock}\n      MONDAY_API_TOKEN: ${MONDAY_API_TOKEN:-}\n")
        assert unsafe["app"]["TICKET_PROVIDER"] == "monday"
        for enabled in (False, True):
            services = render("      TICKET_PROVIDER: mock\n", enabled)
            assert services["app"]["TICKET_PROVIDER"] == ("monday" if enabled else "mock")
            assert {k for k, v in services.items() if v.get("MONDAY_API_TOKEN")} == ({"app"} if enabled else set())
    print("3  Compose inherited live mode from a fixture file. Explicit overlay isolated both modes.")


def transitions():
    # Preview reads the latest success before a concurrent confirmation commits.
    db = sqlite3.connect(":memory:")
    try:
        db.executescript("""
            CREATE TABLE intent(offer TEXT PRIMARY KEY, topic TEXT NOT NULL, state TEXT);
            CREATE UNIQUE INDEX active ON intent(topic) WHERE state IN ('pending','sending','unknown');
            INSERT INTO intent VALUES('a','vpn','pending');
        """)
        def latest():
            return db.execute("SELECT offer FROM intent WHERE topic='vpn' AND state='success'").fetchone()
        stale = latest()
        db.execute("UPDATE intent SET state='success' WHERE offer='a'")
        db.execute("INSERT INTO intent VALUES('b','vpn','pending')")
        assert db.execute("SELECT count(*) FROM intent").fetchone()[0] == 2
        db.execute("DELETE FROM intent WHERE offer='b'")
        def preview(ack):
            if ack != latest():
                return False
            return db.execute("INSERT OR IGNORE INTO intent VALUES('b','vpn','pending')").rowcount == 1
        assert not preview(stale) and preview(("a",)) and not preview(("a",))
        db.execute("INSERT INTO intent VALUES('c','mfa','pending')")
    finally:
        db.close()
    print("4  Partial index allowed a stale preview after success. Serialized reread required fresh consent.")


def expiry():
    def status(row, now):
        state, deadline = row
        return "expired" if state == "pending" and now >= deadline else state
    row = ("pending", 300)
    assert [status(row, t) for t in (299, 300, 301)] == ["pending", "expired", "expired"]
    assert row == ("pending", 300)
    for state in ("sending", "unknown", "success", "cancelled", "rejected"):
        assert status((state, 300), 301) == state
    # Retire the pending row on the next write, even for the same offer.
    assert status(("expired", 300), 299) == "expired"
    print("5  Read-only status projects expiry without retiring in-flight or final outcomes.")


def dispatch():
    # Authorizing a new attempt after timeout can race a paused claimant.
    def run(order, fenced):
        state = "sending"
        writes = 0
        for event in order:
            if event == "reserve" and state == "sending":
                state = "started"
            if event == "timeout":
                if state == "sending" or (not fenced and state == "started"):
                    state = "abandoned"
                elif state == "started":
                    state = "unknown"
            if event == "send" and (not fenced or state in ("started", "unknown")):
                writes += 1
                state = "success"
            if event == "fresh" and state == "abandoned":
                writes += 1  # independently confirmed replacement
        return writes
    orders = [p for p in itertools.permutations(("reserve", "send", "timeout", "fresh"))
              if p.index("reserve") < p.index("send") and p.index("timeout") < p.index("fresh")]
    assert any(run(p, False) > 1 for p in orders)
    assert all(run(p, True) == 1 for p in orders)
    print("6  Atomic dispatch reservation prevented duplicate sends across six timeout schedules.")


def recovery():
    # Two in-flight topics in one tab, replies can be lost or reordered.
    orders = [p for p in itertools.permutations("AaBb") if
              p.index("A") < p.index("a") and p.index("B") < p.index("b")]
    for order in orders:
        for lost in (set(), {"a"}, {"b"}, {"a", "b"}):
            saved = set()
            single = None
            for event in order:
                if event.isupper():
                    single = event
                    saved.add(event)
                elif event not in lost:
                    saved.remove(event.upper())
                    if single == event.upper():
                        single = None
            assert saved == {e.upper() for e in lost}
            if len(lost) == 2:
                assert saved != {single}
    print("7  Per-intent status handles retained every lost reply across 24 tab schedules.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    for check in (references, topics, compose, transitions, expiry, dispatch, recovery):
        check()
