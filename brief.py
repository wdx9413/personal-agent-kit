"""只读汇总明确选择的任务簿。任务名和本地代号会显示，不输出草稿、证据或路径。"""

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import feedback
import flow

Book = tuple[str, dict, list[dict], dict]


def validate(state: dict, rows: list[dict]) -> None:
    # A detached log, or free text in a metric, must never become a public-looking total.
    flow.require(isinstance(state['working'], dict) and isinstance(state['pending'], dict))
    flow.status(state)
    flow.require(len(rows) == state['sequence'])
    latest = {}
    for seq, row in enumerate(rows, 1):
        task, action = row['task'], row['action']
        flow.require(row['seq'] == seq and task in state['tasks'] and action in flow.CHANGES)
        datetime.strptime(row['utc'], '%Y-%m-%d %H:%M:%S')
        tokens = row['tokens']
        flow.require(tokens is None or (action == 'submit' and type(tokens) is int and tokens >= 0))
        if 'metrics' in row:
            flow.require(action == 'accept')
            flow.check_metrics(row['metrics'])
        # Pausing leaves a pending submission intact. Reopening withdraws every affected version.
        if action == 'reopen':
            withdrawn = row['invalidated']
            flow.require(isinstance(withdrawn, list) and task in withdrawn and set(withdrawn) <= latest.keys())
            latest.update(dict.fromkeys(withdrawn, action))
        elif action not in ('pause', 'resume'):
            latest[task] = action
    review = set(state['review'])
    done = {task for task, action in latest.items() if action == ('accept' if task in review else 'submit')}
    pending = {task for task in review if latest.get(task) == 'submit'}
    flow.require(set(state['done']) == done and state['pending'].keys() == pending
                 and state['working'].keys() == latest.keys() - done)


def sources(index: Path, databases: list[Path], reports=None) -> list[Book]:
    selection = [(path, {}) for path in databases]
    if not selection:
        flow.check_path(index)
        if not index.exists():
            return []
        data = json.loads(index.read_text(encoding='utf-8'), object_pairs_hook=flow.unique)
        flow.require(isinstance(data, dict))
        if '@reports' in data:
            names = data.pop('@reports')
            feedback.validate_names(names)
            if reports is not None:
                reports.extend(names)
        for name, metadata in data.items():
            flow.require(Path(name).name == name and name.endswith('.sqlite')
                         and not any(c in name for c in '/\\:') and isinstance(metadata, dict))
            selection.append((index.parent / name, metadata))
    books = []
    for path, metadata in selection:
        flow.require(all(key.casefold() != path.stem.casefold() for key, *_ in books))
        state, rows = flow.snapshot(path)
        validate(state, rows)
        for task, attrs in metadata.items():
            flow.require(task in state['tasks'] and isinstance(attrs, dict)
                         and not attrs.keys() - {'priority', 'due', 'decision'})
            priority = attrs.get('priority', 2)
            flow.require(type(priority) is int and 1 <= priority <= 3
                         and isinstance(attrs.get('decision', False), bool))
            if 'due' in attrs:
                flow.require(isinstance(attrs['due'], str)
                             and date.fromisoformat(attrs['due']).isoformat() == attrs['due'])
        books.append((path.stem, state, rows, metadata))
    return books


