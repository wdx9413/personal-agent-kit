# Personal Agent Kit：个人 AI Native 工作流程

先按[工作流程](workflows/ai-native.md)确定目标、授权和验收。只问问题就直接答；单仓研发沿用项目流程，不强制建任务簿、启队列或拆角色。

- 今天先做什么、有哪些事在等我：在本仓运行 `python -X utf8 brief.py focus --json`，结合用户已授权的原工单给出最多三项建议和待决定项。已有明确目标时直接做该目标，不先拉取无关任务。只问安排时不执行。
- 回顾本周：`python -X utf8 brief.py retro --json`，按需用 week 展开分母。核对[指标口径](automation/review.md)，挑一个真实反例给出下次可验证的改变，缺记录不推算。简报只查明确指定或本人登记的任务簿，不扫目录、不读取模型队列正文。

## 谁接手

- 跨任务协调时，优先只记依赖、负责人、里程碑、证据位置和验收决定。`attach` 会保存草稿全文，`handoff` 和 `history` 可能包含正文，分享前先摘取必要摘要。代码、测试和评审留在目标项目；启用 `craft-super-code` 时由它组织研发交付。
- 只在实际采纳项目经验后，按验证证据给 `craft-context` 反馈。各场景的记忆、知识、经验和档案由 `craft-context` 统一筛选与复核。个人判断由本人筛选后另记，不自动复制任务、对话或项目记忆到 `personal-brain`。
- `worker.py add --send` 只入队；手动或定时 `tick` 才可能把文字发给模型并计费。已有调度时下一轮就可能发送，未经授权不入队、不启动。草稿接受不等于任务验收。

## 接续与验收

在本仓根目录用 Python 3.11+。下文用 `python -X utf8`，macOS/Linux 可换成 `python3 -X utf8`。`flow.py` 和 `practice.py` 需要导入同目录模块，不加 `-I`。

- 离线练习：`python -X utf8 practice.py`。单测：`python -X utf8 -m unittest`。练习只模拟验收，不能证明真实交付。
- 接续已有任务簿：`python -X utf8 flow.py --db local/course.sqlite handoff`。先确认路径，后续命令沿用同一 `--db`；`status`、`report`、`history` 分别查询，不串成管道。
- `start` 只领就绪任务；原执行者用 `submit --note` 记录结果。普通任务提交即完成；列入 `review` 的任务由未参与实施的验收者用 `accept` 或 `reject`，必须带最新 `--at` 和 `--note`。`--by` 是自报身份。
- 绑定代码时，送审、重交和通过都用同一真实工作树的 `--repo`，核实干净状态和提交。序号或提交变化就重验。见[可执行示例](GUIDE.md)与[工作树手册](playbooks/git.md)。

仓库公开。真实计划、数据库和导出只放本机，不能靠 `.gitignore` 代替审查。提交、合并、推送、发布和外发分别核对授权。
