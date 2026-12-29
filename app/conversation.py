"""Bounded session context. Chat can prepare dates but never mutate the ledger."""
import re
from datetime import date, timedelta
import httpx
from fastapi import HTTPException

from app import guides, workflow, ledger
from app.graph import Answer, release
from app.employee_refs import ID_CONTEXT, leave_terms
from app.guards import normalize
from app.handbook import clean
from app.leave import resolve_leave
from app.policy import applies, strip_thanks

WEEK = "monday tuesday wednesday thursday friday saturday sunday".split()
DAY = r"(?:(?:next |this )?(?:" + "|".join(WEEK) + r")|today|tomorrow|\d{4}-\d\d-\d\d)"
DATES = re.compile(rf"(?:can i (?:take|have|book|request)|i(?:'d like| want) to take|"
                   rf"(?:request|book|take)(?: annual)? leave(?: for| from| on)?|make it|what about|how about) "
                   rf"({DAY})(?: (and|to|through|until) ({DAY}))?(?: off)?(?: instead)?[?.!]?")

def validate_plan(view, starts, ends, practice=False):
    try:
        start, end, today = map(date.fromisoformat, (starts, ends, str(view["today"])))
    except ValueError:
        raise HTTPException(422, "Choose valid calendar dates.") from None
    if practice:
        if start < today or end < start or end > today + timedelta(days=90):
            raise HTTPException(422, "Choose dates in the next 90 days, including today.")
        days = sum((start + timedelta(days=i)).weekday() < 5 for i in range((end-start).days + 1))
        if not days:
            raise HTTPException(422, "Include at least one weekday.")
    else:
        days = workflow.workdays(start, end, today)
    if view["remaining"] is None or view["remaining"] - view["reserved"] < days:
        raise HTTPException(409, "There are not enough available days after pending requests.")
    if any(r["state"] in ("approved", "pending") and str(r["starts"]) <= ends and starts <= str(r["ends"])
           for r in view["requests"] if practice or r["employee_id"] == view["actor"]):
        raise HTTPException(409, "Those dates overlap a pending or approved request.")
    return days


def absolute(value, today):
    if value in ("today", "tomorrow"):
        return today + timedelta(days=int(value == "tomorrow"))
    if value[0].isdigit():
        return date.fromisoformat(value)
    weekday = WEEK.index(value.split()[-1])
    offset = (weekday - today.weekday()) % 7
    if value.startswith("this ") and weekday < today.weekday():
        raise ValueError
    return today + timedelta(days=offset or (7 if value.startswith("next ") else 0))


def plan(match, session):
    if not session.tab or (session.tour and session.tour.role != "employee"):
        return Answer(status="clarify", text="Choose the employee walkthrough or sign in with a staff key to plan leave.", sources=[])
    view = session.tour.view() if session.tour else workflow.dashboard(session.actor)
    if not session.tour and not view["manager"]:
        return Answer(status="clarify", text="Ask your operator to assign an approving manager first.", sources=[])
    view["actor"] = session.actor
    today = date.fromisoformat(str(view["today"]))
    first, join, last = match.groups()
    try:
        start = absolute(first, today)
        end = absolute(last, today) if last else start
        if last and last in WEEK and end < start:
            end += timedelta(days=7)
        if join == "and" and end != start + timedelta(days=1):
            raise ValueError
        days = validate_plan(view, str(start), str(end), bool(session.tour))
    except (ValueError, HTTPException) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else "Use consecutive dates or an explicit range, such as Monday through Wednesday."
        return Answer(status="clarify", text=detail, sources=[])
    free = view["remaining"] - view["reserved"]
    dates = str(start) if start == end else f"{start} through {end}"
    text = (f"{dates} · {days} working day{'s' if days != 1 else ''}. You have {free} available after pending "
            f"requests. Approval would leave {free-days} available. Nothing has been submitted.")
    return Answer(status="answered", text=text, sources=[dict(label="Leave planner", starts=str(start), ends=str(end))])