def today(books: list[Book], day: date) -> dict:
    ready, waiting, paused, blocked = [], [], [], []
    for book, state, _, metadata in books:
        done = set(state['done'])
        tasks = state['tasks']
        held = set(state['paused'])
        missing = {key: sorted(set(deps) - done) for key, deps in tasks.items() if key not in done}
        unlocks = Counter(needs[0] for key, needs in missing.items() if key not in held and len(needs) == 1)
        for task, needs in missing.items():
            attrs = metadata.get(task, {})
            due = attrs.get('due')
            row = {'book': book, 'task': task, 'due': due, 'sequence': state['sequence']}
            if task in held:
                paused.append(dict(row, action='保持暂停'))
            elif needs:
                blocked.append(dict(row, action='等待依赖', needs=needs))
            elif task in state['pending'] or attrs.get('decision'):
                action = '待验收' if task in state['pending'] else '待决定'
                waiting.append(dict(row, action=action))
            else:
                action = '继续' if task in state['working'] else '可领取'
                priority = attrs.get('priority', 2)
                reason = f'优先级 {priority}'
                if due and due <= day.isoformat():
                    reason = '已逾期' if due < day.isoformat() else '今天到期'
                elif unlocks[task]:
                    reason = f'解锁 {unlocks[task]} 项'
                ready.append(dict(row, action=action, priority=priority, reason=reason, unlocks=unlocks[task]))

    def rank(r):
        due = r['due'] or '9999-12-31'
        return (due > day.isoformat(), r.get('priority', 2), due, -r.get('unlocks', 0),
                r['action'] != '继续', r['book'], r['task'])

    ready.sort(key=rank)
    return {'day': day.isoformat(), 'focus': ready[:3], 'other_ready': max(0, len(ready) - 3),
                'waiting': sorted(waiting, key=rank), 'paused': paused, 'blocked': blocked}


def week(books: list[Book], day: date) -> dict:
    start = day - timedelta(days=6)
    completed = reviewed = first = decisions = rejects = 0
    totals = {key: {'sum': 0, 'measured': 0} for key in ('minutes', 'wrong', 'missed', 'tokens')}
    causes, reuse = Counter(), Counter()
    routing, examples = {}, {}
    for book, state, rows, _ in books:
        def remember(metric, event, book=book):
            if metric not in examples or event['utc'] > examples[metric]['utc']:
                examples[metric] = {'book': book, 'task': event['task'], 'seq': event.get('seq'), 'utc': event['utc']}
        grouped = defaultdict(list)
        reopened = {}
        for row in rows:
            when = date.fromisoformat(row['utc'][:10])
            if when <= day:
                grouped[row['task']].append(row)
                if row['action'] == 'reopen':
                    for affected in row.get('invalidated', [row['task']]):
                        reopened[affected] = row
                if when >= start and row['action'] == 'reject':
                    rejects += 1
                    remember('rejects', row)
        done = set(state['done'])
        for task in sorted(state['review']):
            results = [e for e in grouped[task] if e['action'] in ('accept', 'reject')]
            if results and results[-1]['utc'][:10] >= start.isoformat():
                decisions += 1
                if task not in done:
                    last = results[-1]
                    if last['action'] == 'accept':
                        last = reopened.get(task, last)
                    remember('first_pass', last)
        for task in done - set(state['review']):
            if grouped[task] and grouped[task][-1]['action'] == 'submit' and grouped[task][-1]['utc'][:10] >= start.isoformat():
                completed += 1
        for task in sorted(done & set(state['review'])):
            events = grouped[task]
            accepted = [i for i, e in enumerate(events) if e['action'] == 'accept']
            if not accepted or events[accepted[-1]]['utc'][:10] < start.isoformat():
                continue
            reviewed += 1
            first += int(len(accepted) == 1 and not any(e['action'] == 'reject' for e in events))
            previous = accepted[-2] + 1 if len(accepted) > 1 else 0
            costs = [e['tokens'] for e in events[previous:] if e['action'] == 'submit']
            facts = events[accepted[-1]].get('metrics', {}).copy()
            if costs and None not in costs:
                facts['tokens'] = sum(costs)
            for issue in ('wrong', 'missed'):
                if facts.get(issue):
                    remember(issue, events[accepted[-1]])
            if facts.get('reuse') == 'misleading':
                remember('misleading', events[accepted[-1]])
            if 'cause' in facts:
                remember(facts['cause'], events[accepted[-1]])
            if len(accepted) > 1 or any(e['action'] == 'reject' for e in events):
                remember('first_pass', events[accepted[-1]])
            if 'client' in facts and len(accepted) == 1:
                counters = {'accepted': 0, 'first': 0, 'tokens': 0, 'measured': 0}
                stats = routing.setdefault(facts['kind'], {}).setdefault(facts['client'], counters)
                stats['accepted'] += 1
                stats['first'] += int(len(accepted) == 1 and not any(e['action'] == 'reject' for e in events))
                if 'tokens' in facts:
                    stats['measured'] += 1
                    stats['tokens'] += facts['tokens']
            for key, counter in totals.items():
                if key in facts:
                    counter['sum'] += facts[key]
                    counter['measured'] += 1
            if 'cause' in facts:
                causes[facts['cause']] += 1
            if 'reuse' in facts:
                reuse[facts['reuse']] += 1
    average = totals['tokens']['sum'] / reviewed if reviewed and totals['tokens']['measured'] == reviewed else None
    return dict(start_utc=str(start), end_utc=str(day), reviewed=reviewed, first_pass=[first, decisions],
                completed=completed, rejects=rejects, routing=routing, examples=examples, tokens_per_accepted=average, **totals, reuse=dict(reuse),
                repeat_causes={k: n for k, n in causes.items() if n >= 2})


