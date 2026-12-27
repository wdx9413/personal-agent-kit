import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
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

    def test_incomplete_result_does_not_unlock_dependents(self):
        self.db = self.db.with_name("ordinary.db")
        self.run_cmd("init", plan={"tasks": PLAN["tasks"]})
        self.run_cmd("start", "draft", "writer")
        for note in (
            "未验证", "测试未验证，缺环境", "结果：阻塞，等授权", "当前阻塞",
            "未能验证", "待验证", "BLOCKED", "not verified", "unverified", "流程阻塞，等待授权",
        ):
            with self.subTest(note=note), self.assertRaisesRegex(ValueError, "pause"):
                self.run_cmd("submit", "draft", "writer", note)
        self.assertEqual(self.run_cmd("status")["ready"], [])
        self.assertEqual(self.run_cmd("history")[-1]["action"], "start")
        self.run_cmd("pause", "draft", "writer", "未验证，缺环境", at=1)
        self.run_cmd("resume", "draft", "writer", "已有环境")
        state = self.run_cmd("submit", "draft", "writer", "测试通过，无阻塞")
        self.assertEqual(state["ready"], ["share"])

    def test_failed_verdict_keeps_current_delivery_open(self):
        self.run_cmd("start", "draft", "writer")
        self.run_cmd("submit", "draft", "writer", "ready for review")
        for note in ("验收未通过", "结果：测试失败，需修复", "验证不通过", "未通过复验", "Tests failed"):
            with self.subTest(note=note), self.assertRaisesRegex(flow.NeedsPause, "reject"):
                self.run_cmd("accept", "draft", "reader", note, at=2)
        self.assertEqual(self.run_cmd("handoff")["sequence"], 2)
        self.run_cmd("reject", "draft", "reader", "验收未通过", at=2)
        self.run_cmd("submit", "draft", "writer", "fixed")
        self.run_cmd("accept", "draft", "reader", "首次测试失败后已修复，复验通过", at=4)
        self.run_cmd("resume", "share", "owner", "ready")
        self.run_cmd("start", "share", "writer")
        with self.assertRaises(flow.NeedsPause):
            self.run_cmd("submit", "share", "writer", "验证失败")
        self.assertEqual(self.run_cmd("report")["rejects"], 1)

    def test_unverified_acceptance_keeps_pending_evidence(self):
        self.run_cmd("start", "draft", "writer")
        self.run_cmd("submit", "draft", "writer", "for review")
        with self.assertRaisesRegex(ValueError, "pause"):
            self.run_cmd("accept", "draft", "reader", "未验证，环境不可用", at=2)
        with self.assertRaisesRegex(ValueError, "pause"):
            self.run_cmd("accept", "draft", "reader", "流程阻塞，等待授权", at=2)
        state = self.run_cmd("pause", "draft", "reader", "等环境", at=2)
        self.assertEqual(state["pending"]["draft"]["evidence"], "for review")
        self.run_cmd("resume", "draft", "reader", "可验收")
        self.run_cmd("accept", "draft", "reader", "阻塞已解除，复测通过", at=4)

    def test_report_counts_rejections_and_first_review_separately(self):
        self.run_cmd("start", "draft", "writer")
        for at in (2, 4):
            self.run_cmd("submit", "draft", "writer", "attempt", tokens=1)
            self.run_cmd("reject", "draft", "reader", "missing page", at=at)
        report = self.run_cmd("report")
        self.assertEqual(report["returned"], 1)
        self.assertEqual(report["rejects"], 2)
        self.assertEqual(report["first_pass"], [0, 0])
        self.run_cmd("submit", "draft", "writer", "complete", tokens=3)
        self.run_cmd("accept", "draft", "reader", "ok", at=6)
        report = self.run_cmd("report")
        self.assertEqual(report["first_pass"], [0, 1])
        self.assertEqual(report["known_tokens"], 5)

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

    def test_reopen_requires_completed_version_and_preserves_review(self):
        self.run_cmd("start", "draft", "writer")
        with patch("flow.revision", return_value="old"):
            self.run_cmd("submit", "draft", "writer", "proof", repo=".")
            with self.assertRaises(ValueError):
                self.run_cmd("reopen", "draft", "owner", "early", at=2)
            self.run_cmd("accept", "draft", "reader", "checked", at=2, repo=".")
        before = self.run_cmd("history")
        for by, note, at in [
            ("", "why", 3),
            ("owner", " ", 3),
            ("owner", "why", None),
            ("owner", "why", 2),
        ]:
            with self.assertRaises(ValueError):
                self.run_cmd("reopen", "draft", by, note, at=at)
        state = self.run_cmd("reopen", "draft", "owner", "bad reference", at=3)
        self.assertEqual(state["done"], [])
        self.assertEqual(state["working"], {"draft": "writer"})
        self.assertEqual(state["paused"], ["share"])
        self.assertEqual(self.run_cmd("history")[:-1], before)
        with self.assertRaises(ValueError):
            self.run_cmd("reopen", "draft", "owner", "again", at=4)
        with patch("flow.revision", return_value="new"):
            for repo in (None, self.db.parent):
                with self.assertRaises(ValueError):
                    self.run_cmd("submit", "draft", "writer", "fix", repo=repo)
            self.run_cmd("submit", "draft", "writer", "fix", repo=".")
            with self.assertRaises(ValueError):
                self.run_cmd("accept", "draft", "WRITER", "ok", at=5, repo=".")
            result = self.run_cmd(
                "accept", "draft", "reader", "rechecked", at=5, repo="."
            )
        self.assertEqual(result["done"], ["draft"])
        report = self.run_cmd("report")
        self.assertEqual(report["first_pass"], [0, 1])
        self.assertEqual(report["rejects"], 0)

    def test_reopen_invalidates_only_dependent_versions(self):
        self.db = self.db.with_name("chain.db")
        tasks = {
            "proof": ["edit"], "edit": ["draft"], "write": ["draft"],
            "draft": [], "other": [], "independent": ["other"],
        }
        self.run_cmd("init", plan={"tasks": tasks, "review": ["proof", "independent"]})
        for task in ("draft", "edit", "other", "proof", "independent"):
            self.run_cmd("start", task, "writer")
            self.run_cmd("submit", task, "writer", task)
        self.run_cmd("start", "write", "worker")
        self.run_cmd("pause", "proof", "reader", "on hold")
        state = self.run_cmd("reopen", "draft", "writer", "wrong input", at=12)
        self.assertEqual(state["done"], ["other"])
        self.assertEqual(state["paused"], ["proof"])
        self.assertEqual(list(state["pending"]), ["independent"])
        self.assertCountEqual(
            self.run_cmd("history")[-1]["invalidated"], ["draft", "edit", "proof"]
        )
        self.run_cmd("resume", "proof", "reader", "available")
        for key in ("edit", "write", "proof"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_cmd("submit", key, state["working"][key], "too soon")
        self.run_cmd("accept", "independent", "reader", "still good", at=14)
        self.run_cmd("submit", "draft", "writer", "fixed")
        self.run_cmd("submit", "edit", "writer", "revised")
        self.run_cmd("submit", "write", "worker", "up to date")
        with self.assertRaises(ValueError):
            self.run_cmd("accept", "proof", "reader", "old proof", at=18)
        self.run_cmd("submit", "proof", "writer", "new proof")
        self.run_cmd("accept", "proof", "reader", "checked", at=19)
        report = self.run_cmd("report")
        self.assertTrue(report["complete"])
        # The invalidated proof was never reviewed.
        self.assertEqual(report["first_pass"], [2, 2])
        self.assertEqual(report["rejects"], 0)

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

    def test_handoff_keeps_reason_and_points_to_current_version(self):
        self.assertEqual(
            self.run_cmd("handoff")["next"], {"draft": "start", "share": "resume"}
        )
        self.run_cmd("start", "draft", "writer")
        self.run_cmd("submit", "draft", "writer", "first")
        self.run_cmd("reject", "draft", "reader", "missing source", at=2)
        self.run_cmd("pause", "draft", "writer", "need access")
        self.run_cmd("resume", "draft", "writer", "granted")
        handoff = self.run_cmd("handoff")
        self.assertEqual(handoff["last_reject"]["draft"]["note"], "missing source")
        self.assertEqual(handoff["next"]["draft"], "submit")
        with patch("flow.revision", return_value="abc"):
            self.run_cmd("submit", "draft", "writer", "fixed", repo=".")
            self.assertEqual(self.run_cmd("handoff")["next"]["draft"], "review")
            self.run_cmd("accept", "draft", "reader", "ok", at=6, repo=".")
        handoff = self.run_cmd("handoff")
        version = handoff["completed"]["draft"]
        self.assertEqual(
            (version["submit_seq"], version["seq"], version["commit"]), (6, 7, "abc")
        )
        self.assertEqual(handoff["next"], {"share": "resume"})
        self.run_cmd("resume", "share", "owner", "approved")
        self.run_cmd("reopen", "draft", "reader", "stale data", at=8)
        handoff = self.run_cmd("handoff")
        self.assertEqual(handoff["completed"], {})
        self.assertEqual(handoff["next"], {"draft": "submit", "share": "wait"})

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

    def test_snapshot_reads_only_committed_raw_state_and_utc_events(self):
        self.db = self.db.rename(self.db.with_name("任务 #1%.db"))
        state = self.run_cmd("start", "draft", "writer")
        del state["ready"]
        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("DELETE FROM current")
            raw, events = flow.snapshot(self.db)
        self.assertEqual(raw, state)
        self.assertEqual(events, self.run_cmd("history"))
        self.assertEqual(events[0]["seq"], 1)
        datetime.strptime(events[0]["utc"], "%Y-%m-%d %H:%M:%S")

    def test_snapshot_never_creates_or_follows_links(self):
        root = self.db.parent
        missing = root / "absent" / "book.db"
        soft, hard, directory = (root / name for name in ("soft", "hard", "folder"))
        soft.symlink_to(self.db)
        directory.symlink_to(root, target_is_directory=True)
        for path in (missing, soft, directory / self.db.name):
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                flow.snapshot(path)
        self.assertFalse(missing.parent.exists())
        hard.hardlink_to(self.db)
        with self.assertRaises(ValueError):
            flow.snapshot(hard)

    def test_redirect(self):
        link = self.db.parent / "link"
        link.symlink_to(self.db.parent)
        with self.assertRaises(ValueError):
            flow.run(link / "sub" / "db", "init", plan=PLAN)
        self.assertFalse((self.db.parent / "sub").exists())
