# Read only selected summaries. Never send raw data to a model.

import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from flow import check_path, require, unique

SIGNALS = ('sessions', 'answers', 'correction', 'status', 'scopeChange', 'boundary', 'explanation', 'complexity', 'progress', 'repeatedQuestions', 'users', 'errors')
STATES = ('unobserved', 'pending', 'failed', 'reported', 'mixed-targets', 'paused', 'stale')


def validate_names(names):
    require(isinstance(names, list) and 0 < len(names) <= 128)
    for name in names:
        require(isinstance(name, str) and re.fullmatch(r'[\w-]{1,96}\.json', name))
        require(name not in ('brief.json', 'brief-latest.json'))
    require(len(names) == len(set(names)))


def diagnostics(data):
    counts = {key: data[key] for key in ('malformed', 'missingTime', 'excludedAgents') if key in data}
    require(all(type(value) is int and value >= 0 for value in counts.values()))
    return counts


def learning_counts(data, bound):
    keys = ('displayed', 'adopted', 'verified', 'feedback', 'settled', 'misleading')
    require(isinstance(data, dict))
    counts = {key: data.get(key) for key in keys}
    require(all(type(v) is int and 0 <= v <= bound for v in counts.values()))
    require(counts['verified'] <= counts['adopted'] and counts['feedback'] <= counts['adopted'])
    require(counts['settled'] <= min(counts['verified'], counts['feedback']))
    require(counts['misleading'] <= counts['feedback'])
    require(counts['displayed'] or not counts['adopted'])
    return counts


def knowledge_counts(data):
    keys = ('active', 'due', 'trials')
    require(all(type(data.get(k)) is int and data[k] >= 0 for k in keys))
    sync, different, recalled = (data[k] for k in ('sync', 'different', 'recalled'))
    if sync == 'unknown':
        require(different is None and recalled is None)
    else:
        require(type(different) is int and different >= 0)
        require(type(recalled) is int and 0 <= recalled <= data['active'])
        require(sync == ('different' if different else 'matched'))
        require(different or recalled == data['active'])
        require(re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})', str(data.get('remoteHead'))))
    return {k: data[k] for k in (*keys, 'sync', 'different', 'recalled')}


def comparison_counts(plan, study):
    # The Eval output is advisory. Bind every case to the original timed export.
    require(plan and plan.get('advisory') is True and isinstance(plan.get('events'), dict))
    require(plan['events'].get('truncatedLog') is False)
    arms = ['native', 'fixed', 'reuse', 'simplify', 'guard']
    require(study.get('strategies') == arms and study.get('scenarios') == ['negative', 'positive', 'holdout'])
    require(study.get('automatic') is False and study.get('independentlyVerified') is False)
    require(isinstance(plan['cases'], list) and isinstance(study['cases'], list))
    require(len(plan['cases']) == len(study['cases']))
    seen, trial, pause = set(), [], []
    for original, row in zip(plan['cases'], study['cases']):
        require(isinstance(original, dict) and isinstance(row, dict))
        source = row.get('source')
        require(isinstance(source, str) and re.fullmatch('[a-f0-9]{64}', source) and source not in seen)
        require(original.get('source') == source and original.get('kind') == row.get('kind'))
        require(row.get('kind') in ('success', 'regression', 'counterexample'))
        seen.add(source)
        observed = row.get('observed')
        require(isinstance(observed, list) and len(observed) == 3)
        require(all(type(n) is int and 0 <= n <= len(arms) for n in observed))
        require(isinstance(row.get('trial'), list) and isinstance(row.get('pause'), list))
        choices = row['trial'] + row['pause']
        require(all(a in arms[2:] for a in choices) and len(set(choices)) == len(choices))
        if row['trial']:
            require(min(observed) >= 2 + len(row['trial']))
            trial.append(source)
        if row['pause']:
            require(any(observed))
            pause.append(source)
    return {'sources': len(seen), 'trial': len(trial), 'pause': len(pause),
            'example': next(iter(pause or trial), None), 'independentlyVerified': False}


