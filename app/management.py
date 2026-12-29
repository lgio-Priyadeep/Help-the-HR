"""Role-scoped reporting and transactional staff administration."""
import os
from decimal import Decimal
from fastapi import HTTPException

from app import tickets


def notify(db, recipient, message):
    db.execute("INSERT INTO staff_notice(recipient,message) SELECT employee_id,%s FROM life_person WHERE employee_id=%s AND life_access(employee_id,epoch)", (message, recipient))


def local_queue():
    return bool(os.getenv("TICKET_DB_PASSWORD")) and os.getenv("TICKET_PROVIDER", "mock") == "mock"


def overview(db, actor, today, hr, calendar_version=0):
    notices = db.execute("""SELECT id::text AS id,message,created,seen FROM staff_notice
        WHERE recipient=%s ORDER BY seen,created DESC,id DESC LIMIT 50""", (actor,)).fetchall()
    unread = db.execute("SELECT count(*) AS n FROM staff_notice WHERE recipient=%s AND NOT seen",
                        (actor,)).fetchone()["n"]
    result = dict(notices=notices, unread=unread, hr=hr)
    members = db.execute("""SELECT s.employee_id,manager,revision,allocated_days,used_days,is_hr
        FROM staff_account s LEFT JOIN leave_balance b
        ON b.employee_id=s.employee_id AND leave_year=%s
        WHERE %s OR (manager=%s AND EXISTS(SELECT 1 FROM life_person p WHERE p.employee_id=s.employee_id AND life_access(p.employee_id,p.epoch))) ORDER BY s.employee_id""", (today.year, hr, actor)).fetchall()
    if not members:
        return result
    report = {}
    for member in members:
        item = dict(employee_id=member["employee_id"], pending=0, approved=0,
                    declined=0, withdrawn=0, expired=0, approved_days=0, pending_days=0)
        if hr:
            item.update(member)
        report[item["employee_id"]] = item
    calendar = []
    for row in db.execute("""SELECT employee_id,d->>'starts' starts,d->>'ends' ends,
            jsonb_array_length(d->'slots')/2.0 days,d->'slots' slots,status,
            (d->>'calendar')::bigint rule_id,d->>'kind' change,
            (greatest(0,(proposal->>'base')::int-coalesce((approved->>'base')::int,0))
            +greatest(0,(proposal->>'carry')::int-coalesce((approved->>'carry')::int,0)))/2.0 incremental
        FROM lifecycle_leave c CROSS JOIN LATERAL (
          SELECT approved,'approved' WHERE approved IS NOT NULL
          UNION ALL SELECT proposal,'pending' WHERE deadline>%s
          UNION ALL SELECT display,CASE WHEN state='pending' THEN 'expired' ELSE state END
            WHERE approved IS NULL AND (deadline IS NULL OR deadline<=%s)
        ) AS parts(d,status)
        WHERE employee_id=ANY(%s) AND left(d->>'starts',4)=%s
        ORDER BY starts,employee_id""",(today,today,list(report),str(today.year))):
        item = report[row["employee_id"]]
        status = row["status"]
        if row.pop("rule_id",0)!=calendar_version:
            row["prior_calendar"]=True
        change=row.pop("change","submit")
        incremental=row.pop("incremental",0)
        if status=="pending" and change!="submit":
            row.update(change=change,additional=incremental)
            item["amendment_hold"]=item.get("amendment_hold",0)+incremental
        item[status] = item.get(status,0) + 1
        if status in ("pending", "approved"):
            item[status + "_days"] += row["days"]
            calendar.append(row)
    result.update(report=list(report.values()), calendar=calendar)
    if hr:
        result["audit"] = db.execute("""SELECT actor,subject,message,created FROM staff_audit
            ORDER BY id DESC LIMIT 30""").fetchall()
        if local_queue():
            result["queue"] = db.execute("""SELECT reference,actor,topic,progress,modified
                FROM staff_queue WHERE progress <> 'resolved' ORDER BY modified,reference""").fetchall()
            for row in result["queue"]:
                row["title"] = tickets.TEMPLATES.get(row.pop("topic"), "Support")
    return result


def validate_manager(managers, employee, proposed):
    visited = {employee}
    while proposed:
        if proposed in visited or proposed not in managers:
            raise HTTPException(409, "Choose an existing manager outside this reporting chain.")
        visited.add(proposed)
        proposed = managers[proposed]


