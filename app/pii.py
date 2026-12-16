"""Contact redaction shared by ingestion and release."""
import re

DIGITS = dict(zip("zero one two three four five six seven eight nine".split(), "0123456789"))
DIGITS["oh"] = "0"
WORD = r"\b(?:" + "|".join(DIGITS) + r")\b"
DIGIT = rf"(?:\d+|{WORD})"

# Match a whole address before interpreting its local part as a phone or employee.
EMAIL_OR_ID = re.compile(
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+|\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
PART = re.compile(rf"\b(?:(double|triple)\s+)?({DIGIT})(?:\b|(?=x\d))", re.I)
GAP = re.compile(r"[\s,().\u200b\u2010-\u2015-]+")
PAUSE = re.compile(r"[\s,]+(?:um+|uh+)[\s,]+", re.I)
PREFIX = re.compile(r"(?:\+\s*)?(?:\(\s*)?$")
EXTENSION = re.compile(rf"\s*(?:ext\.?|extension|x)\s*:?\s*{DIGIT}(?:\s+{DIGIT})*", re.I)
QUANTITY = re.compile(r"\s+(?:days?|hours?|weeks?|months?|years?)\b", re.I)
YEARS = re.compile(r"(?:19|20)\d{2}(?:\s*[,–-]\s*(?:19|20)\d{2})+")
MULTIPLIER = {"double": 2, "triple": 3}
ONLY_DIGITS = re.compile(r"\d+(?:\s+\d+)*")


def mask_phones(text: str) -> str:
    """Count digit runs, including mixed speech, without relying on a prefix list."""
    if len(text) < 7:
        return text
    if ONLY_DIGITS.fullmatch(text) and sum(c.isdecimal() for c in text) >= 7:
        return "[redacted]"
    pieces = []
    cursor = start = end = count = 0

    def flush():
        nonlocal cursor
        if count < 7:
            return
        # Keep explicit policy year ranges, but never exempt phone-labelled runs.
        if YEARS.fullmatch(text, start, end) and re.search(
                r"\b(?:years?|polic(?:y|ies)|leave)\s+(?:for\s+)?$", text[:start], re.I):
            return
        extension = EXTENSION.match(text, end)
        pieces.extend((text[cursor:start], "[redacted]"))
        cursor = extension.end() if extension else end

    for part in PART.finditer(text):
        if part.start() < cursor:
            continue
        gap = text[end:part.start()]
        joined = count and (gap == " " or GAP.fullmatch(gap) or PAUSE.fullmatch(gap))
        # A separate quantity can follow a complete phone. Periods alone can be pauses.
        if not joined or (count >= 7 and gap.strip() in (".", ",")
                          and QUANTITY.match(text, part.end())):
            flush()
            count = 0
            if part.start() < cursor:
                continue
            start = PREFIX.search(text, max(cursor, part.start() - 16), part.start()).start()
        repeat, value = part.groups()
        multiplier = MULTIPLIER[repeat.lower()] if repeat else 1
        count += multiplier * (len(value) if value.isdecimal() else 1)
        end = part.end()
    flush()
    if not pieces:
        return text
    pieces.append(text[cursor:])
    return "".join(pieces)
