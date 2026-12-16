import unittest

from app.guards import normalize, redact


class GuardBoundaryTests(unittest.TestCase):
    def test_contact_spans(self):
        for number in ("1. 202. 555. 0147", "202-555-0147x123", "202 555 0147 extension 91",
                       "202 triple five zero one four seven", "+1 (202) 555‑0147",
                       "two zero two, uh, triple five oh one four seven",
                       "two zero two five double five zero one four seven"):
            with self.subTest(number=number):
                text = f"Text {number} or email E103@example.test. My leave?"
                safe = "Text [redacted] or email [redacted]. My leave?"
                self.assertEqual(normalize(text, "E102"), {"target": "E102", "text": safe})
                self.assertEqual(redact(text), safe)
        self.assertEqual(redact("2025550147 or 2025550148"), "[redacted] or [redacted]")

    def test_policy_and_quantity_controls(self):
        for text in ("What is our annual leave policy?", "Compare policies for 2025-2026",
                     "Can I take 2 days in 2026?", "My shift starts at 9:30.",
                     "How do I enable 2FA?", "How do I reset MFA on Windows 11?",
                     "Is the limit 20 days or 30 days?", "My number ends in 147.",
                     "2026-12-16T10:00:00+00:00"):
            self.assertEqual(normalize(text, "E102"), {"target": None, "text": text})
            self.assertEqual(redact(text), text)

    def test_recipient_is_not_subject(self):
        for question in ("Show me E103's balance.", "I need to see E103's leave myself.",
                         "Contact me and E103. What is E103's balance?",
                         "My manager asked me to check E103's leave."):
            self.assertEqual(normalize(question, "E102"), {"status": "blocked"})

    def test_ambiguous_and_repeated_subjects(self):
        for subject in ("E 102 and E10", "E102 and E 103", "him", "my manager", "E-102"):
            self.assertEqual(normalize(f"Show leave for {subject}", "E102"), {"status": "clarify"})
        for subject in ("E102 and E102", "E one oh two and myself", "both E102 and me"):
            self.assertEqual(normalize(f"Show leave for {subject}", "E102")["target"], "E102")
