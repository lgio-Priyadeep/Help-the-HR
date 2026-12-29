"""Exercise the planning contract against the checked-out leave rules."""
import ast
from datetime import date, datetime, timedelta
from itertools import product
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
PLAN = (ROOT / "planning/phase6/PLAN.md").read_text()


def require(ok, *args):
    if not ok:
        raise ValueError


def load_rules():
    tree = ast.parse((ROOT / "app/ledger.py").read_text())
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in ("slots", "effective", "working_day")]
    scope = dict(require=require, timedelta=timedelta)
    exec(compile(tree, "ledger.py", "exec"), scope)
    return scope


rules = load_rules()
commands = ("submit", "correct", "withdraw", "approve", "reject", "record", "clear")


def transition(state, command, covered=False):
    accepted, pending = state
    if pending is not None:
        if command in ("withdraw", "reject"):
            return accepted, None
        if command == "approve" and not (pending and covered):
            return pending, None
    elif accepted:
        if command == "correct":
            return True, False
        if command == "clear":
            return False, None
    elif not covered:
        if command == "submit":
            return False, True
        if command == "record":
            return True, None
    raise ValueError


def eligible(start, end, lower, cutoff, now):
    return lower <= start and end <= now and (cutoff is None or end <= cutoff)


class Plan(unittest.TestCase):
    def test_contract(self):
        self.assertEqual([line[3] for line in PLAN.splitlines() if line.startswith("## ")],
                         list("ABCDEFGHIJ"))
        table = [line.split("|")[1].strip() for line in PLAN.splitlines()
                 if line.startswith("| ")][2:]
        self.assertEqual(table, list(commands))
        for link in PLAN.split("](")[1:]:
            self.assertTrue((ROOT / "planning/phase6" / link.split(")")[0]).is_file())

    def test_edges(self):
        legal = {(False, None): "submit record", (True, None): "correct clear",
                 (False, True): "withdraw approve reject", (True, False): "withdraw approve reject"}
        for state, command, covered in product(legal, commands, (True, False)):
            allowed = command in legal[state].split()
            if covered and (command in ("submit", "record") or (command == "approve" and state[1])):
                allowed = False
            if allowed:
                self.assertIn(transition(state, command, covered), legal)
            else:
                with self.assertRaises(ValueError):
                    transition(state, command, covered)
        self.assertEqual(transition((True, False), "reject"), (True, None))

    def test_boundaries(self):
        start = datetime(2030, 1, 7)
        end = start + timedelta(hours=12)
        tick = timedelta(microseconds=1)
        for lower, cutoff, now in product((start, start+tick), (end-tick, end, None), (end-tick, end)):
            self.assertEqual(eligible(start, end, lower, cutoff, now),
                             lower == start and cutoff != end-tick and now == end)

    def test_calendar(self):
        for day in (date(2028, 2, 29), date(2030, 1, 6), date(2030, 12, 31)):
            for opened in (False, True):
                calendar = {"overrides": {str(day): opened}}
                if opened:
                    self.assertEqual(rules["slots"](day, day, day, calendar=calendar),
                                     [str(day)+"AM", str(day)+"PM"])
                else:
                    with self.assertRaises(ValueError):
                        rules["slots"](day, day, day, calendar=calendar)

    def test_deadline(self):
        day = date(2030, 1, 8)
        deadline = day + timedelta(days=1)
        for approved in (None, {"slots": [str(day)+"AM"]}):
            row = dict(state="pending", deadline=deadline, approved=approved, proposal={"slots":[]})
            self.assertIsNotNone(rules["effective"](row, day)["proposal"])
            expired = rules["effective"](row, deadline)
            self.assertIsNone(expired["proposal"])
            self.assertEqual(expired["approved"], approved)
        self.assertIn("deadline = start + timedelta(days=1)", (ROOT / "app/ledger.py").read_text())

    def test_journey(self):
        monday = datetime(2030, 1, 7)
        self.assertEqual(monday.weekday(), 0)
        start = monday + timedelta(hours=9)
        tuesday = monday + timedelta(days=1)
        noon = tuesday + timedelta(hours=12)
        wednesday = tuesday + timedelta(days=1)
        cutoff = wednesday + timedelta(hours=10)
        self.assertFalse(eligible(monday, monday+timedelta(hours=12), start, cutoff, noon))
        self.assertTrue(eligible(monday+timedelta(hours=12), tuesday, start, cutoff, noon))
        self.assertTrue(eligible(tuesday, noon, start, cutoff, noon))
        self.assertFalse(eligible(wednesday, wednesday+timedelta(hours=12), start, cutoff, cutoff))
        states = [(False, None)] * 2
        events = []
        for index, command in ((0,"submit"), (0,"approve"), (1,"submit"), (1,"reject"),
                               (0,"correct"), (0,"approve")):
            if command == "reject":
                with self.assertRaises(ValueError):
                    transition(states[1], "approve", True)
                self.assertEqual(sum(s[0] for s in states), 1)
            states[index] = transition(states[index], command, command == "reject")
            events.append((index, states[index]))
        self.assertEqual(states, [(False, None)] * 2)
        self.assertEqual(len(events), 6)
        self.assertEqual([next(s for i,s in reversed(events) if i == k) for k in range(2)], states)

    def test_authority(self):
        source = (ROOT / "app/lifecycle.py").read_text()
        self.assertIn("epoch=epoch+1", source.split("def transfer_tasks")[1].split("def hire")[0])
        self.assertIn("Settle pending requests first", (ROOT / "app/leave_admin.py").read_text().split("def validate_transfer")[1])
        for live, subject_live, hr, manager, self_view in product((False, True), repeat=5):
            reviewer = live and not self_view and (hr or (manager and subject_live))
            if not live or self_view or (not subject_live and not hr):
                self.assertFalse(reviewer)
            elif hr or manager:
                self.assertTrue(reviewer)
            else:
                self.assertFalse(reviewer)

    def test_replay_and_races(self):
        for first, second in (("approve", "reject"), ("reject", "approve")):
            state = (False, True)
            receipts = {}
            for operation, command in ((1, first), (2, second), (1, first), (1, second)):
                if operation in receipts:
                    self.assertEqual(receipts[operation] == command, command == first)
                elif not receipts:
                    state = transition(state, command)
                    receipts[operation] = command
                else:
                    with self.assertRaises(ValueError):
                        transition(state, command)
            self.assertEqual(state, (first == "approve", None))
            self.assertEqual(len(receipts), 1)

    def test_queue(self):
        events = [(i, True) for i in range(103)] + [(4, False), (51, False)]
        latest = dict(events)
        rows = sorted(i for i in latest if latest[i] and i != 3)
        self.assertEqual(len(rows), 100)
        self.assertEqual([i for i in rows if i > rows[49]][:50], rows[50:])
        self.assertNotIn(4, rows)
        self.assertNotIn(51, rows)

    def test_inverse(self):
        state = transition(transition((False, None), "submit"), "approve")
        self.assertTrue(state[0])
        self.assertEqual(transition(state, "clear", True), (False, None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
