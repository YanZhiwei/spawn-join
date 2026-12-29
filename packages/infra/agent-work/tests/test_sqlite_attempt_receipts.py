"""Exercise the SQLite receipt log through the store's existing write API."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest

from spawn_join_agent_work import (
    AttemptReceipt,
    AttemptReceiptPage,
    AttemptReceiptPhase,
    AttemptReceiptResultCode,
    SqliteWorkStore,
    StoreError,
    WorkItem,
    WorkSpec,
    WorkState,
)

NOW = datetime(2026, 11, 22, tzinfo=UTC)
Finish = Literal["complete", "fail", "retry", "defer"]
Receipt = tuple[int, str, int, str, str, str]


@dataclass
class FrozenClock:
    value: datetime = NOW

    def now(self) -> datetime:
        return self.value


def _receipts(database: Path) -> list[Receipt]:
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute(
            "SELECT * FROM work_attempt_receipts ORDER BY sequence"
        ).fetchall()


def _execute_sql(database: Path, statement: str) -> None:
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(statement)


async def _claim(
    store: SqliteWorkStore, now: datetime, *, owner: str, limit: int = 1
) -> list[WorkItem]:
    return await store.claim(
        owner=owner,
        queues=["default"],
        namespace="default",
        limit=limit,
        lease_seconds=10,
        now=now,
    )


def _spec(key: str, *, max_attempts: int = 3, priority: int = 0) -> WorkSpec:
    return WorkSpec(
        kind="report",
        payload=b"private prompt and tool parameters",
        idempotency_key=key,
        max_attempts=max_attempts,
        priority=priority,
    )


async def _finish(
    store: SqliteWorkStore, item: WorkItem, action: Finish, now: datetime
) -> bool:
    assert item.lease is not None
    if action == "complete":
        return await store.complete(
            work_id=item.id, token=item.lease.token, summary="private summary"
        )
    if action == "defer":
        return await store.defer(
            work_id=item.id, token=item.lease.token, until=now + timedelta(minutes=1)
        )
    return await store.fail(
        work_id=item.id,
        token=item.lease.token,
        error="private error",
        retry_at=now + timedelta(minutes=1) if action == "retry" else None,
        terminal=action == "fail",
    )


@pytest.mark.parametrize(
    ("action", "max_attempts", "state", "result_code"),
    [
        ("complete", 3, WorkState.COMPLETED, "completed"),
        ("fail", 3, WorkState.FAILED, "failed"),
        ("fail", 1, WorkState.DEAD, "dead"),
        ("retry", 3, WorkState.QUEUED, "retry_scheduled"),
        ("retry", 1, WorkState.DEAD, "dead"),
        ("defer", 3, WorkState.WAITING, "deferred"),
    ],
)
def test_receipts_contain_only_attempt_metadata(
    tmp_path: Path,
    action: Finish,
    max_attempts: int,
    state: WorkState,
    result_code: str,
) -> None:
    database = tmp_path / "work.db"
    clock = FrozenClock()
    store = SqliteWorkStore(database, clock=clock)

    async def scenario() -> str:
        queued = await store.enqueue(_spec("receipt", max_attempts=max_attempts))
        assert _receipts(database) == []
        (claimed,) = await _claim(store, NOW, owner="worker")
        assert claimed.id == queued.id
        assert claimed.lease is not None
        assert await store.heartbeat(
            work_id=claimed.id,
            token=claimed.lease.token,
            lease_until=NOW + timedelta(seconds=20),
        )
        clock.value += timedelta(seconds=1)
        assert await _finish(store, claimed, action, clock.value)
        finished = await store.get(claimed.id)
        assert finished is not None and finished.state is state
        if action == "defer":
            assert await store.resume(claimed.id)
            assert await store.cancel(claimed.id)
        return claimed.id

    work_id = asyncio.run(scenario())
    assert _receipts(database) == [
        (1, work_id, 1, "claim", NOW.isoformat(), "claimed"),
        (2, work_id, 1, "finish", clock.value.isoformat(), result_code),
    ]


@pytest.mark.parametrize("action", ["complete", "fail", "retry", "defer"])
def test_expiration_rejects_writes_before_and_after_takeover(
    tmp_path: Path, action: Finish
) -> None:
    database = tmp_path / "work.db"
    clock = FrozenClock()
    store = SqliteWorkStore(database, clock=clock)
    other = SqliteWorkStore(database, clock=clock)

    async def scenario() -> str:
        await store.enqueue(_spec("takeover"))
        (previous,) = await _claim(store, NOW, owner="previous")
        assert previous.lease is not None
        clock.value = previous.lease.until

        assert not await _finish(store, previous, action, clock.value)
        assert await store.get(previous.id) == previous
        assert _receipts(database) == [
            (1, previous.id, 1, "claim", NOW.isoformat(), "claimed")
        ]

        (current,) = await _claim(other, clock.value, owner="current")
        assert current.attempts == 2
        assert not await _finish(store, previous, action, clock.value)
        assert await store.get(current.id) == current
        assert await _finish(other, current, "complete", clock.value)
        return current.id

    work_id = asyncio.run(scenario())
    assert _receipts(database) == [
        (1, work_id, 1, "claim", NOW.isoformat(), "claimed"),
        (2, work_id, 2, "claim", clock.value.isoformat(), "claimed"),
        (3, work_id, 2, "finish", clock.value.isoformat(), "completed"),
    ]


def test_concurrent_claim_and_repeated_completion_have_one_receipt_each(
    tmp_path: Path,
) -> None:
    database = tmp_path / "work.db"
    clock = FrozenClock()
    first = SqliteWorkStore(database, clock=clock)
    second = SqliteWorkStore(database, clock=clock)

    async def scenario() -> str:
        queued = await first.enqueue(_spec("one-winner"))
        left, right = await asyncio.gather(
            _claim(first, NOW, owner="first"),
            _claim(second, NOW, owner="second"),
        )
        (claimed,) = left + right
        assert claimed.id == queued.id
        completed = await asyncio.gather(
            _finish(first, claimed, "complete", NOW),
            _finish(second, claimed, "complete", NOW),
        )
        assert sorted(completed) == [False, True]
        assert not await _finish(first, claimed, "complete", NOW)
        return claimed.id

    work_id = asyncio.run(scenario())
    assert _receipts(database) == [
        (1, work_id, 1, "claim", NOW.isoformat(), "claimed"),
        (2, work_id, 1, "finish", NOW.isoformat(), "completed"),
    ]


def test_claim_batch_rolls_back_when_second_receipt_fails(tmp_path: Path) -> None:
    database = tmp_path / "work.db"
    store = SqliteWorkStore(database, clock=FrozenClock())
    _execute_sql(
        database,
        """
        CREATE TRIGGER reject_second_receipt BEFORE INSERT ON work_attempt_receipts
        WHEN EXISTS (SELECT 1 FROM work_attempt_receipts)
        BEGIN
            SELECT RAISE(ABORT, 'receipt write rejected');
        END;
        """,
    )

    async def scenario() -> None:
        first = await store.enqueue(_spec("first", priority=2))
        second = await store.enqueue(_spec("second", priority=1))
        with pytest.raises(StoreError, match="failed to claim") as error:
            await _claim(store, NOW, owner="worker", limit=2)
        assert isinstance(error.value.__cause__, sqlite3.IntegrityError)
        assert await store.get(first.id) == first
        assert await store.get(second.id) == second
        assert _receipts(database) == []

        _execute_sql(database, "DROP TRIGGER reject_second_receipt;")
        claimed = await _claim(store, NOW, owner="worker", limit=2)
        assert [(item.id, item.attempts) for item in claimed] == [
            (first.id, 1),
            (second.id, 1),
        ]
        assert _receipts(database) == [
            (1, first.id, 1, "claim", NOW.isoformat(), "claimed"),
            (2, second.id, 1, "claim", NOW.isoformat(), "claimed"),
        ]

    asyncio.run(scenario())


def test_completion_rolls_back_when_receipt_write_fails(tmp_path: Path) -> None:
    database = tmp_path / "work.db"
    store = SqliteWorkStore(database, clock=FrozenClock())
    _execute_sql(
        database,
        """
        CREATE TRIGGER reject_finish_receipt BEFORE INSERT ON work_attempt_receipts
        WHEN NEW.phase = 'finish'
        BEGIN
            SELECT RAISE(ABORT, 'receipt write rejected');
        END;
        """,
    )

    async def scenario() -> None:
        await store.enqueue(_spec("rollback"))
        (claimed,) = await _claim(store, NOW, owner="worker")
        before = _receipts(database)
        with pytest.raises(StoreError, match="failed to complete") as error:
            await _finish(store, claimed, "complete", NOW)
        assert isinstance(error.value.__cause__, sqlite3.IntegrityError)
        assert await store.get(claimed.id) == claimed
        assert _receipts(database) == before

        _execute_sql(database, "DROP TRIGGER reject_finish_receipt;")
        assert await _finish(store, claimed, "complete", NOW)
        assert _receipts(database) == before + [
            (2, claimed.id, 1, "finish", NOW.isoformat(), "completed")
        ]

    asyncio.run(scenario())


def test_open_legacy_database_preserves_state_without_backfilling(
    tmp_path: Path,
) -> None:
    database = tmp_path / "work.db"
    _execute_sql(
        database,
        """
        CREATE TABLE schema_version (version INTEGER NOT NULL);
        INSERT INTO schema_version VALUES (1);
        CREATE TABLE work_items (
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload BLOB NOT NULL,
          idempotency_key TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
          queue TEXT NOT NULL DEFAULT 'default',
          namespace TEXT NOT NULL DEFAULT 'default',
          priority INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
          max_attempts INTEGER NOT NULL, available_at TEXT NOT NULL,
          deadline_seconds REAL, lease_owner TEXT, lease_token TEXT, lease_until TEXT,
          last_error TEXT, result TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          completed_at TEXT
        );
        INSERT INTO work_items (
          id, kind, payload, idempotency_key, state, attempts, max_attempts,
          available_at, lease_owner, lease_token, lease_until, created_at, updated_at
        ) VALUES (
          'legacy-active', 'report', X'7B7D', 'legacy-active-key', 'running', 2, 3,
          '2026-11-22T00:00:00+00:00', 'old-worker', 'legacy-token',
          '2026-11-22T00:00:10+00:00', '2026-11-22T00:00:00+00:00',
          '2026-11-22T00:00:00+00:00'
        );
        INSERT INTO work_items (
          id, kind, payload, idempotency_key, state, attempts, max_attempts,
          available_at, created_at, updated_at, completed_at, result
        ) VALUES (
          'legacy-done', 'report', X'7B7D', 'legacy-done-key', 'completed', 1, 3,
          '2026-11-22T00:00:00+00:00', '2026-11-22T00:00:00+00:00',
          '2026-11-22T00:00:00+00:00', '2026-11-22T00:00:00+00:00', 'old result'
        );
        """,
    )
    store = SqliteWorkStore(database, clock=FrozenClock())

    async def scenario() -> None:
        active = await store.get("legacy-active")
        assert active is not None and active.lease is not None
        assert active.state is WorkState.RUNNING
        assert active.lease.owner == "old-worker"
        assert active.attempts == 2
        done = await store.get("legacy-done")
        assert done is not None and done.state is WorkState.COMPLETED
        assert done.result == "old result"
        assert _receipts(database) == []
        assert await store.read_attempt_receipts(work_id=done.id) == AttemptReceiptPage(
            (), None
        )
        assert await _finish(store, active, "complete", NOW)
        page = await store.read_attempt_receipts(work_id=active.id)
        assert page == AttemptReceiptPage(
            (
                AttemptReceipt(
                    active.id,
                    2,
                    1,
                    AttemptReceiptPhase.FINISH,
                    NOW,
                    AttemptReceiptResultCode.COMPLETED,
                ),
            ),
            None,
        )

    asyncio.run(scenario())
    SqliteWorkStore(database, clock=FrozenClock())
    assert _receipts(database) == [
        (1, "legacy-active", 2, "finish", NOW.isoformat(), "completed")
    ]


def test_prune_removes_receipts_without_reusing_their_sequence(tmp_path: Path) -> None:
    database = tmp_path / "work.db"
    clock = FrozenClock()
    store = SqliteWorkStore(database, clock=clock)

    async def scenario() -> str:
        await store.enqueue(_spec("old"))
        (old,) = await _claim(store, NOW, owner="worker")
        assert await _finish(store, old, "complete", NOW)
        clock.value += timedelta(days=2)
        assert await store.prune(before=NOW + timedelta(days=1)) == 1
        assert _receipts(database) == []

        new = await store.enqueue(_spec("new"))
        assert [
            item.id for item in await _claim(store, clock.value, owner="worker")
        ] == [new.id]
        return new.id

    work_id = asyncio.run(scenario())
    assert _receipts(database) == [
        (3, work_id, 1, "claim", clock.value.isoformat(), "claimed")
    ]
