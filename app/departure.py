"""Revocation never waits for a successful handover."""

from datetime import date, timedelta

from psycopg.types.json import Jsonb

from app import access, ledger, management
from app import lifecycle as life
from app.ledger import require
from app.lifecycle import open_case, person, put, require_active, update


def now(db):
    return db.execute("SELECT clock_timestamp() t").fetchone()["t"]


def notify_hr(db, subject):
    for r in db.execute(
        "SELECT employee_id FROM staff_account WHERE is_hr AND employee_id<>%s", (subject,)
    ):
        management.notify(db, r["employee_id"], "HR clearance needs attention.")


def disable(db, e, oid, today):
    p = person(db, e)
    require(p["status"] in ("scheduled", "active"))
    clock = now(db)
    due = p["cutoff"] and p["cutoff"] <= clock
    cutoff = p["cutoff"] if due else clock
    settle = p["settle"] if due else today + timedelta(days=1)
    if due:
        # The scheduler can materialize an existing cutoff, but cannot choose one.
        db.execute("""UPDATE life_person SET status='blocked',epoch=epoch+1,revision=revision+1
                      WHERE employee_id=%s""", (e,))
    else:
        db.execute(
            """UPDATE life_person SET status='blocked',epoch=epoch+1,revision=revision+1,
             cutoff=%s,settle=%s WHERE employee_id=%s""",
            (cutoff, settle, e),
        )
    if not open_case(db, e, "exit"):
        put(db, "exit", oid, e, due=settle)
    db.execute("SELECT life_expire(%s)", (e,))
    notify_hr(db, e)


def commitments(db, e, settle):
    return db.execute(
        """SELECT * FROM leave_case c WHERE employee_id=%s AND
        (state='pending' OR EXISTS(SELECT FROM jsonb_array_elements_text(approved->'slots') s
        WHERE left(s,10)>=%s)) ORDER BY id""",
        (e, str(settle)),
    ).fetchall()


def blockers(db, e, settle=None):
    p = person(db, e)
    settle = settle or p["settle"] or life.day(db)
    reports = [
        r["employee_id"]
        for r in db.execute(
            """SELECT employee_id FROM staff_account
        WHERE manager=%s ORDER BY employee_id""",
            (e,),
        )
    ]
    routes = [
        r["employee_id"]
        for r in db.execute(
            """SELECT DISTINCT employee_id FROM leave_case
        WHERE state='pending' AND proposal->'route' ? %s ORDER BY employee_id""",
            (e,),
        )
    ]
    config = ledger.rules(db, life.day(db))
    seconds = [k for k, v in config.get("route", {}).items() if v.get("second") == e]
    delegates = [
        k for k, v in config.get("delegate", {}).items() if v.get("delegate") and e in (k, v["delegate"])
    ]
    obligations = [
        dict(id=r["id"], kind=r["kind"], subject=r["subject"], revision=r["revision"])
        for r in db.execute(
            """SELECT * FROM life_item WHERE state='open' AND kind NOT IN ('exit','handoff') AND
        (subject=%s OR owner_id=%s OR (kind='hire' AND (data->>'manager'=%s OR data->>'approved'=%s)))
        ORDER BY kind,id""",
            (e, e, e, e),
        )
    ]
    leave = [
        dict(
            id=str(r["id"]),
            revision=r["revision"],
            slots=[s for s in (r["approved"] or {}).get("slots", []) if s[:10] >= str(settle)],
        )
        for r in commitments(db, e, settle)
    ]
    tickets = []
    if db.execute("SELECT to_regclass('life_unresolved') v").fetchone()["v"]:
        tickets = [
            str(r["operation"])
            for r in db.execute(
                """SELECT operation FROM life_unresolved u
        WHERE actor=%s AND NOT EXISTS(SELECT FROM life_item WHERE kind='handoff' AND id=u.operation::text)
        ORDER BY operation""",
                (e,),
            )
        ]
    return dict(
        reports=reports,
        routes=routes,
        seconds=sorted(seconds),
        delegations=sorted(delegates),
        obligations=obligations,
        leave=leave,
        tickets=tickets,
    )


