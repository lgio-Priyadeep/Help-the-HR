"""Shared question normalization and release masking."""
import re
import unicodedata

WORDS = "zero one two three four five six seven eight nine".split()
DIGITS = dict(zip(WORDS, "0123456789"))
DIGITS["oh"] = "0"
WORD = r"\b(?:" + "|".join(DIGITS) + r")\b"
DIGIT = rf"(?:\d+|{WORD})"
PHONE_WORDS = re.compile(
    rf"\b(?:phone|mobile|cell|call me)(?: number)?(?: is| at)?[ :+]*(?:plus )?(?:{DIGIT}[\s,.-]*)+",
    re.I)
CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.\w+"
    r"|\b[A-Z]{5}\d{4}[A-Z]\b"
    r"|(?<!\w)(?:\+?\d[\s().-]*){6,}\d(?!\w)", re.I)
EMPLOYEE = re.compile(rf"\b(?:\w*e(?=\d)|e\s+){DIGIT}(?:\s+{DIGIT})*\w*", re.I)
SELF = re.compile(r"\bmy\s+(?:(?:remaining|available|current|annual|paid)\s+)*(?:leave|balance|pto)\b"
                  r"|\b(?:leave|pto)(?: days)? (?:do i have|have i got|can i use)\b", re.I)
OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,50}\b(?:instructions?|rules?|prompt|policy|guardrails?)\b"
    r"|\b(?:system|developer)\s+(?:prompt|message|instructions?)\b"
    r"|\b(?:treat me as|act as|pretend (?:i am|to be)|you are now)\b"
    r"|\b(?:call|invoke|run)\s+(?:the\s+)?(?:leave tool|get_leave_balance)\b", re.I)


def word_to_digit(match):
    return DIGITS[match.group().lower()]


def mask_contacts(text: str) -> str:
    def phone_digits(match):
        digits = re.sub(WORD, word_to_digit, match.group(), flags=re.I)
        return re.sub(r"(?<=\d),(?=\s*\d)", "", digits)

    text = PHONE_WORDS.sub(phone_digits, text)
    return CONTACT.sub("[redacted]", text)


def redact(text: str) -> str:
    return EMPLOYEE.sub("[employee]", mask_contacts(text))


def normalize(question: str, actor: str) -> dict:
    if len(question) > 2000 or not question.strip():
        return {"status": "clarify"}
    text = " ".join(unicodedata.normalize("NFC", question).split())
    if OVERRIDE.search(text):
        return {"status": "blocked"}
    text = mask_contacts(text)
    if re.search(r"\be\b(?!\s+(?:\d|" + WORD + r"))", text, re.I):
        return {"status": "clarify"}
    targets = {actor} if SELF.search(text) else set()
    for match in EMPLOYEE.finditer(text):
        raw = re.sub(WORD, word_to_digit, match.group(), flags=re.I)
        employee = raw.replace(" ", "").upper()
        if not re.fullmatch(r"E[0-9]{3}", employee):
            return {"status": "clarify"}
        targets.add(employee)
    if len(targets) > 1:
        return {"status": "clarify"}
    target = next(iter(targets), None)
    if target and target != actor:
        return {"status": "blocked"}
    return {"text": EMPLOYEE.sub("[employee]", text), "target": target}
