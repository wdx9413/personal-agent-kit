import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import flow

PLAN = {
    "tasks": {"draft": [], "share": ["draft"]},
    "paused": ["share"],
    "review": ["draft"],
}


class FlowTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db = Path(d.name).resolve() / "book.db"
        self.run_cmd("init", plan=PLAN)

    def run_cmd(self, action, task=None, by=None, note=None, **kw):
        return flow.run(self.db, action, task, by, note, **kw)

    def test_work(self):
        self.assertEqual(self.run_cmd("status")["ready"], ["draft"])
        self.run_cmd("start", "draft", "writer")
        self.run_cmd("pause", "draft", "writer", "break")
        self.run_cmd("resume", "draft", "owner", "continue")
        self.run_cmd("submit", "draft", "writer", "first", tokens=0)
        self.run_cmd("reject", "draft", "reader", "missing source", at=4)
        self.run_cmd("submit", "draft", "writer", "second", tokens=40)
        self.run_cmd("accept", "draft", "reader", "checked", at=6)
        self.assertEqual(self.run_cmd("status")["ready"], [])
        self.run_cmd("resume", "share", "owner", "private group")
        self.run_cmd("start", "share", "writer")
        self.run_cmd("submit", "share", "writer", "sent")
        result = self.run_cmd("report")
        self.assertTrue(result["complete"])
        self.assertEqual(result["returned"], 1)
        self.assertEqual(result["known_tokens"], 40)
        self.assertEqual(result["missing_tokens"], 1)
        self.assertEqual(result["first_pass"], [0, 1])
        self.assertEqual(len(self.run_cmd("history")), 10)

    def test_guards(self):
        with self.assertRaises(ValueError):
            self.run_cmd("init", plan=PLAN)
        for args in [
            ("start", "share", "writer"),
            ("start", "draft", ""),
            ("submit", "draft", "writer", "early"),
            ("resume", "draft", "owner", "x"),
            ("pause", "draft", "a"),
            ("bad", "draft", "a", "x"),
            ("start", "no", "a"),
        ]:
            with self.assertRaises(ValueError):
                self.run_cmd(*args)
        self.run_cmd("start", "draft", "writer")
        for kw in [{"tokens": -1}, {"tokens": True}, {"at": 0}]:
            with self.assertRaises(ValueError):
                self.run_cmd("submit", "draft", "writer", "x", **kw)
        with self.assertRaises(ValueError):
            self.run_cmd("submit", "draft", "other", "x")
        self.run_cmd("submit", "draft", "writer", "ok")
        with self.assertRaises(ValueError):
            self.run_cmd("accept", "draft", "writer", "ok", at=2)
        with self.assertRaises(ValueError):
            self.run_cmd("accept", "draft", "reader", "ok")
        self.run_cmd("accept", "draft", "reader", "ok", at=2)
        self.assertEqual(self.run_cmd("report")["first_pass"], [1, 1])
        with self.assertRaises(ValueError):
            self.run_cmd("pause", "draft", "owner", "late")
        self.assertEqual(len(self.run_cmd("history")), 3)

    def test_invalid(self):
        self.assertEqual(flow.unique([("ok", 1)]), {"ok": 1})
        other = self.db.parent / "other"
        with self.assertRaises(ValueError):
            flow.run(other, "status")
        for plan in [
            {},
            dict(PLAN, review=["unknown"]),
            dict(PLAN, done=["draft"]),
            dict(PLAN, paused=["draft", "draft"]),
        ]:
            with self.assertRaises(ValueError):
                flow.run(other, "init", plan=plan)
        self.assertEqual(
            flow.run(other, "init", plan={"tasks": {"x": []}})["ready"], ["x"]
        )
        with self.assertRaises(ValueError):
            flow.unique([("a", 1), ("a", 2)])

    def test_git(self):
        with patch(
            "flow.subprocess.check_output",
            side_effect=["abc\n", "", "abc\n", " M file\n"],
        ):
            self.assertEqual(flow.revision("."), "abc")
            with self.assertRaises(ValueError):
                flow.revision(".")
        with self.assertRaises(ValueError):
            self.run_cmd("start", "draft", "writer", repo=".")
        self.run_cmd("start", "draft", "writer")
        with patch("flow.revision", side_effect=["a", "b", "a"]):
            self.run_cmd("submit", "draft", "writer", "verified", repo=".")
            with self.assertRaises(ValueError):
                self.run_cmd("accept", "draft", "reviewer", "ok", at=2)
            with self.assertRaises(ValueError):
                self.run_cmd("accept", "draft", "reviewer", "ok", at=2, repo=".")
            self.run_cmd("accept", "draft", "reviewer", "ok", at=2, repo=".")

    def test_comparison(self):
        a, b, c = [self.db.parent / name for name in ("a", "b", "c")]
        for db, cost in [(a, 30), (b, 20), (c, None)]:
            flow.run(db, "init", plan={"tasks": {"x": []}})
            flow.run(db, "start", "x", "author")
            self.assertEqual(
                flow.run(db, "handoff")["open"][0]["last"]["action"], "start"
            )
            flow.run(db, "submit", "x", "author", "ok", tokens=cost)
        self.assertEqual(flow.compare(a, b)["token_delta"], -10)
        self.assertIsNone(flow.compare(a, c)["token_delta"])
        for left, right in [(a, a), (self.db, b)]:
            with self.assertRaises(ValueError):
                flow.compare(left, right)

    def test_bound_review(self):
        self.run_cmd("start", "draft", "writer")
        with patch("flow.revision", return_value="a"):
            self.run_cmd("submit", "draft", "writer", "proof", repo=".")
            self.run_cmd("reject", "draft", "tester", "missing", at=2)
            for repo in [None, "", " ", self.db.parent]:
                with self.assertRaises(ValueError):
                    self.run_cmd("submit", "draft", "writer", "proof", repo=repo)
            self.run_cmd("submit", "draft", "writer", "proof", repo=".")
            self.run_cmd("accept", "draft", "tester", "checked", repo=".", at=4)

    def test_redirect(self):
        link = self.db.parent / "link"
        link.symlink_to(self.db.parent)
        with self.assertRaises(ValueError):
            flow.run(link / "sub" / "db", "init", plan=PLAN)
        self.assertFalse((self.db.parent / "sub").exists())