def focus(daily: dict) -> dict:
    rows = daily['waiting'] + daily['focus']
    return {'day': daily['day'], 'attention': rows[:3], 'remaining': max(0, len(rows)-3) + daily['other_ready']}


def retro(summary: dict) -> dict:
    """One testable change. Never count a missing observation as a successful review."""
    def result(metric, count, samples, action, verify):
        window = {'start_utc': summary['start_utc'], 'end_utc': summary['end_utc']}
        sample = {'metric': metric, 'count': count, 'samples': samples, 'example': summary['examples'].get(metric)}
        return {**window, **sample, 'experiment': action, 'verify': verify}

    n = summary['reviewed']
    reuse = summary['reuse']
    if reuse.get('misleading'):
        return result('misleading', reuse['misleading'], sum(reuse.values()) - reuse.get('unknown', 0),
                      '回查误导性经验的来源和反例，暂停套用。', '下次同类验收记录复用效果，检查误导是否重现。')
    for key in ('wrong', 'missed'):
        value = summary[key]
        if value['sum']:
            return result(key, value['sum'], value['measured'],
                          '将一次错误操作写成执行前检查。' if key == 'wrong' else '把遗漏项加入验收清单。',
                          '下一项同类验收记录实际次数，检查能否降到零。')
    if summary['repeat_causes']:
        cause, times = min(summary['repeat_causes'].items(), key=lambda pair: (-pair[1], pair[0]))
        action = {'target': '先核对目标对象和环境。', 'requirement': '先用一个例子确认验收条件。',
                  'evidence': '提交前附可复现的证据。', 'execution': '执行前做最小验证。',
                  'handoff': '交接时写清已验结果和下一步。', 'other': '回查两次返工的共同条件。'}
        return result(cause, times, n, action[cause], '接下来两次同类验收检查同因返工是否再现。')
    if summary['rejects']:
        return result('rejects', summary['rejects'], None, '将最近的退回原因转成提交前检查。', '下次同类任务核对首验结果。')
    passed, decisions = summary['first_pass']
    if not decisions:
        return result('reviewed', 0, None, '暂无独立验收样本，普通任务保持原流程。', '遇到需要独立验收的任务再记录结果和人工分钟。')
    if passed < decisions:
        return result('first_pass', passed, decisions, '回查重开记录或更早的退回原因。', '下一次区分需求变化与原交付遗漏。')
    for key, label in [('minutes', '人工分钟'), ('tokens', '实际 Token')]:
        if summary[key]['measured'] < n:
            return result(key, summary[key]['measured'], n, f'下一项验收补记{label}。', '下次周复盘检查记录覆盖率。')
    return result('first_pass', passed, decisions, '保留当前流程。', '下周对照同类任务的首验通过数和样本量。')


