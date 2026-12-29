"""Versioned HR edits. Preview has no side effects."""

from datetime import date, timedelta
from decimal import Decimal
from psycopg.types.json import Jsonb
from app import ledger, management
from app.ledger import require


def parse(value):
    try:
        parsed = date.fromisoformat(value)
        require(str(parsed) == value, "Use YYYY-MM-DD.", 422)
        return parsed
    except ValueError:
        require(False, "Use a valid calendar date.", 422)


def prepare(db, actor, body, today, config):
    action = body.action
    subject = getattr(body, "employee", None)
    require(subject != actor, "Another HR administrator must edit your account.", 403)
    staff = {
        r["employee_id"]: r
        for r in db.execute("SELECT employee_id,manager,is_hr,revision FROM staff_account")
    }
    require(not subject or subject in staff, "Unknown staff account.", 404)
    values = body.model_dump(mode="json", exclude={"action", "operation", "review", "employee"})
    effective = today
    latest = db.execute("SELECT max(id) id FROM leave_rule").fetchone()["id"]
    before = {}
    if action in ("edit", "allocate"):
        rows = ledger.cases(db, subject, today)
        category = getattr(body, "category", "annual")
        before = ledger.accounts(db, subject, today, rows)[category]
        if action == "edit":
            account = staff[subject]
            require(body.year == today.year and body.revision == account["revision"])
            require(body.previous == (None if before.get("missing") else float(before["granted"] / 2)))
            if body.manager != account["manager"]:
                require(not any(r["proposal"] for r in rows), "Settle pending requests first.")
                management.validate_manager(
                    {k: v["manager"] for k, v in staff.items()}, subject, body.manager
                )
                second = config.get("route", {}).get(subject, {}).get("second")
                require(not second or second != body.manager, "Choose distinct approvers.")
                if account["manager"] and not staff[account["manager"]]["is_hr"]:
                    former = account["manager"]
                    if not any(v["manager"] == former and k != subject for k, v in staff.items()):
                        require(
                            not any(r.get("second") == former for r in config.get("route", {}).values()),
                            "Replace second-level assignments first.",
                        )
            units = before["granted"] if body.previous == body.days else body.days * 2
        else:
            units = body.units
        require(units >= before["spent"] + before["held"], "Allocation must cover used and pending days.")
    elif action == "calendar":
        effective = today + timedelta(days=1)
        require(len(set(body.weekdays)) == len(body.weekdays), "Repeated weekday.", 422)
        for key in body.overrides:
            require(parse(key) >= effective, "Calendar changes begin tomorrow.", 422)
    elif action == "route":
        require(
            not any(r["proposal"] for r in ledger.cases(db, subject, today)), "Settle pending requests first."
        )
        if body.second:
            require(
                body.second in staff
                and body.second not in (subject, staff[subject]["manager"])
                and (staff[body.second]["is_hr"] or any(s["manager"] == body.second for s in staff.values())),
                "Choose a different manager or HR reviewer.",
            )
    elif action == "delegate":
        current = config.get("delegate", {})
        if body.delegate:
            require(body.delegate in staff and subject != body.delegate, "Choose another staff member.")
            require(today <= parse(body.starts) <= parse(body.ends), "Check delegation dates.", 422)
            prior = current.get(subject, {})
            require(
                not prior.get("delegate") or prior["ends"] < str(today),
                "Revoke the existing assignment first.",
            )
            edges = {
                k: v["delegate"] for k, v in current.items() if v.get("delegate") and v["ends"] >= str(today)
            }
            require(
                subject not in edges.values() and body.delegate not in edges,
                "Chained delegation is unavailable.",
            )
        else:
            values.update(starts=str(today), ends=str(today))
    elif action == "policy":
        require(body.year == today.year + 1, "Choose the next UTC year.", 422)
        parse("2001-" + body.expiry)
        effective = date(body.year, 1, 1)
    if action not in ("edit", "allocate"):
        prior = db.execute(
            """SELECT settings FROM leave_rule WHERE kind=%s AND subject=%s
            ORDER BY id DESC LIMIT 1""",
            (action, subject or "*"),
        ).fetchone()
        before = prior["settings"] if prior else {}
    summary = dict(action=action, employee=subject, effective=str(effective), before=before, after=values)
    return summary, [summary, latest, staff]


def apply(db, actor, body, today, summary):
    action = body.action
    subject = summary["employee"]
    if action == "edit":
        management.manage(db, actor, body, today)
    elif action == "allocate":
        if body.category == "annual":
            db.execute(
                """INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days)
              VALUES (%s,%s,%s,0) ON CONFLICT(employee_id,leave_year) DO UPDATE
              SET allocated_days=excluded.allocated_days,updated_at=clock_timestamp()""",
                (subject, today.year, Decimal(body.units) / 2),
            )
        else:
            db.execute(
                """INSERT INTO leave_wallet(employee_id,leave_year,source,granted)
                VALUES(%s,%s,%s,%s) ON CONFLICT(employee_id,leave_year,source) DO UPDATE
                SET granted=excluded.granted,updated_at=clock_timestamp()""",
                (subject, today.year, body.category, body.units),
            )
        db.execute("UPDATE staff_account SET revision=revision+1 WHERE employee_id=%s", (subject,))
        management.notify(db, subject, "Leave allocation updated.")
    else:
        db.execute(
            "INSERT INTO leave_rule(kind,subject,effective,settings) VALUES(%s,%s,%s,%s)",
            (action, subject or "*", summary["effective"], Jsonb(summary["after"])),
        )
        if subject:
            management.notify(db, subject, "Leave settings updated.")
    ledger.event(db, actor, subject, action, summary, operation=body.operation)

def validate_transfer(db,employee,manager,today):
    staff={r["employee_id"]:r for r in db.execute("SELECT employee_id,manager,is_hr FROM staff_account")}
    former=staff[employee]["manager"]
    management.validate_manager({k:v["manager"] for k,v in staff.items()},employee,manager)
    if manager==former:return
    require(not any(r["proposal"] for r in ledger.cases(db,employee,today)), "Settle pending requests first.")
    routes=ledger.rules(db,today).get("route",{})
    require(not manager or routes.get(employee,{}).get("second")!=manager,"Choose distinct approvers.")
    if former and not staff[former]["is_hr"] and not any(v["manager"]==former and k!=employee for k,v in staff.items()):
        require(not any(r.get("second")==former for r in routes.values()),"Replace second-level assignments first.")
