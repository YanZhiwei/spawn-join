# spawn-join-agent-work

[简体中文](README.md) | [English](README.en.md)

Reusable desktop durable-work runtime: SQLite persistence, leases/fencing, retry/backoff,
ZeroMQ wake-ups, and a long-running runner. The desktop default needs no external service;
storage and notification are ports so a Postgres/MQ service tier can be added later.

> Status: Phase 1, version `0.0.1.dev0`, Python `>=3.11`; not yet published to PyPI. See [ADR-0018](../../../docs/decisions/README.md#历史参考) for the historical design context.

## When to use it

Use it when:

- a desktop app needs durable background work that survives restarts;
- the host wants SQLite + local wake-ups instead of Temporal/Celery;
- replaceable storage/notification interfaces are required for a future service tier.

Do not use it for:

- exactly-once side effects (this package promises at-least-once only);
- multi-host scheduling, multi-tenancy, auth, quotas, or billing;
- a built-in Web UI, MCP server, or remote sandbox.

## Installation

Not published yet. In-repo development:

```powershell
uv lock --check --directory packages/infra/agent-work
uv sync --locked --directory packages/infra/agent-work
```

Hosts can use a local path dependency during development:

```toml
dependencies = ["spawn-join-agent-work>=0.0.1.dev0,<0.2.0"]
[tool.uv.sources]
spawn-join-agent-work = { path = "../../infra/agent-work", editable = true }
```

The only runtime dependency is `pyzmq>=27.3.0,<28` (BSD-3-Clause; bundled libzmq is
MPL-2.0). SQLite is from the standard library.

## Minimal example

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
    print(await runner.run_once())  # 1


asyncio.run(main())
```

Continuous mode:

```python
runner = WorkRunner(store, executor, owner="desktop-1")
stop = asyncio.Event()
task = asyncio.create_task(runner.serve(stop))
# ...
await runner.astop()   # stop claiming, release in-flight leases, close notifier, <=10s
```

`WorkRunner.serve()` is a one-shot lifecycle: after `astop()` the same runner will not start
another loop; create a new runner for a new continuous session.

`run_once()` claims and executes items serially, processing at most `limit` items,
or `claim_batch` when omitted. Cancelling it propagates cancellation and leaves
the current item `running` until lease expiry allows recovery. `serve()/astop()`
instead cancel in-flight tasks and release recoverable leases.

## Public API

| Kind | Name | Purpose |
|---|---|---|
| Models | `WorkSpec` | Enqueue definition: `kind`, `payload: bytes`, `idempotency_key`, queue/namespace/priority, available_at, deadline, max_attempts |
| Models | `WorkItem` | Persisted item: state, attempts, lease, last_error, result, timestamps |
| Models | `WorkState` / `WorkOutcome` | `queued/running/waiting/completed/failed/dead/cancelled`; executor `success/retry/fail/defer` |
| Models | `WorkLease` / `WorkResult` / `WorkEvent` | Ownership window / result / wake-up event (no business payload) |
| Policies | `RetryPolicy` / `LeasePolicy` / `ConcurrencyPolicy` | Exponential backoff, lease/heartbeat, concurrency/batch/poll |
| Ports | `WorkStore` / `Notifier` / `Clock` / `WorkExecutor` | Storage, wake-up, clock, executor |
| Adapters | `SqliteWorkStore` / `InMemoryWorkStore` / `ZmqNotifier` | Desktop default, contract-test second implementation, PUB/SUB wake-up |
| Runtime | `WorkRunner` | `run_once()` for one batch; `serve()/astop()` for continuous mode |
| Errors | `WorkError` and subclasses | Configuration, not found, conflict, lease lost, store, notifier |

`WorkStore` methods: `enqueue`, `claim`, `heartbeat`, `complete`, `fail`, `defer`, `resume`,
`cancel`, `get`, `prune`. Public signatures expose no SQL, connection, or path types.

## Semantics and invariants

- The store is the source of truth; wake-ups are best-effort and polling is the fallback.
- SQLite `claim` is atomic via `BEGIN IMMEDIATE`; one valid lease per item at a time.
- Every execution write-back (heartbeat/complete/fail/defer) must carry the matching lease token;
  stale writers are fenced. SQLite `complete`, `fail`, and `defer` check expiry in the write
  transaction: at the deadline they return `False` without changing state or writing a receipt,
  even before reclamation. Heartbeat behavior is unchanged; `resume`/`cancel` take no token.
- Retries follow `RetryPolicy`; the effective stop is
  `min(WorkSpec.max_attempts, RetryPolicy.max_attempts)`: spec exhaustion becomes `dead`,
  an earlier policy stop becomes `failed`, and non-retryable failures become `failed`.
- `waiting` is never claimed automatically; the host must call `resume`.
- Exactly-once is not promised; executors should use the idempotency key or their own key.
- Shutdown stops claiming, cancels and awaits in-flight work, requeues released items, and is idempotent.

### SQLite attempt receipts

Claims and accepted `complete`, `fail`, and `defer` operations record receipts in the same
transaction as the state update. A rollback undoes both. Each receipt stores only the work ID,
attempt number, sequence, phase, UTC time, and a result code: `claimed`, `completed`, `failed`,
`dead`, `retry_scheduled`, or `deferred`. Receipts omit tokens, prompts, tool parameters,
result summaries, and error text. Lease reclamation, heartbeat, and host control-plane operations
do not create receipts. `prune` deletes receipts with their work items.

#### Paging through receipts

`SqliteWorkStore` exposes the optional `AttemptReceiptReader`; required `WorkStore` methods
are unchanged. A plain `WorkRunner` host can pass its own `store`, and a Personal Agent Python
caller can pass the existing `GoalRuntime.store`. Reads use committed SQLite receipts directly
and do not depend on wake-up notifications.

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

- A single `work_id` is required. Ordering is ascending by `(work_id, attempt_no, sequence)`,
  strictly after the cursor. The default `limit` is 50 and only integers from 1 to 100 are
  accepted. Callers can change the page size. Results contain only the receipt metadata above.
- Use the returned `AttemptReceiptCursor` with the same database and work item, including after
  reopening. Each page is consistent, but separate pages are not a frozen snapshot: new commits
  after the anchor can appear on later pages. `next_cursor=None` means no more rows were visible
  on that read; start at the first page to refresh later. Cursors are not authorization credentials.
- `require_attempt_receipt_reader` raises `AttemptReceiptUnsupportedError` for unsupported stores
  such as `InMemoryWorkStore`. Callers can also probe `isinstance(store, AttemptReceiptReader)`.
  Invalid page sizes and unusable or mismatched cursors (including anchors removed by `prune`)
  raise `WorkConfigurationError`. An initial read for a nonexistent item raises `WorkNotFoundError`.
- Existing work items may have no receipts. Empty history does not mean the work never ran, and
  the reader never backfills or infers events. Reads do not modify data or require migration;
  rolling back to the receipt-writing version leaves existing receipts intact.

## Configuration and defaults

- `SqliteWorkStore(path)`: WAL, `busy_timeout=5000ms`, `schema_version=1`. Opening an existing
  agent-work v1 database adds the receipt table without changing work states or backfilling.
  Pre-upgrade attempts can record an actual ending after upgrade. Stop old writers before
  switching versions; old code can still open the v1 database but does not write receipts.
  Other applications' `work.db` files and unknown schema versions are not migrated.
- `LeasePolicy(seconds=60, heartbeat_seconds=20)`; heartbeats only extend.
- `RetryPolicy(max_attempts=3, base_seconds=1, multiplier=2, jitter=0)`.
- `ConcurrencyPolicy(max_concurrency=2, claim_batch=1, poll_interval_seconds=1)`.
- `ZmqNotifier(endpoint="tcp://127.0.0.1:5559")`, payload only `work_id`/`queue`, `LINGER=0`.
  On Windows, `zmq.asyncio` needs a selector event loop; Proactor hosts should set
  `WindowsSelectorEventLoopPolicy` or use `asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)`.
  With `tcp://…:0`, publish once to bind, then give peers `notifier.endpoint`.

