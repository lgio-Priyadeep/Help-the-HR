"""One reviewed Markdown section per policy. Shared by serving and ingestion."""
import hashlib
import json
import math
from array import array
from pathlib import Path

from app.guards import normalize

ROOT = Path(__file__).resolve().parents[1] / "policies"
# pgvector cosine accumulates squared components in float32. Keep the
# squared norm in its normal range with room for rounding near overflow.
MIN_VECTOR_NORM = 2.0 ** -63
MAX_VECTOR_NORM = 2.0 ** 63
CALIBRATION = [
    ("How many annual leave days do full-time employees get?", "annual-leave"),
    ("How do I connect to the company VPN?", "vpn-access"),
    ("I got a new phone. How do I reset MFA?", "mfa-recovery"),
    ("My phone number is +1 202-555-0147. How do I reset MFA?", "mfa-recovery"),
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Catalog:
    def __init__(self, root=ROOT, algorithm="1"):
        self.docs = {}
        manifest = json.loads((root / "manifest.json").read_text())
        sections = {}
        for slug, spec in sorted(manifest.items()):
            version, anchor = spec["version"], spec["anchor"]
            path = f"{slug}/{version}.md"
            raw = (root / path).read_bytes().replace(b"\r\n", b"\n")
            title, heading, body = raw.decode().strip().split("\n\n")
            if not title.startswith("# ") or heading != "## " + anchor.capitalize() or not body:
                raise ValueError("Invalid policy section")
            key = sections[slug] = f"{slug}/{version}#{anchor}"
            self.docs[key] = (slug, version, title[2:], spec["domain"], path, sha(raw), anchor, body)
        self.ids = sorted(self.docs)
        self.manifest = manifest
        self.queries = [(normalize(q, "E102")["text"], sections[slug]) for q, slug in CALIBRATION]
        self.digest = sha(json.dumps([algorithm, manifest, self.docs, self.queries],
                                     sort_keys=True, separators=(",", ":")).encode())


def vector(values):
    if len(values) != 768 or any(type(x) not in (float, int) for x in values):
        raise ValueError("Expected 768 numbers")
    stored = array("f", values)
    norm = math.hypot(*stored)
    if not MIN_VECTOR_NORM <= norm <= MAX_VECTOR_NORM:
        raise ValueError("Vector norm is outside the cosine scoring range")
    return str(stored.tolist())


def ready(conn, catalog, profile):
    row = conn.execute("""
        SELECT cutoff FROM policy_publication p
        WHERE profile_id = %s AND digest = %s AND chunk_ids = %s
        AND cardinality(chunk_ids) = (
            SELECT count(*) FROM policy_embedding e
            WHERE e.profile_id = p.profile_id AND e.chunk_id = ANY(p.chunk_ids)
            AND vector_norm(e.embedding) BETWEEN %s AND %s)
    """, (profile, catalog.digest, catalog.ids, MIN_VECTOR_NORM, MAX_VECTOR_NORM)).fetchone()
    if row and -1 <= row[0] <= 1:
        return row[0]


def rank(conn, catalog, profile, query, cutoff=None):
    rows = conn.execute("""
        SELECT chunk_id, 1 - (embedding <=> %s::vector) AS score
        FROM policy_embedding WHERE profile_id = %s AND chunk_id = ANY(%s)
        ORDER BY score DESC, chunk_id LIMIT 3
    """, (query, profile, catalog.ids)).fetchall()
    if any(not math.isfinite(score) for _, score in rows):
        raise ValueError("Invalid cosine score")
    return {key: score for key, score in rows if cutoff is None or score >= cutoff}
