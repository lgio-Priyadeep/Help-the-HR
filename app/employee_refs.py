"""Resolve leave subjects separately from the person asking the question."""
import re

from app.pii import DIGIT, DIGITS, WORD

# Reserve the entire span, including malformed suffixes, until validation.
EMPLOYEE = re.compile(
    rf"\b(?:\w*e(?=\d)|e\s+){DIGIT}(?:(?:\s+|[-/]){DIGIT})*\w*", re.I)
INCOMPLETE = re.compile(rf"\be\b(?!\s+{DIGIT})", re.I)
# A misheard initial must never turn an uncertain reference into self service.
ID_CONTEXT = re.compile(r"\b(?:employees?|leaves?|pto|vacation|balances?)\b", re.I)
UNCLEAR_ID = re.compile(
    rf"\b[a-df-z](?:[ -]?\d{{3}}|\d[ -]\d[ -]\d|(?:[ -](?:\d|{WORD})){{3}})\b", re.I)
DIGIT_WORD = re.compile(WORD, re.I)
TOPIC = re.compile(r"\b(?:leave|pto|vacation|balances?)\b", re.I)
UNCERTAIN = re.compile(
    r"\b(?:his|her|their|my (?:manager|colleague|team|coworker)['’]s) "
    r"(?:(?:remaining|annual|available|paid|casual|earned|sick|unpaid) )*(?:leave|pto|vacation|balances?)\b"
    r"|\b(?:our|your) (?:(?:remaining|annual|available|paid|leave|pto|vacation) )*balances?\b"
    r"|\b(?:for|and|or) (?:him|her|them|us|(?:my|his|her|their|the) "
    r"(?:manager|colleague|team|coworker|other employee))\b"
    r"|\bemployee\s+(?:id\s+)?\d+\b", re.I)
SELF = re.compile(
    r"\bmy (?:(?:own|remaining|unused|available|current|annual|earned|casual|paid|personal|sick|parental|bereavement|unpaid) )*(?:leave|balances?|pto|vacation)\b"
    r"|\b(?:leave|pto|vacation|balances?)(?: days)?(?: is| are)?(?: left| remaining| available)? "
    r"for (?:me|myself)\b"
    r"|\b(?:leave|pto|vacation|balances?)(?: days)? (?:do i have|have i got|can i use)\b"
    r"|\b(?:compare|and|or|with|versus|for) mine\b", re.I)
# Match a coordinated subject, not the recipient in "show me the balance for ...".
CONJUNCTION = r"(?:and(?: also)?|or|as well as|along with|together with|versus|vs\.?|&|,)"
PRONOUN = r"\b(?:i|me|myself|mine)\b"
JOINT = re.compile(
    rf"(?:{PRONOUN}\s*{CONJUNCTION}\s*\[employee\]"
    rf"|\[employee\](?:['’]s)?\s*{CONJUNCTION}\s*{PRONOUN})", re.I)


def leave_terms(text):
    # Use PTO for matching only. The displayed transcript retains the original words.
    return re.sub(r"\b(?:paid )?time[ -]off\b", "pto", text, flags=re.I)


def resolve(text: str, actor: str) -> dict:
    if INCOMPLETE.search(text) or (ID_CONTEXT.search(leave_terms(text)) and UNCLEAR_ID.search(text)):
        return {"status": "clarify"}
    targets = set()
    for match in EMPLOYEE.finditer(text):
        raw = DIGIT_WORD.sub(lambda m: DIGITS[m.group().lower()], match.group())
        employee = raw.replace(" ", "").upper()
        if not re.fullmatch(r"E[0-9]{3}", employee):
            return {"status": "clarify"}
        targets.add(employee)

    safe = EMPLOYEE.sub("[employee]", text)
    for sentence in re.split(r"(?<=[.!?])\s+", leave_terms(safe)):
        if TOPIC.search(sentence):
            if UNCERTAIN.search(sentence):
                return {"status": "clarify"}
            if SELF.search(sentence) or (targets and JOINT.search(sentence)):
                targets.add(actor)
    if len(targets) > 1:
        return {"status": "clarify"}
    target = next(iter(targets), None)
    if target and target != actor:
        return {"status": "blocked"}
    return {"text": safe, "target": target}