## Errors and limitations

- `WorkConflictError`: duplicate idempotency key; `LeaseLostError`: write-back no longer owns the lease.
- `StoreError`/`NotifierError` preserve the underlying cause.
- SQLite is single-writer; multi-host sharing is unsupported; the service tier must not use SQLite.
- Phase 1 does not implement Postgres/MQ, Temporal, multi-tenancy, auth, or quotas.
- If an executor swallows cancellation, the runner logs it and stops claiming new work; the lease
  is resolved by process exit or expiry.

## Relationship to adjacent packages

- `spawn-join-agent-deepagents` assembles agents and deliberately owns no database or scheduler.
- `spawn-join-personal-agent` composes this package with agent packages; HITL approvals stay
  in the host compatibility layer.
- Dependency direction: host → `agent-work`; this package depends on no LangChain, model, or agent package.

## Development and verification

```powershell
uv lock --check --directory packages/infra/agent-work
uv sync --locked --directory packages/infra/agent-work
uv run --directory packages/infra/agent-work pytest -q
```

Contract tests are parameterized over SQLite and InMemory; ZMQ tests use temporary/`inproc` endpoints.

## Layout

```text
src/spawn_join_agent_work/
  models.py policies.py protocols.py runner.py errors.py
  stores/   sqlite.py memory.py
  notify/   zmq.py
tests/      test_contract_store.py test_runner.py test_lease_and_fencing.py
            test_retry.py test_shutdown.py test_zmq_integration.py ...
```

Storage, notification, and executor concerns are separated from the public models/ports;
`stores/` and `notify/` are adapters, not additional public contracts.

## Versioning and releases

The current version is `0.0.1.dev0` and is not published to PyPI. A release is gated by the package
`uv.lock` and the PR CI 9×3 matrix; change notes live in the repository release
record rather than being copied here. Phase 1 public APIs may change with feedback.

## Ownership, versioning, and license

Maintainer: the SpawnJoin repository maintainers. The package is not published yet; version and
compatibility follow the repository release record, and Phase 1 APIs may change with feedback.
License: see [LICENSE](LICENSE) (LicenseRef-Proprietary).