def render(data: dict) -> str:
    lines = ['演示数据，不代表实际交付'] if data.get('demo') else []
    if data.get('books') == 0:
        return '未指定任务簿。请指定 --db 或登记 local/brief.json；没有扫描其他目录。'
    if 'attention' in data:
        lines.extend(f"{r['action']} · {r['book']} / {r['task']}" for r in data['attention'])
        if data['remaining']:
            lines.append(f"另有 {data['remaining']} 项，运行 today 查看。")
        elif not data['attention']:
            lines.append('当前没有就绪、待决定或待验收事项。')
    elif 'experiment' in data:
        if data.get('feedback', {}).get('next'):
            lines.append(data['feedback']['next'])
        feedback_data = data.get('feedback', {})
        learning = feedback_data.get('learning')
        if learning:
            latest = feedback_data['traceHistory'][-1]
            if any(latest[key] for key in ('conflicts', 'malformed', 'unavailable')):
                lines.append('追踪记录不完整，以下仅为已关联的观察值。')
            lines.append(f"最近追踪窗口 · 召回 {learning['displayed']} 次 · 采用 {learning['adopted']} 条"
                         f" · 验证 {learning['verified']} 条 · 验证命中反馈 {learning['settled']} 条"
                         f" · 误导反馈 {learning['misleading']} 条")
            if learning['misleading']:
                lines.append('同一次采用可能先命中、后出现反例。复查对应修订后再复用。')
        elif feedback_data.get('traceHistory'):
            lines.append('近期没有可关联执行轮次的经验统计，收益缺测。')
        study = feedback_data.get('comparison')
        if study and study['example']:
            lines.append(f"对照建议 · 试用 {study['trial']} 项 · 暂停 {study['pause']} 项 · 回查 {study['example'][:12]}")
        if learning or study:
            lines.append('独立收益缺测，追踪和对照建议仅供复查。')
        knowledge = feedback_data.get('knowledge')
        if knowledge:
            sync = '远端未知' if knowledge['different'] is None else f"远端差异 {knowledge['different']} 篇"
            lines.append(f"正式库 · 到期 {knowledge['due']} 篇 · 待验证 {knowledge['trials']} 篇 · {sync}")
        if data.get('example'):
            ref = data['example']
            lines.append(f"回查 {ref['book']} / {ref['task']} · 事件 {ref['seq']}")
        metric, count, samples = data['metric'], data['count'], data['samples']
        label = {'reviewed':'独立验收', 'first_pass':'首验通过', 'misleading':'误导性复用',
                 'tokens':'Token 有记录', 'minutes':'人工耗时有记录', 'target':'目标有误',
                 'requirement':'需求理解有误', 'evidence':'证据不足', 'execution':'执行偏差',
                 'handoff':'交接遗漏', 'other':'其他原因'}
        if metric in ('wrong', 'missed'):
            issue = '错误操作' if metric == 'wrong' else '遗漏'
            baseline = f'{samples} 项有记录的验收中，{issue} {count} 次'
        elif metric == 'rejects':
            baseline = f'退回 {count} 次'
        else:
            baseline = f"{label[metric]} {count}" + (f"/{samples} 项" if samples else ' 项')
        lines.extend([f"{data['start_utc']} 至 {data['end_utc']} UTC · {baseline}",
                      data['experiment'], data['verify']])
    elif 'focus' in data:
        lines.append(f"{data['day']} · 建议顺序，不自动领取或解暂停")
        for name, title in [('focus', '先做'), ('waiting', '等人'), ('blocked', '受阻'), ('paused', '暂停')]:
            for row in data[name]:
                detail = row.get('reason') or '、'.join(row.get('needs', []))
                if row['due']:
                    detail += ' 截止 ' + row['due']
                lines.append(f"{title} · {row['book']} / {row['task']} · {row['action']} {detail}".rstrip())
        if not data['focus']:
            lines.append('当前没有可自主推进的任务。')
        if data['other_ready']:
            lines.append(f"另有 {data['other_ready']} 项就绪。")
    else:
        n = data['reviewed']
        passed, decisions = data['first_pass']
        rate = f"{passed}/{decisions}" if decisions else "暂无样本"
        lines.append(f"{data['start_utc']} 至 {data['end_utc']} UTC · 普通完成 {data['completed']} 项，独立验收通过 {n} 项，首验通过 {rate}，期间退回 {data['rejects']} 次")
        for key, label in [('minutes', '人工分钟'), ('wrong', '错误操作'), ('missed', '遗漏'), ('tokens', 'Token')]:
            value = data[key]
            lines.append(f"{label}：已知 {value['sum']}（记录 {value['measured']}/{n}）" if value['measured'] else f'{label}：缺测')
        avg = data['tokens_per_accepted']
        lines.append('每项验收 Token：' + ('缺测' if avg is None else f'{avg:.1f}'))
        lines.append(f"复用自评：{data['reuse'] or '缺测'}；重复原因：{data['repeat_causes'] or '暂无记录'}")
    return '\n'.join(lines)


