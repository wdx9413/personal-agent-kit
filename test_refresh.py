import io
import json
import plistlib
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import brief
import flow
import mac_service


class RefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / 'brief.json'
        self.index.write_text('{"book.sqlite":{}}')
        self.db = self.root / 'book.sqlite'
        flow.run(self.db, 'init', plan={'tasks': {'check': [], 'review': ['check']}, 'review': ['review']})
        self.report = self.root / 'brief-latest.json'

    def test_refresh_redacts_and_splits_progress(self):
        flow.run(self.db, 'start', 'check', 'author')
        flow.run(self.db, 'submit', 'check', 'author', 'private evidence')
        brief.refresh(self.index)
        self.assertNotIn('private evidence', self.report.read_text())
        data = json.loads(self.report.read_text())
        self.assertEqual(data['today']['focus'][0]['task'], 'review')
        self.assertEqual(data['week']['completed'], 1)
        self.assertEqual(data['week']['reviewed'], 0)
        self.assertEqual(self.report.stat().st_mode & 0o077, 0)
        flow.run(self.db, 'reopen', 'check', 'author', 'revise', at=2)
        brief.refresh(self.index)
        self.assertEqual(json.loads(self.report.read_text())['week']['completed'], 0)

    def test_failure_replaces_stale_view(self):
        brief.refresh(self.index)
        self.index.write_text('{}')
        with self.assertRaises(ValueError):
            brief.refresh(self.index)
        self.assertEqual(json.loads(self.report.read_text())['status'], 'unavailable')
        self.report.unlink()
        self.report.symlink_to(self.index)
        with self.assertRaises(ValueError):
            brief.refresh(self.index)
        self.assertEqual(self.index.read_text(), '{}')

    def test_launch_entry(self):
        plist = mac_service.install_brief(self.root, self.index, sys.executable)
        args = plistlib.loads(plist.read_bytes())['ProgramArguments']
        subprocess.run(args, cwd=self.root, check=True)
        self.assertEqual(json.loads(self.report.read_text())['today']['books'], 1)
        with self.assertRaises(FileExistsError):
            mac_service.install_brief(self.root, self.index, sys.executable)

    def test_update_preserves_queue_and_backup(self):
        source = self.root / 'worker.py'
        source.write_text('old = True')
        args = (self.root, source, sys.executable, Path('/bin/codex'))
        plist = mac_service.install(*args)
        folder = self.root / 'Library' / 'Application Support' / 'PersonalAgentKit'
        queue = folder / 'queue.sqlite'
        queue.write_bytes(b'untouched')
        source.write_text('new = True')
        mac_service.update_worker(*args)
        mac_service.update_worker(*args)
        self.assertEqual((folder / 'worker.previous').read_text(), 'old = True')
        self.assertEqual((folder / 'worker.py').read_text(), 'new = True')
        self.assertEqual(queue.read_bytes(), b'untouched')
        plist.write_bytes(plistlib.dumps({}))
        with self.assertRaises(ValueError):
            mac_service.update_worker(*args)

    def test_update_brief_rejects_links(self):
        args = (self.root, self.index, sys.executable)
        plist = mac_service.install_brief(*args)
        self.assertEqual(mac_service.install_brief(*args, update=True), plist)
        self.index.unlink()
        self.index.symlink_to(self.db)
        with self.assertRaises(ValueError):
            mac_service.install_brief(*args, update=True)

    def test_detects_outdated_snapshot(self):
        brief.refresh(self.index)
        self.assertEqual(brief.health(self.index)['status'], 'ready')
        flow.run(self.db, 'start', 'check', 'author')
        self.assertEqual(brief.health(self.index)['status'], 'changed')
        brief.refresh(self.index)
        data = json.loads(self.report.read_text())
        data['generated'] = '2000-01-01T00:00:00+00:00'
        self.report.write_text(json.dumps(data))
        self.assertEqual(brief.health(self.index)['status'], 'stale')
        self.index.unlink()
        with self.assertRaises(ValueError):
            brief.health(self.index)

    def test_install_rejects_empty_index(self):
        self.index.write_text('{}')
        with self.assertRaises(ValueError):
            mac_service.install_brief(self.root, self.index, sys.executable)
        self.assertFalse((self.root / 'Library' / 'LaunchAgents' /
                          'local.personal-agent-kit.brief.plist').exists())

    def test_refresh_cli(self):
        def call(*args):
            with patch.object(sys, 'argv', ['brief.py', *args]), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                brief.main()
        call('refresh', '--index', str(self.index))
        with self.assertRaises(SystemExit) as ok:
            call('health', '--index', str(self.index))
        self.assertEqual(ok.exception.code, 0)
        for action in ('health', 'refresh'):
            with self.assertRaises(SystemExit) as invalid:
                call(action, '--demo')
            self.assertEqual(invalid.exception.code, 2)

    def test_install_path_checks(self):
        args = (self.root, self.index, sys.executable)
        with self.assertRaises(ValueError):
            mac_service.install_brief(self.root, self.root / 'missing', sys.executable)
        with self.assertRaises(ValueError):
            mac_service.install_brief(*args, update=True)
        with self.assertRaises(ValueError):
            mac_service.check_paths(self.root)

    def test_service_actions(self):
        def call(action):
            with patch.object(sys, 'argv', ['mac_service.py', action]):
                mac_service.main()
        with patch.object(sys, 'platform', 'darwin'), patch.object(Path, 'home', return_value=self.root), \
                patch('mac_service.shutil.which', return_value='/bin/codex'), \
                patch('mac_service.subprocess.run') as launch, patch('mac_service.install_brief') as setup:
            call('install')
            self.assertEqual(launch.call_count, 1)
            with self.assertRaises(SystemExit) as updated:
                call('update')
            self.assertEqual(updated.exception.code, 0)
            call('install-brief')
            self.assertFalse(setup.call_args.args[-1])
            call('update-brief')
            self.assertTrue(setup.call_args.args[-1])
            self.assertEqual(launch.call_count, 2)
            with self.assertRaises(SystemExit):
                call('invalid')
            with patch('mac_service.shutil.which', return_value=None), self.assertRaises(SystemExit):
                call('update')

    def test_direct_entry_requires_action(self):
        import runpy
        with patch.object(sys, 'argv', ['mac_service.py']), patch('os.umask') as mask, self.assertRaises(SystemExit) as error:
            runpy.run_path(mac_service.__file__, run_name='__main__')
        self.assertIn('install-brief', str(error.exception))
        mask.assert_called_once_with(0o077)

    def test_scan_sends_counts_only(self):
        from datetime import UTC, datetime
        now = datetime(2026, 12, 28, 10, tzinfo=UTC)
        data = brief.views(self.index, now)
        data['today']['focus'][0]['task'] = 'private material'
        with patch('worker.claude', return_value=('建议核对依赖', 20)) as model:
            brief.scan(self.index, data, now)
            model.assert_called_once()
            self.assertNotIn('private material', str(model.call_args))
            self.assertNotIn('book.sqlite', str(model.call_args))
            report = self.root / 'scan-latest.json'
            self.assertEqual(json.loads(report.read_text())['status'], 'ready')
            brief.scan(self.index, data, now.replace(hour=12))
            model.assert_called_once()
            data['today']['focus'].clear()
            data['today']['waiting'].append({})
            model.side_effect = subprocess.TimeoutExpired('claude', 5)
            brief.scan(self.index, data, now.replace(hour=14))
            self.assertEqual(json.loads(report.read_text())['status'], 'unavailable')
            brief.scan(self.index, data, now.replace(hour=16))
            self.assertEqual(model.call_count, 2)

    def test_scan_hours_and_weekly(self):
        from datetime import UTC, datetime
        now = datetime(2026, 12, 25, 18, tzinfo=UTC)
        data = brief.views(self.index, now)
        with patch('worker.claude', return_value=('复核', 20)) as model:
            for when in (now.replace(hour=9), now.replace(hour=11), now.replace(hour=20), now.replace(day=26)):
                brief.scan(self.index, data, when)
            model.assert_not_called()
            brief.scan(self.index, data, now)
            brief.scan(self.index, data, now)
            model.assert_called_once()
            self.assertIn('周复盘', str(model.call_args))

    def test_scheduled_hours(self):
        cfg = mac_service.config(self.root, sys.executable, Path('/bin/codex'))
        self.assertNotIn('RunAtLoad', cfg)
        self.assertEqual(len(cfg['StartCalendarInterval']), 25)

    def test_scan_limits_and_opt_in(self):
        from datetime import UTC, datetime
        now = datetime(2026, 12, 28, 10, tzinfo=UTC)
        data = brief.views(self.index, now)
        data['today']['focus'].clear()
        data['today']['blocked'].clear()
        with patch('worker.claude') as model:
            brief.scan(self.index, data, now)
            model.assert_not_called()
            self.assertEqual(json.loads((self.root / 'scan-latest.json').read_text())['status'], 'empty')
            data['week']['completed'] = 'hidden'
            with self.assertRaises(ValueError):
                brief.scan(self.index, data, now)
            model.assert_not_called()
        args = (self.root, self.index, sys.executable)
        self.assertNotIn('--scan', mac_service.brief_config(*args)['ProgramArguments'])
        cfg = mac_service.brief_config(*args, scan=True)
        self.assertIn('--scan', cfg['ProgramArguments'])
        self.assertEqual(len(cfg['StartCalendarInterval']), 45)
        self.assertEqual({i['Weekday'] for i in cfg['StartCalendarInterval']}, set(range(1, 6)))

    def test_pinned_model_and_no_fallback(self):
        import worker
        settings = self.root / '.claude' / 'settings.json'
        settings.parent.mkdir()
        loopback = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, 'big'))
        settings.write_text(json.dumps({'env': {'ANTHROPIC_BASE_URL': f'http://{loopback}:9999'}}))
        with patch.object(Path, 'home', return_value=self.root), patch('worker.subprocess.run') as run:
            result = run.return_value
            result.returncode = 0
            reply = {'is_error': False, 'modelUsage': {'glm-5.4': {}}, 'result': '建议'}
            result.stdout = json.dumps(reply)
            self.assertEqual(worker.claude('summary', '{}', scan=True), ('建议', None))
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[cmd.index('--model')+1], 'glm-5.4')
            self.assertNotIn('--fallback-model', cmd)
            self.assertEqual(cmd[cmd.index('--tools')+1], '')
            reply['modelUsage'] = {'other': {}}
            result.stdout = json.dumps(reply)
            with self.assertRaises(ValueError):
                worker.claude('summary', '{}', scan=True)
            settings.write_text('{}')
            with self.assertRaises(ValueError):
                worker.claude('summary', '{}', scan=True)
            self.assertEqual(run.call_count, 2)

    def test_scan_is_opt_in_and_empty_reply_stops(self):
        from datetime import UTC, datetime
        with patch('brief.scan') as analyze:
            brief.refresh(self.index)
            analyze.assert_not_called()
            brief.refresh(self.index, analyze=True)
            analyze.assert_called_once()
        with patch.object(sys, 'argv', ['brief.py', 'today', '--scan']), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            brief.main()
        now = datetime(2026, 12, 28, 10, tzinfo=UTC)
        with patch('worker.claude', return_value=('', None)):
            brief.scan(self.index, brief.views(self.index, now), now)
        result = json.loads((self.root / 'scan-latest.json').read_text())
        self.assertEqual(result['status'], 'unavailable')
        self.assertNotIn('suggestion', result)
