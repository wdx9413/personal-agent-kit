"""Offline task log. Actors are self-declared, not authenticated identities."""

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from plan import next_tasks

READS = ("status", "report", "history", "handoff")
CHANGES = ("start", "submit", "pause", "resume", "accept", "reject")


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


def change(s, action, key, by, note, at, repo, tokens):
    require(action in CHANGES and key in s["tasks"] and key not in s["done"])
    require(
        isinstance(by, str)
        and by.strip()
        and (action == "start" or note and note.strip())
    )
    require(by == by.strip() and by.isprintable())
    require(at is None or at == s["sequence"])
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
    if action == "resume":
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
            sha = revision(repo) if repo else None
            if key in s["review"]:
                pending[key] = {"evidence": note, "commit": sha}
            else:
                del working[key]
                s["done"].append(key)
        else:
            require(
                at is not None
                and key in pending
                and by.casefold() != working[key].casefold()
            )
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
    }


def summarize(state, events):
    returned = {e["task"] for e in events if e["action"] == "reject"}
    accepted = set(state["done"]) & set(state["review"])
    costs = [e["tokens"] for e in events if e["action"] == "submit"]
    return {
        "complete": len(state["done"]) == len(state["tasks"]),
        "returned": len(returned),
        "first_pass": [len(accepted - returned), len(accepted)],
        "known_tokens": sum(c for c in costs if c is not None),
        "missing_tokens": costs.count(None),
    }


def handoff(state, events):
    latest = {e["task"]: e for e in events}
    return {
        "sequence": state["sequence"],
        "ready": status(state)["ready"],
        "paused": state["paused"],
        "pending": state["pending"],
        "open": [
            {"task": task, "by": actor, "last": latest[task]}
            for task, actor in state["working"].items()
        ],
        "remaining": [key for key in state["tasks"] if key not in state["done"]],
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
):
    require(not any(item.is_symlink() for item in db.absolute().parents))
    if action == "init":
        state = initial(plan)
        db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not db.is_symlink() and (action == "init" or db.is_file()))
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
            state = json.loads(con.execute("SELECT state FROM current").fetchone()[0])
            if action in ("history", "report", "handoff"):
                rows = [
                    dict(json.loads(e), utc=t)
                    for e, t in con.execute(
                        "SELECT event,recorded FROM log ORDER BY rowid"
                    )
                ]
                if action == "handoff":
                    return handoff(state, rows)
                return rows if action == "history" else summarize(state, rows)
            if action != "status":
                event = change(state, action, task, by, note, at, repo, tokens)
                con.execute("INSERT INTO log(event) VALUES (?)", (json.dumps(event),))
                con.execute("UPDATE current SET state=?", (json.dumps(state),))
        return status(state)


def attach(db, queue, job, task, by, at):
    from worker import export

    text = export(queue, job)
    state = run(db, "status")
    require(task in state["review"] and at == state["sequence"])
    return run(db, "submit", task, by, f"Draft {job}\n{text}", at=at)


def cli():  # pragma: no cover
    parser = argparse.ArgumentParser(description="本地任务和验收记录")
    parser.add_argument("--db", type=Path, default=Path("local/tasks.sqlite"))
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("init").add_argument("file", type=Path)
    sub.add_parser("compare").add_argument("other", type=Path)
    link = sub.add_parser("attach")
    link.add_argument("task")
    link.add_argument("job", type=int)
    link.add_argument("--by", required=True)
    link.add_argument("--at", type=int, required=True)
    for action in READS:
        sub.add_parser(action)
    for action in CHANGES:
        cmd = sub.add_parser(action)
        cmd.add_argument("task")
        cmd.add_argument("--by", required=True)
        cmd.add_argument("--at", type=int, required=action in ("accept", "reject"))
        if action != "start":
            cmd.add_argument("--note", required=True)
        if action in ("submit", "accept"):
            cmd.add_argument("--repo")
        if action == "submit":
            cmd.add_argument("--tokens", type=int)
    args = vars(parser.parse_args())
    if args["action"] == "attach":
        import worker

        args.pop("action")
        with closing(worker.connect(worker.HOME)) as queue:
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
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(f"操作未完成，检查输入和本地记录。{type(error).__name__}")