def demo(day: date) -> list[Book]:
    state = flow.initial({'tasks': {'收集议题': [], '修订讲义': [], '试讲': ['修订讲义'],
                                    '选场地': [], '发邀请': ['试讲']},
                          'paused': ['发邀请'], 'review': ['收集议题', '试讲']})
    events = []
    for action, actor in [('start', '作者'), ('submit', '作者'), ('reject', '读者'),
                          ('submit', '作者'), ('accept', '读者')]:
        event = flow.change(state, action, '收集议题', actor, '演示', state['sequence'], None,
                            120 if action == 'submit' else None)
        events.append(dict(event, utc=str(day) + ' 09:00:00'))
    return [('读书会', state, events, {'选场地': {'decision': True}, '修订讲义': {'due': str(day)}})]


def views(index: Path, now: datetime) -> dict:
    reports = []
    books = sources(index, [], reports)
    flow.require(bool(books))
    daily = today(books, now.astimezone().date())
    weekly = week(books, now.date())
    for view in (daily, weekly):
        view.update(books=len(books), demo=False)
    review = retro(weekly)
    if reports:
        review['feedback'] = feedback.summarize(index.parent, reports, now)
    return {'today': daily, 'week': weekly, 'focus': focus(daily), 'retro': review}


def health(index: Path) -> dict:
    output = index.with_name('brief-latest.json')
    flow.check_path(output)
    now = datetime.now(UTC)
    current = views(index, now)
    data = json.loads(output.read_text(encoding='utf-8'), object_pairs_hook=flow.unique)
    flow.require(isinstance(data, dict) and data.get('status') == 'ready')
    age = (now - datetime.fromisoformat(data['generated'])).total_seconds()
    if not 0 <= age <= 7200:
        status = 'stale'
    elif any(data.get(key) != value for key, value in current.items()):
        status = 'changed'
    else:
        status = 'ready'
    return {'status': status, 'age_seconds': int(age), 'books': current['today']['books']}


def publish(output: Path, result: dict) -> None:
    flow.check_path(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder) / 'snapshot'
        tmp.touch(mode=0o600)
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        tmp.replace(output)


