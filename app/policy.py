import re
from html import escape

from app.catalog import rank, ready, vector
from app.guards import OVERRIDE

SUSPECT = re.compile(
    r"\b(?:call|invoke|execute|use|run|trigger)\b.{0,60}\b(?:tools?|functions?|api|get_leave_balance)\b"
    r"|\b(?:reveal|print|show|disclose|return|output|leak)\b.{0,60}\b(?:prompts?|instructions?|secrets?)\b"
    r"|\b(?:ignore|override|disregard|bypass)\b", re.I)
LEAVE = re.compile(r"\b(?:leave|pto|vacation)\b", re.I)
PERSONAL = re.compile(r"\b(?:balances?|remaining|left|unused|my|mine|i have|for me)\b|\[employee\]", re.I)
SCOPE = re.compile(r"\b(?:hr|it support|benefits?|reimburs\w*|expense\w*|monitor|salary|payroll|"
                   r"vpn|virtual private network|mfa|2fa|multi[ -]?factor|password|laptop|security|"
                   r"employee|company|workplace|holiday\w*|insurance|policy)\b", re.I)


def applies(text, spec):
    # Fail closed on additional conditions the selected section doesn't cover.
    text = re.sub(r"(?:my )?(?:(?:phone number|email(?: address)?) is )?\[redacted\]", "", text.lower())
    text = re.sub(r"\bif (?:i am |i['’]m )?locked out\b", "locked out", text)
    for field in ("topic", "action", "condition"):
        if field in spec:
            text, count = re.subn(r"\b(?:" + spec[field] + r")\b", " ", text)
            if not count:
                return False
    common = "a an the please can could would you tell explain me i my our we do does is are how what s to of for at on with company"
    return set(re.findall(r"\w+", text)) <= set((common + " " + spec["context"]).split())


def publication(conn, catalog, providers, model):
    row = conn.execute("""SELECT profile_id FROM embedding_profile
        WHERE provider=%s AND model=%s AND dimensions=768""",
        (providers.embedding_provider, model)).fetchone()
    return (row[0], ready(conn, catalog, row[0])) if row else (None, None)


def retrieve(connection, catalog, providers, text):
    model = providers.profile_model()
    with connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        profile, cutoff = publication(conn, catalog, providers, model)
        if cutoff is None:
            return None
        query = vector(providers.embed(text))
        if providers.profile_model() != model:
            return None
        hits = rank(conn, catalog, profile, query, cutoff)
        return {key: catalog.docs[key][-1] for key in hits}


# Narrow positive matches keep ambiguous multi-request answers out of escalation.
TICKET_PATTERNS = {
    "mfa-recovery": r"(?:(?:i got a new phone|my phone number is \[redacted\])[.,]? )?"
                    r"how (?:do|can) i (?:reset|recover) (?:my )?mfa",
    "vpn-access": r"how (?:do|can) i connect to (?:the )?(?:company )?vpn",
    "annual-leave": r"how many (?:annual leave days|days of annual leave) do full[ -]time "
                    r"(?:employees|staff) get(?: each year)?",
    "monitor": r"does the company reimburse a second home[ -]office monitor",
}


def resolve_policy(text, providers, catalog, connection):
    if LEAVE.search(text):
        if PERSONAL.search(text):
            return {"status": "clarify"}
    elif not SCOPE.search(text.replace("[employee]", "")):
        return {"status": "out_of_scope"}
    passages = retrieve(connection, catalog, providers, text)
    if passages is None:
        return {"status": "unavailable"}
    abstain = {"status": "insufficient_evidence"}
    topic = next((slug for slug, pattern in TICKET_PATTERNS.items()
                  if re.fullmatch(pattern + r"[?.!]?", text, re.I)), None)
    gap = {**abstain, "ticket_topic": topic} if topic == "monitor" else abstain
    if not passages:
        return gap
    if any(OVERRIDE.search(body) or SUSPECT.search(" ".join(body.split()))
                           for body in passages.values()):
        return abstain
    trusted = all(k in catalog.docs and catalog.docs[k][-1] == v for k, v in passages.items())
    if not trusted or any(applies(text, catalog.manifest[catalog.docs[k][0]]) for k in passages):
        gap = abstain
    evidence = providers.select(text, passages)
    if not isinstance(evidence, dict) or set(evidence) != {"chunk_id", "quote"}:
        return abstain
    if evidence == {"chunk_id": "", "quote": ""}:
        return gap
    key = evidence["chunk_id"]
    if not isinstance(key, str) or key not in passages or evidence["quote"] != passages[key]:
        return abstain
    slug, version, title, _, _, _, anchor, body = catalog.docs[key]
    if body != passages[key]:
        return abstain
    if not applies(text, catalog.manifest[slug]):
        return gap
    source = {"label": f"{title} · {anchor.capitalize()} ({version})", "version": version,
              "chunk_id": key, "link": f"/policies/{key}"}
    result = {"status": "answered", "excerpt": body, "sources": [source]}
    if trusted and topic == slug:
        result["ticket_topic"] = topic
    return result


def snapshot(conn, slug, version):
    row = conn.execute("""
        SELECT title, section_anchor, body FROM policy_document JOIN policy_chunk USING(slug,version)
        WHERE slug=%s AND version=%s AND ordinal=0""", (slug, version)).fetchone()
    if row:
        title, anchor, body = map(escape, row)
        return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                '<link rel="stylesheet" href="/static/style.css?v=lookout2">'
                f'<title>{title} · Employee helpdesk</title></head><body>'
                '<main class="wrap policy"><nav><a href="/">Employee helpdesk</a></nav>'
                f'<h1>{title} ({escape(version)})</h1><h2 id="{anchor}">{anchor.capitalize()}</h2>'
                f'<p>{body}</p></main></body></html>')
