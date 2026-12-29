"""Leave accounting. Slot identifiers are ISO dates followed by AM or PM."""

import json
from datetime import date, timedelta
from decimal import Decimal
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from app.management import notify

TYPES = ("annual", "earned", "casual", "sick", "unpaid")


def require(ok, message="The request changed. Refresh and review again.", status=409):
    if not ok:
        raise HTTPException(status, message)


def working_day(day, calendar):
    return calendar.get("overrides", {}).get(str(day), day.weekday() in calendar.get("weekdays", range(5)))


def slots(start, end, today, first="AM", last="PM", calendar=None):
    calendar = calendar or {}
    require(
        today <= start <= end and end.year == today.year,
        "Choose dates from today through December 31 of this year (UTC).",
        422,
    )
    parts = []
    day = start
    while day <= end:
        if working_day(day, calendar):
            for half in ("AM", "PM"):
                if (start, first) <= (day, half) <= (end, last):
                    parts.append(str(day) + half)
        day += timedelta(days=1)
    require(
        parts
        and (first == "AM" or parts[0] == str(start) + "PM")
        and (last == "PM" or parts[-1] == str(end) + "AM"),
        "Choose working days and valid halves.",
        422,
    )
    return parts


def rules(db, today):
    result = {}
    for row in db.execute(
        """SELECT DISTINCT ON(kind,subject) * FROM leave_rule
            WHERE effective<=%s ORDER BY kind,subject,effective DESC,id DESC""",
        (today,),
    ):
        result.setdefault(row["kind"], {})[row["subject"]] = dict(row["settings"], version=row["id"])
    # Tomorrow's schedule applies to future dates even when booking today.
    future = db.execute(
        """SELECT id,settings FROM leave_rule WHERE kind='calendar'
        AND effective=%s ORDER BY id DESC LIMIT 1""",
        (today + timedelta(days=1),),
    ).fetchone()
    if future:
        active = result.get("calendar", {}).get("*", {})
        now_open = active.get("overrides", {}).get(
            str(today), today.weekday() in active.get("weekdays", range(5))
        )
        schedule = future["settings"]
        schedule["overrides"][str(today)] = now_open
        result.setdefault("calendar", {})["*"] = dict(schedule, version=future["id"])
    result["_inactive"]={r["employee_id"]:True for r in db.execute("SELECT employee_id FROM life_person WHERE NOT life_access(employee_id,epoch)")}
    return result


def reviewers(case, config, today):
    if case["state"] != "pending" or case["deadline"] <= today:
        return []
    route = case["proposal"]["route"]
    inactive=config.get("_inactive",{})
    if any(x in inactive for x in [case["employee_id"],*route]):return []
    principal = route[case["step"]]
    sub = config.get("delegate", {}).get(principal, {})
    who = sub.get("delegate")
    if (
        who
        and sub["starts"] <= str(today) <= sub["ends"]
        and who not in inactive
        and who not in [case["employee_id"], case["signer"], *route]
    ):
        return [principal, who]
    return [principal]


def event(db, actor, employee, kind, details, case=None, operation=None, key=None):
    return db.execute(
        """INSERT INTO leave_event(actor,subject,kind,details,case_id,operation,once_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(once_key) DO NOTHING RETURNING id""",
        (
            actor,
            employee,
            kind,
            Jsonb(details, dumps=lambda v: json.dumps(v, default=str)),
            case,
            operation,
            key,
        ),
    ).fetchone()


def effective(row, today):
    if row["state"] == "pending" and row["deadline"] <= today:
        return dict(row, state="approved" if row["approved"] else "expired", proposal=None)
    return row


def cases(db, employee, today):
    return [
        effective(r, today)
        for r in db.execute(
            "SELECT * FROM leave_case WHERE employee_id=%s ORDER BY created DESC,id", (employee,)
        )
    ]


def hold(row, source):
    return max(0, (row["proposal"] or {}).get(source, 0) - (row["approved"] or {}).get(source, 0))


