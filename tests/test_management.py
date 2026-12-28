from datetime import date
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from app import management
from app.main import StaffEdit, Submission


class ManagementTests(unittest.TestCase):
    def test_reporting_chain(self):
        managers = dict(E201=None, E202="E201", E203="E202", E204=None)
        management.validate_manager(managers, "E201", "E204")
        management.validate_manager(managers, "E202", None)
        for proposed in ("E201", "E202", "E203", "E102"):
            with self.subTest(proposed=proposed), self.assertRaises(HTTPException):
                management.validate_manager(managers, "E201", proposed)

    def test_allocation_contract(self):
        valid = dict(action="edit", operation="00000000-0000-0000-0000-000000000001", employee="E201", manager=None, previous=None, days=0,
                     revision=0, year=2026)
        StaffEdit(**valid)
        StaffEdit(**dict(valid,days=1.5))
        StaffEdit(**dict(valid,previous=3.25,days=3.25))
        for invalid in [dict(days=-1), dict(days=367), dict(days=True), dict(days=1.25),
                        dict(employee="E2010"), dict(is_hr=True), dict(revision=-1)]:
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                StaffEdit(**{**valid, **invalid})

    def test_confirmation_needs_manager(self):
        with self.assertRaises(ValidationError):
            Submission(action="submit",operation="00000000-0000-0000-0000-000000000001", id="00000000-0000-0000-0000-000000000001",
                       starts="2026-01-02", ends="2026-01-02")

    def test_local_queue_only(self):
        with patch.dict("os.environ", {"TICKET_DB_PASSWORD": "fixture", "TICKET_PROVIDER": "monday"}):
            self.assertFalse(management.local_queue())
        with patch.dict("os.environ", {"TICKET_DB_PASSWORD": "", "TICKET_PROVIDER": "mock"}):
            self.assertFalse(management.local_queue())

    def test_report_counts_and_private_fields(self):
        db = Mock()
        member = dict(employee_id="E222", manager="E221", revision=0, is_hr=False,
                      allocated_days=20, used_days=3)
        requests = [dict(employee_id="E222", status=s, days=d) for s, d in
                    [("pending", 2), ("expired", 4), ("approved", 3), ("withdrawn", 1), ("declined", 3)]]
        db.execute.side_effect = [Mock(fetchall=lambda: []), Mock(fetchone=lambda: {"n": 0}),
                                  Mock(fetchall=lambda: [member]), requests]
        view = management.overview(db, "E221", date(2026, 2, 1), False)
        self.assertEqual(view["report"], [dict(employee_id="E222", approved_days=3, pending_days=2,
                                                approved=1, pending=1, expired=1, withdrawn=1, declined=1)])
        self.assertEqual([r["status"] for r in view["calendar"]], ["pending", "approved"])
