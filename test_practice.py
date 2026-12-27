import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import practice


class PracticeTests(unittest.TestCase):
    def test_repeatable(self):
        for _ in range(2):
            with redirect_stdout(io.StringIO()) as log:
                report = practice.practice()
            self.assertIn("预期 ['B']，实际 ['A']", log.getvalue())
            self.assertIn("8/8", log.getvalue())
            self.assertTrue(report["complete"])
            self.assertEqual(report["first_pass"], [0, 1])
            self.assertEqual(report["returned"], 1)
            self.assertEqual(report["known_tokens"], 0)

    def test_still_wrong(self):
        with redirect_stdout(io.StringIO()):
            report = practice.practice(lambda copies, target: target)
        self.assertFalse(report["complete"])

    def test_no_discrimination(self):
        with (
            patch.object(practice, "first_match", practice.unique_match),
            self.assertRaisesRegex(ValueError, "未能发现"),
        ):
            practice.practice()
