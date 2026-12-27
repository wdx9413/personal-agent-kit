# 给一次改动单独开工作树

若 `craft-super-code` 或项目已有隔离工作树，先核对任务、路径、分支和起点，复用它，不再创建第二份。以下是手动操作示例。先确认当前状态、远端和约定的开发分支；远端默认分支只能说明默认检出的分支。

```sh
git status --short --branch
git remote -v
git branch -avv
```

假设已经确认起点是远端的 personal-dev，且允许获取更新。在原仓库逐条运行，任何一步失败就停，不要使用旧的 `FETCH_HEAD`。示例路径和分支名都要换成当前任务的值。

```text
git fetch origin personal-dev
git worktree add -b task/return-book ../book-return FETCH_HEAD
git -C ../book-return rev-parse HEAD
```

记下输出作为起点。在新目录复现、改动、测试。获准提交后只暂存本次文件，检查 `git diff --cached` 和 `git diff --cached --check`。提交后用 `git diff 起点 HEAD` 复核完整变化，确认 `git status --porcelain` 没有输出。

若用[任务簿](../GUIDE.md)，把数据库放在被验收仓库外。送审和通过时都传 `--repo` 指向同一个工作树。验收前读取 handoff，`--at` 填刚读到的序号。提交、任务序号或目标分支变了，重新核对差异和测试结果。

获得合入授权后，回到干净的开发分支，确认本地与远端起点一致，再用 `git merge --ff-only task/return-book`。无法快进就停下看分叉。推送、提请合入主分支和发布各自按授权执行。远端回读提交号后再报告同步成功。

放弃未合入的改动时先保留工作树供检查。已共享的提交需要撤销时，先评估数据是否也要恢复，获准后用回退提交保留历史。不要覆盖别人的工作。
