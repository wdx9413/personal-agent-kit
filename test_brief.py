import io
import json
import runpy
import sqlite3
import subprocess
from contextlib import redirect_stdout
from unittest.mock import patch
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import brief
import flow


class BriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / 'study.sqlite'
        self.index = self.root / 'brief.json'
        self.today = date(2026, 12, 28)

    def save(self, data):
        self.index.write_text(json.dumps(data), encoding='utf-8')

    def test_no_sources_does_not_scan_or_create(self):
        self.db.write_bytes(b'ignored')
        self.assertEqual(brief.sources(self.index, []), [])
        self.assertFalse(self.index.exists())
        self.save({'missing.sqlite': {}})
        with self.assertRaises((ValueError, OSError)):
            brief.sources(self.index, [])
        self.assertFalse((self.root / 'missing.sqlite').exists())

    def test_scoped_sources(self):
        flow.run(self.db, 'init', plan={'tasks': {'read': []}})
        for invalid in [[], {'../study.sqlite': {}}, {'study.sqlite': []},
                        {'study.sqlite': {'ghost': {}}}, {'study.sqlite': {'read': {'priority': True}}},
                        {'study.sqlite': {'read': {'due': 'invalid'}}},
                        {'study.sqlite': {'read': {'decision': 1}}},
                        {'study.sqlite': {'read': {'command': 'anything'}}}]:
            self.save(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                brief.sources(self.index, [])
        self.index.write_text('{"a":{},"a":{}}')
        with self.assertRaises(ValueError):
            brief.sources(self.index, [])
        self.assertEqual(len(brief.sources(self.index, [self.db])), 1)
        with self.assertRaises(ValueError):
            brief.sources(self.index, [self.db, self.db])
        alias = self.root / 'alias.json'
        alias.symlink_to(self.index)
        with self.assertRaises(ValueError):
            brief.sources(alias, [])

    def test_rank_multiple_sources_and_conceal_body(self):
        flow.run(self.db, 'init', plan={'tasks': {'read': [], 'share': ['read'], 'hold': [], 'ask': [], 'edit': []}, 'paused': ['hold']})
        flow.run(self.db, 'start', 'edit', 'editor')
        talk = self.root / 'talk.sqlite'
        flow.run(talk, 'init', plan={'tasks': {'review': [], 'slides': [], 'other': []}, 'review': ['review']})
        flow.run(talk, 'start', 'review', 'writer')
        flow.run(talk, 'submit', 'review', 'writer', 'private draft')
        self.save({'talk.sqlite': {'slides': {'due': '2026-12-27'}}, 'study.sqlite': {'read': {'priority': 1}, 'ask': {'decision': True}, 'hold': {'due': '2026-12-01'}}})
        before = self.db.read_bytes()
        result = brief.today(brief.sources(self.index, []), self.today)
        self.assertEqual([r['task'] for r in result['focus']], ['slides', 'read', 'edit'])
        self.assertEqual(result['focus'][0]['reason'], '已逾期')
        self.assertEqual(result['focus'][2]['action'], '继续')
        self.assertEqual([r['task'] for r in result['waiting']], ['ask', 'review'])
        self.assertEqual([r['task'] for r in result['paused']], ['hold'])
        self.assertEqual(result['blocked'][0]['needs'], ['read'])
        self.assertEqual(result['other_ready'], 1)
        top = brief.focus(result)
        self.assertEqual([row['task'] for row in top['attention']], ['ask','review','slides'])
        self.assertEqual(top['remaining'],3)
        self.assertIn('待验收',brief.render(top))
        self.assertNotIn('private draft', str(result))
        self.assertEqual(before, self.db.read_bytes())
        self.assertIn('已逾期', brief.render(result))

    def test_deadline_and_dependencies(self):
        flow.run(self.db, 'init', plan={'tasks': {'a': [], 'b': [], 'c': ['b'], 'd': []}})
        self.save({'study.sqlite': {'d': {'due': str(self.today)}}})
        rows = brief.today(brief.sources(self.index, []), self.today)['focus']
        self.assertEqual([r['task'] for r in rows], ['d', 'b', 'a'])
        self.assertEqual(rows[0]['reason'], '今天到期')
        self.assertEqual(rows[1]['unlocks'], 1)

    def test_week_counts_current_accepted_revision(self):
        state = flow.initial({'tasks': {'a': [], 'b': [], 'c': []}, 'review': ['a','b','c']})
        state['done'] = ['a','b']
        rows = []
        def event(task, action, days=0, **extra):
            rows.append(dict(task=task, action=action, utc=str(self.today - timedelta(days=days))+' 12:00:00', **extra))
        event('a', 'submit', 10, tokens=50)
        event('a', 'accept', 10, metrics={'minutes': 300})
        event('a', 'reopen', 9)
        event('a', 'submit', 8, tokens=30)
        event('a', 'reject', 7)
        event('a', 'submit', 6, tokens=0)
        event('a', 'reject', 6)
        event('a', 'submit', tokens=60)
        event('a', 'accept', metrics={'client':'agy','kind':'review','minutes': 5,'missed': 0, 'wrong': 1, 'reuse': 'helpful', 'cause': 'target'})
        event('b', 'submit', tokens=None)
        event('b', 'accept', metrics={'minutes': 7, 'missed': 1, 'wrong': 0, 'reuse': 'misleading', 'cause':'target'})
        event('c', 'submit', tokens=200)
        result = brief.week([('demo', state, rows, {})], self.today)
        self.assertEqual(result['reviewed'], 2)
        self.assertEqual(result['routing'], {})
        self.assertEqual(brief.retro(dict(result, reuse={}))['metric'], 'wrong')
        advice = brief.retro(dict(result, reuse={'misleading': 1, 'unknown': 4}))
        self.assertEqual((advice['metric'],advice['samples']), ('misleading',1))
        self.assertIn('反例',brief.render(advice))
        with self.assertRaises(ValueError):
            flow.check_metrics({'client':'agy'})
        self.assertEqual(result['first_pass'], [1, 2])
        self.assertEqual(result['rejects'], 1)
        self.assertEqual(result['minutes'], {'sum':12,'measured':2})
        self.assertEqual(result['tokens'], {'sum':90,'measured':1})
        self.assertIsNone(result['tokens_per_accepted'])
        self.assertEqual(result['wrong']['sum'], 1)
        self.assertEqual(result['missed']['sum'], 1)
        self.assertEqual(result['reuse'], {'helpful':1,'misleading':1})
        self.assertEqual(result['repeat_causes'], {'target':2})
        self.assertIn('target', brief.render(result))
        self.assertIn('缺测', brief.render(result))

    def test_measured_acceptance_and_reopen(self):
        flow.run(self.db, 'init', plan={'tasks': {'edit': []}, 'review': ['edit']})
        flow.run(self.db, 'start', 'edit', 'writer')
        flow.run(self.db, 'submit', 'edit', 'writer', 'checked changes', tokens=80)
        for bad in [{'wrong': True}, {'minutes': -1}, {'cause': 'sensitive text'},
                    {'missed': 1.2}, {'unknown': 1}, {'reuse': 'maybe'}, []]:
            with self.assertRaises(ValueError):
                flow.run(self.db, 'accept', 'edit', 'reader', 'read it', at=2, metrics=bad)
        with self.assertRaises(ValueError):
            flow.run(self.db, 'reject', 'edit', 'reader', 'wrong version', at=2, metrics={'minutes': 2})
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(Path(flow.__file__)),
            '--db', str(self.db), 'accept', 'edit', '--by', 'reader', '--at', '2', '--note', 'reader passed',
            '--client', 'codex', '--kind', 'writing', '--minutes', '11', '--missed', '0', '--wrong', '1', '--cause', 'target', '--reuse', 'helpful'],
            cwd=self.root, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        def week():
            selected = brief.sources(self.index, [self.db])
            return brief.week(selected, date.fromisoformat(selected[0][2][-1]['utc'][:10]))
        first = week()
        self.assertEqual(first['first_pass'], [1, 1])
        self.assertEqual(first['minutes']['sum'], 11)
        self.assertEqual(first['routing']['writing']['codex']['tokens'], 80)
        self.assertEqual(brief.retro(first)['example']['seq'], 3)
        self.assertNotIn('reader passed', str(first))
        self.assertEqual(first['tokens_per_accepted'], 80)
        self.assertEqual(first['repeat_causes'], {})
        self.assertIn('80.0', brief.render(first))
        flow.run(self.db, 'reopen', 'edit', 'reader', 'recheck facts', at=3)
        self.assertEqual(week()['reviewed'], 0)
        self.assertEqual(week()['first_pass'], [0, 1])
        self.assertEqual(brief.retro(week())['samples'], 1)
        self.assertIn('首验通过 0/1', brief.render(week()))
        self.assertFalse(week()['routing'])
        self.assertEqual(brief.retro(week())['example']['seq'], 4)
        flow.run(self.db, 'submit', 'edit', 'writer', 'corrected', tokens=50)
        flow.run(self.db, 'accept', 'edit', 'reader', 'verified', at=5, metrics={'wrong': 0})
        current = week()
        self.assertEqual(brief.retro(current)['metric'], 'first_pass')
        self.assertEqual(current['first_pass'], [0, 1])
        self.assertEqual(current['minutes']['measured'], 0)
        self.assertEqual(current['tokens_per_accepted'], 50)

    def test_corrupt_book_hides_private_values(self):
        from contextlib import closing
        flow.run(self.db, 'init', plan={'tasks': {'edit': []}, 'review': ['edit']})
        flow.run(self.db, 'start', 'edit', 'writer')
        flow.run(self.db, 'submit', 'edit', 'writer', 'real result')
        flow.run(self.db, 'accept', 'edit', 'reader', 'read it', at=2)
        accepted = flow.run(self.db, 'history')[-1]
        with closing(sqlite3.connect(self.db)) as con:
            for patch_row in [{'metrics': {'minutes': -40}}, {'metrics': {'reuse': 'PRIVATE_BODY'}},
                              {'seq': 99}, {'action': 'reject'}, {'task': 'ghost'}, {'tokens': 'PRIVATE_BODY'}]:
                con.execute('UPDATE log SET event=? WHERE rowid=3', (json.dumps({**accepted, **patch_row}),))
                con.commit()
                with self.subTest(row=patch_row), self.assertRaises(ValueError):
                    brief.sources(self.index, [self.db])
            con.execute('DELETE FROM log WHERE rowid=3')
            con.commit()
            with self.assertRaises(ValueError):
                brief.sources(self.index, [self.db])

    def test_snapshot_matches_done_and_pending_history(self):
        flow.run(self.db, 'init', plan={'tasks': {'write': [], 'check': ['write']}, 'review': ['check']})
        flow.run(self.db, 'start', 'write', 'writer')
        flow.run(self.db, 'submit', 'write', 'writer', 'ready')
        flow.run(self.db, 'start', 'check', 'editor')
        flow.run(self.db, 'submit', 'check', 'editor', 'revised')
        flow.run(self.db, 'pause', 'check', 'reader', 'waiting')
        state, events = flow.snapshot(self.db)
        brief.validate(state, events)
        for patch_state in ({'done': []}, {'pending': {}}, {'working': {}}, {'pending': ['check']}):
            with self.subTest(change=patch_state), self.assertRaises(ValueError):
                brief.validate({**state, **patch_state}, events)
        flow.run(self.db, 'resume', 'check', 'reader', 'ready')
        brief.validate(*flow.snapshot(self.db))
        flow.run(self.db, 'reopen', 'write', 'writer', 'source changed', at=6)
        state, events = flow.snapshot(self.db)
        brief.validate(state, events)
        self.assertEqual(state['pending'], {})
        with self.assertRaises(ValueError):
            brief.validate(state, [*events[:-1], {**events[-1], 'invalidated': ['write']}])

    def test_weekly_rejections_deduplicate_tasks(self):
        state = flow.initial({'tasks': {'a': [], 'b': []}, 'review': ['a', 'b']})
        rows = []
        for task, age in [('a', 6), ('a', 1), ('b', 7)]:
            rows.append({'task': task, 'action': 'reject', 'utc': str(self.today - timedelta(days=age))})
        report = brief.week([('demo', state, rows, {})], self.today)
        self.assertEqual(report['first_pass'], [0, 1])
        self.assertEqual(report['rejects'], 2)
        self.assertIsNone(report['tokens_per_accepted'])

    def test_complete_first_pass_retro(self):
        state = flow.initial({'tasks': {'a': []}, 'review': ['a']})
        state['done'] = ['a']
        rows = [{'task': 'a', 'action': 'submit', 'utc': str(self.today), 'tokens': 12}]
        rows.append({'task': 'a', 'action': 'accept', 'utc': str(self.today), 'metrics': {'minutes': 1}})
        summary = brief.week([('demo', state, rows, {})], self.today)
        self.assertEqual(brief.retro(summary)['metric'], 'first_pass')
        self.assertEqual(brief.retro(summary)['samples'], 1)

    def test_no_independent_review(self):
        state = flow.initial({'tasks': {'write': []}})
        state['done'] = ['write']
        report = brief.week([('demo', state, [], {})], self.today)
        self.assertEqual(report['first_pass'], [0, 0])
        self.assertIsNone(report['tokens_per_accepted'])
        self.assertIn('缺测', brief.render(report))

    def test_cli_explicit_empty_and_demo(self):
        def invoke(*args):
            stream = io.StringIO()
            with redirect_stdout(stream), patch.object(sys, 'argv', [brief.__file__, *args]):
                runpy.run_path(brief.__file__, run_name='__main__')
            return stream.getvalue()
        self.save({})
        self.assertIn('未指定', invoke('today', '--index', str(self.index)))
        self.assertIn('今天到期', invoke('today', '--demo'))
        self.assertEqual(json.loads(invoke('week', '--demo', '--json'))['first_pass'], [0, 1])
        with self.assertRaisesRegex(SystemExit, '无法生成完整简报'):
            invoke('week', '--index', str(self.root/'missing.json'))
        flow.run(self.db, 'init', plan={'tasks': {'read': []}, 'paused': ['read']})
        self.assertIn('当前没有可自主推进', invoke('today', '--db', str(self.db)))

    def test_outside_window_and_incomplete_counts(self):
        state = flow.initial({'tasks': {'read': [], 'print': []}, 'review': ['read', 'print']})
        state['done'] = ['read', 'print']
        rows = [{'action': 'accept', 'task': 'read', 'utc': '2026-12-20 20:00:01'},
                {'action': 'submit', 'task': 'print', 'utc': '2026-12-29 10:00:00', 'tokens': 40}]
        metrics = brief.week([('demo', state, rows, {})], self.today)
        self.assertEqual(metrics['reviewed'], 0)
        self.assertEqual(metrics['tokens']['measured'], 0)
        flow.check_metrics({'minutes': 1, 'missed': 0, 'wrong': 0, 'reuse': 'neutral'})
        self.assertIn('缺测', brief.render(metrics))

    def test_demo_and_empty_cli(self):
        def run(*args):
            return subprocess.run([sys.executable, '-X', 'utf8', '-B', str(Path(brief.__file__)), *args],
                cwd=self.root, encoding='utf-8', capture_output=True)
        for mode in ('today','week'):
            r = run(mode,'--demo','--json')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)['demo'])
        self.index.write_text('{}', encoding='utf-8')
        self.assertIn('未指定', run('today','--index',str(self.index)).stdout)
        self.assertNotEqual(run('today','--db',str(self.db)).returncode,0)
        self.assertNotEqual(run('today','--demo','--db',str(self.db)).returncode,0)
        self.assertEqual(list(self.root.iterdir()), [self.index])
