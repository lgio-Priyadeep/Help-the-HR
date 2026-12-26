"""Offline routing and topic vectors for the reviewed policy catalog."""
import re
from functools import lru_cache

from app.catalog import Catalog
from app.policy import LEAVE, PERSONAL, SCOPE, applies


@lru_cache(maxsize=1)
def catalog():
    return Catalog()


def route(text):
    if LEAVE.search(text) and (PERSONAL.search(text) or re.search(r"\bavailable\b", text, re.I)):
        return {"intent": "leave"}
    if LEAVE.search(text) or SCOPE.search(text.replace("[employee]", "")):
        return {"intent": "policy"}
    return {"intent": "refusal"}


def embed(text, document):
    # Stable dimensions per catalog, with the last slot reserved for no match.
    # Document identity avoids misclassifying the VPN instructions as MFA.
    c = catalog()
    if len(c.ids) >= 768:
        raise ValueError("Too many sections for the local topic index")
    # MFA is a step in VPN sign-in. Counting it as a separate topic drops
    # the cosine score below the cutoff even for a covered VPN question.
    if not document and re.search(r"\b(?:vpn|virtual private network)\b", text, re.I):
        text = re.sub(r"\b(?:with|using|through) (?:sso and )?mfa\b", "", text, flags=re.I)
    values = [0.] * 768
    for index, key in enumerate(c.ids):
        slug, *_, body = c.docs[key]
        pattern = c.manifest[slug]["topic"]
        if (text == body if document else re.search(r"\b(?:" + pattern + r")\b", text, re.I)):
            values[index] = 1.
    if not any(values):
        if document:
            raise ValueError("Unknown local document")
        values[-1] = 1.
    return values


def select(text, passages):
    c = catalog()
    matches = [key for key in passages if applies(text, c.manifest[c.docs[key][0]])]
    if len(matches) != 1:
        return {"chunk_id": "", "quote": ""}
    key, = matches
    return {"chunk_id": key, "quote": passages[key]}