def article(doc):
    return Answer(status="answered", text=doc.body, sources=[dict(
        label=f"{doc.title} ({doc.version})", chunk_id=doc.key, version=doc.version, link="/policies/"+doc.key)])


def practice_answer(state, view, catalog):
    text = state["text"]
    def lookup(actor, target, year):
        return {"structuredContent": dict(status="ok", year=year, remaining_days=view["remaining"],
                                          updated_at=view["updated"])}
    if state.get("target") or (ID_CONTEXT.search(leave_terms(text)) and re.search(r"\b[0-9]{3}\b", text)):
        data = resolve_leave(dict(state, actor="sample"), lookup)
        return release(data["status"], data.get("excerpt", ""), data.get("sources", []), data.get("reason"))
    return public_part(text, None, catalog) or release("insufficient_evidence")


def related(text, handbook, providers):
    # Suggest related pages for unsupported wording. Only an exact approved excerpt
    # selected by the optional Ollama adapter can become an answer on this path.
    words = {w for w in clean(text).split() if len(w) > 3} - {
        "have", "what", "when", "where", "which", "about", "with", "from", "will", "work",
        "please", "should", "could", "would", "need", "company", "policy", "does", "help",
        "more", "team", "leave", "office", "days", "your", "this", "that", "access", "request",
        "reset", "change", "after", "phone", "employee", "support", "laptop", "email"}
    ranked = sorted(((len(words & set(clean(d.title + " " + " ".join(d.aliases)).split())), d)
                     for d in handbook.live.values()), key=lambda pair: -pair[0])
    docs = [doc for n, doc in ranked[:3] if n]
    if not docs:
        return None
    if providers and providers.provider == "ollama":
        try:
            evidence = providers.select(text, {d.key: d.body for d in docs})
        except (httpx.HTTPError, ValueError, TimeoutError):
            return dict(answer=release("unavailable"))
        for d in docs:
            if evidence == {"chunk_id": d.key, "quote": d.body}:
                return dict(answer=article(d), text=text, context={"topic": d.slug})
    links = [article(d).sources[0] for d in docs]
    return dict(answer=Answer(status="insufficient_evidence", text="I couldn’t confirm that detail. "
                              "These related sections may help. Check with HR or IT before acting.", sources=links),
                text=text)


def public_part(text, handbook, catalog):
    doc = handbook.find(text) if handbook else None
    if doc:
        return article(doc)
    guide = guides.answer(text)
    if guide:
        return release("answered", guide["excerpt"], guide["sources"])
    for key, (slug, version, title, _, _, _, _, body) in catalog.docs.items():
        if applies(text, catalog.manifest[slug]):
            return release("answered", body, [dict(label=f"{title} ({version})", chunk_id=key,
                                                   version=version, link="/policies/"+key)])


STAFF_DATES = re.compile(
    rf"(?:can i (?:take|book|request)|request|take|book|make it|what about|how about) "
    rf"(?:(annual|sick|casual|earned|unpaid) )?leave(?: on| from| for)? "
    rf"({DAY})(?: (am|pm|morning|afternoon))?(?: (to|through|until|and) ({DAY})(?: (am|pm|morning|afternoon))?)?[?.!]?")
BALANCE = re.compile(r"(?:what(?:'s| is) |show |check )?my (casual|earned|sick|unpaid) leave(?: balance| remaining)?[?.!]?"
                     r"|how (?:many|much) (casual|earned|sick|unpaid) leave(?: days)? do i have(?: left)?[?.!]?")


