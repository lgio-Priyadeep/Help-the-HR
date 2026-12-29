"""Reviewed employee lifecycle commands. No client-supplied principal or clock."""

import hmac
import re
import time
import unicodedata
from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid5

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import access, management, workflow
from app.ledger import require


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class People(Strict):
    action: Literal["people"]
    page: Literal[
        "people", "tasks", "documents", "assets", "organization", "cases", "history", "blockers", "receipt"
    ] = "people"
    after: Annotated[str, Field(max_length=100)] = ""
    employee: Annotated[str, Field(pattern=r"^E[0-9]{3}$")] | None = None
    operation: str | None = None
    overdue: bool = False


# Every action has an exact, closed set of input fields.
FIELDS = {
    "catalog": "kind code label",
    "archive": "kind code",
    "hire": "employee name manager department designation start days probation equipment",
    "revise": "employee name manager department designation start days probation equipment",
    "ready": "employee",
    "cancel_hire": "employee reason",
    "transfer": "employee manager department designation",
    "correction": "name",
    "correct": "id choice",
    "finish": "employee",
    "task": "employee owner label due dependency optional",
    "complete": "id",
    "waive": "id reason",
    "reassign": "id owner due",
    "requirement": "employee label audience mode due",
    "publish": "id handle digest expiry",
    "acknowledge": "id",
    "verify": "id choice reason",
    "purge": "id version reason",
    "register": "code label condition",
    "issue": "code employee due",
    "receive": "id",
    "dispute": "id reason",
    "return": "id",
    "inspect": "id condition",
    "writeoff": "id reason",
    "authorize_loss": "id",
    "repair": "code",
    "enroll": "employee start probation",
    "reviewer": "id owner",
    "recommend": "id advice",
    "decide": "id outcome extension reason",
    "schedule": "employee cutoff reason",
    "rescind": "employee reason",
    "disable": "employee reason",
    "catch_up": "employee",
    "settle": "employee",
    "reroute": "employee manager second",
    "close": "employee",
    "handoff": "employee reason",
}
ENUM = {
    "kind": {"department", "designation"},
    "choice": {"accept", "reject"},
    "mode": {"issue", "submit"},
    "audience": {"staff", "hr"},
    "condition": {"good", "damaged"},
    "advice": {"confirm", "extend"},
    "outcome": {"confirm", "extend", "revise"},
    "reason": {
        "correction",
        "missing",
        "damaged",
        "departure",
        "other",
        "verified",
        "replacement",
        "incomplete",
    },
}


