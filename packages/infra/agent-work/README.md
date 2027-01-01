# spawn-join-agent-work

[简体中文](README.md) | [English](README.en.md)

可复用的桌面长任务运行时：SQLite 持久化、租约/fencing、重试/退避、ZeroMQ 唤醒与常驻 runner。
桌面默认不要求任何外部服务；存储与通知通过端口替换，为后续 Postgres/MQ 服务端档位保留接缝。

> 状态：Phase 1，版本 `0.0.1.dev0`，要求 Python `>=3.11`；尚未发布到 PyPI。包边界的历史背景见 [ADR-0018](../../../docs/decisions/README.md#历史参考)。

## 适用与不适用

适用：

- 桌面应用需要“提交后可恢复、崩溃后不丢”的后台任务；
- 宿主希望自己装配 SQLite + 本地唤醒，而不是引入 Temporal/Celery；
- 需要可替换的存储/通知接口，为服务端档位预留路径。

不适用：

- 需要 exactly-once 副作用（本包只承诺 at-least-once）；
- 多机分布式调度、多租户/认证/配额/计费；
- 需要内置 Web UI、MCP Server 或远程沙箱。

## 安装

尚未发布。仓库内开发：

```powershell
uv lock --check --directory packages/infra/agent-work
uv sync --locked --directory packages/infra/agent-work
```

宿主可通过本地路径依赖开发：

```toml
dependencies = ["spawn-join-agent-work>=0.0.1.dev0,<0.2.0"]
[tool.uv.sources]
spawn-join-agent-work = { path = "../../infra/agent-work", editable = true }
```

运行时依赖只有 `pyzmq>=27.3.0,<28`（BSD-3-Clause；随包 libzmq 为 MPL-2.0）。SQLite 使用 stdlib。

## 最短示例

```python
import asyncio
from pathlib import Path

from spawn_join_agent_work import (
    SqliteWorkStore, WorkOutcome, WorkResult, WorkRunner, WorkSpec,
)


async def main() -> None:
    store = SqliteWorkStore(Path("work.db"))
    await store.enqueue(
        WorkSpec(kind="report", payload=b"hello", idempotency_key="demo-1")
    )

    async def executor(item):
        return WorkResult(outcome=WorkOutcome.SUCCESS, summary="done")

    runner = WorkRunner(store, executor, owner="desktop-1")
    processed = await runner.run_once()
    print(processed)  # 1


asyncio.run(main())
```

常驻模式：

```python
runner = WorkRunner(store, executor, owner="desktop-1")
stop = asyncio.Event()
task = asyncio.create_task(runner.serve(stop))
# ...
await runner.astop()   # 停止领取、释放在飞租约、关闭 notifier，≤10s
```

`WorkRunner.serve()` 是单次生命周期：`astop()` 后该 runner 不再启动新循环；再次常驻请新建 runner。

`run_once()` 串行逐项领取，单次最多执行 `limit` 项，省略时使用 `claim_batch`。
取消 `run_once()` 会继续传播取消，当前任务保留为 `running`，等待租约过期后恢复。
`serve()/astop()` 则负责取消在途任务并释放可回收的租约。

## 公开 API

| 类别 | 名称 | 说明 |
|---|---|---|
| 模型 | `WorkSpec` | 入队定义：`kind`、`payload: bytes`、`idempotency_key`、queue/namespace/priority、available_at、deadline、max_attempts |
| 模型 | `WorkItem` | 持久化任务：状态、attempts、lease、last_error、result、时间戳 |
| 模型 | `WorkState` / `WorkOutcome` | `queued/running/waiting/completed/failed/dead/cancelled`；执行结果 `success/retry/fail/defer` |
| 模型 | `WorkLease` / `WorkResult` / `WorkEvent` | 所有权窗口 / 执行结果 / 唤醒事件（事件不携带业务 payload） |
| 策略 | `RetryPolicy` / `LeasePolicy` / `ConcurrencyPolicy` | 指数退避、租约与心跳、并发/claim 批量/poll |
| 端口 | `WorkStore` / `Notifier` / `Clock` / `WorkExecutor` | 存储、唤醒、时钟、执行器 |
| 适配器 | `SqliteWorkStore` / `InMemoryWorkStore` / `ZmqNotifier` | 桌面默认、契约测试第二实现、PUB/SUB 唤醒 |
| 运行时 | `WorkRunner` | `run_once()` 单批；`serve()/astop()` 常驻与优雅关闭 |
| 错误 | `WorkError` 及子类 | 配置、未找到、冲突、租约丢失、存储、通知 |

`WorkStore` 方法：`enqueue`、`claim`、`heartbeat`、`complete`、`fail`、`defer`、`resume`、
`cancel`、`get`、`prune`。公共签名不暴露 SQL、连接或路径类型。

## 语义与不变量

- Store 是真相；唤醒只是 best-effort，丢失时由轮询兜底；
- `claim` 在 SQLite 中通过 `BEGIN IMMEDIATE` 原子领取；同一任务同一时刻只有一个有效租约；
- 所有执行写回（heartbeat/complete/fail/defer）必须携带匹配的 lease token（fencing）。
  SQLite 的 `complete`、`fail`、`defer` 在写入事务内检查租约：达到到期时间即返回 `False`，
  即使尚未回收，也不更新状态或写回执。心跳规则不变；`resume`/`cancel` 不需要 token；
- 重试按 `RetryPolicy` 退避；实际停止点为 `min(WorkSpec.max_attempts, RetryPolicy.max_attempts)`：
  spec 耗尽进入 `dead`，policy 提前停止进入 `failed`；不可重试失败进入 `failed`；
- `waiting` 不会被自动领取，宿主必须调用 `resume`；
- 不承诺 exactly-once；执行器应使用 `idempotency_key` 或外部幂等键；
- 关闭停止 claim、取消并等待在途任务、重新排队已释放任务，幂等。

### SQLite 尝试回执

领取与获准的 `complete`、`fail`、`defer` 在原状态写入事务中记录回执；回滚同时撤销状态和回执。
每条回执只保存工作 ID、尝试编号、顺序号、阶段、UTC 时间与结果码：`claimed`、`completed`、
`failed`、`dead`、`retry_scheduled` 或 `deferred`。不保存 token、提示、工具参数、结果摘要或错误正文。
租约回收、心跳及宿主控制面操作不产生回执；`prune` 删除工作项时一并清理其回执。

#### 分页读取

`SqliteWorkStore` 提供可选的 `AttemptReceiptReader`，不改变 `WorkStore` 的必选方法。
普通 `WorkRunner` 宿主传入自己的 `store`，Personal Agent 的 Python 调用者可传入既有
`GoalRuntime.store`。读取直接访问已提交的 SQLite 回执，不依赖唤醒通知。

```python
from spawn_join_agent_work import require_attempt_receipt_reader

reader = require_attempt_receipt_reader(store)
cursor = None
while True:
    page = await reader.read_attempt_receipts(work_id=item.id, limit=20, cursor=cursor)
    for receipt in page.receipts:
        print(receipt.attempt_no, receipt.phase, receipt.result_code)
    cursor = page.next_cursor
    if cursor is None:
        break
```

- 必须指定一个 `work_id`；按 `(work_id, attempt_no, sequence)` 升序，续页严格排除锚点。
  `limit` 默认 50，只接受 1–100 的整数；分页大小可以改变。输出仅包含上述回执元数据。
- 将返回的 `AttemptReceiptCursor` 用于同一数据库和工作项，重开后仍可用。每页读取一致，
  跨页不是冻结快照：锚点之后已提交的新增行可出现在后续页。`next_cursor=None` 只表示
  当前读取已到末尾；稍后刷新要从第一页开始。游标不是授权凭据。
- 读取不受支持时，`require_attempt_receipt_reader` 抛出 `AttemptReceiptUnsupportedError`
  （如 `InMemoryWorkStore`）；也可用 `isinstance(store, AttemptReceiptReader)` 探测。
  非法页长、无效或不匹配的游标（包括锚点被 `prune` 删除）抛出 `WorkConfigurationError`。
  不带游标查询不存在的工作项抛出 `WorkNotFoundError`。
- 既有工作项可能没有回执；空历史不代表没有执行，不补写或推断事件。读取不改写数据，
  无需迁移；回退到仅支持写回执的版本不会丢失已有回执。

## 配置与默认值

- `SqliteWorkStore(path)`：WAL、`busy_timeout=5000ms`、`schema_version=1`。打开已有 agent-work v1
  数据库时只增建回执表，不改工作状态、不补写历史；旧尝试可在升级后记录真实结束。
  切换版本前先停止旧写入进程；旧版代码仍可打开 v1 数据库，但不会写回执。
  不迁移其他应用的 `work.db` 或未知 schema 版本。
- `LeasePolicy(seconds=60, heartbeat_seconds=20)`；心跳只延长，不缩短。
- `RetryPolicy(max_attempts=3, base_seconds=1, multiplier=2, jitter=0)`。
- `ConcurrencyPolicy(max_concurrency=2, claim_batch=1, poll_interval_seconds=1)`。
- `ZmqNotifier(endpoint="tcp://127.0.0.1:5559")`，payload 只有 `work_id`/`queue`，`LINGER=0`。
  Windows 上 `zmq.asyncio` 需要 selector event loop；默认 Proactor 宿主应设置
  `WindowsSelectorEventLoopPolicy` 或使用 `asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)`。
  `tcp://…:0` 先 publish 绑定后再用 `notifier.endpoint` 供对端订阅。

## 错误与限制

- `WorkConflictError`：重复幂等键；`LeaseLostError`：写回不再拥有租约；
- `StoreError`/`NotifierError` 保留底层原因；
- SQLite 为单写者；不支持多机共享；服务端档位不得使用 SQLite；
- Phase 1 不实现 Postgres/MQ、Temporal、多租户、认证、配额；
- 关闭时若执行器吞掉取消，runner 只能记录日志并停止抢占，其租约由进程退出/过期处理。

## 与相邻包的关系

- `spawn-join-agent-deepagents` 负责 Agent 装配，不实现数据库/后台调度；
- `spawn-join-personal-agent` 组合本包与 agent 包；HITL 审批仍在宿主兼容层；
- 依赖方向：宿主 → `agent-work`；本包不依赖 LangChain、模型包或 Agent 包。

## 开发与测试

```powershell
uv lock --check --directory packages/infra/agent-work
uv sync --locked --directory packages/infra/agent-work
uv run --directory packages/infra/agent-work pytest -q
```

契约测试对 SQLite 与 InMemory 参数化；ZMQ 测试使用临时/`inproc` 端点。

## 目录布局

```text
src/spawn_join_agent_work/
  models.py policies.py protocols.py runner.py errors.py
  stores/   sqlite.py memory.py
  notify/   zmq.py
tests/      test_contract_store.py test_runner.py test_lease_and_fencing.py
            test_retry.py test_shutdown.py test_zmq_integration.py ...
```

存储、通知、执行器都与公共模型/端口分离；`stores/` 与 `notify/` 是适配器，不作为新的公共契约。

## 版本与发布

当前版本 `0.0.1.dev0`，未发布到 PyPI。发布时以包级 `uv.lock` 和 CI 9×3 组合为前置证据；
变更说明记录在仓库发布记录，不在 README 复制历史。Phase 1 的公共 API 可能随反馈调整。

## 所有权、版本与许可证

维护者：SpawnJoin 仓库维护者。当前尚未发布；版本与兼容性以仓库发布记录为准，Phase 1
接口可能随反馈调整。许可证：见 [LICENSE](LICENSE)（LicenseRef-Proprietary）。
