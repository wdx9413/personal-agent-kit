"""离线练习。每条记录代表一本借出的同名书，归还事件依次改变在架状态。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import flow

ROOT = Path(__file__).resolve().parent
TASK = "登记归还"


def first_match(copies, target):
    """故意保留的错误做法，用搜索结果第一项代替确认的副本。"""
    return next(iter(copies), None)


def unique_match(copies, target):
    return target if target and copies.count(target) == 1 else None


def check(cases, choose):
    failures = []
    for case in cases:
        events = []
        for target in case["confirm"]:
            selected = choose(tuple(case["copies"]), target)
            if selected is not None and selected not in events:
                events.append(selected)
        if events != case["events"]:
            failures.append(f"{case['name']} 预期 {case['events']}，实际 {events}")
    return failures


def practice(candidate=unique_match):
    plan = json.loads((ROOT / "examples/bookshelf.json").read_text(encoding="utf-8"))
    cases = json.loads((ROOT / "evaluations/returns.json").read_text(encoding="utf-8"))
    with TemporaryDirectory() as folder:
        db = Path(folder).resolve() / "practice.sqlite"
        flow.run(db, "init", plan=plan)
        flow.run(db, "start", TASK, "maker")
        for label, choose in (("按列表顺序", first_match), ("按副本编号", candidate)):
            flow.run(db, "submit", TASK, "maker", label, tokens=0)
            seq = flow.run(db, "handoff")["sequence"]
            errors = check(cases, choose)
            if choose is first_match and not errors:
                raise ValueError("样例未能发现还错书的问题")
            flow.run(
                db,
                "reject" if errors else "accept",
                TASK,
                "reader",
                "、".join(errors) or f"{len(cases)} 项通过",
                at=seq,
            )
            print(label, f"{len(cases) - len(errors)}/{len(cases)}", *errors, sep="\n")
        return flow.run(db, "report")


if __name__ == "__main__":
    result = practice()
    print("退回过的任务数", result["returned"], "完成", result["complete"])
    raise SystemExit(0 if result["complete"] else 1)
