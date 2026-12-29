"""Planning counterexamples and independent checks against unchanged Phase 4 sources."""
import ast
from datetime import date, timedelta
from decimal import Decimal
from itertools import permutations, product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app.employee_refs import resolve


def baseline():
    # Load only pure Phase 4 functions so this planning check needs no app dependencies.
    path = ROOT / "app/ledger.py"
    tree = ast.parse(path.read_text())
    chosen = {"slots", "price", "effective", "hold", "reviewers"}
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in chosen]

    def require(ok, *args):
        if not ok:
            raise AssertionError(args)

    env = dict(require=require, timedelta=timedelta)
    exec(compile(tree, str(path), "exec"), env)
    return {k: env[k] for k in chosen}


ledger = baseline()


class Execution(unittest.TestCase):
    def test_subject_counterexample(self):
        ambiguous = ("her probation", "my manager’s equipment", "B904 probation")
        for query in ambiguous:
            self.assertEqual(resolve(query, "E903").get("target"), None)
            self.assertNotIn("status", resolve(query, "E903"))
        self.assertEqual(resolve("documents for E904", "E903")["status"], "blocked")
        self.assertEqual(resolve("documents for E903 and E904", "E903")["status"], "clarify")

    def test_fixed_journey(self):
        # Fixed calendar avoids weekends and makes both approval and amendment possible.
        start = date(2029, 12, 31)
        review = start + timedelta(days=1)
        confirmation = review + timedelta(days=7)
        booking = date(2030, 1, 14)
        cutoff = date(2030, 1, 12)
        self.assertLess(confirmation, cutoff)
        self.assertLess(cutoff, booking)
        for d in (booking, booking + timedelta(days=1)):
            self.assertEqual(ledger["slots"](d, d, confirmation, "AM", "AM"), [f"{d}AM"])
        self.assertEqual((review.year, review.month, review.day), (2030, 1, 1))

    def test_reference_refund(self):
        worker = ast.parse((ROOT / "app/leave_worker.py").read_text())
        defaults = next(n.value for n in worker.body if isinstance(n, ast.Assign)
                        and getattr(n.targets[0], "id", None) == "DEFAULT")
        policy = {x.arg: ast.literal_eval(x.value) for x in defaults.keywords}
        carry = min(20 * 2, policy["cap"])
        balances = {"annual": {"free": policy["annual"]},
                    "carry": {"free": carry, "expires": "2030-" + policy["expiry"]}}
        approved = ledger["price"](["2030-01-14AM"], "annual", balances)
        self.assertEqual(approved, {"base": 0, "carry": 1})
        balances["carry"]["free"] -= approved["carry"]
        amended = ledger["price"](["2030-01-15AM"], "annual", balances, approved)
        self.assertEqual(ledger["hold"](dict(approved=approved, proposal=amended), "carry"), 0)
        self.assertEqual((balances["carry"]["free"] + approved["carry"])/2, 5)
        self.assertEqual((balances["annual"]["free"] - approved["base"])/2, 20)

    def test_reconcile_prices(self):
        today = date(2030, 1, 1)
        slots = ledger["slots"](today, today + timedelta(days=9), today, "PM", "AM",
                                {"overrides": {"2030-01-03": False}})
        runs = 0
        for category, days, credit in product(("annual", "earned", "casual", "sick", "unpaid"),
                                               range(-1, 11), range(len(slots)+1)):
            expiry = str(today + timedelta(days=days))
            funding = ledger["price"](slots, category, {category: {"free": 100},
                                      "carry": {"free": credit, "expires": expiry}})
            # Independent per-slot attribution, then compare each possible cutoff.
            sources = []
            for slot in slots:
                use = category == "annual" and slot[:10] <= expiry and sources.count("carry") < credit
                sources.append("carry" if use else "base")
            self.assertEqual(funding["carry"], sources.count("carry"))
            self.assertEqual(funding["base"], sources.count("base"))
            for day in range(11):
                cutoff = str(today + timedelta(days=day))
                k = sum(slot[:10] < cutoff for slot in slots)
                kept = min(k, funding["carry"])
                self.assertEqual(funding["carry"] - kept, sources[k:].count("carry"))
                refund = funding["base"] - (k - kept)
                self.assertEqual(refund, sources[k:].count("base"))
                if category == "annual":
                    opening = Decimal("3.25")
                    self.assertEqual(opening + Decimal(funding["base"] - refund)/2,
                                     opening + Decimal(sources[:k].count("base"))/2)
                runs += 1
        print("Phase 4 price and settlement comparisons", runs)

    def test_pending_change_at_exit(self):
        approved = dict(base=3, carry=1)
        for new_base, new_carry in product(range(6), repeat=2):
            row = dict(approved=approved, proposal=dict(base=new_base, carry=new_carry),
                       state="pending", deadline=date(2030, 1, 10))
            for source in approved:
                self.assertEqual(ledger["hold"](row, source)+approved[source],
                                 max(approved[source], row["proposal"][source]))
                expired = ledger["effective"](row, row["deadline"])
                self.assertEqual(ledger["hold"](expired, source), 0)
                self.assertEqual(expired["approved"], approved)

    def test_approver_exit(self):
        today = date(2030, 1, 4)
        route = ["E901", "E904"]
        case = dict(employee_id="E903", state="pending", deadline=today+timedelta(days=1),
                    signer="E901", step=1, proposal=dict(route=route))
        # A delegate does not replace the original principal in Phase 4.
        rule = dict(delegate={"E904": dict(delegate="E905", starts=str(today), ends=str(today))})
        self.assertEqual(ledger["reviewers"](case, rule, today), ["E904", "E905"])
        revised = dict(case, signer=None, step=0, proposal=dict(route=["E901", "E906"]))
        self.assertEqual(ledger["reviewers"](revised, rule, today), ["E901"])
        self.assertEqual(ledger["reviewers"](revised, rule, case["deadline"]), [])
        self.assertEqual(case["proposal"]["route"], route)

    def test_exit_settlement_boundary(self):
        # A midnight emergency action cannot postpone an already effective scheduled exit.
        for now, scheduled in product(range(0, 73), (24, 48, 72)):
            effective = min(now, scheduled)
            settled_from = scheduled//24 if now >= scheduled else now//24 + 1
            self.assertLessEqual(settled_from, scheduled//24)
            for day in range(4):
                self.assertEqual(day < settled_from,
                                 day*24 < scheduled and day <= now//24)
                self.assertFalse(day*24 >= scheduled and day*24 < effective)

    def test_review_independence(self):
        actors = {"E900", "E901", "E904"}
        for subject, recommender, approver in product(actors, repeat=3):
            allowed = approver in {"E900", "E904"} and len({subject, recommender, approver}) == 3
            if allowed:
                self.assertNotIn(approver, (subject, recommender))
        # A departing HR holder and one remaining HR cannot complete a two-person write-off.
        self.assertLess(len({"E900", "E904"} - {"E900"}), 2)
        self.assertEqual(len(({"E900", "E904"} - {"E900"}) | {"E905"}), 2)

    def test_version_limit(self):
        versions = list(range(1, 11))
        current = 10
        retired = set(versions[:-1])
        for candidate in versions:
            permitted = candidate in retired and candidate != current
            remaining = [v for v in versions if v != candidate or not permitted]
            self.assertIn(current, remaining)
            self.assertEqual(len(remaining) < 10, permitted)
            # Never recycle version numbers after purging bytes.
            self.assertNotIn(max(versions) + 1, versions)

    def test_notice_catch_up(self):
        # Select the highest applicable milestone before testing whether it was sent.
        for delay in range(-10, 6):
            milestones = [-7, 0, 1]
            applicable = [d for d in milestones if d <= delay]
            delivered = set()
            for _ in range(3):
                if applicable:
                    delivered.add(max(applicable))
            expected = [] if delay < -7 else [-7] if delay < 0 else [0] if delay == 0 else [1]
            self.assertEqual(sorted(delivered), expected)

    def test_stage_consume(self):
        for order in permutations(("expire", "confirm", "retry", "revoke")):
            consumed, authorized, fresh = False, True, True
            writes = 0
            for step in order:
                if step == "expire":
                    fresh = False
                elif step == "revoke":
                    authorized = False
                elif authorized and fresh and not consumed:
                    consumed = True
                    writes += 1
            self.assertEqual(writes, int(order[0] in ("confirm", "retry")))

    def test_hold_over_midnight(self):
        # A scheduled departure at Jan 1 is already inactive at the grant boundary.
        boundary = date(2030, 1, 1)
        for activation, cutoff in product(range(-2, 3), repeat=2):
            if cutoff <= activation:
                continue
            start = boundary + timedelta(days=activation)
            end = boundary + timedelta(days=cutoff)
            activation_grant = start == boundary
            rollover = start < boundary < end
            self.assertEqual(int(activation_grant) + int(rollover), int(start <= boundary < end))


if __name__ == "__main__":
    unittest.main(verbosity=2)
