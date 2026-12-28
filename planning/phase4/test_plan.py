"""Independent planning oracle. Counts are half-day units unless explicitly Decimal days."""
from datetime import date, timedelta
from decimal import Decimal
from itertools import permutations, product
import unittest

D = date.fromisoformat
def slots(first, last, start=0, end=1, holidays=(), weekdays=range(5)):
    if first.year != last.year or first > last or (first == last and start > end):
        raise ValueError
    result = {(d, p) for n in range((last-first).days+1)
              for d in [first+timedelta(days=n)] if d.weekday() in weekdays and d not in holidays
              for p in (0, 1) if (first, start) <= (d, p) <= (last, end)}
    if not result or (start and (first, 1) not in result) or (not end and (last, 0) not in result):
        raise ValueError
    return result

def cost(early, late, free_carry):
    draw = min(early, free_carry)
    return early + late - draw, draw

def hold(old, new):
    return tuple(max(0, n-o) for o,n in zip(old,new))

def eligible(actor, owner, principal, prior, substitute, day, future=()):
    who, first, last = substitute
    return actor not in {owner, *prior, *future} and (actor == principal or
        (actor == who and first <= day <= last))

def route(manager, second, owner):
    if not manager or manager == owner or (second and second in (manager, owner)):
        raise ValueError
    return (manager, second) if second else (manager,)

def simulate(order, levels=2):
    status, step, used, reserved = 'pending', 1, 0, 2
    events = []
    for action in order:
        if status != 'pending' or (action.startswith('ok') and int(action[2]) != step):
            continue
        events.append(action)
        if action.startswith('ok'):
            if step < levels:
                step += 1
                continue
            status, used = 'approved', 2
        else:
            status = action
        reserved = 0
    return status, used, reserved, events

def commit(state, actor, key, reviewed, current, active=True, fail=False):
    if not active: raise PermissionError
    if (actor,key) in state:
        if state[actor,key] != reviewed: raise ValueError
        return state
    if reviewed != current: raise ValueError
    draft = {**state,(actor,key):reviewed}
    if fail: raise RuntimeError
    return draft

def tick(grants, sent, day, base_left, cap, pending, recipient, revision):
    grants.setdefault(('A',2029,'annual'),(40,min(cap,int(base_left*2))))
    if 1 <= 3-day <= 2:
        if pending:
            sent.add((recipient,revision,'pending'))
        else:
            sent.add(('A',revision,'upcoming'))

