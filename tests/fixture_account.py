"""Create Phase 4-compatible baseline fixture accounts only on disposable stacks."""

import argparse
import os
import secrets
from hashlib import sha256

from db.migrate import connect


def provision(employee, manager, days, hr=False):
    if os.getenv("DISPOSABLE") != "yes":
        raise ValueError("Disposable tests only")
    key = secrets.token_urlsafe(32)
    with connect("migrator", "MIGRATION_PASSWORD") as db:
        db.execute("SELECT pg_advisory_xact_lock(4101,0)")
        db.execute("INSERT INTO employee VALUES(%s)", (employee,))
        db.execute("INSERT INTO life_person(employee_id,status) VALUES(%s,'active')", (employee,))
        db.execute(
            "INSERT INTO staff_account(employee_id,key_digest,manager,is_hr) VALUES(%s,%s,%s,%s)",
            (employee, sha256(key.encode()).hexdigest(), manager, hr),
        )
        db.execute(
            "INSERT INTO leave_balance VALUES(%s,extract(year from now() at time zone 'UTC'),%s,0)",
            (employee, days),
        )
        db.execute(
            """INSERT INTO leave_wallet(employee_id,leave_year,source,granted)
        SELECT %s,extract(year from now() at time zone 'UTC'),k,0 FROM unnest(ARRAY['earned','casual','sick','unpaid']) k""",
            (employee,),
        )
    return key


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["create"])
    p.add_argument("employee")
    p.add_argument("--days", type=int, default=20)
    p.add_argument("--manager")
    p.add_argument("--hr", action="store_true")
    a = p.parse_args()
    print(provision(a.employee, a.manager, a.days, a.hr))
