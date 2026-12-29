"""Finite counterexamples for the Phase 5 design. No application imports or database access."""
from itertools import permutations, product
from graphlib import TopologicalSorter, CycleError
import unittest


def schedules():
    for order in permutations("aAbB"):
        if order.index("a") < order.index("A") and order.index("b") < order.index("B"):
            yield order


def conflicts(kind, guarded):
    """Lowercase = preview, uppercase = commit. B is the competing command."""
    failures = 0
    for order in schedules():
        open_access, free, hrs, revision = True, True, 2, 0
        seen, writes = {}, []
        for event in order:
            who = event.lower()
            eligible = dict(exit=open_access if who == "a" else True,
                            asset=free, admin=hrs > 1, review=revision == 0)[kind]
            if event.islower():
                seen[event] = eligible
            elif seen[who] and (eligible or not guarded):
                writes.append(who)
                if kind == "exit" and who == "b":
                    open_access = False
                free, hrs, revision = False, hrs-1, revision+1
        failures += (writes == ["b", "a"] if kind == "exit" else len(writes) > 1)
    return failures


def cycles(edges):
    try:
        tuple(TopologicalSorter(edges).static_order())
    except CycleError:
        return True
    return False


class Plan(unittest.TestCase):
    def test_commit_order(self):
        self.assertEqual(len(list(schedules())), 6)
        for k, expected in (("exit", 2), ("asset", 4), ("admin", 4), ("review", 4)):
            print(k, "unsafe schedules before / after", conflicts(k, False), conflicts(k, True))
            self.assertEqual(conflicts(k, False), expected)
            self.assertEqual(conflicts(k, True), 0)

    def test_exit_barriers(self):
        # Never require a blocked employee to sign back in or an inactive manager to act.
        bad = {"revoke": (), "employee_ack": ("active_login",), "active_login": ("close",),
               "close": ("employee_ack", "revoke")}
        self.assertTrue(cycles(bad))
        fixed = {"revoke": (), "hr_clearance": ("revoke",), "close": ("hr_clearance",)}
        self.assertFalse(cycles(fixed))
        for asset, route, task, leave in product((0, 1), repeat=4):
            blockers = {i for i, on in enumerate((asset, route, task, leave)) if on}
            for order in permutations(blockers):
                pending = blockers.copy()
                for item in order:
                    self.assertTrue(pending)
                    pending.remove(item)
                self.assertFalse(pending)

    def test_bootstrap(self):
        self.assertTrue(cycles({"activate": ["staff_ack"], "staff_ack": ["login"], "login": ["activate"]}))
        self.assertFalse(cycles({"activate": ["hr_ready"], "staff_ack": ["login"],
                                 "login": ["activate"], "finish": ["staff_ack"]}))

    def test_due_boundaries_and_epoch(self):
        # Fixed UTC instants. A stored active flag alone leaks when the worker is down.
        unsafe = 0
        for now, issued, current, status in product((9, 10, 11), (1, 2), (1, 2), ("active", "blocked")):
            naive = status == "active"
            allow = naive and now < 10 and issued == current
            unsafe += naive and not allow
            self.assertEqual(allow, (now, status, issued-current) == (9, "active", 0))
        self.assertEqual(unsafe, 10)

    def test_duplicate_delivery_and_reschedule(self):
        events = [(1, "due"), (1, "due"), (2, "due"), (2, "late")]
        for order in permutations(events):
            current, sent = 1, set()
            for rev, milestone in order:
                current = max(current, rev)
                if rev == current:
                    sent.add((rev, milestone))
            self.assertEqual({x for x in sent if x[0] == 2}, {(2, "due"), (2, "late")})
            self.assertLessEqual(len(sent), 3)

    def test_replacement_document(self):
        # A replacement must invalidate both the old acceptance and any open preview.
        for order in permutations(("replace", "accept_v1", "accept_v2")):
            version, accepted = 1, set()
            for action in order:
                if action == "replace":
                    version += 1
                elif int(action[-1]) == version:
                    accepted.add(version)
            self.assertEqual(version in accepted, order.index("replace") < order.index("accept_v2"))

    def test_reporting_graph(self):
        # Concurrent cross-transfers look valid independently. Validate the whole locked tree.
        self.assertFalse(cycles({"A": ["B"], "B": []}))
        self.assertFalse(cycles({"A": [], "B": ["A"]}))
        self.assertTrue(cycles({"A": ["B"], "B": ["A"]}))

    def test_cutoff_accounting(self):
        # Prefix kept, suffix returned. Carry is consumed first on eligible slots.
        count = 0
        for slots in range(1, 13):
            for carry, retained in product(range(slots + 1), repeat=2):
                base = slots - carry
                refund_carry = max(carry - retained, 0)
                refund_base = slots - retained - refund_carry
                self.assertTrue(0 <= refund_base <= base)
                self.assertTrue(0 <= refund_carry <= carry)
                self.assertEqual(base - refund_base, max(retained - carry, 0))
                self.assertEqual(carry - refund_carry, min(retained, carry))
                count += 1
        print("funding splits", count)

    def test_scheduled_hr_coverage(self):
        # Two individually safe future exits can collectively strand the installation.
        exits = [10, 11]
        self.assertEqual(sum(t > 9 for t in exits), 2)
        self.assertEqual(sum(t > 11 for t in exits), 0)
        self.assertFalse(any(t is None for t in exits))
        self.assertTrue(any(t is None for t in [10, None]))

    def test_probation_end(self):
        from datetime import date, timedelta
        for start, days, expected in (("2028-02-28", 2, "2028-02-29"),
                                      ("2027-12-31", 2, "2028-01-01"), ("2027-01-01", 1, "2027-01-01")):
            self.assertEqual(str(date.fromisoformat(start) + timedelta(days=days-1)), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
