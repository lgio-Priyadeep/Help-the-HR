"""Deterministic property checks. Expected values are independent of the parsers."""
import itertools
import unittest

from app.guards import normalize, redact

WORDS = "zero one two three four five six seven eight nine".split()


def spoken(digits):
    return " ".join(WORDS[int(d)] for d in digits)


def fullwidth(digits):
    return digits.translate(str.maketrans("0123456789", "０１２３４５６７８９"))


class GuardProperties(unittest.TestCase):
    def test_phone_representations(self):
        prefixes = ("My new number is ", "My number has changed to ", "Contact: ", "",
                    "Text me after lunch at ")
        for i, prefix, separator in itertools.product(range(100), prefixes, (" ", ", ", ".", "-", "‑")):
            last = f"01{i:02}"
            for groups in (("202", "555", last), ("202", "triple five", spoken(last)),
                           (spoken("202"), spoken("555"), spoken(last)),
                           ("(202)", "555", spoken(last))):
                text = prefix + separator.join(groups) + ". Reset MFA?"
                safe = prefix + "[redacted]. Reset MFA?"
                self.assertEqual(normalize(text, "E102"), {"text": safe, "target": None})
                self.assertEqual(redact(text), safe)
                self.assertEqual(redact(safe), safe)

    def test_reference_boundaries_and_reordering(self):
        for i in range(1000):
            digits = f"{i:03}"
            employee = "E" + digits
            single = {"text": "Leave for [employee]", "target": "E102"}
            joint = "self" if i == 102 else "clarify"
            for ref in (employee, "E " + digits, "E " + spoken(digits)):
                text = "Leave for " + ref
                self.assertEqual(normalize(text, "E102"), single if i == 102 else {"status": "blocked"})
                self.assertEqual(redact(text), single["text"])
                for extra in (" 3", " three", "9"):
                    self.assertEqual(normalize(text + extra, "E102"), {"status": "clarify"})
                for subject in (f"both {ref} and me", f"both me and {ref}",
                                f"myself along with {ref}", f"{ref} as well as myself"):
                    question = "Show leave balances for " + subject
                    expected = ({"target": "E102", "text": question.replace(ref, "[employee]")}
                                if joint == "self" else {"status": "clarify"})
                    self.assertEqual(normalize(question, "E102"), expected)

    def test_mixed_contacts_and_subjects(self):
        for i in range(1000):
            ref = f"E{i:03}"
            for phone in ("2025550147", "(202) 555-0147", "202 triple five 0147",
                          spoken("2025550147"), "202, 555, 0147"):
                text = f"New number {phone}. Leave for {ref}?"
                safe = "New number [redacted]. Leave for [employee]?"
                self.assertEqual(redact(text), safe)
                self.assertEqual(normalize(text, "E102"), {"status": "blocked"} if i != 102
                                 else {"text": safe, "target": "E102"})

    def test_unicode_and_ordinary_quantities(self):
        for i in range(1000):
            digits = f"{i:03}"
            for sep in ("\u00a0", "\u2013"):
                phone = sep.join(map(fullwidth, ("202", "555", "0" + digits)))
                self.assertEqual(normalize(phone, "E102"), {"text": "[redacted]", "target": None})
                self.assertEqual(redact(phone), "[redacted]")
            text = f"Error {i} on Windows 11. Can I use 3.5 days in 2026?"
            self.assertEqual(normalize(text, "E102"), {"text": text, "target": None})
            self.assertEqual(redact(text), text)