class Contract(unittest.TestCase):
    def test_slots(self):
        fri, mon = D('2028-01-07'), D('2028-01-10')
        self.assertEqual(len(slots(fri,mon,1,0)),2)
        self.assertEqual(len(slots(fri,mon,holidays=[mon])),2)
        self.assertEqual(len(slots(fri,mon,weekdays=range(6))),6)
        self.assertEqual(len(slots(D('2028-02-28'), D('2028-03-01'))),6)
        for args in [(fri,mon,0,0,[mon]),(fri,fri,1,0),(mon,fri),
                     (fri,D('2029-01-01')),(fri,fri,0,1,[fri])]:
            with self.assertRaises(ValueError): slots(*args)
        self.assertFalse(slots(fri,fri,0,0) & slots(fri,fri,1,1))
        self.assertTrue(slots(fri,mon) & slots(mon,mon,1,1))

    def test_independent_sources(self):
        credit = dict(annual=40, earned=4, casual=2, sick=0)
        for kind, amount in product([*credit,'unpaid'],range(1,6)):
            after = credit.copy()
            if kind != 'unpaid' and amount <= credit[kind]:
                after[kind] -= amount
            self.assertTrue(all(after[k]==credit[k] for k in credit if k!=kind))
            self.assertEqual(sum(credit.values())-sum(after.values()),
                             amount if kind in credit and amount<=credit[kind] else 0)
            self.assertGreaterEqual(min(after.values()),0)

    def test_cutoffs(self):
        # A proposed move may expire earlier than the original.
        for original, proposed in product(range(2,6),range(1,6)):
            deadline = min(original, proposed+1)
            for today in range(1,7):
                self.assertEqual(today<deadline, today<original and today<=proposed)
        # Eligible carry cannot still be reserved after the final eligible day.
        for first, last in product(range(1,6),repeat=2):
            if last<first: continue
            for today in range(1,7):
                if today>3 and today<=first:
                    self.assertEqual(cost(sum(d<=3 for d in range(first,last+1)),last-first+1,10)[1],0)

    def test_migration(self):
        allocated, used, approved, pending = map(Decimal, ('20.25','3.25','1','1'))
        residual = used-approved
        self.assertEqual(residual,Decimal('2.25'))
        self.assertEqual(allocated-residual-approved-pending,16)
        self.assertEqual(used-approved, residual)  # refund only the approved case
        self.assertLess(Decimal('0.25')*2,1)

    def test_amendment_capacity(self):
        # For each funding source the larger of two mutually exclusive outcomes must fit.
        for base, carry, old_early, old_late, early, late in product(range(5),repeat=6):
            old = cost(old_early,old_late,carry)
            new = cost(early,late,carry)
            delta = hold(old,new)
            locked = tuple(x+y for x,y in zip(old,delta))
            self.assertEqual(sum(new),early+late)
            self.assertLessEqual(new[1],early)
            self.assertEqual(locked[0]<=base and locked[1]<=carry,
                             max(sum(pair)-carry for pair in [(early,late),(old_early,old_late)])<=base
                             and max(late,old_late)<=base)
            for outcome in (old,new):
                self.assertTrue(all(x>=y for x,y in zip(locked,outcome)))
        # Equal total length moved beyond expiry still needs base credit.
        self.assertEqual(hold((0,2),(2,0)),(2,0))

    def test_decision_orders(self):
        for order in permutations(['ok1','ok1b','ok2','declined','withdrawn','expired']):
            state, used, reserved, events = simulate(order)
            self.assertEqual(reserved,0)
            self.assertEqual(used,2 if state=='approved' else 0)
            self.assertLessEqual(len(events),2)
            if state=='approved':
                self.assertEqual(events[-1],'ok2')
                self.assertIn(events[0],('ok1','ok1b'))
        self.assertEqual(simulate(['ok1'])[:3],('pending',0,2))
        self.assertEqual(simulate(['ok1','ok1'],1)[:3],('approved',2,0))

    def test_authority(self):
        for bad in [(None,None,'A'),('A',None,'A'),('B','A','A'),('B','B','A')]:
            with self.assertRaises(ValueError): route(*bad)
        self.assertEqual(route('B','C','A'),('B','C'))
        for day in range(5):
            for actor in 'ABCDE':
                self.assertEqual(eligible(actor,'A','C',['B'],('D',1,3),day),
                                 actor=='C' or (actor=='D' and 1<=day<=3))
        self.assertFalse(eligible('C','A','B',[],('C',1,3),2,('C',)))
        for actor in 'AB':
            self.assertFalse(eligible(actor,'A','C',['B'],(actor,1,3),2))

    def test_slot_union_on_replace(self):
        old, proposed = {1,2}, {2,3}
        occupied = old | proposed
        self.assertEqual(len(occupied),3)
        self.assertEqual(occupied-(proposed-old),old)
        self.assertEqual(occupied-(old-proposed),proposed)

    def test_year_and_reminders(self):
        for run_days in ([1,1,2,3],[2,3],[3,3]):
            grants, sent = {}, set()
            for day in run_days:
                for worker in range(2):
                    tick(grants,sent,day,Decimal('6.5'),10,False,'B',1)
            self.assertEqual(list(grants.values()),[(40,10)])
            self.assertEqual(len(sent),int(min(run_days)<3))
        grants, sent = {}, set()
        tick(grants,sent,1,Decimal('1.25'),10,True,'B',1)
        tick(grants,sent,2,Decimal('5'),10,True,'C',2)
        self.assertEqual(list(grants.values()),[(40,2)])
        self.assertEqual(sent,{('B',1,'pending'),('C',2,'pending')})

    def test_stale_or_lost_response(self):
        reviewed = ('manager','calendar','balance','route','day','case')
        state = {}
        for index in range(len(reviewed)):
            current = list(reviewed)
            current[index] = 'changed'
            with self.assertRaises(ValueError):
                commit(state,'A','op',reviewed,tuple(current))
        with self.assertRaises(RuntimeError):
            commit(state,'A','op',reviewed,reviewed,fail=True)
        self.assertFalse(state)
        state = commit(state,'A','op',reviewed,reviewed)
        self.assertIs(commit(state,'A','op',reviewed,('changed',)),state)
        with self.assertRaises(PermissionError):
            commit(state,'A','op',reviewed,reviewed,active=False)
        with self.assertRaises(ValueError):
            commit(state,'A','op',('different',),reviewed)
        self.assertEqual(len(state),1)

if __name__ == '__main__':
    unittest.main()
