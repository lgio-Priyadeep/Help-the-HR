"""Local operator CLI. Secrets are issued once after commit, never accepted as arguments."""

import argparse
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import UUID, uuid5

from fastapi import HTTPException
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app import access, ledger
from app import lifecycle as life
from db.migrate import connect


def provision(
    employee,
    manager=None,
    days=20,
    action="activate",
    hr=False,
    *,
    operation,
    revision=None,
    reason="verified",
):
    if not re.fullmatch(r"E[0-9]{3}", employee) or employee in ("E102", "E103"):
        raise ValueError("Invalid employee ID.")
    operation = str(UUID(str(operation)))
    fingerprint = sha256(str((employee, action, revision, reason, manager, days, hr)).encode()).hexdigest()
    key = secrets.token_urlsafe(32)
    digest = sha256(key.encode()).hexdigest()
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        db.row_factory = dict_row
        access.lock(db, True)
        if db.execute("SELECT 1 FROM lifecycle_install WHERE version=5 AND attendance_ready()").fetchone() is None:
            raise ValueError("Upgrade the workflow database first.")
        prior = db.execute(
            "SELECT fingerprint FROM life_event WHERE actor='operator' AND operation=%s", (operation,)
        ).fetchone()
        if prior:
            if prior["fingerprint"] != fingerprint:
                raise ValueError("Operation already used.")
            return None
        today = life.day(db)
        if action == "bootstrap":
            if not db.execute(
                "INSERT INTO employee VALUES(%s) ON CONFLICT DO NOTHING RETURNING employee_id", (employee,)
            ).fetchone():
                raise ValueError("ID unavailable.")
            db.execute(
                "INSERT INTO life_person(employee_id,status,activated) VALUES(%s,'active',clock_timestamp())",
                (employee,),
            )
            hr = True
        else:
            p = life.person(db, employee)
            if action != "disable" and p["revision"] != revision:
                raise ValueError("Review the current revision.")
            if action == "activate":
                case = life.open_case(db, employee, "hire")
                if p["status"] != "ready" or today < p["start_day"] or not case:
                    raise ValueError("Hire is not ready.")
                if case["data"].get("template") != 1:
                    raise ValueError("HR must review the current checklist.")
                f = p["profile"]
                manager = f["manager"]
                days = Decimal(str(f["days"]))
                reviewer = case["data"]["approved"]
                life.require_active(db, reviewer)
                life.require_active(db, manager)
                life.catalog(db, f)
                approved = date.fromisoformat(case["data"]["approved_on"])
                end = p["start_day"] + timedelta(days=f["probation"] - 1)
                if (
                    not life.person(db, reviewer)["is_hr"]
                    or approved.year != today.year
                    or (f["probation"] and end < today and approved < today)
                ):
                    raise ValueError("HR must renew approval.")
                db.execute(
                    """UPDATE life_person SET status='active',activated=clock_timestamp(),epoch=epoch+1,
                 revision=revision+1 WHERE employee_id=%s""",
                    (employee,),
                )
                life.update(db, case, state="activated")
            elif action == "disable":
                from app.departure import disable

                disable(db, employee, operation, today)
            else:
                life.require_active(db, employee)
                if action == "rotate":
                    db.execute(
                        "UPDATE staff_account SET key_digest=%s WHERE employee_id=%s", (digest, employee)
                    )
                elif action == "promote":
                    db.execute(
                        "UPDATE staff_account SET is_hr=true,revision=revision+1 WHERE employee_id=%s",
                        (employee,),
                    )
                elif action != "allocate":
                    raise ValueError("Unsupported operation")
                db.execute(
                    "UPDATE life_person SET epoch=epoch+1,revision=revision+1 WHERE employee_id=%s",
                    (employee,),
                )
        if action in ("activate", "bootstrap"):
            db.execute(
                "INSERT INTO staff_account(employee_id,key_digest,manager,is_hr) VALUES (%s,%s,%s,%s)",
                (employee, digest, manager, hr),
            )
            db.execute(
                """INSERT INTO leave_wallet(employee_id,leave_year,source,granted)
              SELECT %s,%s,k,0 FROM unnest(ARRAY['earned','casual','sick','unpaid']) k""",
                (employee, today.year),
            )
        if action in ("activate", "bootstrap", "allocate"):
            if not 0 <= days <= 366 or not ledger.ready(db, employee, today):
                raise ValueError("Check grant and annual maintenance.")
            if not db.execute(
                """INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days)
              VALUES(%s,%s,%s,0) ON CONFLICT DO NOTHING""",
                (employee, today.year, days),
            ).rowcount:
                raise ValueError("Existing allocation.")
            ledger.event(
                db, None, employee, "grant", dict(annual=str(days), year=today.year, by="operator")
            )
        if action == "activate":

            def ident(s):
                return str(uuid5(UUID(operation), s))

            due = today + timedelta(days=7)
            life.put(db, "onboard", ident("onboard"), employee, reviewer, due)
            life.task(db, ident("induct"), employee, manager, "Manager induction", due, "induction")
            life.put(
                db,
                "document",
                ident("book"),
                employee,
                employee,
                due,
                label="Handbook",
                mode="issue",
                audience="staff",
                version=0,
            )
            life.task(
                db,
                ident("ack"),
                employee,
                employee,
                "Acknowledge handbook",
                due,
                "document",
                link=ident("book"),
            )
            if f["equipment"]:
                life.task(db, ident("kit"), employee, employee, "Receive equipment", due, "equipment")
            if f["probation"]:
                life.put(db, "probation", ident("review"), employee, manager, end, cycle=1)
        db.execute(
            """INSERT INTO life_event(actor,subject,action,operation,fingerprint,details)
            VALUES('operator',%s,%s,%s,%s,%s)""",
            (employee, action, operation, fingerprint, Jsonb(dict(reason=reason))),
        )
        if today != life.day(db):
            raise ValueError("UTC day changed. Retry.")
    return key if action in ("activate", "bootstrap", "rotate") else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["bootstrap", "activate", "rotate", "allocate", "promote", "disable"]
    )
    parser.add_argument("employee")
    parser.add_argument("--operation", type=UUID, required=True)
    parser.add_argument("--revision", type=int)
    parser.add_argument("--reason", choices=sorted(life.ENUM["reason"]), required=True)
    parser.add_argument("--days", type=int, default=20)
    args = parser.parse_args()
    try:
        key = provision(**vars(args))
    except (ValueError, HTTPException) as exc:
        parser.error(str(exc))
    print(
        "Private sign-in key for " + args.employee + " " + key
        if key
        else "Operation recorded. No key reissued."
    )
