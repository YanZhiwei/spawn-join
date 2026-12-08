# ADR-0022: Personal Agent 循环计划语义与持久化边界

- Status: Proposed
- Date: 2026-12-06
- Domain: agent
- Classification: 约束 Personal Agent 循环计划的持久化 schema、时间语义、漏跑策略和 CLI 入口，属于 agent 产品组合层的 durable scheduling 决策。
- Decision owner: 仓库维护者
- Accepted by / date: 未批准
- Depends on: [ADR-0015](0015-personal-assistant-host-boundary.md)、[ADR-0016](../engineering/0016-desktop-first-service-ready-packages.md)、[ADR-0018](../engineering/0018-agent-work-package-boundary.md)
- Related: [ADR-0010](0010-deepagents-product-boundary.md)、[ADR-0019](0019-personal-agent-identity.md)、[ADR-0021](0021-personal-agent-memory-maintenance.md)
- Supersedes: 无（扩展 ADR-0015 的 rich cron 排除项）
- Superseded by: 无

## Context and drivers

ADR-0015 把 rich cron 语法排除在 v1 之外；现有 `WorkStore` 只有一次性 `due_at`，终态工作项不可变。
用户要求基本版本支持循环计划，并做出以下决定：

1. 未显式指定时区时使用本机时区，保存解析后的 IANA 时区；DST 自动处理；
2. 固定间隔 `every` 从计划时间起算，保持固定节拍；执行超时/跨过下一次计划时间时，按最多
   补跑一次合并，不产生漂移。

外部证据：nanobot、ShibaClaw、CowAgent 都使用 `croniter` 或自研调度；常见模型是
`at/every/cron` 三类计划、持久化 next-run、run history，并在重启后恢复。`APScheduler`
会引入第二套进程内调度/持久化语义，与现有 durable queue 重叠。

约束：

- 终态 work item 不可变；不能把 completed 项改回 queued；
- 同一 schedule 同一时刻最多一个未完成 occurrence；
- 计划语义必须可离线测试，使用 fake clock/时区；
- 不引入外部数据库/MQ；桌面默认 SQLite；
- 不改变 `agent-work` 公共契约；不承诺 exactly-once 副作用。

## Options considered

1. **独立 `schedules` 表 + occurrence work item（采用）**：计划元数据与工作项历史分离；
   每次 occurrence 新建 work item，终态不可变；幂等键防重复。
2. **直接改 completed work item 回 queued**：违反终态不可变；历史/attempts 被污染。
3. **只给 `work_items` 加 recurrence 列**：每个 occurrence 重复计划元数据；查询/更新复杂。
4. **`APScheduler`**：第二套进程内调度/持久化语义，与现有 durable queue 重叠。
5. **每次漏跑全部重放**：停机后风暴式执行；违反“最多补跑一次”决定。
6. **默认 UTC**：用户需要心算本地时间；违反 Q4。

## Decision

采用选项 1，并确定以下长期契约：

### 持久化

- 新增 app 拥有的 `data/schedules.db`：

```sql
schedules(
  id TEXT PRIMARY KEY,
  series_key TEXT NOT NULL UNIQUE,
  goal TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('at','every','cron')),
  at_time TEXT, every_seconds REAL, cron_expr TEXT,
  timezone TEXT NOT NULL,
  anchor_at TEXT NOT NULL,
  next_run_at TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  last_run_at TEXT, last_status TEXT, last_error TEXT, last_result TEXT,
  skipped_count INTEGER NOT NULL DEFAULT 0
)
```

- `work_items` 新增 nullable `schedule_id`、`occurrence_index`、`scheduled_for`；
  旧 schema 启动时通过 `PRAGMA table_info` 逐列补齐。
- occurrence 幂等键：`schedule:<schedule_id>:<scheduled_for_utc_iso>`。

### 时间语义

- 支持 `at`（带时区 ISO-8601）、`every`（正数秒）、`cron`（5 字段 + IANA 时区）。
- 未指定时区：`tzlocal` 解析本机 IANA 时区并持久化；无法解析时要求显式 `--tz`，不静默用 UTC。
- `every` 以 `anchor_at` 为固定节拍锚点；第 n 次为 `anchor_at + n * every_seconds`。
- `cron` 用 `croniter` 基于 `ZoneInfo` 计算；DST 自动处理。
- 停机/重叠：每个 tick 只创建最新 due occurrence；更早的计入 `skipped_count`；最多补跑一次。
- 同一 schedule 有未完成 occurrence（queued/running/waiting）时，不创建第二个。
- `at` 完成后 `enabled=0`；`every`/`cron` 完成后继续下一次。
- 执行失败不阻止后续计划；记录 `last_status/last_error`。

### 入口与所有权

- app 拥有 `ScheduleStore`/`ScheduleService`；`agent-work` 继续拥有 durable queue 语义。
- `run`/`serve` 每周期先 `ScheduleService.tick()` 再 `Scheduler.run_due()`。
- CLI 新增 `schedule add/list/show/pause/resume/remove`；`accept` 保持一次性。
- 不改变 `agent-work` 公共 API；不实现 Postgres/MQ/多机。

## Key design and invariants

- 终态 work item 不可变；每个 occurrence 是新 work item。
- 幂等键唯一；重启后 tick 可安全重放。
- 计划时区持久化为 IANA 名称；UTC 时间用于存储/比较。
- 固定节拍不因执行时长漂移；漏跑合并而非全部重放。
- 单写者：同一数据目录单宿主进程；不做跨进程锁。
- 副作用仍是 at-least-once；执行器/工具需自行幂等。

## Consequences and migration

收益：

- 计划历史与 work item 历史分离；终态语义不被破坏；
- 离线可测；无需外部服务；
- 固定节拍可预测；停机后不会风暴式重放；
- 后续可扩展 heartbeat/触发器/日历集成，而不改基础 occurrence 语义。

成本与限制：

- 两个 SQLite 文件（`work.db` + `schedules.db`）；跨库操作靠幂等键/tick 恢复，不是分布式事务；
- 不做多进程/多机；不承诺 exactly-once；
- `croniter`/`tzlocal` 是新增依赖；
- `at` 失败后不自动重跑，需要用户重新添加；
- 旧计划数据无迁移（首次创建当前 schema）。

迁移：

- 旧 `work_items` 行新增列为 NULL，行为不变；
- 旧代码忽略 `schedules.db`/新增列；回滚不删除它们；
- 不把 completed 项改回 queued，不迁移旧 due_at 为 schedule。

## Verification and implementation status

本 ADR 为 **Proposed**，尚未实现。计划验证：

- `test_schedule.py`：`at/every/cron` 下一次/最新 due、DST、默认/显式时区、固定节拍；
- `test_schedule_store.py`：schema/迁移、幂等、重叠抑制、重启、skipped_count、旧 DB；
- CLI tests：add/list/show/pause/resume/remove、退出码、report；
- 端到端：fake clock 推进、run/serve、重启恢复、失败后继续。

实现与证据将在本 Feature 的后续阶段补充；本 ADR 不把计划写成已验证结果。

## Revision history

- 2026-12-06：根据用户 Q4–Q5 决定和 nanobot/ShibaClaw/CowAgent 证据，提出独立 schedules 表、
  occurrence work item、固定节拍和漏跑合并；状态 Proposed。
