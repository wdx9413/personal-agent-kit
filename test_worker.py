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
        self.assertEqual(service["StartInterval"], 900)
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
