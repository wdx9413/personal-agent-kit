# Personal Agent Kit：个人 AI Native 工作流程

[怎样交接任务](workflows/ai-native.md) · [任务单](templates/task.md) · [分工和验收](ROLES.md) · [任务簿示例](GUIDE.md) · [可选草稿队列](WORKER.md)

这里解决三件事：**人决定什么，助手接手什么，怎样证明做对了。** 简单问题直接答；单个开发任务在项目里完成；需要协调依赖、暂停或独立验收时，再用本机任务簿。Python 工具和 Craft 插件都不是阅读或使用这套方法的前提。

[全局规则](https://github.com/wdx9413/my-agents)只负责选择入口和限定授权。研发交给项目及可用的 `craft-super-code`，项目经验由 `craft-context` 依据验证结果更新。由本人判断哪些通用经验值得写入[个人知识库](https://github.com/wdx9413/personal-brain)。三个仓库都是公开的，真实任务和草稿不随仓库共享。

## 第一次把任务交给 AI

在仓库根目录使用 Python 3.11+，Windows PowerShell 运行 `python -X utf8 practice.py`，macOS/Linux 运行 `python3 -X utf8 practice.py`。下文使用 `python`，按本机解释器名替换。

两本同名书，归还 B，为什么 A 从借出列表里消失了？先看旧做法通过 2/8、改后通过 8/8，再按[操作指南](workflows/ai-native.md)换成自己的任务。练习不联网，不用模型账号，结果只代表示例。

想直接开工，可以复制[任务单](templates/task.md)的前三行。需要改代码时再看[如何单独开工作树](playbooks/git.md)。

## 今天从哪里继续

| 我想做什么 | 在仓库根目录运行 | 重点看什么 |
| --- | --- | --- |
| 排一下阅读顺序 | [按终端选命令](GUIDE.md#临时排程) | 能直接开始的事和前置条件 |
| 接着做昨天的项目 | `python -X utf8 flow.py --db local/course.sqlite handoff` | 谁已领取、哪些成果等验收、什么仍暂停 |
| 查一份稿子 | `python -X utf8 -I worker.py list` | 找到编号，再用 `show 编号` 阅读 |
| 看模型用了多少 | `python -X utf8 -I worker.py report` | 区分近一天用量和滚动七天统计 |
| 暂停新请求 | `python -X utf8 -I worker.py pause` | 已发送的请求仍可能消耗额度 |

`local/course.sqlite` 是[试讲示例](GUIDE.md)的任务簿，接续真实任务时换成原文件。最后三项只用于已启用的[个人草稿队列](WORKER.md)，定时安装仅支持 macOS。

## 一个例子，准备十分钟读书会

[这份计划](examples/workshop.json)把备课、试讲、邀请听众分开。试讲要由另一人验收，邀请默认暂停。

| 走到哪一步 | 现在可以做什么 | 为什么停在这里 |
| --- | --- | --- |
| 备课完成 | 领取试讲，计时并记录结果 | 课件齐全，仍要验证能否讲完 |
| 试讲稿已交 | 让听众独立完成练习 | 讲者自己知道答案，容易漏掉题干缺失的条件 |
| 练习通过 | 查看报告，由本人决定是否继续 | 验收只覆盖试讲，工具不会联系听众 |

## 哪些东西值得保留

- **任务簿**留计划、依赖、提交、退回理由和验收证据。想试新方法时，保留两份可比的记录。[比较两次练习](GUIDE.md#比较两次练习)
- **草稿队列**留明确派给模型的输入、结果、人工决定和用量。接受草稿后，仍要单独交给项目验收。[查看预算和暂停条件](WORKER.md)
- **个人笔记**留以后还能用的判断和证据。手动挑选已接受的内容，再整理成自己的话。[在知识库首页读短答用量实测](https://github.com/wdx9413/personal-brain)

任务簿、队列和笔记分开保存。日常查阅、记录进度和验收都能在本机完成。只有主动排入队列的任务会交给模型处理。

## 改哪个文件

| 想改变什么 | 修改入口 | 检查方式 |
| --- | --- | --- |
| 怎么排任务先后 | [plan.py](plan.py) 和 [阅读计划](examples/reading.json) | [排程测试](test_plan.py) |
| 谁能送审，退回后怎样再交 | [flow.py](flow.py) 和 [试讲计划](examples/workshop.json) | [交付测试](test_flow.py) |
| 哪些草稿允许发送、如何计量、何时暂停 | [worker.py](worker.py) | [队列测试](test_worker.py) |
| Mac 如何定时运行 | [mac_service.py](mac_service.py) | [安装与暂停说明](WORKER.md) |

示例只放虚构数据。任务簿和队列留在本机。修改仓库源码后，已安装的调度脚本仍是安装时的副本。
