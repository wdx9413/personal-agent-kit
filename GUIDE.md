# 从一份计划到一次验收

用一份计划和一个本地任务簿管理合作。助手能找到可做的事，交接时可以核对提交、验收和未完项。需要 Python 3.11 以上。只有绑定代码提交时才使用 Git。

## 跑一次试讲

在仓库根目录逐行执行。Windows PowerShell 用 `python -X utf8`，macOS/Linux 按需换成 `python3 -X utf8`。不要给 `flow.py` 加 `-I`，它需要导入同目录的 `plan.py`。此例不会发邀请。若 `local/course.sqlite` 已存在，停止演示，换一个新文件名并同步替换每条命令的 `--db`。

```text
python -X utf8 flow.py --db local/course.sqlite init examples/workshop.json
python -X utf8 flow.py --db local/course.sqlite start 备课 --by author
python -X utf8 flow.py --db local/course.sqlite submit 备课 --by author --note '课件已整理' --tokens 180
python -X utf8 flow.py --db local/course.sqlite start 试讲 --by author
python -X utf8 flow.py --db local/course.sqlite submit 试讲 --by author --note '十分钟内讲完，附一题练习' --tokens 120
python -X utf8 flow.py --db local/course.sqlite handoff
```

确认 `pending` 是本次试讲，读取刚返回的 `sequence`。下例的 `4` 只适用于这次全新演示。真实任务须由未参与实施的验收者复查后决定；序号变化要重新核对，不能只改数字重试。

```text
python -X utf8 flow.py --db local/course.sqlite accept 试讲 --by listener --at 4 --note '练习能独立完成'
python -X utf8 flow.py --db local/course.sqlite report
python -X utf8 flow.py --db local/course.sqlite handoff
```

试讲已验收，但“邀请听众”仍暂停，故 `complete` 为 `false`。下次从最后一条 `handoff` 接续，不要重新初始化或自动解暂停。

## 按自己的任务使用

- 复制[计划样例](examples/workshop.json)到 `local/`。`tasks` 是任务到前置任务的映射，`paused` 列出暂时不做的任务。**初始化前**把必须独立验收的任务列入 `review`；省略它等于没有任何独立验收项。所有列表只能引用已有任务。
- 只有需要单独协调依赖或验收时才建任务簿。每件事用独立文件，后续每条命令都带同一个 `--db`。省略时默认使用当前目录下的 `local/tasks.sqlite`，不会自动选择最近一个任务簿。
- `start` 领取就绪任务，原执行者用 `submit` 写明结果。普通任务提交后直接完成。列入 `review` 的任务交给未参与实施的人复核，用 `accept` 或 `reject` 记录决定，带上最新的 `--at` 和具体理由。退回后由原执行者重交。
- 缺少验证条件或遇到阻塞时，用 `pause` 写下原因。验收不通过时，用 `reject` 记录反例。普通任务的 `submit` 和验收者的 `accept` 遇到“未验证”“阻塞”“验收未通过”“测试失败”“unverified”“blocked”等明确标记会拒绝完成，任务簿保持原样。工具只能识别常见措辞，仍需按约定核验证据。
- `pause` 和 `resume` 都需要 `--by` 和 `--note`，可加 `--at` 防止覆盖新的决定。暂停保留已有工作及待验收结果。确认暂停原因已消除后再恢复。
- Git 交付在 `submit` 和 `accept` 都带上 `--repo 路径`，检查工作树干净且提交一致。工具只存路径摘要，不能靠 `handoff` 还原原路径。在本机记下原工作树，验收结束前保留它；退回后重交不得省略或更换。即使提交相同也不能换目录。路径无法确认时停止验收。只对可信仓库使用。
- 使用[协作说明](ROLES.md)分配职责。`--by` 是自报名称，不验证身份。共享机器上的数据库不提供权限隔离。暂停和验收记录不能代替实际授权。

