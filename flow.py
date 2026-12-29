"""Offline task log. Actors are self-declared, not authenticated identities."""

import argparse
import hashlib
import json
import re
import sqlite3
import stat
import subprocess
import sys
from collections import Counter
from contextlib import closing, contextmanager
from graphlib import TopologicalSorter
from pathlib import Path

from plan import next_tasks

READS = ("status", "report", "history", "handoff")
DECISIONS = ("accept", "reject", "reopen")
CHANGES = ("start", "submit", "pause", "resume", *DECISIONS)
INCOMPLETE = re.compile(
    r"未(?:能|经)?验证|待验证|无法验证|受阻"
    r"|(?<![无非不])(?<!没有)(?<!解除)阻塞(?!已解除|已解决)"
    r"|(?:(?:验收|验证|复验|测试)(?:未通过|不通过|失败)|未通过(?:验收|验证|复验|测试))(?=$|[\s，。；：！,.;:!])"
    r"|\b(?:unverified|not\s+verified|(?<!not )blocked|(?:tests?|verification)\s+failed)\b",
    re.IGNORECASE,
)


class NeedsPause(ValueError):
    pass


def require(condition):
    if not condition:
        raise ValueError("请核对计划、当前步骤、操作人和记录序号")


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def revision(repo):
    def git(*cmd):
        return subprocess.check_output(
            ["git", "-C", repo, *cmd], text=True, timeout=15, stderr=subprocess.PIPE
        ).strip()

    sha = git("rev-parse", "--verify", "HEAD")
    require(not git("status", "--porcelain", "--untracked-files=all"))
    return sha


def initial(plan):
    require(
        isinstance(plan, dict)
        and plan.get("tasks")
        and not plan.keys() - {"tasks", "paused", "review"}
    )
    graph = plan["tasks"]
    paused = plan.get("paused", [])
    review = plan.get("review", [])
    next_tasks(graph, [], paused)
    next_tasks(graph, [], review)
    return {
        "tasks": graph,
        "paused": paused,
        "review": review,
        "done": [],
        "working": {},
        "bindings": {},
        "pending": {},
        "sequence": 0,
    }


def status(state):
    ready = next_tasks(state["tasks"], state["done"], state["paused"])
    return dict(state, ready=[key for key in ready if key not in state["working"]])


def _reopen(s, key, events):
    affected = {key}
    for task in TopologicalSorter(s["tasks"]).static_order():
        if affected.intersection(s["tasks"][task]):
            affected.add(task)
    invalidated = [t for t in (*s["done"], *s["pending"]) if t in affected]
    # Restoring submitters keeps the original implementers out of independent review.
    owners = {e["task"]: e["by"] for e in events if e["action"] == "submit"}
    require(owners.keys() >= set(invalidated))
    s["done"] = [t for t in s["done"] if t not in affected]
    for task in invalidated:
        s["pending"].pop(task, None)
        s["working"][task] = owners[task]
    return invalidated


COUNTS = ("minutes", "wrong", "missed")
CATEGORIES = {
    "client": ("codex", "claude", "agy"),
    "kind": ("code", "review", "research", "writing"),
    "reuse": ("helpful", "neutral", "misleading", "unknown"),
    "cause": ("target", "requirement", "evidence", "execution", "handoff", "other"),
}


def check_metrics(metrics: dict) -> None:
    require(isinstance(metrics, dict) and metrics)
    require(("client" in metrics) == ("kind" in metrics))
    for key, value in metrics.items():
        if key in COUNTS:
            require(type(value) is int and value >= 0)
        else:
            require(key in CATEGORIES and value in CATEGORIES[key])