def trim(db, r, settle, actor, operation):
    old = r["approved"]
    if not old:
        return
    slots = old["slots"]
    keep = [s for s in slots if s[:10] < str(settle)]
    if slots == keep:
        return
    require(
        slots == sorted(set(slots))
        and old["base"] + old["carry"] == len(slots)
        and 0 <= old["carry"] <= len(slots),
        "Reconcile historical funding before clearance.",
    )
    year = int(slots[0][:4])
    if old["carry"]:
        source = db.execute(
            "SELECT expires FROM leave_wallet WHERE employee_id=%s AND leave_year=%s AND source='carry'",
            (r["employee_id"], year),
        ).fetchone()
        require(source and slots[old["carry"] - 1][:10] <= str(source["expires"]), "Reconcile carry.")
    c = min(len(keep), old["carry"])
    new = dict(old, slots=keep, carry=c, base=len(keep) - c)
    if keep:
        new.update(starts=keep[0][:10], ends=keep[-1][:10], first=keep[0][10:], last=keep[-1][10:])
    ledger.post(db, dict(r, proposal=new), year)
    ledger.save(
        db,
        dict(
            r,
            approved=new if keep else None,
            state="approved" if keep else "cancelled",
            proposal=None,
            deadline=None,
            step=0,
            signer=None,
        ),
    )
    if not keep:
        db.execute("INSERT INTO life_cancel VALUES(%s,%s,%s)", (r["id"], r["revision"] + 1, Jsonb(old)))
    ledger.event(
        db,
        actor,
        r["employee_id"],
        "exit_adjustment",
        dict(original=old, retained=new, settle=str(settle)),
        r["id"],
        operation,
    )


def reset_rule(db, k, e, settings, today):
    db.execute(
        "INSERT INTO leave_rule(kind,subject,effective,settings) VALUES(%s,%s,%s,%s)",
        (k, e, today, Jsonb(settings)),
    )


def settle_subject(db, e, p, today, actor, oid):
    ledger.expire(db, e, today)
    for row in commitments(db, e, p["settle"]):
        if row["proposal"]:
            ledger.save(
                db,
                dict(
                    row,
                    state="approved" if row["approved"] else "withdrawn",
                    proposal=None,
                    deadline=None,
                    step=0,
                    signer=None,
                ),
            )
            ledger.event(db, actor, e, "exit_withdraw", row["proposal"], row["id"], oid)
            row["revision"] += 1
        trim(db, row, p["settle"], actor, oid)
    for key, rule in ledger.rules(db, today).get("delegate", {}).items():
        if rule.get("delegate") and e in (key, rule["delegate"]):
            reset_rule(db, "delegate", key, dict(delegate=None, starts=str(today), ends=str(today)), today)
    reset_rule(db, "route", e, dict(second=None), today)
    db.execute("UPDATE staff_account SET manager=NULL,revision=revision+1 WHERE employee_id=%s", (e,))
    db.execute(
        """UPDATE life_item SET state='retired',revision=revision+1 WHERE subject=%s
        AND (kind='document' OR (state='open' AND kind NOT IN ('custody','exit')))""",
        (e,),
    )
    db.execute(
        "DELETE FROM life_blob WHERE version IS NULL AND (actor=%s OR requirement IN (SELECT id FROM life_item WHERE kind='document' AND subject=%s))",
        (e, e),
    )
    for r in db.execute(
        """SELECT * FROM life_item WHERE state='open' AND kind NOT IN ('exit','handoff') AND subject<>%s
        AND (owner_id=%s OR (kind='hire' AND (data->>'manager'=%s OR data->>'approved'=%s)))""",
        (e, e, e, e),
    ).fetchall():
        if r["kind"] == "hire":
            db.execute(
                "UPDATE life_person SET status='draft',revision=revision+1 WHERE employee_id=%s",
                (r["subject"],),
            )
            r["owner_id"] = actor
            update(db, r, approved=None, manager=None)
        elif r["kind"] != "custody":
            r["owner_id"] = actor if r["subject"] != actor else None
            update(db, r, recommender=None, advice=None)
    exit_case = open_case(db, e, "exit")
    update(db, exit_case, settled=True)