def accounts(db, employee, today, rows):
    annual = db.execute(
        """SELECT allocated_days,used_days,updated_at FROM leave_balance
        WHERE employee_id=%s AND leave_year=%s""",
        (employee, today.year),
    ).fetchone()
    data = {k: dict(granted=0, spent=0, held=0) for k in (*TYPES, "carry")}
    if annual:
        data["annual"].update(
            granted=annual["allocated_days"] * 2,
            spent=annual["used_days"] * 2,
            updated=str(annual["updated_at"]),
        )
    else:
        data["annual"]["missing"] = True
    for w in db.execute(
        "SELECT * FROM leave_wallet WHERE employee_id=%s AND leave_year=%s", (employee, today.year)
    ):
        if not w["expires"] or w["expires"] >= today:
            data[w["source"]].update(
                granted=w["granted"],
                spent=w["spent"],
                expires=str(w["expires"]),
                updated=str(w["updated_at"]),
            )
    for r in rows:
        if r["proposal"]:
            data[r["category"]]["held"] += hold(r, "base")
            data["carry"]["held"] += hold(r, "carry")
    for item in data.values():
        item["free"] = item["granted"] - item["spent"] - item["held"]
    return data


def price(parts, category, balances, old=None):
    old = old or {}
    source = balances[category]
    carry = balances["carry"]
    early = sum(p[:10] <= carry.get("expires", "") for p in parts) if category == "annual" else 0
    draw = min(early, carry["free"] + old.get("carry", 0))
    base = len(parts) - draw
    require(
        category == "unpaid" or (not source.get("missing") and base <= source["free"] + old.get("base", 0)),
        "Insufficient leave after pending requests.",
    )
    return dict(base=base, carry=draw)


def occupy(db, row):
    db.execute("DELETE FROM leave_slot WHERE id=%s", (row["id"],))
    parts = sorted({p for doc in (row["approved"], row["proposal"]) if doc for p in doc["slots"]})
    if parts:
        db.execute(
            "INSERT INTO leave_slot SELECT %s,unnest(%s::text[]),%s", (row["employee_id"], parts, row["id"])
        )


def save(db, row):
    db.execute(
        """UPDATE leave_case SET revision=revision+1,state=%(state)s,approved=%(approved)s,
        proposal=%(proposal)s,step=%(step)s,signer=%(signer)s,deadline=%(deadline)s,
        decided=CASE WHEN %(state)s='pending' THEN NULL ELSE clock_timestamp() END WHERE id=%(id)s""",
        dict(row, **{k: Jsonb(row[k]) if row[k] else None for k in ("approved", "proposal")}),
    )
    occupy(db, row)


def expire(db, employee, today):
    for r in db.execute(
        """SELECT * FROM leave_case WHERE employee_id=%s AND deadline<=%s
            ORDER BY id FOR UPDATE""",
        (employee, today),
    ):
        save(db, dict(effective(r, today), deadline=None))
        event(db, None, employee, "expired", dict(revision=r["revision"], proposal=r["proposal"]), r["id"])
        notify(db, employee, "Leave proposal expired.")


def post(db, row, year):
    old, new = row["approved"] or {}, row["proposal"]
    for field, source in [("base", row["category"]), ("carry", "carry")]:
        delta = new[field] - old.get(field, 0)
        if not delta:
            continue
        if source == "annual":
            result = db.execute(
                """UPDATE leave_balance SET used_days=used_days+%s,updated_at=clock_timestamp()
                WHERE employee_id=%s AND leave_year=%s""",
                (Decimal(delta) / 2, row["employee_id"], year),
            )
        else:
            result = db.execute(
                """UPDATE leave_wallet SET spent=spent+%s,updated_at=clock_timestamp()
                WHERE employee_id=%s AND leave_year=%s AND source=%s""",
                (delta, row["employee_id"], year, source),
            )
        require(result.rowcount == 1, "Allocation unavailable. Contact HR.")