def summarize(folder, names, now):
    end_ms = int(now.timestamp()*1000)
    cutoff = end_ms - 7*86400000
    brain = plan = study = comparison = None
    signals, practice, states = Counter(), Counter(), Counter()
    tasks, writers = defaultdict(list), defaultdict(set)
    window = None
    quality = {}
    traces = []
    practice_pairs = {}
    unchecked = 0
    expired = False
    for name in names:
        path = folder / name
        check_path(path)
        require(path.is_file() and path.stat().st_size <= 1048576)
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)
        require(isinstance(data, dict))
        if data.get('format') == 'brain.review':
            require(brain is None and type(data.get('at')) is int and 0 < data['at'] <= end_ms)
            brain = data
            continue
        if 'cases' in data:
            require('runs' not in data and 'goals' not in data)
            if 'strategies' in data:
                require(study is None)
                study = data
            else:
                require(data.keys() == {'from', 'to', 'events', 'cases', 'advisory'})
                require(plan is None and type(data.get('from')) is int and type(data.get('to')) is int)
                require(0 < data['from'] < data['to'] <= end_ms)
                plan = data
            continue
        if data.get('format') == 'craft.quality':
            require('runs' not in data and 'goals' not in data)
            start, end = data.get('from'), data.get('to')
            require(type(start) is int and type(end) is int and 0 < start < end <= now.timestamp()*1000)
            require(data.get('advisory') is True and isinstance(data.get('quality'), dict))
            keys = ('total', 'bound', 'withRun', 'multiPlugin', 'chains', 'conflicts', 'malformed', 'unavailable', 'duplicates')
            counts = {k: data['quality'].get(k) for k in keys}
            require(all(type(v) is int and v >= 0 for v in counts.values()))
            require(counts['total'] >= counts['bound'] >= counts['withRun'] >= max(counts['chains'], counts['multiPlugin']))
            require(all(end <= r['from'] or start >= r['to'] for r in traces))
            if 'learning' in data['quality']:
                counts['learning'] = learning_counts(data['quality']['learning'], counts['withRun'])
            if 'browser' in data['quality']:
                browser = data['quality']['browser']
                require(isinstance(browser, dict))
                outcomes = ('toolBlocked', 'loginRequired', 'matched', 'mismatch', 'pageUnavailable', 'unconfirmed')
                selected = {k: browser.get(k) for k in (*outcomes, 'observed', 'fallback', 'reused')}
                require(all(type(v) is int and 0 <= v <= counts['bound'] for v in selected.values()))
                require(selected['observed'] == sum(selected[k] for k in outcomes))
                require(selected['observed'] >= max(selected['fallback'], selected['reused']))
                counts['browser'] = selected
            traces.append({'from': start, 'to': end, **counts})
            continue
        if 'independentPractice' in data:
            pairs = data['independentPractice']
            require(isinstance(pairs, list) and pairs)
            for row in pairs:
                require(isinstance(row, dict) and re.fullmatch('[a-f0-9]{64}', str(row.get('skill'))))
                require(row['skill'] not in practice_pairs and row.get('unaided') is True)
                require(type(row.get('before')) is bool and type(row.get('after')) is bool)
                practice_pairs[row['skill']] = int(row['after']) - int(row['before'])
            continue
        if 'hosts' in data:
            # Exactly one combined host report per review avoids overlapping windows.
            start, end = data.get('from'), data.get('to')
            require(window is None and type(start) is int and type(end) is int and start < end)
            window = [start, end]
            require(end <= now.timestamp()*1000)
            if start < now.timestamp()*1000-7*86400000:
                expired = True
                continue
            quality = diagnostics(data)
            hosts = data['hosts']
            require(data.get('advisory') is True and isinstance(hosts, dict) and hosts)
            require(set(hosts) <= {'codex', 'claude', 'antigravity'})
            for counts in hosts.values():
                require(isinstance(counts, dict))
                for key in SIGNALS:
                    value = counts.get(key, 0)
                    require(type(value) is int and 0 <= value <= 10000000)
                    signals[key] += value
        elif 'practice' in data:
            items = data['practice']
            require(isinstance(items, list) and all(item in ('confirmed','contradicted','pending') for item in items))
            require(not practice and items)
            practice.update(items)
            continue
        if 'hosts' not in data:
            require(isinstance(data.get('files'), list) and data.get('followUp') in STATES)
            require(type(data.get('accepted')) is bool and type(data.get('stale')) is bool and type(data.get('at')) is int)
            keys = [data.get(key) for key in ('repo','task','basis','session')] + data['files']
            require(all(isinstance(key, str) and re.fullmatch('[a-f0-9]{64}', key) for key in keys))
            tasks[data['task']].append(data)
    if study is not None or plan is not None:
        require(study is not None and plan is not None)
        comparison = comparison_counts(plan, study)
        if plan['from'] < cutoff:
            expired, comparison = True, None
    knowledge = knowledge_counts(brain) if brain else None
    if brain and brain['at'] < cutoff:
        expired, knowledge = True, None
    for rows in tasks.values():
        row = max(rows, key=lambda item: item['at'])
        current = [item for item in rows if 0 <= now.timestamp()*1000-item['at'] <= 7200000]
        state = row['followUp']
        if state == 'paused':
            states[state] += 1
            continue
        ambiguous = any(item['at'] == row['at'] and item != row for item in rows)
        if row not in current or row['stale'] or len({item['basis'] for item in current}) != 1 or ambiguous:
            state = 'stale'
        if state == 'reported' and not row['accepted']:
            unchecked += 1
        states[state] += 1
        if state not in ('paused', 'reported'):
            for item in current:
                for file in item['files']:
                    writers[item['repo'], file].add(item['session'])
    conflicts = sum(len(owners) > 1 for owners in writers.values())
    traces.sort(key=lambda row: row['to'])
    latest = traces[-1] if traces else {}
    if latest and latest['from'] < cutoff:
        expired, latest = True, {}
    issues = sum(latest.get(k, 0) for k in ('conflicts', 'malformed', 'unavailable'))
    learning = latest.get('learning') if latest.get('withRun') else None
    change = Counter(practice_pairs.values())
    growth = {'improved': change[1], 'unchanged': change[0], 'regressed': change[-1]}
    actions = []
    actions.append((states['failed'], '回查失败的原场景与反例。'))
    actions.append((conflicts, '核对多个会话的写入范围和负责人。'))
    actions.append((states['stale'] + states['mixed-targets'], '核对当前基线、目标和证据有效期。'))
    actions.append((unchecked, '回查缺失的独立验收。'))
    actions.append((states['pending'], '核对部署及原问题复验结果。'))
    incomplete = quality.get('malformed', 0) + quality.get('missingTime', 0)
    actions.append((incomplete, '存在解析失败或缺少时间的记录，先核对会话统计范围。'))
    actions.append((issues, '先复核追踪冲突、损坏或不可读的记录，再比较效果。'))
    if comparison:
        actions.append((comparison['pause'], '暂停套用有风险的策略，按来源复核反例。'))
    if learning:
        actions.append((learning['misleading'], '复查误导性经验对应的来源和反例。'))
    browser = latest.get('browser', {})
    actions.append((browser.get('mismatch'), '核对页面目标与实际回读结果，复验不符的原场景。'))
    actions.append((browser.get('toolBlocked'), '先检查 ego-browser 连接，不从工具故障推断登录失效。'))
    actions.append((browser.get('unconfirmed'), '操作结果尚未确认，先回读原目标，不重复提交。'))
    actions.append((change[-1], '复查独立练习退步的技能，换等难度新题复测。'))
    actions.append((signals['correction'], '抽查纠正原因，下一次独立验收复核。'))
    actions.append((practice['contradicted'], '对照原判断与反例，在下一次实践中复查。'))
    actions.append((signals['complexity'], '检查已有能力能否复用，避免重复设计。'))
    actions.append((signals['repeatedQuestions'], '核对重复提问前事实或授权是否改变。'))
    if comparison:
        actions.append((comparison['trial'], '按对照结果选择一条候选，在独立任务复验。'))
    if learning:
        actions.append((learning['adopted'] - learning['verified'], '回查已采用经验缺失的专项验证。'))
        actions.append((learning['verified'] - learning['settled'], '核对验证回执与经验反馈是否一致。'))
    if knowledge:
        actions.append((knowledge['due'], '在正式库复查一条到期判断的依据。'))
        actions.append((knowledge['trials'], '选一条待验证试验，补充反例和下次检验条件。'))
        actions.append((knowledge['sync'] != 'matched', '只读核对正式库与远端分支的差异。'))
    action = next((label for count, label in actions if count), None)
    totals = {'window': window, 'sessionQuality': quality, 'expired': expired, 'unchecked': unchecked, 'followUp': dict(states)}
    totals.update(traceHistory=traces, independentPractice=growth, learning=learning,
                  knowledge=knowledge, comparison=comparison)
    return {**totals, 'conflicts': conflicts, 'signals': dict(signals), 'practice': dict(practice), 'next': action}