def staff_plan(session,category,start,end,first,last):
    view = workflow.dashboard(session.actor)
    if view.get('pending_setup'):
        raise HTTPException(409,'Annual setup pending. Contact your operator.')
    if not view['manager']:
        raise HTTPException(409,"Ask your operator to assign an approving manager first.")
    today = view['today']
    parts = ledger.slots(start,end,today,first,last,view['calendar_rule'])
    if getattr(session,"epoch",None):
        from app import access
        with workflow.connect() as db:
            access.lock(db)
            access.verify(db,session.actor,session.epoch)
            access.routing(db,session.actor,dict(route=[view["manager"]],slots=parts))
    occupied = {p for r in view['requests'] if r['employee_id']==session.actor
                and r['state'] in ('approved','pending') for p in r['slots']+(r['original'] or {}).get('slots',[])}
    if occupied.intersection(parts):
        raise HTTPException(409,"Those dates overlap a pending or approved request.")
    balances = view['wallets']
    payment = ledger.price(parts,category,balances)
    item = balances[category]
    carry = balances['carry'] if category=='annual' else {}
    free = (float(item['free'])+carry.get('free',0))/2
    held = (float(item['held'])+carry.get('held',0))/2
    days = len(parts)/2
    text = f"{start} {first} through {end} {last} · {days:g} working days of {category} leave. "
    if category=='unpaid':
        text += "No paid balance will be used. "
    else:
        text += f"{held:g} pending. Approval would leave {free-days:g} available. "
        if carry.get('expires'):
            text += f"Uses {payment['carry']/2:g} carry days, valid through {carry['expires']}. "
    return Answer(status="answered",text=text+"Nothing has been submitted.",
                  sources=[dict(label="Leave planner",starts=str(start),ends=str(end),
                                first=first,last=last,category=category,updated_at=view['as_of'])])


def private_plan(phrase,session,context):
    match = STAFF_DATES.fullmatch(phrase)
    simple = DATES.fullmatch(phrase)
    balance = BALANCE.fullmatch(phrase)
    if balance:
        category = balance[1] or balance[2]
        view = workflow.dashboard(session.actor)
        if view.get('pending_setup'):
            return dict(answer=release('unavailable',reason='rollover'))
        item = view['wallets'][category]
        amount = f"{item['spent']/2:g} used" if category=='unpaid' else f"{item['free']/2:g} available"
        return dict(answer=Answer(status="answered",text=f"{category.title()} leave · {amount}, {item['held']/2:g} pending days for {view['today'].year}.",
                    sources=[dict(label="Employee leave records",updated_at=view['as_of'])]))
    previous = context.get('plan',{})
    if match or simple:
        follow = phrase.startswith(('make it','what about','how about'))
        if follow and not previous:
            return dict(answer=release('clarify'))
        if match:
            category,left,first,join,right,last = match.groups()
            category = category or 'annual'
        else:
            left,join,right = simple.groups()
            category = previous.get('category','annual') if follow else 'annual'
            first = last = None
        def half(value,default):
            if not value:
                return default
            return 'AM' if value in ('am','morning') else 'PM'
        today=workflow.current_day()
        start=absolute(left,today)
        end=absolute(right,today) if right else start
        if right and right in WEEK and end<start:
            end+=timedelta(days=7)
        if join=='and' and end!=start+timedelta(days=1):
            raise ValueError
        proposal=dict(category=category,start=str(start),end=str(end),
                      first=half(first,previous.get('first','AM') if follow else 'AM'),
                      last=half(last if right else first,previous.get('last','PM') if follow else 'PM'))
    elif previous and clean(phrase) in ('how many days would i have left','how much would be left','what dates'):
        proposal=previous
    elif previous and re.fullmatch(r"make it (am|pm|morning|afternoon)[?.!]?",phrase):
        value='AM' if clean(phrase).split()[-1] in ('am','morning') else 'PM'
        proposal=dict(previous,first=value,last=value)
    else:
        return
    answer=staff_plan(session,proposal['category'],date.fromisoformat(proposal['start']),
                      date.fromisoformat(proposal['end']),proposal['first'],proposal['last'])
    return dict(answer=answer,context={'plan':proposal})