跨多个任务簿比较先后，运行 `python -X utf8 brief.py today --db local/course.sqlite`，可重复 `--db`。独立验收时可记录实际人工分钟、遗漏、误操作、复用反馈和主要返工原因，见[每周回顾](automation/review.md#回顾近七天)。不需要为记指标重复验收。

## 接手和纠正已完成的结果

先读 `handoff`。`ready` 列出可领取的任务，`open` 保留负责人和最近一条记录，`pending` 展示当前待验收的证据。`next` 按任务提示下一步。`start` 表示可领取，`submit` 表示由原执行者继续，`review` 表示等待独立验收，`wait` 表示前置任务未完成。标为 `resume` 的任务仍在 `paused` 中，须先确认能否恢复。

`completed` 只列当前有效的结果。`submit_seq` 对应交付记录，`seq` 对应完成记录，绑定代码时看 `commit`。`last_reject` 和 `last_reopen` 分别保留最近的退回和重开原因。用 `history` 按序号查完整记录和 UTC 时间。交接和历史可能带有正文，分享前先检查。

假如试讲通过后才发现讲义引用了旧题，先核对 `handoff` 中的版本和 `sequence`。接着上面的全新演示，序号应为 `5`，可以重开“备课”。

```text
python -X utf8 flow.py --db local/course.sqlite reopen 备课 --by author --at 5 --note '讲义仍是旧题，需换题后重新试讲'
python -X utf8 flow.py --db local/course.sqlite handoff
```

这次 `reopen` 会撤销“备课”和“试讲”的完成状态。“邀请听众”仍暂停。重开只适用于已完成的任务，必须带 `--by`、最新 `--at` 和 `--note`。所有直接、间接依赖它的已完成和待验收版本一起失效，具体任务见重开记录的 `invalidated`。历史、工作树绑定、原执行者和暂停状态都保留。

原执行者按依赖顺序重新核对并 `submit`，无需再 `start`。前置任务未完成时，下游即使已开工也不能提交。需要独立验收的任务仍要重新送审，旧证据不能沿用。

## 比较两次练习

两轮用相同任务和验收标准，每轮只改一个做法。完成两份任务簿后运行 `python -X utf8 flow.py --db local/before.sqlite compare local/after.sqlite`。差值按后一次减前一次计算。

| 先看哪一项 | 怎么读 |
| --- | --- |
| `returned` | 被退回过的任务数。同一项退回两次也只算一项，`return_delta` 仍按任务数比较 |
| `rejects` | 实际退回次数。每次 `reject` 都算一次，重开或随上游失效不计入 |
| `first_pass` | `[2, 3]` 表示当前通过独立验收的三项中，两项只验收通过一次且从未退回。通过后重开再验的任务不算一次通过。被撤销的待审稿若尚未验收，不增加验收次数。分母为零时还不能判断 |
| 模型用量 | 提交时 `--tokens` 只记本轮新增用量。有漏报时只显示已知小计，总量差值留空 |

先看哪些任务返工，再看节省了多少用量。如果第二次换了更简单的题，就不能把差异归功于新做法。工具不会自动采用新的流程。

## 临时排程

`plan.py` 从标准输入读取 `tasks`、`done`、`paused`，只返回可做的任务，不创建任务簿。PowerShell 不支持直接使用 `<`，可让 `cmd` 转交原始 UTF-8 文件。

- Windows PowerShell：`cmd /d /c "python -X utf8 -I plan.py < examples\reading.json"`
- macOS/Linux：`python3 -X utf8 -I plan.py < examples/reading.json`

## 开发与隐私

`python -X utf8 -m unittest` 运行测试。真实计划、任务簿和导出内容留在本机 `local/`。只使用自己的数据库与真实目录，拒绝软链接路径。不要在命令参数里写凭据、私人原文或受限制资料。所有角色均可由人或本机助手承担，不需要安装平台插件或连接远端服务。

## 自动派工与复盘

在 Mac 登录后可运行[个人草稿队列](WORKER.md)。仅处理手动排入的内容。队列、原有任务簿和私人笔记彼此隔离。已确认的草稿可以手动交回任务簿，仍然需要独立验收。
