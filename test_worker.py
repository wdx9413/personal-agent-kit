import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import worker as w


def draft(*args):
    return "sample", 50


class WorkerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.db = w.connect(self.home)
        self.addCleanup(self.db.close)

    def add(self, text="Outline a walk", after=None):
        return w.enqueue(self.db, "outline", text, after)

    def test_work(self):
        first = self.add()
        second = self.add(after=first)
        self.assertEqual(w.tick(self.db, draft, 100), "review")
        self.assertEqual(w.tick(self.db, draft, 101), "idle")
        with self.assertRaises(ValueError):
            w.export(self.db, first)
        w.decide(self.db, first, "accept")
        self.assertEqual(w.export(self.db, first), "sample")
        self.assertEqual(w.tick(self.db, draft, 102), "review")
        w.decide(self.db, second, "return")
        with self.assertRaises(ValueError):
            w.decide(self.db, second, "accept")
        self.assertEqual(w.stats(self.db, 103)["known_tokens"], 100)
        self.assertEqual(len(w.list_jobs(self.db)), 2)

    def test_budget(self):
        for _ in range(5):
            self.add()
        for now in range(3):
            self.assertEqual(w.tick(self.db, draft, 100 + now), "review")
        self.assertEqual(w.tick(self.db, draft, 200), "budget")
        self.assertEqual(w.tick(self.db, draft, 100000), "review")

    def test_pause_cancel(self):
        n = self.add()
        w.pause(self.db, True)
        self.assertEqual(w.tick(self.db, draft, 100), "paused")
        w.pause(self.db, False)
        w.decide(self.db, n, "cancel")
        self.assertEqual(w.tick(self.db, draft, 101), "idle")
        n = self.add()

        def stop(*args):
            w.decide(self.db, n, "cancel")
            return draft()

        self.assertEqual(w.tick(self.db, stop, 200), "discarded")

    def test_crash(self):
        self.add()
        self.add()
        with self.assertRaises(SystemExit):
            w.tick(self.db, lambda *args: (_ for _ in ()).throw(SystemExit()), 100)
        self.assertEqual(w.tick(self.db, draft, 110), "busy")
        self.assertEqual(w.tick(self.db, draft, 500), "review")
        self.assertEqual(w.stats(self.db, 501)["failed"], 1)

    def test_failures(self):
        for _ in range(3):
            self.add()

        def fail(*args):
            raise TimeoutError()

        for now in (1, 2):
            self.assertEqual(w.tick(self.db, fail, now), "failed")
        self.assertEqual(w.tick(self.db, draft, 3), "paused")
        w.pause(self.db, False)
        self.assertEqual(w.tick(self.db, draft, 4), "review")

    def test_invalid(self):
        for value in [
            "",
            "a" * 3000,
            "key" + "@" + "example.invalid",
            "/ho" + "me/someone/a",
        ]:
            with self.assertRaises(ValueError):
                self.add(value)
        with self.assertRaises(ValueError):
            self.add(after=9)
        with self.assertRaises(ValueError):
            w.enqueue(self.db, "unknown", "x", None)
        link = self.home / "link"
        link.symlink_to(self.home)
        with self.assertRaises(ValueError):
            w.connect(link)

    def test_format(self):
        for i, choice in enumerate(["return", "return", "accept", "accept", "return"]):
            n = self.add()
            self.assertEqual(w.tick(self.db, draft, 1 + i * w.DAY), "review")
            w.decide(self.db, n, choice)
            self.assertEqual(w.variant(self.db, "outline"), int(i in (2, 3)))
        report = w.snapshot(self.db, 5 * w.DAY, "idle")
        self.assertEqual(list(w.reports(self.db).values()), [report])
        self.assertEqual(report["formats"]["1"], {"accepted": 1, "returned": 1})
        self.assertNotIn("sample", str(report))

    def test_report_splits_roles_reviews_missing_usage(self):
        for day, decision in enumerate(("return", "return", "accept", "return")):
            key = self.add()
            w.tick(self.db, draft, day * w.DAY)
            w.decide(self.db, key, decision)
        now = 4 * w.DAY
        key = w.enqueue(self.db, "write", "First", None)
        w.tick(self.db, lambda *a: ("draft", None), now)
        w.decide(self.db, key, "accept")
        w.enqueue(self.db, "write", "Second", None)
        self.assertEqual(w.tick(self.db, lambda *a: ("", 7), now + 1), "failed")
        w.enqueue(self.db, "critique", "Third", None)
        self.assertEqual(w.tick(self.db, lambda *a: ("draft", 0), now + 2), "review")
        w.enqueue(self.db, "critique", "Fourth", None)
        self.assertEqual(w.tick(self.db, lambda *a: ("", None), now + w.DAY), "failed")

        report = w.stats(self.db, now + w.DAY)
        self.assertEqual(report["formats"]["0"], {"accepted": 2, "returned": 2})
        self.assertEqual((report["failed"], report["missing_tokens"]), (2, 2))
        self.assertEqual(report["known_tokens"], 207)
        self.assertEqual(report.get("failed_missing_tokens"), 1)
        outline = report["by_role"]["outline"]
        self.assertEqual((outline["reviewed"], outline["return_rate"]), (4, 3 / 4))
        self.assertEqual(
            outline["formats"]["0"],
            {"accepted": 1, "returned": 2, "reviewed": 3, "return_rate": 2 / 3},
        )
        self.assertEqual(outline["formats"]["1"]["return_rate"], 1)
        write = report["by_role"]["write"]
        self.assertEqual((write["reviewed"], write["return_rate"]), (1, 0))
        self.assertIsNone(write["formats"]["1"]["return_rate"])
        self.assertEqual((write["failed"], write["missing_tokens"]), (1, 1))
        self.assertEqual(write["failed_missing_tokens"], 0)
        critique = report["by_role"]["critique"]
        self.assertEqual((critique["review"], critique["failed"]), (1, 1))
        self.assertEqual((critique["reviewed"], critique["missing_tokens"]), (0, 1))
        self.assertEqual(critique["failed_missing_tokens"], 1)
        self.assertIsNone(critique["return_rate"])

    def test_limit(self):
        n = self.add()
        self.add(after=n)
        self.add()
        w.tick(self.db, lambda *args: ("example", 30000), 100)
        w.decide(self.db, n, "return")
        self.assertEqual(w.tick(self.db, draft, 101), "budget")
        self.assertEqual(w.list_jobs(self.db)[1]["phase"], "blocked")

    def test_adapter(self):
        from subprocess import CompletedProcess

        def model(cmd, **kw):
            self.assertEqual(cmd[0], "codex")
            self.assertNotIn("demo", cmd)
            self.assertEqual(kw["timeout"], w.TIMEOUT)
            self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")
            Path(cmd[-2]).write_text("draft")
            return CompletedProcess(cmd, 0, stdout=events)

        with patch.object(w.subprocess, "run", side_effect=model):
            events = '{"type":"turn.completed","usage":{"input_tokens":30,"output_tokens":10}}'
            self.assertEqual(w.codex("test", "demo"), ("draft", 40))
            events = '{"type":"turn.completed"}'
            self.assertEqual(w.codex("test", "demo"), ("draft", None))
            events = '{"type":"error"}'
            with self.assertRaises(ValueError):
                w.codex("test", "demo")

    def test_install(self):
        import plistlib

        import mac_service

        source = Path(w.__file__)
        args = (self.home, source, "python3", Path("tools/codex"))
        plist = mac_service.install(*args)
        service = plistlib.loads(plist.read_bytes())
        self.assertEqual(len(service["StartCalendarInterval"]), 25)
        self.assertEqual(
            Path(service["ProgramArguments"][2]).read_bytes(), source.read_bytes()
        )
        with self.assertRaises(FileExistsError):
            mac_service.install(*args)
        redirect = self.home / "alias"
        redirect.symlink_to(self.home)
        with self.assertRaises(ValueError):
            mac_service.install(redirect, *args[1:])

    def test_link(self):
        import flow

        db = self.home / "tasks.sqlite"
        flow.run(db, "init", plan={"tasks": {"edit": []}, "review": ["edit"]})
        flow.run(db, "start", "edit", "writer")
        n = self.add()
        w.tick(self.db, draft, 100)
        with self.assertRaises(ValueError):
            flow.attach(db, self.db, n, "edit", "writer", 1)
        w.decide(self.db, n, "accept")
        result = flow.attach(db, self.db, n, "edit", "writer", 1)
        self.assertIn("sample", result["pending"]["edit"]["evidence"])
        self.assertFalse(result["done"])

    def test_invalid_output_still_charged(self):
        self.add()
        self.add()
        self.assertEqual(w.tick(self.db, lambda *a: ("x" * 6001, 30000), 10), "failed")
        self.assertEqual(w.tick(self.db, draft, 20), "budget")
        self.assertEqual(w.stats(self.db, 20)["tokens_24h"], 30000)

    def test_crashes(self):
        for _ in range(3):
            self.add()
        for now in (10, 200):
            w.reserve(self.db, now)
        self.assertEqual(w.tick(self.db, draft, 400), "paused")
        self.assertEqual(w.stats(self.db, 400)["failed"], 2)
        w.pause(self.db, False)
        self.assertEqual(w.tick(self.db, draft, 401), "review")

    def test_variant_pending(self):
        for i in range(3):
            n = self.add()
            w.tick(self.db, draft, i * w.DAY)
            w.decide(self.db, n, "return")
        n = self.add()
        second = self.add()
        w.tick(self.db, draft, 4 * w.DAY)
        self.assertEqual(w.list_jobs(self.db)[1]["variant"], 1)
        self.assertEqual(w.tick(self.db, draft, 4 * w.DAY + 1), "idle")
        w.decide(self.db, n, "return")
        self.assertEqual(w.tick(self.db, draft, 4 * w.DAY + 2), "review")
        self.assertEqual(w.list_jobs(self.db)[0]["id"], second)
        self.assertEqual(w.list_jobs(self.db)[0]["variant"], 0)

    def tick_output(self, now):
        with (
            patch.object(w, "HOME", self.home),
            patch.object(w.os, "umask"),
            patch.object(w.time, "time", return_value=now),
            patch.object(
                w.subprocess, "run", side_effect=AssertionError("model called")
            ),
            patch.object(w.sys, "argv", ["worker.py", "tick"]),
            patch.object(w.sys, "stdout", io.StringIO()) as stdout,
            patch.object(w.sys, "stderr", io.StringIO()) as stderr,
        ):
            w.cli()
        return stdout.getvalue(), stderr.getvalue()

    def test_trial_older_than_both_windows(self):
        for day in range(3):
            key = self.add()
            w.tick(self.db, draft, day * w.DAY)
            w.decide(self.db, key, "return")
        trial = self.add("Private request")
        w.tick(self.db, draft, 3 * w.DAY)
        now = 11 * w.DAY
        self.assertEqual(self.tick_output(now), ("idle\n", ""))
        waiting = [self.add() for _ in range(50)]
        other = w.enqueue(self.db, "write", "Unrelated request", None)
        self.assertNotIn("waiting_for_trial", w.list_jobs(self.db)[0])
        w.pause(self.db, True)
        self.assertEqual(self.tick_output(now), ("paused\n", ""))
        w.pause(self.db, False)
        self.assertEqual(w.tick(self.db, draft, now), "review")
        self.assertEqual(w.export(self.db, other, preview=True), "sample")
        stdout, stderr = self.tick_output(now + 1)
        self.assertEqual(stdout, "idle\n")
        (report,) = w.reports(self.db).values()
        self.assertEqual((report["attempts"], report["review"]), (1, 1))
        self.assertEqual(report["by_role"]["outline"]["review"], 0)
        self.assertEqual(
            report.get("blockers"),
            [{"id": trial, "role": "outline", "reason": "trial_review", "waiting": 50}],
        )
        self.assertEqual(json.loads(stderr), {"blockers": report["blockers"]})
        recent = w.list_jobs(self.db)
        self.assertEqual([r["id"] for r in recent], [other, *waiting[:0:-1]])
        self.assertNotIn("waiting_for_trial", recent[0])
        self.assertEqual(recent[1]["waiting_for_trial"], [trial])
        for private in ("Private request", "Unrelated request", "sample"):
            self.assertNotIn(private, str((recent, report, w.reports(self.db))))
        with self.assertRaises(ValueError):
            w.export(self.db, trial)
        w.decide(self.db, trial, "accept")
        self.assertEqual(w.stats(self.db, now + 2)["blockers"], [])
        self.assertNotIn("waiting_for_trial", w.list_jobs(self.db)[1])
        self.assertEqual(w.tick(self.db, draft, now + 2), "review")
        self.assertEqual(w.export(self.db, waiting[0], preview=True), "sample")

    def test_legacy_store(self):
        self.db.execute("ALTER TABLE jobs DROP COLUMN decided")
        restored = w.connect(self.home)
        self.addCleanup(restored.close)
        self.assertEqual(w.stats(restored, 1)["attempts"], 0)

    def test_missing_answer(self):
        from subprocess import CompletedProcess

        event = (
            '{"type":"turn.completed","usage":{"input_tokens":29999,"output_tokens":1}}'
        )
        for code in (0, 1):
            with patch.object(
                w.subprocess,
                "run",
                return_value=CompletedProcess([], code, stdout=event),
            ):
                self.assertEqual(w.codex("role", "task"), ("", 30000))


