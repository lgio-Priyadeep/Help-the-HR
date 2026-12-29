"""Idempotent workflow maintenance. No HTTP clock overrides."""

from datetime import date, timedelta
from decimal import Decimal
import logging
import sys
import time
import psycopg
from app import ledger, management, workflow,lifecycle_worker

DEFAULT = dict(annual=40, casual=0, earned=0, sick=0, cap=10, expiry="03-31")


def rollover(db, employee, today):
    start = db.execute(
        """SELECT greatest(extract(year FROM activated)::int,
        coalesce((SELECT min(leave_year) FROM leave_wallet WHERE employee_id=%s),0)) y FROM leave_install""",
        (employee,),
    ).fetchone()["y"]
    for year in range(start + 1, today.year + 1):
        key = f"grant/{employee}/{year}"
        if db.execute("SELECT id FROM leave_event WHERE once_key=%s", (key,)).fetchone():
            continue
        rules = ledger.rules(db, date(year, 1, 1)).get("policy", {})
        override = rules.get(employee, {})
        policy = override if override.get("year") == year else rules.get("*", DEFAULT)
        prev = db.execute(
            """SELECT allocated_days-used_days AS remaining FROM leave_balance
            WHERE employee_id=%s AND leave_year=%s""",
            (employee, year - 1),
        ).fetchone()
        left = prev["remaining"] if prev else Decimal(0)
        carry = min(int(left * 2), policy["cap"])
        expiry = date.fromisoformat(f"{year}-{policy['expiry']}")
        annual = db.execute(
            """INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days)
            VALUES(%s,%s,%s,0) ON CONFLICT DO NOTHING""",
            (employee, year, Decimal(policy["annual"]) / 2),
        )
        for k in ("earned", "casual", "sick", "unpaid", "carry"):
            db.execute(
                """INSERT INTO leave_wallet(employee_id,leave_year,source,granted,expires)
                VALUES(%s,%s,%s,%s,%s)""",
                (
                    employee,
                    year,
                    k,
                    carry if k == "carry" else policy.get(k, 0),
                    expiry if k == "carry" else None,
                ),
            )
        ledger.event(
            db, None, employee, "grant", dict(year=year, policy=policy, existing=not annual.rowcount), key=key
        )
        ledger.event(
            db, None, employee, "carry", dict(year=year, units=carry, expires=str(expiry)), key=key + "/carry"
        )
        ledger.event(
            db,
            None,
            employee,
            "forfeit",
            dict(year=year - 1, days=str(left - Decimal(carry) / 2)),
            key=key + "/loss",
        )
        management.notify(db, employee, f"Leave allocations ready for {year}.")
    for w in db.execute(
        """SELECT * FROM leave_wallet WHERE employee_id=%s AND expires<%s""", (employee, today)
    ):
        ledger.event(
            db,
            None,
            employee,
            "carry_expiry",
            dict(year=w["leave_year"], units=w["granted"] - w["spent"]),
            key=f"expired/{employee}/{w['leave_year']}",
        )


def maintain(db, employee, today, now):
    ledger.expire(db, employee, today)
    rollover(db, employee, today)
    config = ledger.rules(db, today)
    for row in ledger.cases(db, employee, today):

        def send(recipient, kind, message):
            key = f"{kind}/{row['id']}/{row['revision']}/{row['step']}/{recipient}"
            if ledger.event(db, None, employee, kind, dict(recipient=recipient), row["id"], key=key):
                management.notify(db, recipient, message)

        if row["proposal"] and (
            now - row["created"] >= timedelta(days=1) or row["deadline"] <= today + timedelta(days=2)
        ):
            for reviewer in ledger.reviewers(row, config, today):
                send(reviewer, "pending_reminder", "Leave review due. Open Requests and decisions.")
        if row["approved"] and today < date.fromisoformat(row["approved"]["starts"]) <= today + timedelta(
            days=2
        ):
            send(employee, "upcoming", "Approved leave starts soon. Check your requests.")


def run():
    life_failures=lifecycle_worker.run()
    with workflow.connect(worker=True) as db:
        users = db.execute("SELECT employee_id FROM staff_account ORDER BY employee_id").fetchall()
    failures = 0
    for user in users:
        employee = user["employee_id"]
        try:
            with workflow.connect(worker=True) as db:
                db.execute("SELECT pg_advisory_xact_lock_shared(4101,0)")
                db.execute("SELECT pg_advisory_xact_lock(4100,%s)", (int(employee[1:]),))
                today = workflow.today_utc(db)
                if db.execute("SELECT 1 FROM life_person WHERE employee_id=%s AND life_access(employee_id,epoch)",(employee,)).fetchone():
                    maintain(db, employee, today, db.execute("SELECT clock_timestamp() n").fetchone()["n"])
                    if not db.execute("SELECT 1 FROM life_person WHERE employee_id=%s AND life_access(employee_id,epoch)",(employee,)).fetchone():
                        raise RuntimeError("Access ended")
                if today != workflow.today_utc(db):
                    raise RuntimeError("Date changed")
        except (psycopg.Error, RuntimeError, ValueError):
            logging.error("Maintenance transaction failed")
            failures += 1
    with workflow.connect(worker=True) as db:
        db.execute(
            """INSERT INTO leave_job VALUES('worker',clock_timestamp(),%s) ON CONFLICT(name)
           DO UPDATE SET finished=excluded.finished,failures=excluded.failures""",
            (failures,),
        )
    return failures+life_failures


if __name__ == "__main__":
    if "--health" in sys.argv:
        with workflow.connect(worker=True) as db:
            result = db.execute("""SELECT count(*)=2 AND bool_and(finished>clock_timestamp()-interval '30 minutes' AND failures=0)
              AND EXISTS(SELECT 1 FROM lifecycle_install WHERE version=5) ok
              FROM leave_job WHERE name IN ('worker','lifecycle')""").fetchone()
            print(result)
            sys.exit(0 if result and result["ok"] else 1)
    while True:
        failures = run()
        if "--once" in sys.argv:
            sys.exit(int(bool(failures)))
        time.sleep(600)