def reroute(db, e, f, today, actor, oid):
    # Subject is the affected report. Only replace unavailable assignments.
    p = person(db, e)
    require(p["status"] in ("active", "scheduled"))
    m = f["manager"] or None
    second = f["second"] or None
    rules = ledger.rules(db, today)
    old = rules.get("route", {}).get(e, {}).get("second")
    ledger.expire(db, e, today)
    pending = [r for r in ledger.cases(db, e, today) if r["proposal"]]
    require(
        any(
            k and not access.eligible(db, k)
            for k in [p["manager"], old] + [k for r in pending for k in r["proposal"]["route"]]
        ),
        "Use normal transfer.",
    )
    require(m or not (pending or second), "Select a replacement manager.")
    if m:
        require_active(db, m)
    staff = {
        r["employee_id"]: r["manager"] for r in db.execute("SELECT employee_id,manager FROM staff_account")
    }
    management.validate_manager(staff, e, m)
    if second:
        require_active(db, second)
        require(
            second not in (e, m)
            and (person(db, second)["is_hr"] or any(v == second and k != e for k, v in staff.items()))
        )
    require(not old or second, "Retain two steps.")
    db.execute("UPDATE staff_account SET manager=%s,revision=revision+1 WHERE employee_id=%s", (m, e))
    reset_rule(db, "route", e, dict(second=second), today)
    life.transfer_tasks(db, e, p["manager"], m, actor)
    route = [m] + ([second] if second else [])
    for r in pending:
        require(len(route) >= len(r["proposal"]["route"]))
        ledger.save(db, dict(r, proposal=dict(r["proposal"], route=route), step=0, signer=None))
        ledger.event(
            db, actor, e, "reroute", dict(previous=r["proposal"]["route"], route=route), r["id"], oid
        )
        management.notify(db, m, "A leave review was reassigned.")
    return e, {"route": route, "pending": [str(r["id"]) for r in pending]}


def change(db, actor, cmd, f, today, oid):
    e = f["employee"]
    p = person(db, e)
    if cmd == "reroute":
        return reroute(db, e, f, today, actor, oid)
    due = p["cutoff"] and p["cutoff"] <= now(db)
    if cmd in ("schedule", "disable", "rescind"):
        require(p["status"] in ("active", "scheduled") and not due)
        if cmd != "rescind":
            require(
                db.execute(
                    """SELECT 1 FROM staff_account JOIN life_person USING(employee_id)
              WHERE is_hr AND status='active' AND employee_id<>%s""",
                    (e,),
                ).fetchone(),
                "Ensure active HR coverage.",
            )
        case = open_case(db, e, "exit")
        if cmd == "disable":
            disable(db, e, oid, today)
            return e, blockers(db, e)
        if cmd == "rescind":
            require(case)
            update(db, case, state="cancelled")
            db.execute(
                "UPDATE life_person SET status='active',epoch=epoch+1,revision=revision+1,settle=NULL,cutoff=NULL WHERE employee_id=%s",
                (e,),
            )
            return e
        cutoff = date.fromisoformat(f["cutoff"])
        require(cutoff > today, "Choose a future UTC day.", 422)
        if case:
            case["due"] = cutoff
            update(db, case)
        else:
            put(db, "exit", oid, e, due=cutoff)
        db.execute(
            """UPDATE life_person SET status='scheduled',cutoff=%s::date::timestamp AT TIME ZONE 'UTC',
            settle=%s,epoch=epoch+1,revision=revision+1 WHERE employee_id=%s""",
            (cutoff, cutoff, e),
        )
        return e, blockers(db, e, cutoff)
    if cmd == "catch_up":
        require(due and p["status"] == "scheduled")
        disable(db, e, oid, today)
        return e
    require(p["status"] == "blocked", "Disable access first.")
    before = blockers(db, e)
    case = open_case(db, e, "exit")
    if cmd == "settle":
        require(not case["data"].get("settled"))
        settle_subject(db, e, p, today, actor, oid)
    if cmd == "handoff":
        require(before["tickets"])
        for op in before["tickets"]:
            put(db, "handoff", op, e, actor)
    if cmd == "close":
        require(
            case["data"].get("settled") and not any(before.values()), "Resolve clearance blockers first."
        )
        update(db, case, state="closed")
        db.execute("UPDATE life_person SET status='closed',revision=revision+1 WHERE employee_id=%s", (e,))
    return e, before
