"""Bounded lifecycle model. Exercise interrupted paths and compare independent invariants."""
from collections import deque
from dataclasses import dataclass, replace
from itertools import product
import unittest


@dataclass(frozen=True)
class State:
    phase: str = "draft"
    clock: int = 0
    cutoff: int = 0
    grants: int = 0
    tasks: bool = False
    custody: bool = False
    leave: bool = False
    handover: bool = False
    issued: int = 0
    returned: int = 0

    def allowed(self):
        return self.phase in ("active", "scheduled") and (not self.cutoff or self.clock < self.cutoff)

    def successors(self):
        if self.clock < 3:
            yield "tick", replace(self, clock=self.clock+1)
        if self.phase == "draft":
            yield "approve", replace(self, phase="ready")
        if self.phase in ("draft", "ready"):
            yield "cancel", replace(self, phase="cancelled")
        if self.phase == "ready":
            yield "edit", replace(self, phase="draft")
            if self.clock >= 1:
                yield "activate", replace(self, phase="active", tasks=True, grants=1)
        if self.allowed():
            if self.tasks:
                yield "ack", replace(self, tasks=False)
            if self.phase == "active":
                if self.issued == 0:
                    yield "issue", replace(self, custody=True, issued=1)
                yield "book", replace(self, leave=True)
                yield "assign", replace(self, handover=True)
                if self.clock < 3:
                    yield "schedule", replace(self, cutoff=3, phase="scheduled")
            else:
                yield "rescind", replace(self, phase="active", cutoff=0)
            yield "immediate", replace(self, phase="blocked", cutoff=self.clock)
        if self.phase == "scheduled" and self.clock >= self.cutoff:
            yield "catch_up", replace(self, phase="blocked")
        if self.phase == "blocked":
            if self.tasks:
                yield "retire", replace(self, tasks=False)
            if self.handover:
                yield "transfer", replace(self, handover=False)
            if self.leave:
                yield "settle", replace(self, leave=False)
            if self.custody:
                yield "inspect", replace(self, custody=False, returned=1)
            if not any((self.tasks, self.custody, self.leave, self.handover)):
                yield "close", replace(self, phase="closed")


class Paths(unittest.TestCase):
    def test_all_reachable(self):
        # Every reachable state is also a possible restart point. One hire and one asset.
        queue = deque([State()])
        seen, predecessors, terminal = set(), {}, set()
        while queue:
            s = queue.popleft()
            if s in seen:
                continue
            seen.add(s)
            self.assertEqual(s.issued-s.returned, int(s.custody))
            self.assertEqual(s.grants, int(s.phase in {"active", "scheduled", "blocked", "closed"}))
            if s.phase in ("closed", "cancelled"):
                self.assertFalse(any((s.tasks, s.custody, s.leave, s.handover, s.allowed())))
                terminal.add(s)
            if s.cutoff and s.clock >= s.cutoff:
                self.assertFalse(s.allowed())
                self.assertFalse({"rescind", "ack", "issue", "book"} & {a for a, _ in s.successors()})
            for action, nxt in s.successors():
                if action == "activate":
                    self.assertGreaterEqual(s.clock, 1)
                if s.phase in ("blocked", "closed"):
                    self.assertFalse(nxt.allowed())
                predecessors.setdefault(nxt, set()).add(s)
                queue.append(nxt)
        # A terminal is reachable from every state given an eligible HR and a returned asset.
        reachable = set(terminal)
        queue.extend(terminal)
        while queue:
            for prev in predecessors.get(queue.popleft(), ()):
                if prev not in reachable:
                    reachable.add(prev)
                    queue.append(prev)
        self.assertEqual(seen, reachable)
        self.assertEqual({s.phase for s in seen},
                         {"draft", "ready", "active", "scheduled", "blocked", "closed", "cancelled"})
        self.assertTrue(any(s.phase == "blocked" and s.custody and s.handover and s.leave and s.tasks for s in seen))
        print("reachable states", len(seen), "edges", sum(map(len, predecessors.values())))

    def test_chain_of_authority(self):
        # Distinct actors for an HR subject, a recommender and an HR decision maker.
        for role_bits in product((False, True), repeat=4):
            hr = {i for i, yes in enumerate(role_bits) if yes}
            for subject, first in product(range(4), repeat=2):
                options = {a for a in hr if a != subject and a != first} if first != subject else set()
                valid = {a for a in range(4) if role_bits[a] and len({subject, first, a}) == 3}
                self.assertEqual(options, valid)
                if first in hr:
                    self.assertEqual(bool(valid), first != subject and len(hr - {subject}) >= 2)

    def test_ticket_dispatch_boundary(self):
        # Disable can occur before confirmation, between claim and reservation, or after reservation.
        for disable_before in range(4):
            state = "pending"
            sends = 0
            for index, step in enumerate(("claim", "reserve", "record")):
                enabled = index < disable_before
                if step == "claim":
                    state = "sending" if enabled else "expired"
                if step == "reserve" and state == "sending":
                    state = "reserved" if enabled else "rejected"
                if step == "record" and state == "reserved":
                    sends += 1
                    state = "unknown"
            self.assertEqual(sends, int(disable_before >= 2))
            self.assertIn(state, {"unknown", "rejected", "expired"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