class ProviderTest(unittest.TestCase):
    def test_isolated_queue(self):
        self.assertEqual(w.queue_for("codex"), (w.HOME, w.codex))
        self.assertEqual(w.queue_for("claude"), (w.HOME / "claude", w.claude))
        with self.assertRaises(ValueError):
            w.queue_for("other")

    @patch("worker.subprocess.run")
    def test_no_tools_or_fallback(self, run):
        result = run.return_value
        result.returncode = 0
        result.stdout = json.dumps(
            {
                "is_error": False,
                "result": "draft",
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_read_input_tokens": 4,
                },
            }
        )
        self.assertEqual(w.claude("outline", "sample task"), ("draft", 19))
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertIn("--safe-mode", cmd)
        self.assertIn("--strict-mcp-config", cmd)
        self.assertNotIn("sample task", cmd)
        self.assertIn("sample task", run.call_args.kwargs["input"])
        result.stdout = (
            '{"is_error":false,"result":"draft","usage":{"input_tokens":true}}'
        )
        self.assertEqual(w.claude("role", "test"), ("draft", None))
        result.stdout = "{}"
        self.assertEqual(w.claude("role", "test"), ("", None))
        result.returncode = 1
        self.assertEqual(w.claude("role", "test"), ("", None))
        result.stdout = "[]"
        with self.assertRaises(ValueError):
            w.claude("role", "test")

    def test_attach_same_id(self):
        import flow

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(w, "HOME", Path(tmp).resolve()),
        ):
            for engine in ("codex", "claude"):
                queue = w.connect(w.queue_for(engine)[0])
                self.addCleanup(queue.close)
                job = w.enqueue(queue, "write", "practice", None)
                self.assertEqual(job, 1)
                w.tick(queue, lambda *a, name=engine: (name + " note", 10), 50)
                w.decide(queue, job, "accept")
            db = w.HOME / "tasks.sqlite"
            flow.run(db, "init", plan={"tasks": {"edit": []}, "review": ["edit"]})
            flow.run(db, "start", "edit", "writer")
            args = [
                "flow.py",
                "--db",
                str(db),
                "attach",
                "edit",
                "1",
                "--by",
                "writer",
                "--at",
                "1",
            ]
            with patch("sys.argv", args), self.assertRaises(ValueError):
                flow.cli()
            with (
                patch("sys.argv", args + ["--engine", "claude"]),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                flow.cli()
                self.assertIn("claude note", out.getvalue())
                self.assertNotIn("codex note", out.getvalue())
