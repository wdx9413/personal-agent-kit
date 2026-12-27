"""只读汇总明确选择的任务簿。任务名和本地代号会显示，不输出草稿、证据或路径。"""

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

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


def sources(index: Path, databases: list[Path]) -> list[Book]:
    selection = [(path, {}) for path in databases]
    if not selection:
        flow.check_path(index)
        if not index.exists():
            return []
        data = json.loads(index.read_text(encoding='utf-8'), object_pairs_hook=flow.unique)
        flow.require(isinstance(data, dict))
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
            row = dict(book=book, task=task, due=due, sequence=state['sequence'])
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
    return dict(day=day.isoformat(), focus=ready[:3], other_ready=max(0, len(ready) - 3),
                waiting=sorted(waiting, key=rank), paused=paused, blocked=blocked)


def week(books: list[Book], day: date) -> dict:
    start = day - timedelta(days=6)
    reviewed = first = rejects = 0
    totals = {key: {'sum': 0, 'measured': 0} for key in ('minutes', 'wrong', 'missed', 'tokens')}
    causes, reuse = Counter(), Counter()
    for _, state, rows, _ in books:
        grouped = defaultdict(list)
        for row in rows:
            when = date.fromisoformat(row['utc'][:10])
            if when <= day:
                grouped[row['task']].append(row)
                rejects += int(when >= start and row['action'] == 'reject')
        for task in set(state['done']) & set(state['review']):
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
            for key, counter in totals.items():
                if key in facts:
                    counter['sum'] += facts[key]
                    counter['measured'] += 1
            if 'cause' in facts:
                causes[facts['cause']] += 1
            if 'reuse' in facts:
                reuse[facts['reuse']] += 1
    average = totals['tokens']['sum'] / reviewed if reviewed and totals['tokens']['measured'] == reviewed else None
    return dict(start_utc=str(start), end_utc=str(day), reviewed=reviewed, first_pass=[first, reviewed],
                rejects=rejects, tokens_per_accepted=average, **totals, reuse=dict(reuse),
                repeat_causes={k: n for k, n in causes.items() if n >= 2})


def render(data: dict) -> str:
    lines = ['演示数据，不代表实际交付'] if data.get('demo') else []
    if data.get('books') == 0:
        return '未指定任务簿。请指定 --db 或登记 local/brief.json；没有扫描其他目录。'
    if 'focus' in data:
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
        lines.append(f"{data['start_utc']} 至 {data['end_utc']} UTC · 独立验收 {n} 项，首验通过 {data['first_pass'][0]}/{n}，期间退回 {data['rejects']} 次")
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('today', 'week'))
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--index', type=Path)
    target.add_argument('--db', action='append', type=Path)
    target.add_argument('--demo', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    daily = args.mode == 'today'
    day = date.today() if daily else datetime.now(timezone.utc).date()
    index = args.index or Path(__file__).resolve().parent / 'local' / 'brief.json'
    if args.index and not index.is_file():
        raise ValueError('找不到指定清单')
    books = demo(day) if args.demo else sources(index, args.db or [])
    result = (today if daily else week)(books, day)
    result.update(books=len(books), demo=args.demo)
    print(json.dumps(result, ensure_ascii=False) if args.json else render(result))


if __name__ == '__main__':
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        sys.exit(f'无法生成完整简报，请核对选定清单和任务簿。{type(error).__name__}')