def edit_staff(db, actor, body, today):
    employee = body.employee
    if actor == employee:
        raise HTTPException(403, "Another HR administrator must edit your account.")
    if body.year != today.year:
        raise HTTPException(409, "Refresh for this year's allocation.")
    # Serialize edits across the reporting tree, then take the same lock as leave decisions.
    db.execute("SELECT pg_advisory_xact_lock(4101, 0)")
    db.execute("SELECT pg_advisory_xact_lock(4100, %s)", (int(employee[1:]),))
    managers = {r["employee_id"]: r["manager"] for r in
                db.execute("SELECT employee_id,manager FROM staff_account")}
    validate_manager(managers, employee, body.manager)
    if not db.execute("""UPDATE staff_account SET manager=%s,revision=revision+1
        WHERE employee_id=%s AND revision=%s""", (body.manager, employee, body.revision)).rowcount:
        raise HTTPException(409, "Staff record changed or unavailable. Refresh before editing.")
    old = db.execute("""SELECT allocated_days,used_days FROM leave_balance
        WHERE employee_id=%s AND leave_year=%s FOR UPDATE""", (employee, today.year)).fetchone()
    if (float(old["allocated_days"]) if old else None) != body.previous:
        raise HTTPException(409, "Allocation changed. Refresh before editing.")
    commitments = db.execute("""SELECT count(*) n,coalesce(sum(
        greatest(0,(proposal->>'base')::int-coalesce((approved->>'base')::int,0)))
        FILTER(WHERE category='annual'),0)/2.0 days
        FROM leave_case WHERE employee_id=%s AND deadline>%s""",(employee,today)).fetchone()
    pending = commitments["days"]
    changes = []
    if body.manager != managers[employee]:
        if commitments["n"]:
            raise HTTPException(409, "Decide or withdraw pending requests before changing manager.")
        from app.lifecycle import transfer_tasks,validate_task_transfer
        validate_task_transfer(db,employee,body.manager)
        transfer_tasks(db,employee,managers[employee],body.manager,actor)
        changes.append(f"Manager {managers[employee] or 'unassigned'} → {body.manager or 'unassigned'}")
        if body.manager:
            notify(db, body.manager, f"{employee} now reports to you.")
        if managers[employee]:
            notify(db, managers[employee], f"{employee} no longer reports to you.")
    if body.days != body.previous:
        if Decimal(str(body.days)) < pending + (old["used_days"] if old else 0):
            raise HTTPException(409, "Allocation must cover used and pending days.")
        if old:
            db.execute("""UPDATE leave_balance SET allocated_days=%s,updated_at=clock_timestamp()
                WHERE employee_id=%s AND leave_year=%s""", (body.days, employee, today.year))
        elif not db.execute("""INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days)
                VALUES (%s,%s,%s,0) ON CONFLICT DO NOTHING""", (employee, today.year, body.days)).rowcount:
            raise HTTPException(409, "Allocation changed. Refresh before editing.")
        before = body.previous if old else "unassigned"
        changes.append(f"{today.year} allocation {before} → {body.days} days")
    if not changes:
        raise HTTPException(422, "Change the manager or annual allocation first.")
    return employee, " · ".join(changes)


def manage(db, actor, body, today):
    if body.action == "read":
        if not db.execute("UPDATE staff_notice SET seen=true WHERE recipient=%s AND id=%s",
                          (actor, int(body.notice))).rowcount:
            raise HTTPException(404, "Notification unavailable.")
        return
    if not db.execute("SELECT 1 FROM staff_account WHERE employee_id=%s AND is_hr",
                      (actor,)).fetchone():
        raise HTTPException(403, "HR access required.")
    if body.action == "edit":
        subject, message = edit_staff(db, actor, body, today)
    else:
        if not local_queue():
            raise HTTPException(409, "Local ticket queue disabled.")
        before, after = ("open", "working") if body.action == "start" else ("working", "resolved")
        row = db.execute("""UPDATE mock_ticket m SET progress=%s,updated=clock_timestamp()
            FROM staff_queue q WHERE q.reference=m.reference AND m.reference=%s AND m.progress=%s
            RETURNING q.actor""", (after, body.reference, before)).fetchone()
        if not row:
            raise HTTPException(409, "Ticket changed or unavailable. Refresh the queue.")
        subject, message = row["actor"], f"{body.reference} · {after}"
    notify(db, subject, message)
    db.execute("INSERT INTO staff_audit(actor,subject,message) VALUES (%s,%s,%s)", (actor, subject, message))
