"""List ready tasks from a JSON plan without executing any actions."""

import json
import sys
from graphlib import TopologicalSorter


def next_tasks(tasks, done, paused):
    if not isinstance(tasks, dict) or not all(
        isinstance(name, str) and name.strip() for name in tasks
    ):
        raise ValueError("任务需要有名称")

    def names(values):
        if not isinstance(values, list) or not all(
            isinstance(v, str) and v in tasks for v in values
        ):
            raise ValueError("请使用计划中的任务名列表")
        if len(values) != len(set(values)):
            raise ValueError("任务名重复")
        return set(values)

    finished, held = names(done), names(paused)
    dependencies = {key: names(value) for key, value in tasks.items()}
    TopologicalSorter(dependencies).prepare()
    if finished & held or any(not dependencies[key] <= finished for key in finished):
        raise ValueError("完成状态与暂停状态或依赖冲突")
    return [
        key
        for key, needs in dependencies.items()
        if key not in finished and key not in held and needs <= finished
    ]


if __name__ == "__main__":  # pragma: no cover
    try:
        print(json.dumps(next_tasks(**json.load(sys.stdin)), ensure_ascii=False))
    except (ValueError, TypeError):
        sys.exit("计划无效，请检查任务名、依赖、循环和状态。")
