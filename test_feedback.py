import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import brief
import flow


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / 'brief.json'
        flow.run(self.root / 'book.sqlite', 'init', plan={'tasks': {'demo': []}})
        self.now = datetime.now(UTC)
        self.record = {'task':'a'*64, 'repo':'b'*64, 'basis':'c'*64, 'session':'d'*64, 'files':['e'*64]}
        self.record.update(at=int(self.now.timestamp()*1000), followUp='pending', accepted=True, stale=False)

    def inspect(self, *reports):
        names = []
        for i, report in enumerate(reports):
            names.append(f'input{i}.json')
            (self.root / names[-1]).write_text(json.dumps(report))
        self.index.write_text(json.dumps({'book.sqlite': {}, '@reports': names}))
        result = brief.views(self.index, self.now)['retro']
        self.assertNotIn('private', json.dumps(result))
        return result['feedback']

    def test_review(self):
        other = dict(self.record, session='f'*64, task='0'*64)
        end = self.record['at']
        usage = {'from':end-3600000,'to':end,'hosts': {'codex': {'correction': 2, 'scopeChange': 3, 'explanation': 9, 'progress': 7, 'extra': 'private'}}, 'advisory': True}
        result = self.inspect(self.record, other, usage)
        self.assertEqual(result['conflicts'], 1)
        self.assertEqual(result['signals']['correction'], 2)
        self.assertEqual(result['signals']['explanation'], 9)
        self.assertEqual(result['followUp'], {'pending': 2})
        self.assertIn('范围', result['next'])
        self.assertIn('范围', brief.render(brief.views(self.index, self.now)['retro']))
        self.assertEqual(self.inspect(self.record, self.record)['followUp'], {'pending': 1})
        self.assertEqual(self.inspect(self.record, dict(other, task='a'*64, basis='1'*64))['followUp'], {'stale': 1})
        self.assertEqual(self.inspect(dict(other, at=0))['followUp'], {'stale': 1})
        self.assertEqual(self.inspect(dict(other, followUp='paused'))['next'], None)
        self.assertIn('复验', self.inspect(self.record)['next'])
        self.assertIn('纠正', self.inspect(usage)['next'])
        with self.assertRaises(ValueError):
            self.inspect(usage, usage)
        self.assertEqual(self.inspect(dict(other, at=0, followUp='paused'))['next'], None)
        self.assertEqual(self.inspect(dict(other, accepted=False, followUp='reported'))['unchecked'], 1)
        self.assertIn('失败', self.inspect(dict(other, followUp='failed'))['next'])
        self.assertIn('判断', self.inspect({'practice': ['confirmed','contradicted','pending']})['next'])

    def test_reject_invalid(self):
        invalid = {'from':1, 'to':self.record['at'], 'advisory':True, 'hosts':{'claude':{'progress':-1}}}
        self.assertTrue(self.inspect(invalid)['expired'])
        invalid['from'] = invalid['to']-3600000
        for row in [dict(self.record, files=['private']), dict(self.record, followUp='bad'), invalid, {'practice':['secret']}, {}]:
            with self.assertRaises(ValueError):
                self.inspect(row)
        for names in [[], ['../secret.json'], ['a.json','a.json'], ['brief.json']]:
            self.index.write_text(json.dumps({'@reports': names}))
            with self.assertRaises(ValueError):
                brief.views(self.index, self.now)

    def test_retro_cli(self):
        self.inspect(self.record)
        self.assertEqual(len(brief.sources(self.index, [])), 1)
        out = io.StringIO()
        with patch('sys.argv', ['brief', 'retro', '--json', '--index', str(self.index)]), redirect_stdout(out):
            brief.main()
        self.assertEqual(json.loads(out.getvalue())['feedback']['followUp'], {'pending':1})

    def test_demo_is_independent_of_local_feedback(self):
        out = io.StringIO()
        with patch('sys.argv', ['brief', 'retro', '--demo', '--json']), redirect_stdout(out):
            brief.main()
        self.assertNotIn('feedback', json.loads(out.getvalue()))

    def test_opt_in_session_refresh(self):
        import subprocess

        import mac_service

        log = self.root / 'dialog.jsonl'
        log.write_text('private')
        config = self.root / 'sessions.json'
        config.write_text(json.dumps({'hours': 10, 'files': [str(log)]}))
        index = {'book.sqlite': {}, '@reports': ['sessions-latest.json']}
        self.index.write_text(json.dumps(index))
        end = self.record['at']
        usage = {'hosts': {'codex': {'correction': 1}}, 'from': end-36000000, 'to': end, 'advisory': True}
        usage.update(malformed=1, missingTime=2, excludedAgents=3, private='private')
        output = self.root / 'sessions-latest.json'
        with patch('feedback.subprocess.run') as command:
            command.return_value.stdout = json.dumps(usage)
            command.return_value.returncode = 0
            brief.refresh(self.index, sessions=True)
            self.assertEqual(brief.health(self.index)['status'], 'ready')
            self.assertIn(str(log), command.call_args.args[0])
            self.assertNotIn('private', output.read_text())
            review = json.loads((self.root/'brief-latest.json').read_text())['retro']['feedback']
            self.assertEqual(review['sessionQuality']['excludedAgents'], 3)
            self.assertIn('解析失败', review['next'])
            brief.refresh(self.index)
            self.assertEqual(command.call_count, 1)
            command.side_effect = subprocess.TimeoutExpired('usage', 10)
            with self.assertRaises(ValueError):
                brief.refresh(self.index, sessions=True)
            self.assertEqual(json.loads((self.root/'brief-latest.json').read_text())['status'], 'unavailable')
        with patch('mac_service.shutil.which', return_value='/opt/runtime/node'):
            settings = mac_service.brief_config(self.root, self.index, Path('/python'), sessions=True)
        self.assertIn('--sessions', settings['ProgramArguments'])
        self.assertTrue(settings['EnvironmentVariables']['PATH'].startswith('/opt/runtime:'))
        with patch('mac_service.shutil.which', return_value=None), self.assertRaises(ValueError):
            mac_service.brief_config(self.root, self.index, Path('/python'), sessions=True)
        for files in [[], ['../other.jsonl'], [str(self.root / 'book.sqlite')], [str(log), str(log)]]:
            config.write_text(json.dumps({'hours': 1, 'files': files}))
            with self.assertRaises(ValueError):
                brief.refresh(self.index, sessions=True)

    def test_sessions_never_runs_on_retro(self):
        from contextlib import redirect_stderr
        with patch('sys.argv', ['brief', 'retro', '--sessions']), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            brief.main()

    def test_quality_history_and_unaided_pairs(self):
        end = self.record['at']
        counts = {'total': 20, 'bound': 18, 'withRun': 12, 'multiPlugin': 3, 'chains': 2, 'conflicts': 1}
        counts.update(malformed=0, unavailable=0, duplicates=0, private='private')
        stats = {'format':'craft.quality', 'from':end-20, 'to':end, 'quality':counts, 'advisory':True}
        earlier = {**stats, 'from':end-40, 'to':end-20}
        pair = {'skill':'a'*64,'unaided':True,'before':True,'after':False}
        report = {'independentPractice':[pair]}
        result = self.inspect(stats, earlier, report)
        self.assertEqual(result['traceHistory'][0]['from'], end-40)
        self.assertEqual(result['independentPractice']['regressed'], 1)
        self.assertIn('冲突', result['next'])
        self.assertIn('退步', self.inspect(report)['next'])
        for rows in [(stats,stats), (report,report), ({'independentPractice':[dict(pair,unaided=False)]},)]:
            with self.assertRaises(ValueError):
                self.inspect(*rows)

    def test_browser_separates_tool_failures(self):
        end = self.record['at']
        browser = {'observed': 2, 'toolBlocked': 1, 'loginRequired': 0, 'matched': 1, 'mismatch': 0, 'fallback': 1, 'reused': 1}
        counts = {'total': 2, 'bound': 2, 'withRun': 2, 'multiPlugin': 0, 'chains': 0, 'conflicts': 0}
        counts.update(malformed=0, unavailable=0, duplicates=0, browser=browser)
        stats = {'format':'craft.quality', 'from':end-20, 'to':end, 'quality':counts, 'advisory':True}
        browser.update(url='private', pageUnavailable=0, unconfirmed=0)
        self.assertIn('ego-browser', self.inspect(stats)['next'])
        browser.update(matched=0, mismatch=1)
        self.assertIn('不符', self.inspect(stats)['next'])
        browser.update(observed=1)
        with self.assertRaises(ValueError):
            self.inspect(stats)
