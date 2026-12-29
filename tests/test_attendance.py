from datetime import date, datetime, timezone, timedelta
from itertools import product
import unittest
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from app import attendance as a


class Attendance(unittest.TestCase):
    def test_commands(self):
        expected = {
            (False, None): {"submit": (False, True), "record": (True, None)},
            (True, None): {"correct": (True, False), "clear": (False, None)},
            (False, True): {"withdraw": (False, None), "reject": (False, None), "approve": (True, None)},
            (True, False): {"withdraw": (True, None), "reject": (True, None), "approve": (False, None)},
        }
        for state, command, covered in product(expected, a.SELF+a.REVIEW+a.HR, (False, True)):
            result = expected[state].get(command)
            if covered and result == (True, None) and command in ("record", "approve"):
                result = None
            if covered and command == "submit":
                result = None
            if result:
                self.assertEqual(a.transition(*state, command, covered), result)
            else:
                with self.assertRaises(HTTPException):
                    a.transition(*state, command, covered)

    def test_time(self):
        day = date(2030, 1, 7)
        midnight = datetime(2030, 1, 7, tzinfo=timezone.utc)
        noon = midnight + timedelta(hours=12)
        tick = timedelta(microseconds=1)
        person = dict(installed=midnight, start_day=None, activated=None, cutoff=noon)
        self.assertTrue(a.eligible(person, day, "AM", noon))
        self.assertFalse(a.eligible(person, day, "AM", noon-tick))
        self.assertFalse(a.eligible(person, day, "PM", noon+timedelta(days=1)))
        for field, value in (("installed", midnight+tick), ("activated", midnight+tick),
                             ("start_day", day+timedelta(days=1)), ("cutoff", noon-tick)):
            self.assertFalse(a.eligible({**person, field:value}, day, "AM", noon))
        self.assertTrue(a.eligible({**person, "cutoff":None}, day, "PM", midnight+timedelta(days=1)))
        self.assertFalse(a.eligible(person, date.max, "PM", noon))

    def test_calendar(self):
        sunday = date(2030, 1, 6)
        rules = [dict(id=3, effective=date(2030,1,7), settings={"weekdays":[]}),
                 dict(id=2, effective=sunday, settings={"overrides":{str(sunday):True}}),
                 dict(id=1, effective=sunday, settings={})]
        self.assertEqual(a.calendar_for(rules, sunday), (2, True))
        self.assertEqual(a.calendar_for(rules, date(2030,1,7)), (3, False))
        self.assertEqual(a.calendar_for([], date(2028,2,29)), (None, True))

    def test_input(self):
        data = dict(action="attendance", subject="E903", date="2030-01-07", half="PM",
                    operation=str(uuid4()), revision=0, command="submit")
        a.Change(**data)
        for key, value in (("date","2030-02-29"), ("half","am"), ("operation","0"*36),
                           ("subject","E1"), ("revision",False), ("revision",-1),
                           ("actor","E900"), ("review","invalid")):
            with self.assertRaises(ValidationError):
                a.Change(**{**data,key:value})
        with self.assertRaises(ValidationError):
            a.View(action="attendance_view",subject="E900",start="2030-01-01",end="2030-02-01")

    def test_role(self):
        now = datetime.now(timezone.utc)
        subject = dict(employee_id="E903", manager="E901", cutoff=now)
        manager = dict(employee_id="E901", is_hr=False)
        self.assertEqual(a.role(manager, subject, now), ())
        self.assertEqual(a.role(manager, subject, now-timedelta(seconds=1)), a.REVIEW)
        self.assertEqual(a.role({**manager, "is_hr":True}, subject, now), a.REVIEW+a.HR)
        self.assertEqual(a.role(dict(employee_id="E903",is_hr=True), subject, now), a.SELF)

    def test_conflict(self):
        day = date(2030,1,7)
        event = dict(id=4, accepted=True, pending=False)
        row = a.state(day, "AM", event, None, {"2030-01-07AM":1}, a.REVIEW+a.HR)
        self.assertEqual(row["worked"], 0)
        self.assertTrue(row["conflict"])
        self.assertEqual(row["commands"], ["approve","reject"])
