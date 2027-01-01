"""Public receipt pagination over real, temporary SQLite stores."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from spawn_join_agent_work import (
    AttemptReceiptCursor,
    AttemptReceiptPage,
    AttemptReceiptPhase,
    AttemptReceiptReader,
    AttemptReceiptResultCode,
    AttemptReceiptUnsupportedError,
    InMemoryWorkStore,
    SqliteWorkStore,
    WorkConfigurationError,
    WorkItem,
    WorkNotFoundError,
    WorkOutcome,
    WorkResult,
    WorkRunner,
    WorkSpec,
    WorkStore,
    require_attempt_receipt_reader,
)

NOW = datetime(2026, 12, 29, tzinfo=UTC)


class FrozenClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


async def _claim(store: SqliteWorkStore, queue: str) -> WorkItem:
    (item,) = await store.claim(
        owner="paging-worker",
        queues=[queue],
        namespace="default",
        limit=1,
        lease_seconds=10,
        now=NOW,
    )
    return item


async def _schedule_retry(store: SqliteWorkStore) -> None:
    item = await _claim(store, "default")
    assert item.lease is not None
    assert await store.fail(
        work_id=item.id,
        token=item.lease.token,
        error="private error",
        retry_at=NOW,
        terminal=False,
    )


async def _complete_attempt(store: SqliteWorkStore) -> None:
    item = await _claim(store, "default")
    assert item.lease is not None
    assert await store.complete(
        work_id=item.id, token=item.lease.token, summary="private summary"
    )


def test_pages_resume_after_reopen_without_mixing_work_items(tmp_path: Path) -> None:
    database = tmp_path / "work.db"
    clock = FrozenClock(NOW)

    async def scenario() -> None:
        store = SqliteWorkStore(database, clock=clock)
        item = await store.enqueue(WorkSpec("example", b"prompt", "target"))
        await store.enqueue(WorkSpec("example", b"other", "other", queue="other"))
        await _schedule_retry(store)
        unrelated = await _claim(store, "other")
        await _complete_attempt(store)

        first = await store.read_attempt_receipts(work_id=item.id, limit=1)
        assert first.next_cursor == AttemptReceiptCursor(item.id, 1, 1)
        reader = require_attempt_receipt_reader(SqliteWorkStore(database, clock=clock))
        pages = [first]
        for _ in range(3):
            cursor = pages[-1].next_cursor
            assert cursor is not None
            pages.append(
                await reader.read_attempt_receipts(
                    work_id=item.id, limit=1, cursor=cursor
                )
            )
        assert pages[-1].next_cursor is None
        assert all(len(page.receipts) == 1 for page in pages)
        receipts = [receipt for page in pages for receipt in page.receipts]
        assert {receipt.work_id for receipt in receipts} == {item.id}
        assert [
            (receipt.attempt_no, receipt.sequence, receipt.result_code)
            for receipt in receipts
        ] == [
            (1, 1, AttemptReceiptResultCode.CLAIMED),
            (1, 2, AttemptReceiptResultCode.RETRY_SCHEDULED),
            (2, 4, AttemptReceiptResultCode.CLAIMED),
            (2, 5, AttemptReceiptResultCode.COMPLETED),
        ]
        assert await reader.read_attempt_receipts(work_id=item.id, limit=1) == first
        with pytest.raises(WorkConfigurationError, match="does not match work_id"):
            await reader.read_attempt_receipts(
                work_id=unrelated.id, cursor=first.next_cursor
            )
        with pytest.raises(
            WorkConfigurationError, match="receipt no longer exists or is invalid"
        ):
            await reader.read_attempt_receipts(
                work_id=item.id, cursor=AttemptReceiptCursor(item.id, 1, 3)
            )

    asyncio.run(scenario())


def test_cursor_observes_commits_after_its_anchor(tmp_path: Path) -> None:
    database = tmp_path / "work.db"
    clock = FrozenClock(NOW)
    reader = SqliteWorkStore(database, clock=clock)
    writer = SqliteWorkStore(database, clock=clock)

    async def scenario() -> None:
        item = await writer.enqueue(WorkSpec("example", b"prompt", "live"))
        await _schedule_retry(writer)
        first = await reader.read_attempt_receipts(work_id=item.id, limit=1)
        cursor = first.next_cursor
        assert cursor is not None

        during, _ = await asyncio.gather(
            reader.read_attempt_receipts(work_id=item.id, cursor=cursor),
            _complete_attempt(writer),
        )
        after = await reader.read_attempt_receipts(work_id=item.id, cursor=cursor)
        assert during.receipts
        assert during.receipts == after.receipts[: len(during.receipts)]
        result_codes = [
            receipt.result_code for receipt in (*first.receipts, *after.receipts)
        ]
        assert result_codes == [
            AttemptReceiptResultCode.CLAIMED,
            AttemptReceiptResultCode.RETRY_SCHEDULED,
            AttemptReceiptResultCode.CLAIMED,
            AttemptReceiptResultCode.COMPLETED,
        ]
        assert after.next_cursor is None

    asyncio.run(scenario())


def test_page_has_a_default_and_a_hard_limit(tmp_path: Path) -> None:
    store = SqliteWorkStore(tmp_path / "work.db", clock=FrozenClock(NOW))

    async def scenario() -> None:
        item = await store.enqueue(
            WorkSpec("example", b"prompt", "many", max_attempts=52)
        )
        for _ in range(51):
            await _schedule_retry(store)
        default = await store.read_attempt_receipts(work_id=item.id)
        maximum = await store.read_attempt_receipts(work_id=item.id, limit=100)
        assert len(default.receipts) == 50
        assert default.next_cursor == AttemptReceiptCursor(item.id, 25, 50)
        assert len(maximum.receipts) == 100
        assert maximum.next_cursor == AttemptReceiptCursor(item.id, 50, 100)

        final = await store.read_attempt_receipts(
            work_id=item.id, limit=2, cursor=maximum.next_cursor
        )
        assert [receipt.sequence for receipt in final.receipts] == [101, 102]
        assert final.next_cursor is None

    asyncio.run(scenario())


@pytest.mark.parametrize("limit", [0, -1, 101, True, 1.5, "1"])
def test_invalid_limits_are_rejected(tmp_path: Path, limit: object) -> None:
    store = SqliteWorkStore(tmp_path / "work.db")
    with pytest.raises(WorkConfigurationError, match="limit"):
        asyncio.run(store.read_attempt_receipts(work_id="work", limit=cast(int, limit)))


@pytest.mark.parametrize(
    ("attempt_no", "sequence"), [(0, 1), (1, -1), (1, 1 << 63), (True, 1), (1, "2")]
)
def test_invalid_cursor_fields_are_rejected(
    attempt_no: object, sequence: object
) -> None:
    with pytest.raises(WorkConfigurationError, match="cursor"):
        AttemptReceiptCursor("work", cast(int, attempt_no), cast(int, sequence))


def test_invalid_filter_and_cursor_type_are_not_empty_history(tmp_path: Path) -> None:
    store = SqliteWorkStore(tmp_path / "work.db")
    with pytest.raises(WorkConfigurationError, match="work_id"):
        asyncio.run(store.read_attempt_receipts(work_id=" "))
    with pytest.raises(WorkConfigurationError, match="cursor"):
        asyncio.run(
            store.read_attempt_receipts(
                work_id="work", cursor=cast(AttemptReceiptCursor, "not a cursor")
            )
        )


def test_unknown_work_and_pruned_cursor_are_reported_separately(tmp_path: Path) -> None:
    clock = FrozenClock(NOW)
    store = SqliteWorkStore(tmp_path / "work.db", clock=clock)

    async def scenario() -> None:
        item = await store.enqueue(WorkSpec("example", b"prompt", "prune"))
        assert await store.read_attempt_receipts(work_id=item.id) == AttemptReceiptPage(
            (), None
        )
        await _complete_attempt(store)
        first = await store.read_attempt_receipts(work_id=item.id, limit=1)
        assert first.next_cursor is not None
        clock.value += timedelta(days=2)
        assert await store.prune(before=NOW + timedelta(days=1)) == 1
        with pytest.raises(WorkNotFoundError, match="work item does not exist"):
            await store.read_attempt_receipts(work_id=item.id)
        with pytest.raises(WorkConfigurationError, match="cursor"):
            await store.read_attempt_receipts(work_id=item.id, cursor=first.next_cursor)

    asyncio.run(scenario())


def test_optional_reader_is_not_required_by_work_store() -> None:
    store: WorkStore = InMemoryWorkStore()
    assert not isinstance(store, AttemptReceiptReader)
    with pytest.raises(AttemptReceiptUnsupportedError, match="does not support"):
        require_attempt_receipt_reader(store)


def test_plain_runner_reads_only_metadata_without_a_notifier(tmp_path: Path) -> None:
    clock = FrozenClock(NOW)
    database = tmp_path / "work.db"
    store: WorkStore = SqliteWorkStore(database, clock=clock)
    payload = b"private prompt and tool parameters"

    async def executor(item: WorkItem) -> WorkResult:
        assert item.spec.payload == payload
        return WorkResult(outcome=WorkOutcome.SUCCESS, summary="private summary")

    async def scenario() -> None:
        item = await store.enqueue(WorkSpec("example", payload, "private key"))
        runner = WorkRunner(store, executor, clock=clock)
        assert await runner.run_once() == 1

        reader = require_attempt_receipt_reader(store)
        page = await reader.read_attempt_receipts(work_id=item.id)
        assert page.next_cursor is None
        assert [asdict(receipt) for receipt in page.receipts] == [
            {
                "work_id": item.id,
                "attempt_no": 1,
                "sequence": sequence,
                "phase": phase,
                "recorded_at": NOW,
                "result_code": result_code,
            }
            for sequence, phase, result_code in [
                (1, AttemptReceiptPhase.CLAIM, AttemptReceiptResultCode.CLAIMED),
                (2, AttemptReceiptPhase.FINISH, AttemptReceiptResultCode.COMPLETED),
            ]
        ]

    asyncio.run(scenario())
