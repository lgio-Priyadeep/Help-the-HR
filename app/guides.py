"""Versioned instructions for the local helpdesk, separate from employer policy."""
from html import escape
import re

GUIDES = {
    "request-leave": (
        "Request annual leave",
        "Sign in with a staff key. Under Annual leave, choose your first and last day, then select "
        "Request leave and confirm. Your assigned manager reviews the request. Pending days reduce "
        "what you can request. Approval updates your balance.",
        r"(?:how (?:can|do) i |how to )(?:request|apply for|book|take) (?:annual )?(?:leave|pto|time off)"),
    "withdraw-leave": (
        "Withdraw a pending request",
        "Open Requests and decisions and select Withdraw beside your pending request. Confirm to "
        "release the reserved days. For an approved request, contact your manager.",
        r"(?:how (?:can|do) i |how to )(?:cancel|withdraw) (?:a |my )?(?:pending )?(?:annual )?leave(?: request)?"),
    "count-days": (
        "How leave days are counted",
        "The local planner counts full weekdays from the first through the last day, including weekday "
        "holidays. Weekends do not count. Both dates must be in the current UTC year.",
        r"how (?:are (?:annual )?leave days counted|does (?:the )?(?:planner|helpdesk) count leave days)"),
    "review-requests": (
        "Review team requests",
        "Sign in with your manager key and open Requests and decisions. Review the employee, dates "
        "and number of days, then confirm Approve or Decline. Only pending requests for your direct "
        "reports can be decided.",
        r"how (?:do|can) i (?:review|approve|decline) (?:a |team )?(?:annual )?leave requests?"),
    "track-ticket": (
        "Find a support ticket",
        "Staff accounts can open My recent tickets for the last 50 updates. Choose Check status to "
        "look up a receipt. If confirmation was interrupted, check the status before creating another ticket.",
        r"how (?:do|can) i (?:find|track|check) (?:a |my )?(?:support )?ticket(?: status)?"),
}


LEGACY = GUIDES.copy()
for slug, body in {
    "request-leave": "Sign in with a staff key. Choose the leave type, dates and halves. Select Request leave. Review the charged dates and approvers before confirming. Pending requests reserve credit.",
    "withdraw-leave": "Open Requests and decisions. Withdraw a pending proposal or request cancellation of a future approval. An approved booking stays in place until cancellation is approved.",
    "count-days": "Staff leave uses the current UTC year and the published working calendar. AM and PM each cost half a day. Review the exact charged dates before confirming. Practice uses full weekdays.",
    "review-requests": "Open Requests and decisions. Review the dates and select Approve or Decline. Only the current reviewer or an eligible delegate can decide. The last approval charges the balance.",
}.items():
    title, _, pattern = GUIDES[slug]
    GUIDES[slug] = (title,body,pattern)


def entries():
    for slug, (title, body, _) in GUIDES.items():
        yield dict(title=title, domain="Guide", version="v2", section="Steps", body=body,
                   link=f"/policies/{slug}/v2#steps")


def answer(text):
    for item, (_, _, pattern) in zip(entries(), GUIDES.values()):
        if re.fullmatch(pattern + r"[?.!]?", text, re.I):
            return {"status": "answered", "excerpt": item["body"], "sources": [{
                "label": item["title"] + " · Helpdesk guide (v2)", "version": "v2",
                "chunk_id": item["link"].removeprefix("/policies/"), "link": item["link"]}]}


def snapshot(slug, version="v2"):
    title, body, _ = (LEGACY if version=="v1" else GUIDES)[slug]
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<link rel="stylesheet" href="/static/style.css?v=lookout5">'
            f'<title>{escape(title)}</title><main class="wrap policy"><nav><a href="/">Employee helpdesk</a></nav>'
            f'<h1 id="steps">{escape(title)}</h1><p>Helpdesk guide · {version}</p><p>{escape(body)}</p></main></html>')