def collect_sessions(index, now):
    # The executable comes from the user's installation, never from the manifest.
    check_path(index)
    selected = json.loads(index.read_text(encoding='utf-8'), object_pairs_hook=unique)
    require(isinstance(selected, dict))
    validate_names(selected.get('@reports'))
    require('sessions-latest.json' in selected['@reports'])
    source = index.with_name('sessions.json')
    check_path(source)
    require(source.is_file() and source.stat().st_size <= 262144)
    config = json.loads(source.read_text(encoding='utf-8'), object_pairs_hook=unique)
    require(isinstance(config, dict) and config.keys() == {'hours', 'files'})
    hours, files = config['hours'], config['files']
    require(type(hours) is int and 1 <= hours <= 167)
    require(isinstance(files, list) and 1 <= len(files) <= 512)
    for name in files:
        require(isinstance(name, str) and name.endswith('.jsonl'))
        path = Path(name)
        require(path.is_absolute() and '..' not in path.parts and path.is_file())
        check_path(path)
    require(len(set(files)) == len(files))
    program = Path.home() / '.local/bin/craft-usage'
    try:
        result = subprocess.run([str(program), 'review', str(hours), *files], capture_output=True, timeout=90, check=True)
    except (subprocess.SubprocessError, OSError):
        raise ValueError('会话统计不可用') from None
    data = json.loads(result.stdout, object_pairs_hook=unique)
    require(isinstance(data, dict) and data.get('advisory') is True and isinstance(data.get('hosts'), dict))
    end = data.get('to')
    require(type(end) is int and data.get('from') == end-hours*3600000 and abs(end-now.timestamp()*1000) <= 120000)
    counts = {}
    for host, row in data['hosts'].items():
        require(host in ('codex', 'claude', 'antigravity') and isinstance(row, dict))
        counts[host] = {key: row[key] for key in SIGNALS if key in row}
        require(all(type(value) is int and 0 <= value <= 10000000 for value in counts[host].values()))
    require(counts)
    return {**diagnostics(data), 'hosts': counts, 'from': data['from'], 'to': end, 'advisory': True, 'generatedBy': 'craft-usage'}
