# 哪些步骤值得自动跑

按目标看收益，按执行轮次查耗时与资源。一个目标可能跨工具和会话，重试要计入成本，不能算成新的成功。优先检查人工打断次数、重复修复、长尾耗时、未测比例和最终验收。把缓存读取、实际新增输入和输出分开，缺单价时只报用量。零步骤会话、工具报错和未评价任务均不能单独判定业务成败。缺少任何外部报告时仍按本地任务簿复盘。

## 今天先做什么

让助手在本仓运行 `python -X utf8 brief.py today`。只临时查询时追加 `--db local/course.sqlite --db local/talk.sqlite`，每个文件一个不同的短名。需要机器可读结果加 `--json`。只看示例用 `--demo`，它与真实来源互斥。

长期使用时，由本人在本机 `local/brief.json` 登记允许汇总的任务簿。每项键为同目录已有的 `.sqlite` 文件名，值为可选的任务偏好。只想列出一个库就写 `{"course.sqlite": {}}`。例如：

```json
{
  "course.sqlite": {"试讲": {"priority": 1, "due": "2030-03-01"}},
  "talk.sqlite": {"地点": {"decision": true}}
}
```

`--index 文件` 可替换默认清单。这里只存偏好，不复制任务状态。登记不构成项目写权限。只使用可信的本机文件和不敏感的任务名。指定 `--db` 时不读清单；没有来源时不扫目录、不建库。若指定来源缺失、记录损坏，或历史与当前已完成、待验收、进行中的任务对不上，就停止汇总。先核对原记录，避免把已完成的事又排进今天的计划。

先排除已完成、暂停、依赖未满足、待验和标注需本人决定的任务。其余按是否已到期、优先级（1 最高、默认 2、最低 3）、较早期限、可解锁项数、是否进行中排序。日期按本地日历。`decision` 是人工标记，决定后需更新。简报只建议，不领取、恢复或发布。执行前复读原任务和最新序号，核对负责人、目标与授权。

## 回顾近七天

`python -X utf8 brief.py week` 接受同样的来源参数，按 UTC 今天及以前六个日历日统计。首验分母按窗口内有独立通过或退回结果的任务去重，退回未重交和重开未重验也计入。分子只计首次通过且从未重开的任务。成本和用量仍只看窗口内通过且当前有效的任务。退回次数按窗口内实际 `reject` 事件数，含尚未完成的工作。普通任务不进入首验分母。

验收时可在原 `accept` 命令后附 `--minutes 12 --missed 1 --wrong 0 --reuse helpful --cause target`。每个值独立选填，未记录就留空。分钟、遗漏、误操作均为这轮交付到通过为止的累计实测；复用自评为 `helpful` / `neutral` / `misleading` / `unknown`，不替代项目经验回执。主因选 `target`（对象）、`requirement`、`evidence`、`execution`、`handoff` 或 `other`。两项同因才列为候选，不代表因果。Token 汇总上次通过后至当前通过的各次提交，任何一项缺测就不给整体均值，不能据此估算账单。

## 从返工挑一次试验

已使用任务簿时，按[指南](../GUIDE.md)运行 `python -X utf8 flow.py --db local/course.sqlite handoff`，换成原任务簿路径。已有项目交接时直接核对原记录。待验收的先看结果，暂停的保留原状。没有待办就结束。模型草稿按[队列说明](../WORKER.md)单独授权，先核实接收方和已有用量上限；普通笔记不入队。

