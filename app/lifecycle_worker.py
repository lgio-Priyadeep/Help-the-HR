"""Due exits are materialized separately from notices and leave rollover."""

import logging
from uuid import uuid4

import psycopg

from app import access, departure, management, workflow


def reminders(db, e, today):
    for expired in db.execute(
        """UPDATE life_item SET state='open',revision=revision+1
        WHERE subject=%s AND kind='document' AND state='done' AND nullif(data->>'expiry','')::date<%s RETURNING id""",
        (e, today),
    ):
        db.execute(
            "INSERT INTO life_event(actor,subject,action,operation) VALUES('scheduler',%s,'expired',%s)",
            (e, str(uuid4())),
        )
        departure.notify_hr(db, e)
    for row in db.execute(
        """SELECT * FROM life_item WHERE subject=%s AND state='open'
        AND kind IN ('task','probation','document','custody') AND due<=%s::date+7 ORDER BY due,id""",
        (e, today),
    ):
        delta = (row["due"] - today).days
        stage = "late" if delta < 0 else "due" if not delta else "soon"
        owners = set()
        if row["owner_id"]:
            owners.add(row["owner_id"])
        if delta < 0 or not owners or row["data"].get("advice"):
            owners.update(
                x["employee_id"]
                for x in db.execute(
                    "SELECT employee_id FROM staff_account WHERE is_hr AND employee_id<>%s", (e,)
                )
            )
        for owner in sorted(owners):
            if not access.eligible(db, owner):
                continue
            key = f"{row['kind']}/{row['id']}/{row['revision']}/{stage}/{owner}"
            if db.execute(
                """INSERT INTO life_event(actor,subject,action,operation)
                VALUES('scheduler',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                (e, stage, key),
            ).fetchone():
                management.notify(
                    db,
                    owner,
                    "Staff work is "
                    + {"soon": "due soon.", "due": "due today.", "late": "overdue."}[stage],
                )


def run():
    failures = 0
    with workflow.connect(worker=True) as db:
        db.execute("SELECT life_sweep()")
        people = db.execute(
            "SELECT employee_id FROM life_person WHERE status IN ('scheduled','active','draft') ORDER BY employee_id"
        ).fetchall()
    for row in people:
        e = row["employee_id"]
        try:
            with workflow.connect(worker=True) as db:
                access.lock(db, True)
                today = workflow.today_utc(db)
                p = departure.person(db, e)
                if p["status"] == "scheduled" and p["cutoff"] <= departure.now(db):
                    op = str(uuid4())
                    departure.disable(db, e, op, today)
                    db.execute(
                        "INSERT INTO life_event(actor,subject,action,operation) VALUES('scheduler',%s,'blocked',%s)",
                        (e, op),
                    )
                elif p["status"] in ("active", "scheduled", "draft"):
                    reminders(db, e, today)
        except (psycopg.Error, ValueError, RuntimeError):
            logging.error("Lifecycle job failed")
            failures += 1
    with workflow.connect(worker=True) as db:
        db.execute(
            """INSERT INTO leave_job VALUES('lifecycle',clock_timestamp(),%s)
         ON CONFLICT(name) DO UPDATE SET finished=excluded.finished,failures=excluded.failures""",
            (failures,),
        )
    return failures
