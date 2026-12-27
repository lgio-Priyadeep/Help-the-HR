"""Self-service admission, bounded MCP transport and strict response validation."""
import asyncio
import logging
import os
import re
from datetime import datetime, timezone
from decimal import Decimal

import httpx

from app.deadline import remaining
from app.employee_refs import leave_terms
from app.policy import LEAVE, SCOPE, strip_thanks

# fromisoformat accepts arbitrary date/time separators and normalizes out-of-range
# offset minutes. Check the time and offset syntax before parsing the timestamp.
ISO_TIME = re.compile(r"T[0-9]{2}(?:(?::[0-9]{2}){1,2}|[0-9]{2}(?:[0-9]{2})?)?"
                      r"(?:[.,][0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3])(?::?[0-5][0-9])?)\Z")


def make_lookup():
    secret = os.environ.get("MCP_SERVICE_SECRET", "").strip()
    if not secret:
        raise ValueError("Set MCP_SERVICE_SECRET")
    # Keep protocol diagnostics from logging employee data in responses or errors.
    logging.getLogger("mcp").setLevel(logging.CRITICAL)

    async def call(actor, target, year):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        headers = {"Authorization": "Bearer " + secret}
        async with asyncio.timeout(remaining(8)), httpx.AsyncClient(headers=headers, timeout=5, trust_env=False) as http:
            async with streamable_http_client("http://mcp:8001/mcp", http_client=http) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    result = await session.call_tool("get_leave_balance", {
                        "actor": actor, "target": target, "year": year})
                    return result.model_dump(by_alias=True, exclude_none=True)

    return lambda actor, target, year: asyncio.run(call(actor, target, year))


def validate(envelope, year):
    failed = {"status": "unavailable"}
    if (not isinstance(envelope, dict) or "error" in envelope
            or envelope.get("isError", False) is not False):
        return failed
    data = envelope.get("structuredContent")
    if data == {"status": "denied"}:
        return {"status": "blocked"}
    if data == {"status": "missing"}:
        return {**failed, "reason": "missing"}
    if not isinstance(data, dict) or set(data) != {"status", "year", "remaining_days", "updated_at"}:
        return failed
    days, stamp = data["remaining_days"], data["updated_at"]
    if (data["status"] != "ok" or type(data["year"]) is not int or data["year"] != year
            or type(days) not in (int, float, Decimal) or not isinstance(stamp, str)
            or not ISO_TIME.search(stamp)):
        return failed
    days = Decimal(str(days))
    try:
        updated = datetime.fromisoformat(stamp)
    except ValueError:
        return failed
    if not days.is_finite() or days < 0 or updated.utcoffset() is None:
        return failed
    amount = format(days.normalize(), "f")
    unit = "day" if days == 1 else "days"
    return {"status": "answered", "excerpt": f"You have {amount} {unit} of annual leave remaining for {year}.",
            "sources": [{"label": "Employee leave records", "updated_at": stamp}]}


PERIOD = re.compile(
    r"\b(?:(?:for|in) )?(?:the )?((?:last|previous|next|this|current) year)\b"
    r"|\b(?:(?:for|in) )?(?:the year )?([0-9]{4})\b"
)
# Only admit recognized balance vocabulary after resolving the time period.
WORDS = set(("a the please can could would you tell show check get me i my own for myself and "
             "what s is are how much many do does have has left remaining available unused days "
             "annual leave pto vacation employee balance balances in of this current now still").split())


def resolve_leave(state, lookup):
    text = leave_terms(strip_thanks(state["text"].lower()))
    clarify = {"status": "clarify"}
    if not LEAVE.search(text):
        return clarify if SCOPE.search(text.replace("[employee]", "")) else {"status": "out_of_scope"}
    if not state.get("target") or state["target"] != state["actor"]:
        return clarify
    if re.search(r"\b(?:personal|sick|parental|bereavement|unpaid) leave\b", text):
        return {**clarify, "reason": "leave_type"}
    year = datetime.now(timezone.utc).year
    offsets = {"last year": -1, "previous year": -1, "next year": 1, "this year": 0, "current year": 0}
    years = {year + offsets[relative] if relative else int(absolute)
             for relative, absolute in PERIOD.findall(text)}
    if len(years) > 1:
        return clarify
    text = PERIOD.sub("", text).strip()
    text = re.sub(r"\bhave i got\b", "do i have", text)
    text = re.sub(r"\b(?:(?:as of )?today|right now)\b", "now", text)
    text = re.sub(r"\b(?:left|remaining) on my\b", "left for my", text)
    text = re.sub(r"^(?:my (?:phone|telephone) number is )?\[redacted\][., ]+", "", text)
    text = re.sub(r"^please[, ]+|[, ]+please[?.! ]*$", "", text)
    if re.search(r"(?:\b(?:and|or|for|of|in|my|employee)|[&+/])$", text.rstrip(" ?.!,")):
        return clarify
    text = re.sub(r"^can i see my ", "show my ", text)
    if set(re.findall(r"\w+", text)) - WORDS:
        return clarify
    if not (re.search(r"\b(?:balances?|left|remaining|unused|available)\b", text)
            or re.fullmatch(r"how (?:much|many) (?:annual )?(?:leave|pto|vacation)"
                            r"(?: days)? do i have(?: now)?[?.! ]*", text)
            or re.fullmatch(r"(?:(?:can|could|would) you )?(?:tell me |show me |show |check )?"
                            r"my (?:annual )?(?:leave|pto|vacation)(?: now)?[?.! ]*", text)):
        return clarify
    if years and year not in years:
        return {**clarify, "reason": "period"}
    remaining()
    envelope = lookup(state["actor"], state["target"], year)
    # A request may cross midnight while the private service is reading the record.
    if datetime.now(timezone.utc).year != year:
        return {"status": "unavailable", "reason": "rollover"}
    return validate(envelope, year)