def change(s, action, key, by, note, at, repo, tokens, *, events=(), metrics=None):
    require(action in CHANGES and key in s["tasks"])
    require((key in s["done"]) == (action == "reopen"))
    require(isinstance(by, str) and by and by == by.strip() and by.isprintable())
    require(action == "start" or (isinstance(note, str) and note.strip()))
    require(at is not None or action not in DECISIONS)
    require(at is None or (type(at) is int and at == s["sequence"]))
    completing = action == "accept" or (action == "submit" and key not in s["review"])
    if completing and INCOMPLETE.search(note):
        raise NeedsPause("结果未通过、未验证或受阻。验收退回用 reject，暂时受阻用 pause")
    if repo is not None:
        require(action in ("submit", "accept") and str(repo).strip())
        mark = hashlib.sha256(str(Path(repo).resolve(strict=True)).encode()).hexdigest()
        require(s["bindings"].setdefault(key, mark) == mark)
    elif action in ("submit", "accept"):
        require(key not in s["bindings"])
    require(
        tokens is None or (action == "submit" and type(tokens) is int and tokens >= 0)
    )
    pending = s["pending"]
    working = s["working"]
    paused = s["paused"]
    sha = None
    extra = {}
    if metrics is not None:
        require(action == "accept")
        check_metrics(metrics)
        extra["metrics"] = metrics
    if action == "reopen":
        extra["invalidated"] = _reopen(s, key, events)
    elif action == "resume":
        require(key in paused)
        paused.remove(key)
    else:
        require(key not in paused)
        if action == "pause":
            paused.append(key)
        elif action == "start":
            require(key in status(s)["ready"])
            working[key] = by
        elif action == "submit":
            require(working.get(key) == by and key not in pending)
            require(set(s["tasks"][key]).issubset(s["done"]))
            sha = revision(repo) if repo else None
            if key in s["review"]:
                pending[key] = {"evidence": note, "commit": sha}
            else:
                del working[key]
                s["done"].append(key)
        else:
            require(key in pending and by.casefold() != working[key].casefold())
            sha = pending.pop(key)["commit"]
            if action == "accept":
                require((revision(repo) if repo else None) == sha)
                del working[key]
                s["done"].append(key)
    s["sequence"] += 1
    return {
        "seq": s["sequence"],
        "task": key,
        "action": action,
        "by": by,
        "note": note,
        "commit": sha,
        "tokens": tokens,
        **extra,
    }


def summarize(state, events):
    rejects = Counter(e["task"] for e in events if e["action"] == "reject")
    accepted = set(state["done"]) & set(state["review"])
    approvals = Counter(e["task"] for e in events if e["action"] == "accept")
    reviewed = approvals.keys() | rejects.keys()
    first = sum(approvals[t] == 1 and not rejects[t] for t in accepted)
    costs = [e["tokens"] for e in events if e["action"] == "submit"]
    summary = {
        "complete": len(state["done"]) == len(state["tasks"]),
        "returned": len(rejects),
        "rejects": rejects.total(),
        "known_tokens": sum(c for c in costs if c is not None),
        "missing_tokens": costs.count(None),
    }
    summary["first_pass"] = [first, len(reviewed)]
    return summary


def handoff(state, events):
    latest = {e["task"]: e for e in events}
    submitted = {e["task"]: e["seq"] for e in events if e["action"] == "submit"}
    done = set(state["done"])
    remaining = [t for t in state["tasks"] if t not in done]

    def next_action(task):
        if task in state["paused"]:
            return "resume"
        if not done.issuperset(state["tasks"][task]):
            return "wait"
        if task in state["pending"]:
            return "review"
        return "submit" if task in state["working"] else "start"

    return {
        "sequence": state["sequence"],
        "ready": status(state)["ready"],
        "paused": state["paused"],
        "pending": state["pending"],
        "open": [
            {"task": task, "by": actor, "last": latest[task]}
            for task, actor in state["working"].items()
        ],
        "remaining": remaining,
        "completed": {
            t: dict(latest[t], submit_seq=submitted[t]) for t in state["done"]
        },
        "last_reject": {e["task"]: e for e in events if e["action"] == "reject"},
        "last_reopen": {e["task"]: e for e in events if e["action"] == "reopen"},
        "next": {t: next_action(t) for t in remaining},
    }


def compare(left, right):
    require(not left.samefile(right))
    a, b = (run(db, "status") for db in (left, right))
    require(a["tasks"] == b["tasks"] and set(a["review"]) == set(b["review"]))
    first, second = (run(db, "report") for db in (left, right))
    require(first["complete"] and second["complete"])
    return {
        "before": first,
        "after": second,
        "token_delta": None
        if first["missing_tokens"] or second["missing_tokens"]
        else second["known_tokens"] - first["known_tokens"],
        "return_delta": second["returned"] - first["returned"],
    }


def _current(con):
    row = con.execute("SELECT state FROM current").fetchone()
    require(row is not None)
    return json.loads(row[0])


def _events(con):
    rows = con.execute("SELECT event,recorded FROM log ORDER BY rowid")
    return [dict(json.loads(event), utc=recorded) for event, recorded in rows]


