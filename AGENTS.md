# 项目 Agent 规则（Personal Agent Kit）

本仓库是个人项目的任务簿与草稿队列，适合个人改动的草稿、独立验收、模型用量跟踪。

## 职责与边界
- 任务簿（`flow.py`）与草稿队列（`worker.py`）只作本机记录，不自动发布、不跨机器同步，数据库不加密。
- 小改动由一个人完成即可，不必按 `ROLES.md` 硬拆角色；涉及数据格式变更或多模块时，再请设计者列出选择。
- `worker.py add --send` 会真正把文字发给模型服务，消耗额度，未经本人确认不得自动入队。
- 验收必须由未参与实施的人完成，接受前必须读 `handoff` 并带上 `--at`；`-repo` 绑定后不可换路径。

## 常用命令（跨平台）
- `python flow.py init examples/workshop.json`  初始化示例任务簿（`local/` 下自建 `tasks.sqlite`，已入 gitignore）
- `python flow.py status | handoff | report`       只读查询，任意目录
- `python flow.py start <任务> --by <人> --note '...'` / `submit ... --tokens <数>` 记录进度
- `python flow.py accept <任务> --by <人> --at <序号> --repo <工作树>` 独立验收（需另一人）
- `python -I plan.py < examples/reading.json`     仅排序，不落库
- `python practice.py`                            离线“还错书”练习，不联网、不花模型额度

Git 只用于提交源码，不执行合并/发布；跨会话接续前先核对 `handoff` 与授权。