def prepare(db, actor, employee, body, today, config):
    rows = cases(db, employee, today)
    row = next((r for r in rows if r["id"] == body.id), None)
    action = body.action
    if action == "submit":
        require(row is None, "Already submitted.")
        row = dict(
            id=body.id,
            employee_id=employee,
            category=body.category,
            revision=0,
            approved=None,
            proposal=None,
            state="new",
            step=0,
            signer=None,
            deadline=None,
        )
    else:
        require(row, "Request unavailable.", 404)
        if not (actor == employee or actor in reviewers(row, config, today)):
            if db.execute(
                "SELECT 1 FROM staff_account WHERE employee_id=%s AND manager=%s", (employee, actor)
            ).fetchone():
                require(False, "Review no longer available.")
            require(False, "Request unavailable.", 404)
        require(row["revision"] == body.revision)
    owner = actor == employee
    eligible = reviewers(row, config, today)
    require(owner if action not in ("approve", "decline") else actor in eligible, "Request unavailable.", 404)
    balances = accounts(db, employee, today, [r for r in rows if r["id"] != body.id])
    old = row["approved"]
    if action in ("submit", "reschedule", "cancel"):
        require(row["state"] in ("new", "pending", "approved"))
        require(not old or old["starts"] > str(today), "Started leave cannot be changed.")
        manager = db.execute(
            "SELECT manager FROM staff_account WHERE employee_id=%s", (employee,)
        ).fetchone()["manager"]
        require(
            manager and manager == body.manager,
            "Approving manager changed. Refresh and review before submitting.",
        )
        route = [manager]
        second = config.get("route", {}).get(employee, {}).get("second")
        if second:
            require(second not in (manager, employee), "Invalid approval route.")
            route.append(second)
        calendar = config.get("calendar", {}).get("*", {})
        if action == "cancel":
            require(old and not row["proposal"], "Withdraw any pending change first.")
            proposal = dict(old, slots=[], base=0, carry=0)
            deadline = date.fromisoformat(old["starts"])
        else:
            start, end = date.fromisoformat(body.starts), date.fromisoformat(body.ends)
            parts = slots(start, end, today, body.first, body.last, calendar)
            require(
                not set(parts).intersection(
                    p
                    for r in rows
                    if r["id"] != body.id
                    for d in (r["approved"], r["proposal"])
                    if d
                    for p in d["slots"]
                ),
                "These dates overlap an approved or pending request.",
            )
            proposal = dict(
                starts=body.starts,
                ends=body.ends,
                first=body.first,
                last=body.last,
                slots=parts,
                calendar=calendar.get("version", 0),
                **price(parts, row["category"], balances, old),
            )
            deadline = start + timedelta(days=1)
            if old:
                deadline = min(deadline, date.fromisoformat(old["starts"]))
        proposal.update(kind=action, route=route)
        new = dict(row, proposal=proposal, deadline=deadline, state="pending", step=0, signer=None)
    else:
        require(row["proposal"], "Request already decided or expired.")
        proposal = row["proposal"]
        if action == "approve" and row["step"] + 1 < len(proposal["route"]):
            new = dict(row, step=row["step"] + 1, signer=actor)
        else:
            if action == "approve":
                old = proposal if proposal["slots"] else None
                state = "approved" if old else "cancelled"
            else:
                state = "approved" if old else ("declined" if action == "decline" else "withdrawn")
            new = dict(row, approved=old, state=state, proposal=None, deadline=None)
    return row, new, balances, eligible, reviewers(new, config, today)


def apply(db, actor, body, today, prepared):
    row, new, balances, eligible, recipients = prepared
    employee = row["employee_id"]

    def snapshot():
        data = accounts(db, employee, today, cases(db, employee, today))
        return {
            k: {
                field: str(value) for field, value in account.items() if field in ("granted", "spent", "held")
            }
            for k, account in data.items()
            if k in (row["category"], "carry")
        }

    prior = snapshot()
    if body.action == "submit":
        db.execute(
            """INSERT INTO leave_case(id,employee_id,category,state,proposal,deadline)
            VALUES (%s,%s,%s,'pending',%s,%s)""",
            (body.id, employee, row["category"], Jsonb(new["proposal"]), new["deadline"]),
        )
        occupy(db, new)
    else:
        if body.action == "approve" and new["state"] != "pending":
            post(db, row, today.year)
        save(db, new)
    event(
        db,
        actor,
        employee,
        body.action,
        dict(
            revision=row["revision"] + 1,
            step=row["step"],
            principal=eligible[0] if eligible else None,
            category=row["category"],
            state=new["state"],
            balances_before=prior,
            balances_after=snapshot(),
            before=row["approved"],
            proposal=new["proposal"] or row["proposal"],
            after=new["approved"],
        ),
        body.id,
        body.operation,
    )
    for recipient in set(recipients + [employee] + eligible) - {actor}:
        notify(db, recipient, f"{employee} · Leave {new['state']}.")


def ready(db, employee, today):
    return db.execute(
        """SELECT count(*)=4 AS ok FROM leave_wallet
        WHERE employee_id=%s AND leave_year=%s AND source<>'carry'""",
        (employee, today.year),
    ).fetchone()["ok"]