def respond(question, session, handbook, catalog, fallback, providers=None):
    state = normalize(question, session.actor)
    if "status" in state:
        return dict(answer=release(state["status"], reason=state.get("reason")))
    text = strip_thanks(state["text"].lower())
    key = clean(text)
    context = session.context
    from app import life_answers
    local=life_answers.answer(session,state,text)
    if local:return local
    if key in ("start over", "clear conversation", "forget this conversation"):
        return dict(answer=Answer(status="answered", text="Conversation cleared.", sources=[]))
    # Only the local full-match parser sees ISO dates. Keep the masked transcript
    # for UI display and never forward an unmatched raw fragment.
    phrase = " ".join(question.lower().split())
    if session.tab and not session.tour and state.get("target") in (None,session.actor):
        try:
            private = private_plan(phrase,session,context)
            if private:
                return dict(private,text=state["text"])
        except (HTTPException,ValueError) as exc:
            message = exc.detail if isinstance(exc,HTTPException) else "Choose valid, consecutive dates."
            return dict(answer=Answer(status="clarify",text=message,sources=[]))
    match = DATES.fullmatch(phrase)
    if match:
        if phrase.startswith(("make it", "what about", "how about")) and not context.get("dates"):
            return dict(answer=Answer(status="clarify", text="Are you planning annual leave? Ask to take a specific day off.", sources=[]))
        answer = plan(match, session)
        memory = {}
        if answer.sources:
            source = answer.sources[0]
            memory["dates"] = f'request leave from {source["starts"]} through {source["ends"]}'
        return dict(answer=answer, text=state["text"], context=memory)
    if context.get("dates") and key in ("how many days would i have left", "how much would be left", "what dates"):
        return dict(answer=plan(DATES.fullmatch(context["dates"]), session), text=state["text"], context=context)
    if context.get("topic") and key in ("what is the deadline", "when is it due", "how much", "how much is it",
                                        "tell me more", "what is the source", "repeat that", "who approves it"):
        doc = handbook.live[context["topic"]]
        answer = article(doc)
        relevant = {"who approves it": r"approval|reviews|approves",
                    "what is the deadline": r"within|before|ahead|deadline|days from",
                    "when is it due": r"within|before|ahead|deadline|days from",
                    "how much": r"USD", "how much is it": r"USD"}.get(key)
        if relevant:
            sentences = [s for s in re.split(r"(?<=\.) ", doc.body) if re.search(relevant, s)]
            if sentences:
                answer.text = " ".join(sentences)
            else:
                answer.status = "insufficient_evidence"
                answer.text = f"{doc.title} doesn’t specify that detail. Ask {doc.domain} before proceeding."
        else:
            answer.text = "The complete published section says “" + doc.body + "”"
        return dict(answer=answer, text=state["text"], context=context)
    doc = handbook.find(text)
    if doc:
        return dict(answer=article(doc), text=state["text"], context={"topic": doc.slug})
    # Only split independent public topics. Never split an employee reference or a private record.
    parts = re.split(r"\?\s+(?:and )?|;\s*|\s+and\s+", text.rstrip("?.!"))
    if 2 <= len(parts) <= 3 and "[employee]" not in text and "[redacted]" not in text:
        if any(handbook.find(part) for part in parts):
            answers = [public_part(part, handbook, catalog) for part in parts]
            lines = [f"{n}. {a.sources[0]['label']} — {a.text}" if a else
                     f"{n}. I couldn’t verify this part. Ask it separately." for n, a in enumerate(answers, 1)]
            return dict(answer=Answer(status="answered" if all(answers) else "insufficient_evidence",
                                      text="\n\n".join(lines), sources=[a.sources[0] for a in answers if a]),
                        text=state["text"])
    if (len(parts) == 1 and not state.get("target") and "[" not in text
            and not ID_CONTEXT.search(leave_terms(text)) and not re.search(r"\d", text)
            and not re.search(r"\b(?:vpn|mfa|2fa|monitor|leave|pto|balance|vacation)\b", text)
            and not guides.answer(text)):
        suggestion = related(text, handbook, None if session.tour else providers)
        if suggestion:
            return suggestion
    if session.tour:
        return dict(answer=practice_answer(state, session.tour.view(), catalog), text=state["text"])
    return fallback(question, session.actor)
