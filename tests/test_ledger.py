from datetime import date
from itertools import product
import unittest
from fastapi import HTTPException
from app import ledger

D = date.fromisoformat


class LeaveAccounting(unittest.TestCase):
    def test_calendar(self):
        fri, mon = D("2028-01-07"), D("2028-01-10")
        self.assertEqual(ledger.slots(fri, mon, fri, "PM", "AM"), ["2028-01-07PM", "2028-01-10AM"])
        rule = {"overrides": {str(mon): False}}
        self.assertEqual(len(ledger.slots(fri, mon, fri, calendar=rule)), 2)
        with self.assertRaises(HTTPException):
            ledger.slots(fri, mon, fri, "PM", "AM", rule)
        self.assertEqual(len(ledger.slots(fri, mon, fri, calendar={"weekdays": range(6)})), 6)
        self.assertEqual(len(ledger.slots(D("2028-02-28"), D("2028-03-01"), fri)), 6)
        for args in [
            (fri, fri, fri, "PM", "AM"),
            (mon, fri, fri),
            (fri, mon, mon),
            (fri, D("2029-01-01"), fri),
        ]:
            with self.assertRaises(HTTPException):
                ledger.slots(*args)

    def test_source_bounds(self):
        for early, late, credit, carry in product(range(5), repeat=4):
            parts = ["2028-03-31AM"] * early + ["2028-04-01PM"] * late
            data = dict(annual=dict(free=credit), carry=dict(free=carry, expires="2028-03-31"))
            if late > credit or early + late > credit + carry:
                with self.assertRaises(HTTPException):
                    ledger.price(parts, "annual", data)
            else:
                result = ledger.price(parts, "annual", data)
                self.assertEqual(result["carry"], min(early, carry))
                self.assertEqual(sum(result.values()), early + late)

    def test_delegation(self):
        row = dict(
            state="pending",
            proposal=dict(route=["E100", "E101"]),
            step=0,
            employee_id="E102",
            signer=None,
            deadline=D("2028-02-01"),
        )
        for who in ["E100", "E101", "E102", "E103"]:
            rules = {"delegate": {"E100": dict(delegate=who, starts="2028-01-01", ends="2028-01-05")}}
            self.assertEqual(
                ledger.reviewers(row, rules, D("2028-01-05")), ["E100", "E103"] if who == "E103" else ["E100"]
            )
            self.assertEqual(ledger.reviewers(row, rules, D("2028-01-06")), ["E100"])
            self.assertFalse(ledger.reviewers(row, rules, D("2028-02-01")))


class StaffSpeech(unittest.TestCase):
    def test_scoped_retry(self):
        from app import voice
        from unittest.mock import patch

        with patch.object(
            voice, "_recognize", return_value="How many earned leave days do I have left?"
        ) as retry:
            for text in ("How many earnedly days do I have left for E103?", "What is my earthly balance?"):
                self.assertEqual(voice._retry_balance(None, text), text)
            retry.assert_not_called()
            self.assertEqual(
                voice._retry_balance(None, "How many earnedly days do I have left?"), retry.return_value
            )
            retry.return_value = "How many earned leave days does E103 have left?"
            self.assertIsNone(voice._retry_balance(None, "How many earnedly days do I have left?"))