class Command(Strict):
    action: Literal["lifecycle"]
    command: str
    fields: dict
    operation: Annotated[str, Field(pattern=r"^[a-f0-9-]{36}$")]
    review: Annotated[str, Field(pattern=r"^[0-9]{1,12}\.[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        if (
            str(UUID(self.operation)) != self.operation
            or self.command not in FIELDS
            or set(self.fields) != set(FIELDS[self.command].split())
        ):
            raise ValueError("Invalid operation")
        for k, v in self.fields.items():
            valid = False
            if k in ("probation", "version", "extension"):
                valid = type(v) == int and 0 <= v <= (2147483647 if k == "version" else 365)
            elif k == "days":
                valid = type(v) in (int, float) and 0 <= v <= 366 and v * 2 == int(v * 2)
            elif k in ("equipment", "optional"):
                valid = type(v) == bool
            elif isinstance(v, str):
                if k in ENUM:
                    valid = v in ENUM[k]
                elif k in ("employee", "owner", "manager", "second"):
                    valid = (
                        (not v and k in ("manager", "second"))
                        or re.fullmatch(r"E[0-9]{3}", v)
                        and v not in ("E102", "E103")
                    )
                elif k in ("start", "due", "cutoff", "expiry"):
                    valid = (not v and k == "expiry") or (
                        str(date.fromisoformat(v)) == v
                        and date(1900, 1, 1) <= date.fromisoformat(v) <= date(9998, 12, 31)
                    )
                elif k in ("label", "name"):
                    self.fields[k] = unicodedata.normalize("NFC", v.strip())
                    valid = 0 < len(self.fields[k]) <= 100 and self.fields[k].isprintable()
                elif k in ("code", "department", "designation"):
                    self.fields[k] = v.strip().upper()
                    valid = re.fullmatch(r"[A-Z0-9](?:[A-Z0-9-]{0,30}[A-Z0-9])?", self.fields[k])
                elif k == "digest":
                    valid = re.fullmatch("[a-f0-9]{64}", v)
                else:
                    valid = (k == "dependency" and not v) or str(UUID(v)) == v
            if not valid:
                raise ValueError(k)
        return self


def day(db):
    return workflow.today_utc(db)


def person(db, e):
    row = db.execute(
        """SELECT p.*,a.manager,a.is_hr FROM life_person p LEFT JOIN staff_account a USING(employee_id)
        WHERE employee_id=%s""",
        (e,),
    ).fetchone()
    require(row, "Record unavailable.", 404)
    return row


def item(db, kind, ident):
    row = db.execute("SELECT * FROM life_item WHERE kind=%s AND id=%s", (kind, ident)).fetchone()
    require(row, "Record unavailable.", 404)
    return row


def put(db, kind, ident, subject=None, owner=None, due=None, **data):
    db.execute(
        """INSERT INTO life_item(kind,id,subject,owner_id,due,state,data)
        VALUES(%s,%s,%s,%s,%s,'open',%s)""",
        (kind, ident, subject, owner, due, Jsonb(data)),
    )


def update(db, row, *, state=None, **changes):
    data = {**row["data"], **changes}
    db.execute(
        """UPDATE life_item SET state=%s,data=%s,owner_id=%s,due=%s,revision=revision+1 WHERE kind=%s AND id=%s""",
        (state or row["state"], Jsonb(data), row["owner_id"], row["due"], row["kind"], row["id"]),
    )


def open_case(db, e, kind):
    return db.execute(
        "SELECT * FROM life_item WHERE subject=%s AND kind=%s AND state='open'", (e, kind)
    ).fetchone()


def task(db, ident, e, owner, label, due, step="manual", **fields):
    put(db, "task", ident, e, owner, due, label=label, step=step, **fields)
    management.notify(db, owner, "A new staff task is ready.")


def require_active(db, e):
    require(e and access.eligible(db, e), "Choose an active employee.")


def catalog(db, f):
    for k in ("department", "designation"):
        require(item(db, k, f[k])["state"] == "open", "Choose an active catalog entry.")


def validate_task_transfer(db, e, manager):
    if not manager:
        require(
            not db.execute(
                "SELECT 1 FROM life_item WHERE subject=%s AND state='open' AND kind='task' AND data->>'step'='induction'",
                (e,),
            ).fetchone(),
            "Assign an induction manager first.",
        )


def transfer_tasks(db, e, former, new, actor=None):
    db.execute("""UPDATE life_person SET profile=profile||jsonb_build_object('manager',%s::text),
                  revision=revision+1 WHERE employee_id=%s""", (new, e))
    for row in db.execute(
        """SELECT * FROM life_item WHERE subject=%s AND state='open'
          AND (kind='probation' OR (kind='task' AND owner_id=%s))""",
        (e, former),
    ).fetchall():
        row["owner_id"] = new
        update(db, row, advice=None, recommender=None)
        if new:
            management.notify(db, new, "A staff assignment changed.")
    db.execute(
        "UPDATE life_person SET epoch=epoch+1, revision=revision+1 WHERE employee_id=ANY(%s)",
        ([x for x in (former, new) if x and x != actor],),
    )


def hire(db, actor, cmd, f, today, oid):
    e = f["employee"]
    if cmd in ("hire", "revise"):
        catalog(db, f)
        require_active(db, f["manager"])
        require(f["manager"] != e and date.fromisoformat(f["start"]) >= today, "Check start and manager.")
        if cmd == "hire":
            require(
                db.execute(
                    "INSERT INTO employee VALUES(%s) ON CONFLICT DO NOTHING RETURNING employee_id", (e,)
                ).fetchone(),
                "ID reserved. Choose an unused ID.",
            )
            db.execute("INSERT INTO life_person(employee_id,status) VALUES(%s,'draft')", (e,))
        else:
            require(person(db, e)["status"] in ("draft", "ready"))
            db.execute(
                "UPDATE life_item SET state='superseded',revision=revision+1 WHERE subject=%s AND kind IN ('hire','task') AND state='open'",
                (e,),
            )
        db.execute(
            "UPDATE life_person SET profile=%s,start_day=%s,status='draft',revision=revision+1 WHERE employee_id=%s",
            (Jsonb(f), f["start"], e),
        )
        labels = {k: item(db, k, f[k])["data"]["label"] for k in ("department", "designation")}
        put(db, "hire", oid, e, actor, f["start"], template=1, labels=labels, **f)
        task(
            db,
            str(uuid5(UUID(oid), "prepare")),
            e,
            actor,
            "Verify pre-start details",
            f["start"],
            "prepare",
        )
    else:
        p = person(db, e)
        require(p["status"] in ("draft", "ready"))
        case = open_case(db, e, "hire")
        if cmd == "cancel_hire":
            db.execute(
                "UPDATE life_item SET state='cancelled',revision=revision+1 WHERE subject=%s AND state='open'",
                (e,),
            )
            status = "cancelled"
        else:
            require(
                p["status"] == "draft" and not open_case(db, e, "task"),
                "Complete pre-start verification first.",
            )
            require(case["data"].get("template") == 1, "Revise the hire checklist.")
            require_active(db, p["profile"]["manager"])
            catalog(db, p["profile"])
            update(db, case, approved=actor, approved_on=str(today))
            status = "ready"
        db.execute(
            "UPDATE life_person SET status=%s, revision=revision+1 WHERE employee_id=%s", (status, e)
        )
    return e


def staff_command(db, actor, cmd, f, today, oid, hr):
    e = f.get("employee", actor)
    if cmd in ("catalog", "archive"):
        require(hr, "HR required.", 403)
        k, code = f["kind"], f["code"]
        if cmd == "archive":
            require(
                not db.execute(
                    """SELECT 1 FROM life_person WHERE status NOT IN ('cancelled','closed')
                 AND profile->>%s=%s""",
                    (k, code),
                ).fetchone(),
                "Catalog entry in use.",
            )
            row = item(db, k, code)
            require(row["state"] == "open")
            update(db, row, state="archived")
        else:
            row = db.execute("SELECT * FROM life_item WHERE kind=%s AND id=%s", (k, code)).fetchone()
            if row:
                require(row["state"] == "open", "Code retired.")
                update(db, row, label=f["label"])
            else:
                put(db, k, code, label=f["label"])
        return None
    if cmd in ("hire", "revise", "ready", "cancel_hire"):
        require(hr and actor != e, "Independent HR required.", 403)
        return hire(db, actor, cmd, f, today, oid)
    if cmd == "correction":
        require_active(db, actor)
        require(not open_case(db, actor, "correction"))
        put(db, "correction", oid, actor, name=f["name"])
    elif cmd in ("correct", "complete", "waive", "reassign"):
        row = item(db, "correction" if cmd == "correct" else "task", f["id"])
        e = row["subject"]
        require(
            hr and e != actor or (cmd == "complete" and row["owner_id"] == actor),
            "Record unavailable.",
            404,
        )
        require(row["state"] == "open")
        p = person(db, e)
        require(
            p["status"] in ("draft", "active", "scheduled")
            and (
                not p["cutoff"]
                or db.execute("SELECT clock_timestamp()<%s AS ok", (p["cutoff"],)).fetchone()["ok"]
            )
        )
        if cmd == "correct":
            if f["choice"] == "accept":
                db.execute(
                    "UPDATE life_person SET profile=profile||%s, revision=revision+1 WHERE employee_id=%s",
                    (Jsonb({"name": row["data"]["name"]}), e),
                )
            update(db, row, state=f["choice"])
            management.notify(db, e, "Your profile request has been reviewed.")
        elif cmd == "complete":
            require(
                row["owner_id"] == actor and row["data"]["step"] in ("prepare", "manual", "induction"),
                "Assigned evidence required.",
            )
            if row["data"]["step"] == "prepare":
                require(hr, "HR required.", 403)
            dep = row["data"].get("dependency")
            if dep:
                require(item(db, "task", dep)["state"] in ("done", "waived"), "Complete the prerequisite.")
            update(db, row, state="done")
        elif cmd == "waive":
            require(row["data"].get("optional"), "Required task.")
            update(db, row, state="waived")
        else:
            require_active(db, f["owner"])
            require(row["data"]["step"] in ("manual", "induction", "prepare"))
            require(
                f["owner"] in (e, p["manager"]) or person(db, f["owner"])["is_hr"],
                "Choose the subject, manager or HR.",
            )
            if row["data"]["step"] == "prepare":
                require(person(db, f["owner"])["is_hr"])
            row.update(owner_id=f["owner"], due=f["due"])
            update(db, row)
            management.notify(db, f["owner"], "A task has been reassigned.")
    else:
        require(hr and actor != e, "Independent HR required.", 403)
        require_active(db, e)
        p = person(db, e)
        if cmd == "transfer":
            catalog(db, f)
            manager = f["manager"] or None
            if manager:
                require_active(db, manager)
            from app.leave_admin import validate_transfer

            validate_transfer(db, e, manager, today)
            db.execute(
                "UPDATE staff_account SET manager=%s,revision=revision+1 WHERE employee_id=%s", (manager, e)
            )
            db.execute(
                "UPDATE life_person SET profile=profile||%s,revision=revision+1 WHERE employee_id=%s",
                (Jsonb(f), e),
            )
            if manager != p["manager"]:
                validate_task_transfer(db, e, manager)
                transfer_tasks(db, e, p["manager"], manager, actor)
            management.notify(db, e, "Your reporting details changed.")
        elif cmd == "task":
            require_active(db, f["owner"])
            require(f["owner"] in (e, p["manager"]) or person(db, f["owner"])["is_hr"])
            if f["dependency"]:
                prior = item(db, "task", f["dependency"])
                require(prior["subject"] == e and prior["state"] in ("open", "done", "waived"))
                require(prior["due"] <= date.fromisoformat(f["due"]))
            task(
                db,
                oid,
                e,
                f["owner"],
                f["label"],
                f["due"],
                optional=f["optional"],
                dependency=f["dependency"],
            )
        elif cmd == "finish":
            case = open_case(db, e, "onboard")
            require(case, "No open onboarding.")
            require(
                not db.execute(
                    """SELECT 1 FROM life_item WHERE subject=%s AND state='open' AND
               ((kind='task' AND NOT coalesce((data->>'optional')::boolean,false)) OR kind='document')""",
                    (e,),
                ).fetchone(),
                "Required work remains.",
            )
            require(
                not db.execute(
                    """SELECT 1 FROM life_item WHERE kind='document' AND subject=%s AND state='done'
                AND nullif(data->>'expiry','')::date<%s""",
                    (e, today),
                ).fetchone(),
                "Replace expired evidence.",
            )
            db.execute(
                "UPDATE life_item SET state='skipped',data=data||jsonb_build_object('reason','onboarding complete'),revision=revision+1 WHERE subject=%s AND kind='task' AND state='open'",
                (e,),
            )
            update(db, case, state="done")
            management.notify(db, e, "Onboarding complete.")
        else:
            require(False, "Unknown action.", 422)
    return e


def apply(db, actor, body, today):
    cmd, f, oid = body.command, body.fields, body.operation
    hr = person(db, actor)["is_hr"]
    if cmd in ("schedule", "rescind", "disable", "catch_up", "settle", "reroute", "close", "handoff"):
        from app.departure import change

        require(hr and f["employee"] != actor, "Independent HR required.", 403)
        return change(db, actor, cmd, f, today, oid)
    if cmd in (
        "register",
        "issue",
        "receive",
        "dispute",
        "return",
        "inspect",
        "writeoff",
        "authorize_loss",
        "repair",
        "enroll",
        "reviewer",
        "recommend",
        "decide",
        "requirement",
        "publish",
        "acknowledge",
        "verify",
        "purge",
    ):
        from app.resources import change

        return change(db, actor, cmd, f, today, oid, hr)
    return staff_command(db, actor, cmd, f, today, oid, hr)


def dependencies(db, actor, body):
    # The roster is bounded to 998 IDs. Include relationship and scheduling changes in every review.
    rows = db.execute("""SELECT p.employee_id,p.revision,p.epoch,p.status,p.cutoff,a.manager,a.is_hr,a.revision AS staff_rev,
      (p.cutoff IS NULL OR p.cutoff>clock_timestamp()) AS within_time
      FROM life_person p LEFT JOIN staff_account a USING(employee_id) ORDER BY p.employee_id""").fetchall()
    items = db.execute(
        """SELECT kind,id,revision FROM life_item WHERE subject=ANY(%s) OR kind IN ('department','designation')
      OR id=ANY(%s) ORDER BY kind,id""",
        ([actor, body.fields.get("employee")], [body.fields.get("id"), body.fields.get("code")]),
    ).fetchall()
    cases = []
    if body.command in ("schedule", "disable", "settle", "reroute", "close", "transfer"):
        cases = db.execute(
            """SELECT id,revision,deadline FROM leave_case WHERE employee_id=%s OR
            (state='pending' AND proposal->'route' ? %s) ORDER BY id""",
            (body.fields["employee"], body.fields["employee"]),
        ).fetchall()
    return workflow.digest([rows, items, cases, db.execute("SELECT max(id) FROM leave_rule").fetchone()])


def change(session, body, check, preview):
    from uuid import uuid4

    from fastapi import HTTPException

    try:
        return reviewed(session, body, check, preview)
    except HTTPException as error:
        if error.status_code == 403:
            with workflow.connect() as db:
                db.execute(
                    """INSERT INTO life_event(actor,action,operation,details)
                    VALUES(%s,'denied',%s,%s)""",
                    (session.actor, str(uuid4()), Jsonb(dict(command=body.command))),
                )
        raise


def reviewed(session, body, check, preview):
    actor = session.actor
    fingerprint = workflow.digest(body.model_dump(exclude={"review"}))
    with workflow.connect() as db:
        access.lock(db, True)
        access.verify(db, actor, session.epoch)
        check()
        prior = db.execute(
            "SELECT fingerprint FROM life_event WHERE actor=%s AND operation=%s", (actor, body.operation)
        ).fetchone()
        if prior:
            require(not preview and hmac.compare_digest(fingerprint, prior["fingerprint"]))
            return {"saved": True}
        require(preview or body.review, "Review before confirming.", 422)
        today = day(db)
        deps = dependencies(db, actor, body)
        # Execute the exact constraints in a rollback-only savepoint for previews.
        with db.transaction(force_rollback=preview):
            result = apply(db, actor, body, today)
            e, effects = result if isinstance(result, tuple) else (result, {})
            fields = {k: v for k, v in body.fields.items() if k not in ("handle", "digest")}
            summary = dict(command=body.command, employee=e, changes=fields, effects=effects)
            now = int(time.time())
            stamp = now if preview else int(body.review.split(".")[0])
            msg = workflow.digest(
                [actor, session.tab, session.epoch, today, stamp, fingerprint, deps, summary]
            )
            token = f"{stamp}." + hmac.digest(workflow._SECRET, msg.encode(), "sha256").hex()
            check()
            require(day(db) == today)
            if preview:
                return {"review": token, "summary": summary}
            require(
                0 <= now - stamp < 300 and hmac.compare_digest(token, body.review),
                "Review expired or changed. Refresh.",
            )
            db.execute(
                """INSERT INTO life_event(actor,subject,action,operation,fingerprint,details)
                VALUES(%s,%s,%s,%s,%s,%s)""",
                (actor, e, body.command, body.operation, fingerprint, Jsonb(summary)),
            )
            access.verify(db, actor, session.epoch)
            check()
            return {"saved": True}


def view(session, body):
    actor = session.actor
    with workflow.connect() as db:
        access.lock(db)
        access.verify(db, actor, session.epoch)
        hr = person(db, actor)["is_hr"]
        e = body.employee
        if body.page == "receipt":
            return {
                "saved": bool(
                    db.execute(
                        "SELECT 1 FROM life_event WHERE actor=%s AND operation=%s", (actor, body.operation)
                    ).fetchone()
                )
            }
        if body.page == "blockers":
            from app.departure import blockers

            require(hr and e and e != actor, "HR access required.", 403)
            return blockers(db, e)
        if body.page == "people":
            rows = db.execute(
                """SELECT p.employee_id id,p.status,p.revision,p.start_day,p.profile,a.manager,a.is_hr,p.cutoff
             FROM life_person p LEFT JOIN staff_account a USING(employee_id) WHERE
              (%s OR p.employee_id=%s OR (a.manager=%s AND life_access(p.employee_id,p.epoch)))
              AND (%s::text IS NULL OR p.employee_id=%s) AND p.employee_id>%s ORDER BY p.employee_id LIMIT 51""",
                (hr, actor, actor, e, e, body.after),
            ).fetchall()
            for r in rows:
                if not hr or r["id"] == actor:
                    r["profile"] = {
                        k: v for k, v in r["profile"].items() if k in ("name", "department", "designation")
                    }
                    r.pop("cutoff")
                    if r["status"] == "scheduled":
                        r["status"] = "active"
        elif body.page == "history":
            require(
                not body.after or (body.after.isascii() and body.after.isdigit() and len(body.after) < 19),
                "Invalid cursor.",
                422,
            )
            rows = db.execute(
                """SELECT id::text AS id,actor,subject,action,created,details FROM life_event h
              WHERE (%s OR (subject=%s AND actor=%s)) AND (%s::text IS NULL OR subject=%s)
              AND NOT (subject IS NOT DISTINCT FROM %s AND action IN ('schedule','disable','rescind'))
              AND h.id<%s ORDER BY h.id DESC LIMIT 51""",
                (hr, actor, actor, e, e, actor, int(body.after or 2**63 - 1)),
            ).fetchall()
            for r in rows:
                if not hr or r["subject"] == actor:
                    r.pop("details")
                    r.pop("actor")
        else:
            kinds = {
                "organization": ["department", "designation"],
                "tasks": ["task"],
                "documents": ["document"],
                "assets": ["asset", "custody"],
                "cases": ["probation", "correction", "hire", "onboard", "exit"],
            }[body.page]
            rows = db.execute(
                """SELECT *,kind||'/'||id AS cursor FROM life_item i WHERE kind=ANY(%s) AND NOT (kind='exit' AND subject=%s)
                AND (%s::text IS NULL OR subject=%s) AND (NOT %s OR (state='open' AND due<%s))
                AND (%s OR kind IN ('department','designation') OR
                  (kind='task' AND owner_id=%s) OR
                  (kind='probation' AND owner_id=%s AND state='open') OR
                  (subject=%s AND (kind IN ('onboard','custody','probation','correction') OR
                     (kind='document' AND data->>'audience'='staff'))))
                AND kind||'/'||id>%s ORDER BY kind||'/'||id LIMIT 51""",
                (kinds, actor, e, e, body.overdue, day(db), hr, actor, actor, actor, body.after),
            ).fetchall()
            for r in rows:
                if not hr or r["subject"] == actor:
                    r["data"] = {
                        k: v
                        for k, v in r["data"].items()
                        if k
                        in (
                            "label",
                            "step",
                            "tag",
                            "condition",
                            "version",
                            "mode",
                            "expiry",
                            "received",
                            "requested",
                            "outcome",
                            "optional",
                        )
                    }
        return {
            "rows": rows[:50],
            "next": (rows[49].get("cursor") or rows[49]["id"]) if len(rows) > 50 else None,
            "hr": hr,
        }
