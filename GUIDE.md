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
- `start` 领取就绪任务，`submit` 由原执行者记录结果。需要评审时，另一位参与者可用 `accept` 或 `reject`，必须提供 --at 和具体理由。退回后原执行者重新提交。普通任务提交后直接完成。
- `pause` 和 `resume` 都需要 --by 和 --note。暂停保留已有工作及待验收结果。使用 --at 可以防止覆盖新的决定。
- Git 交付在 `submit` 和 `accept` 都带上 `--repo 路径`，检查工作树干净且提交一致。工具只存路径摘要，不能靠 `handoff` 还原原路径。在本机记下原工作树，验收结束前保留它；退回后重交不得省略或更换。即使提交相同也不能换目录。路径无法确认时停止验收。只对可信仓库使用。
- `history` 查看带 UTC 时间的记录。`handoff` 输出可做任务、当前负责人、待验收证据、暂停项和未完项。提供给其他人前先人工检查正文。
- 使用 [协作说明](ROLES.md) 分配职责。--by 是自报名称，不验证身份。共享机器上的数据库不提供权限隔离。暂停和验收记录不能代替实际授权。

## 比较两次练习

两轮用相同任务和验收标准，每轮只改一个做法。完成两份任务簿后运行 `python -X utf8 flow.py --db local/before.sqlite compare local/after.sqlite`。差值按后一次减前一次计算。

| 先看哪一项 | 怎么读 |
| --- | --- |
| `returned` | 有几项任务被退回过。同一项被退回两次也只算一项。要查每次退回的原因，看 `history` |
| `first_pass` | 例如 `[2, 3]` 表示完成独立验收的三项中，两项一次通过。分母为零时还不能判断 |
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
