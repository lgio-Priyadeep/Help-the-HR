"""Local operator command. Keys are printed once, never accepted as command arguments."""
import argparse
from hashlib import sha256
import re
import secrets

from db.migrate import connect


def provision(employee, manager, days, action="create", hr=False):
    if not re.fullmatch(r"E[0-9]{3}", employee) or employee in ("E102", "E103"):
        raise ValueError("Use E followed by three digits. E102 and E103 are reserved.")
    if not 0 <= days <= 366:
        raise ValueError("Specify 0 to 366 days.")
    key = secrets.token_urlsafe(32)
    digest = sha256(key.encode()).hexdigest()
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        db.execute("SELECT pg_advisory_xact_lock(4101,0)")
        db.execute("SELECT pg_advisory_xact_lock(4100,%s)", (int(employee[1:]),))
        if not db.execute("SELECT version FROM leave_install WHERE version=4").fetchone():
            raise ValueError("Upgrade the workflow database first.")
        if action == "create":
            if manager and not db.execute("SELECT 1 FROM staff_account WHERE employee_id=%s",
                                          (manager,)).fetchone():
                raise ValueError("Create the manager account first.")
            if not db.execute("INSERT INTO employee VALUES (%s) ON CONFLICT DO NOTHING RETURNING employee_id",
                              (employee,)).fetchone():
                raise ValueError("Employee already exists. Use rotate to replace a lost key.")
            db.execute("INSERT INTO staff_account(employee_id,key_digest,manager,is_hr) VALUES (%s,%s,%s,%s)",
                       (employee, digest, manager, hr))
        elif action == "rotate":
            if not db.execute("UPDATE staff_account SET key_digest=%s WHERE employee_id=%s",
                              (digest, employee)).rowcount:
                raise ValueError("Account missing.")
            return key
        elif not db.execute("SELECT 1 FROM staff_account WHERE employee_id=%s", (employee,)).fetchone():
            raise ValueError("Account missing.")
        if action=="allocate" and not db.execute("""SELECT 1 FROM leave_wallet WHERE employee_id=%s
            AND leave_year=extract(year FROM now() AT TIME ZONE 'UTC') AND source='unpaid'""",(employee,)).fetchone():
            raise ValueError("Complete the annual maintenance run before allocating.")
        if not db.execute("""INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days)
            VALUES (%s,extract(year FROM now() AT TIME ZONE 'UTC'),%s,0)
            ON CONFLICT DO NOTHING""", (employee, days)).rowcount:
            raise ValueError("This year's allocation already exists.")
        db.execute("""INSERT INTO leave_wallet(employee_id,leave_year,source,granted)
            SELECT %s,extract(year FROM now() AT TIME ZONE 'UTC'),k,0
            FROM unnest(ARRAY['earned','casual','sick','unpaid']) k ON CONFLICT DO NOTHING""",(employee,))
        db.execute("""INSERT INTO leave_event(subject,kind,details)
            VALUES(%s,'grant',jsonb_build_object('annual',%s::numeric,'by','operator',
            'year',extract(year FROM now() AT TIME ZONE 'UTC')))""",(employee,days))
    return key if action == "create" else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "rotate", "allocate"])
    parser.add_argument("employee")
    parser.add_argument("--manager")
    parser.add_argument("--days", type=int, default=20)
    parser.add_argument("--hr", action="store_true", help="Issue a new HR administrator account")
    args = parser.parse_args()
    if args.hr and args.action != "create":
        parser.error("--hr is only valid for create")
    if args.manager and args.action != "create":
        parser.error("--manager is only valid for create")
    try:
        key = provision(args.employee, args.manager, args.days, args.action, args.hr)
    except ValueError as exc:
        parser.error(str(exc))
    if key:
        print("Private sign-in key for", args.employee, key)
    else:
        print("Allocation created for", args.employee)