每周挑一次真实返工，在原任务里写下原要求、当时做错的动作和下次怎样发现。相同原因出现在两个任务里，再尝试改一条规则。用 [项目经验反馈](../workflows/ai-native.md#项目经验怎样复验) 检验一条技术做法；下面的对照才用于评价整个个人流程。

例如，助手两次都选了同名列表的第一项。把旧做法和新规则分别交给两个全新会话，固定模型、输入和权限。先用书架例子，再用未参与编写规则的清单例子。另加一个只有唯一匹配且已明确授权的例子，看看是否平白多问了一轮。

- 对照原始要求逐条记录选错次数、漏做次数、额外提问和耗时。发生越权就停。
- 使用两份独立任务簿。`tasks` 映射必须相同，包括任务名和每项前置列表的顺序，`review` 集合也须相同。全部完成后运行 `python -X utf8 flow.py --db local/before.sqlite compare local/after.sqlite`。`returned` 统计被退回过的任务数；同一项退回三次变为两次时，`return_delta` 仍为零，实际次数查 `report.rejects`，原因回到 `history`。首验通过数要连分母一起看，没记的用量留空。
- 如果仍会选错，保留失败例子，撤下候选规则。如果只在同名时有帮助，就缩小触发条件。由本人决定是否启用，下一轮继续检查新例子。

这个流程只提供操作方法。阅读本文或运行离线练习都不会安装定时任务、修改技能配置或自动发布。

## 让 Mac 定时生成本机简报

先登记 `local/brief.json`，再运行 `python3 brief.py today` 核对任务来源。个人任务簿只保存必要的任务名、依赖和验收记录。公司原文、账号和日志留在原系统。

- 首次用 `python3 -I mac_service.py install-brief` 安装。服务按本机时间周一至周五 10 点至 18 点，每个整点读取清单，生成 `local/brief-latest.json`。休眠或退出登录会中断刷新。快照含任务名，只供本机查看。
- 修改简报代码后，用安装时的 Python 运行 `python3 -I mac_service.py update-brief`。它核对原配置并更新固定副本，下次调度生效。需要立即刷新时用 `python3 brief.py refresh`，这只证明手动生成成功。
- 运行 `python3 brief.py health` 对比快照和实时查询。只有 `ready` 返回成功。`changed` 表示内容已变化，`stale` 表示快照超过两小时或时间异常。清单缺失、快照损坏或来源不可读时，先查原任务簿和服务状态，不能据此判断没有任务。
- 用 `launchctl print gui/$(id -u)/local.personal-agent-kit.brief` 查运行次数和退出码。停止调度用 `launchctl bootout gui/$(id -u)/local.personal-agent-kit.brief`，恢复用 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.personal-agent-kit.brief.plist`。

复盘把普通完成和独立验收分开。普通完成只数近七天提交且当前仍完成的免审任务。重开后不计。首验通过率只看独立验收，有效样本为零时显示暂无样本。普通简报只在本机生成，不领取任务、调用模型或发布笔记。

## 可选的进度扫描

仅在本人允许将汇总数字发给指定模型时，安装简报服务加 `--scan`，例如 `python3 -I mac_service.py install-brief --scan`。更新已开启扫描的副本时用 `python3 -I mac_service.py update-brief --scan`。配置不匹配会停止更新。安装不自动开启已有服务的扫描。

工作日 10、12、14、16、18 点检查统计变化。仅将待决定或验收、受阻、暂停、可推进、七日普通完成、独立验收、退回、独立验收任务数和首验通过数量交给 `claude --model glm-5.4`。周五 18 点用七日复盘代替普通扫描，另加用时、错误、遗漏和用量的总数及样本量。任务名、正文、路径和模型队列都不发送。缺少样本不代表数值为零。

- 数字未变或全部为零时跳过普通扫描。模型不可用时本轮结束，不追发相同的数据，不切换模型。普通简报照常生成。关闭电脑时错过的时段不逐次补跑。
- 在 `local/scan-latest.json` 和 `local/scan-week.json` 查看最近一次进度和周复盘结果。先核对时段、统计和状态。只有 `ready` 有建议，`empty` 表示没有统计活动，`unavailable` 表示本轮没有可用结果。建议只供本人参考，不能授权操作。
- 手动运行 `python3 brief.py today`、`week`、`health` 或不带 `--scan` 的 `refresh` 均不调用模型。模型扫描使用本机 Claude 用户设置中的回环代理。实际计费与额度以模型服务回执为准。

## 把复盘带到下一项任务

运行 `python3 brief.py focus` 看最多三项，`python3 brief.py retro` 看一项改进和复验办法。按任务簿、任务与事件号回查原始证据。误导性复用优先，随后检查错误、遗漏、重复原因、退回、重开和缺测。发生误导时先停止套用，核实后按原项目流程反馈给 craft-context。简报本身不改任务、偏好或知识。

独立验收时，如能确认整轮工作的客户端和类型，可给原有 accept 命令成对添加 `--client codex --kind review`。客户端可选 codex、claude、agy，类型可选 code、review、research、writing。混用客户端或不确定时省略这两个字段。每次 submit 在有可靠记录时用 --tokens 填写这次新增消耗。week.routing 按类型和客户端统计已验收任务，重开重验排除，成本缺失不填零。周报本身仍按原口径统计重验。

refresh 同时生成 focus 和 retro，供本机查看。新字段不进入模型扫描。已安装的定时服务需要更新程序副本后才能生成新格式。新旧程序混用可能无法识别新增的验收字段，先更新所有读取端再启用记录。

## 把已授权的交付结果带入复盘

在原有任务簿清单中按需增加 `"@reports": ["delivery.json", "session-report.json", "practice.json"]`，每个文件都可省略。仅接受与清单同目录的私有 JSON，最多 128 个，每个不超过 1 MiB。普通使用无需配置。运行 `python3 brief.py retro --json` 或已有的 refresh 即可读取，不会自行找会话、启动模型、发布或恢复暂停任务。

- delivery 文件来自 craft-delivery snapshot，每个会话各一份。超过两小时或不同基线标为过期。重叠文件计入冲突线索，回到原工作树核实。暂停保持暂停。已报告但缺独立验收的任务单列。
- sessions 文件来自 craft-usage review，仅接收一份合并报告。时间窗起点超出七天的报告只标过期。重复问题与用户纠正需要人核实。
- practice 只登记本人复核的判断结果，例如 `{"practice":["confirmed","contradicted","pending"]}`。遇到反例时回看原预期和依据，下次实践检验是否重现。不得由对话次数推断能力成长。

复盘只给一条优先建议。输入由获准的原任务更新，模型简报不读取新增统计和原文。

### 按指定清单自动刷新会话统计

默认关闭。在私有目录里用 `sessions-latest.json` 替换 @reports 中的手工会话报告。与 brief.json 同目录的 sessions.json 单独保存配置，例如 `{"hours":10,"files":["/absolute/path/to/approved.jsonl"]}`。只登记获准的绝对路径，1 至 167 小时，最多 512 份日志，合计最多 512 MiB。新增会话要单独登记。使用真实路径，避免符号链接。

确认本机 ~/.local/bin/craft-usage 支持 review 后，先运行 `python3 brief.py refresh --sessions --index "$DIR/brief.json"`，再运行 `python3 brief.py health --index "$DIR/brief.json"`。DIR 为私有目录。简报仅保存汇总计数，不转发日志。命令失败时本轮标记为不可用，旧报告不能当作新结果。

如已获准安装后台任务，首次 install-brief 可带 --sessions。安装时记录 Node 所在目录，升级 Node 后核对路径。update-brief 仅更新参数一致的已有服务，不会自行启用采集。--scan 另行授权。

### 跟踪可评测性与个人复测

将 craft-usage timeline 10 quality 输出保存在本地私有目录，例如 trace-morning.json。加入 brief.json 的 @reports 后，retro --json 的 feedback.traceHistory 按结束时间排列各窗口的计数。只允许不重叠的时间段，同一滚动窗口重复刷新时覆盖原报告。优先排查冲突、损坏和不可读的记录。请勿登记包含完整时间线的文件。

个人复测单独登记。先独立做一道题，经过学习后在同一判断标准下独立做另一道等难度的题。本人确认两次都没有借助 AI 后再写入本地报告，例如 `{"independentPractice":[{"skill":"此处替换为能力标识的64位小写十六进制摘要","before":false,"after":true,"unaided":true}]}`。每个能力在同次汇总中仅保留一组前后观测。improved、unchanged、regressed 分别表示由错到对、结果不变和由对到错。没有样本时不推断个人能力变化。配对是否等难、评分是否可信仍需本人核查。

若 quality 带 browser，简报保留六种结果计数和通道回退、登录复用计数，不保留地址和账号。工具阻塞时先查连接，写后未确认时先回读，实际不符时复验原场景。没有观测时不推算登录成功率。

### 用周复盘检查经验和正式笔记

只在已有私有清单的 `@reports` 里登记需要的文件名。以下三项可以独立使用，报告留在清单所在目录。用 `python3 brief.py retro --json` 回读。

- **经验验证**　在目标项目运行 `craft-usage timeline 24 quality`。最新窗口的 `feedback.learning` 区分召回、采用、验证和反馈。同一工作下的同一研发任务可跨轮次按采用编号去重。一条召回可能对应多次采用。验证命中只说明存在关联回执，不能证明节省了时间。同一采用可能既有命中又有误导反馈，先核对修订和反例。两项不能相减得出有效经验数。发现追踪冲突、损坏或缺失时只报观察值。
- **对照复验**　用 `craft-usage timeline 24 cases` 保存脱敏来源清单。在 Craft Eval 中运行 `node src/delivery-study.ts improve cases.json observations.jsonl`，按实填写正例、反例和独立样本。把来源清单和比较结果一起登记，原始观测留在原项目。追踪不完整或来源不一致时停止比较。可从 `feedback.comparison.example` 回查来源摘要，核对证据后再决定是否试用或暂停。没有独立验收时收益仍然缺测。
- **知识复查**　在 Personal Brain 中运行 `python3 -I notes.py review-report`。登记其输出即可核对到期、待验证和远端差异数量。回到原库运行 `python3 -I notes.py review-queue` 查看具体条目。候选经本人筛选、独立改写后才可进入草稿，公开、提交和推送分别确认。

超过七天的来源不用于本次建议。不要登记完整时间线、笔记正文、原始观测或聊天记录。