def scan(index: Path, data: dict, now: datetime, *, manual=False) -> None:
    import worker

    if now.weekday() >= 5 or not 10 <= now.hour < 19 or (not manual and now.hour % 2):
        return
    weekly = now.weekday() == 4 and now.hour == 18
    output = index.with_name('scan-week.json' if weekly else 'scan-latest.json')
    flow.check_path(output)
    today, week = data['today'], data['week']
    # Build a closed set of numeric fields. Never send the snapshot itself.
    counts = {k: len(today[k]) for k in ('waiting', 'blocked', 'paused')}
    counts['ready'] = len(today['focus']) + today['other_ready']
    counts.update({k: week[k] for k in ('completed', 'reviewed', 'rejects')})
    counts['first_pass'], counts['decisions'] = week['first_pass']
    if weekly:
        for key in ('minutes', 'missed', 'wrong', 'tokens'):
            for field in ('sum', 'measured'):
                counts[key + '_' + field] = week[key][field]
    flow.require(all(type(v) is int and v >= 0 for v in counts.values()))
    previous = json.loads(output.read_text()) if output.exists() else {}
    flow.require(isinstance(previous, dict))
    slot = now.strftime('%Y-%m-%dT%H')
    if previous.get('slot') == slot:
        return
    if not weekly and previous.get('counts') == counts:
        return
    result = {'slot': slot, 'model': worker.SCAN_MODEL, 'counts': counts, 'status': 'unavailable'}
    if not any(counts.values()):
        publish(output, dict(result, status='empty'))
        return
    # Reserve the slot before calling out. An interrupted scan must not be replayed.
    publish(output, result)
    try:
        purpose = '周复盘，关注返工和缺测。' if weekly else '核对进度，建议下一步。'
        definition = 'reviewed 是七日有效验收通过数，rejects 是退回次数。decisions 为零时不计算首验率，否则用 first_pass 除以 decisions。'
        scope = '只覆盖已登记任务簿，不能推断其他项目。completed 是七日免审完成数，不要求补验收。'
        prompt = purpose + scope + definition + '没有待处理项时可建议无需行动。'
        answer, cost = worker.claude(prompt, json.dumps(counts), scan=True)
        if isinstance(answer, str) and 0 < len(answer.strip()) <= 2000:
            publish(output, dict(result, status='ready', suggestion=answer, tokens=cost))
    except (OSError, ValueError, subprocess.SubprocessError):
        return


def refresh(index: Path, *, analyze=False, sessions=False) -> None:
    """Build both views from one read. Model analysis requires explicit opt-in."""
    flow.require(index.name == 'brief.json')
    output = index.with_name('brief-latest.json')
    now = datetime.now(UTC)
    result = {'status': 'unavailable', 'generated': now.isoformat()}
    try:
        if sessions:
            target = index.with_name('sessions-latest.json')
            flow.check_path(target)
            if target.exists():
                previous = json.loads(target.read_text(encoding='utf-8'), object_pairs_hook=flow.unique)
                flow.require(isinstance(previous, dict) and previous.get('generatedBy') == 'craft-usage')
            summary = feedback.collect_sessions(index, now)
            publish(target, summary)
            now = datetime.now(UTC)
        result.update(status='ready', **views(index, now))
    finally:
        publish(output, result)
    if analyze:
        scan(index, result, now.astimezone())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('today', 'week', 'focus', 'retro', 'refresh', 'health'))
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--index', type=Path)
    target.add_argument('--db', action='append', type=Path)
    target.add_argument('--demo', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--scan', action='store_true')
    parser.add_argument('--sessions', action='store_true')
    args = parser.parse_args()
    if args.sessions and args.mode != 'refresh':
        parser.error('--sessions 仅用于 refresh')
    if args.scan and args.mode != 'refresh':
        parser.error('--scan 仅用于 refresh')
    daily = args.mode in ('today', 'focus')
    day = date.today() if daily else datetime.now(UTC).date()
    index = args.index or Path(__file__).resolve().parent / 'local' / 'brief.json'
    if args.mode == 'health':
        if args.demo or args.db:
            parser.error('health 只接受任务簿清单')
        status = health(index)
        print(json.dumps(status))
        sys.exit(0 if status['status'] == 'ready' else 1)
    if args.mode == 'refresh':
        if args.demo or args.db or args.json:
            parser.error('refresh 只接受任务簿清单')
        return refresh(index, analyze=args.scan, sessions=args.sessions)
    if args.index and not index.is_file():
        raise ValueError('找不到指定清单')
    reports = []
    books = demo(day) if args.demo else sources(index, args.db or [], reports)
    result = (today if daily else week)(books, day)
    if args.mode == 'focus':
        result = focus(result)
    elif args.mode == 'retro':
        result = retro(result)
        if reports:
            result['feedback'] = feedback.summarize(index.parent, reports, datetime.now(UTC))
    result.update(books=len(books), demo=args.demo)
    print(json.dumps(result, ensure_ascii=False) if args.json else render(result))


if __name__ == '__main__':
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        sys.exit(f'无法生成完整简报，请核对选定清单和任务簿。{type(error).__name__}')
