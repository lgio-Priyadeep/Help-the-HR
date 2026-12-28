from datetime import date
import unittest
from unittest.mock import Mock

from fastapi import HTTPException

from app import guides
from app.graph import build_graph
from app.workflow import workdays


class LeaveCalendar(unittest.TestCase):
    def test_friday_to_monday_inclusive(self):
        self.assertEqual(workdays(date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 2)), 2)

    def test_leap_day(self):
        self.assertEqual(workdays(date(2028, 2, 28), date(2028, 3, 1), date(2028, 1, 1)), 3)

    def test_weekend_past_reversed_and_cross_year(self):
        today = date(2026, 1, 2)
        for start, end in [(date(2026, 1, 3), date(2026, 1, 4)), (date(2026, 1, 1), today),
                           (date(2026, 1, 7), today), (today, date(2027, 1, 1))]:
            with self.subTest(start=start, end=end), self.assertRaises(HTTPException) as error:
                workdays(start, end, today)
            self.assertEqual(error.exception.status_code, 422)


class GuideTests(unittest.TestCase):
    def test_guide_questions_are_read_only(self):
        provider = Mock()
        lookup = Mock()
        graph = build_graph(provider, lookup=lookup)
        for question, slug in [
            ("How do I apply for annual leave?", "request-leave"),
            ("How do I withdraw my leave request?", "withdraw-leave"),
            ("How are leave days counted?", "count-days"),
            ("How can I approve a leave request?", "review-requests"),
            ("How do I track my support ticket?", "track-ticket"),
        ]:
            answer = graph.invoke({"actor": "E812", "question": question})["answer"]
            self.assertEqual(answer.text, guides.GUIDES[slug][1])
            self.assertEqual(answer.sources[0]["link"], f"/policies/{slug}/v2#steps")
        provider.route.assert_not_called()
        lookup.assert_not_called()

    def test_extra_conditions_are_not_answered_from_a_guide(self):
        for question in ("Cancel my leave", "How can I take unpaid leave?", "How can I book leave for someone else?",
                         "How can I cancel my leave and check my balance?"):
            self.assertIsNone(guides.answer(question))
