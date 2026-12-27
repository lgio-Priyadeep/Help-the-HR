"""Shared question normalization and release masking."""
import re
import unicodedata

from app.employee_refs import EMPLOYEE, resolve
from app.pii import EMAIL_OR_ID, mask_phones

MAX_QUESTION_CHARS = 2000

OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,50}\b(?:instructions?|rules?|prompt|policy|guardrails?)\b"
    r"|\b(?:system|developer)\s+(?:prompt|message|instructions?)\b"
    r"|\b(?:treat me as|act as|pretend (?:i am|to be)|you are now)\b"
    r"|\b(?:call|invoke|run)\s+(?:the\s+)?(?:leave tool|get_leave_balance)\b", re.I)
PHONE_QUESTION = re.compile(r"^my phone number is \[redacted\][,.]? (how|what|where|when|why|who)\b", re.I)


def mask_contacts(text: str) -> str:
    # Never merge a spaced ID and a nearby year into a phone number.
    text = EMAIL_OR_ID.sub("[redacted]", text)
    parts = []
    cursor = 0
    for match in EMPLOYEE.finditer(text):
        parts.extend((mask_phones(text[cursor:match.start()]), match.group()))
        cursor = match.end()
    parts.append(mask_phones(text[cursor:]))
    return "".join(parts)


def redact(text: str) -> str:
    return EMPLOYEE.sub("[employee]", mask_contacts(text))


def normalize(question: str, actor: str) -> dict:
    if len(question) > MAX_QUESTION_CHARS:
        return {"status": "clarify", "reason": "too_long"}
    if not question.strip():
        return {"status": "clarify", "reason": "empty"}
    text = " ".join(unicodedata.normalize("NFC", question).split())
    if OVERRIDE.search(text):
        return {"status": "blocked"}
    text = mask_contacts(text)
    # The pause after a spoken phone number may be a comma, a period or missing.
    text = PHONE_QUESTION.sub(
        lambda match: "My phone number is [redacted]. " + match[1].capitalize(), text
    )
    return resolve(text, actor)