def check_path(db: Path) -> None:
    for path in (*reversed(db.absolute().parents), db):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(info.st_mode))
        attributes = getattr(info, "st_file_attributes", 0)
        require(not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    require(not db.is_file() or db.stat().st_nlink == 1)


@contextmanager
def _reader(db):
    check_path(db)
    require(db.is_file())
    with closing(sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True)) as con:
        con.execute("BEGIN")
        yield con


def snapshot(db: Path) -> tuple[dict, list[dict]]:
    """Read raw state and UTC history from one read-only SQLite transaction."""
    with _reader(db) as con:
        return _current(con), _events(con)


def run(
    db,
    action,
    task=None,
    by=None,
    note=None,
    *,
    plan=None,
    at=None,
    repo=None,
    tokens=None,
    metrics=None,
):
    if action == "status":
        with _reader(db) as con:
            return status(_current(con))
    if action in READS:
        state, rows = snapshot(db)
        if action == "handoff":
            return handoff(state, rows)
        return rows if action == "history" else summarize(state, rows)

    check_path(db)
    if action == "init":
        state = initial(plan)
        db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    else:
        require(db.is_file())
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if action == "init":
            require(not con.execute("SELECT 1 FROM sqlite_master").fetchone())
            con.execute("CREATE TABLE current (state TEXT)")
            con.execute(
                "CREATE TABLE log (event TEXT, recorded TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            con.execute("INSERT INTO current VALUES (?)", (json.dumps(state),))
        else:
            state = _current(con)
            events = _events(con) if action == "reopen" else ()
            event = change(state, action, task, by, note, at, repo, tokens,
                           events=events, metrics=metrics)
            con.execute("INSERT INTO log(event) VALUES (?)", (json.dumps(event),))
            con.execute("UPDATE current SET state=?", (json.dumps(state),))
        return status(state)


def attach(db, queue, job, task, by, at, engine="codex"):
    from worker import export

    text = export(queue, job)
    state = run(db, "status")
    require(task in state["review"] and at == state["sequence"])
    return run(db, "submit", task, by, f"Draft {engine} #{job}\n{text}", at=at)


def cli():  # pragma: no cover
    parser = argparse.ArgumentParser(description="本地任务和验收记录")
    parser.add_argument("--db", type=Path, default=Path("local/tasks.sqlite"))
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("init").add_argument("file", type=Path)
    sub.add_parser("compare").add_argument("other", type=Path)
    link = sub.add_parser("attach")
    link.add_argument("task")
    link.add_argument("job", type=int)
    link.add_argument("--engine", choices=("codex", "claude"))
    link.add_argument("--by", required=True)
    link.add_argument("--at", type=int, required=True)
    for action in READS:
        sub.add_parser(action)
    for action in CHANGES:
        cmd = sub.add_parser(action)
        cmd.add_argument("task")
        cmd.add_argument("--by", required=True)
        cmd.add_argument("--at", type=int, required=action in DECISIONS)
        if action != "start":
            cmd.add_argument("--note", required=True)
        if action in ("submit", "accept"):
            cmd.add_argument("--repo")
        if action == "submit":
            cmd.add_argument("--tokens", type=int)
        if action == "accept":
            for name in COUNTS:
                cmd.add_argument("--" + name, type=int)
            for name, choices in CATEGORIES.items():
                cmd.add_argument("--" + name, choices=choices)
    args = vars(parser.parse_args())
    if args["action"] == "accept":
        facts = {k: args.pop(k) for k in (*COUNTS, *CATEGORIES)}
        args["metrics"] = {k: v for k, v in facts.items() if v is not None} or None
    if args["action"] == "attach":
        import worker

        args.pop("action")
        if args["engine"] is None:
            require(not (worker.HOME / "claude" / "queue.sqlite").exists())
            args["engine"] = "codex"
        home, _ = worker.queue_for(args["engine"])
        with closing(worker.connect(home)) as queue:
            print(json.dumps(attach(queue=queue, **args), ensure_ascii=False))
        return
    if "other" in args:
        print(json.dumps(compare(args["db"], args["other"]), indent=2))
        return
    if "file" in args:
        args["plan"] = json.loads(
            args.pop("file").read_text(), object_pairs_hook=unique
        )
    print(json.dumps(run(**args), ensure_ascii=False, indent=2))


if __name__ == "__main__":  # pragma: no cover
    try:
        cli()
    except NeedsPause as error:
        sys.exit(str(error))
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(f"操作未完成，检查输入和本地记录。{type(error).__name__}")
