"""due 调度器的离线测试：拾取、约束、取消、恢复。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from spawn_join_personal_agent import (
    HostSchedulingError,
    ScheduleKind,
    Scheduler,
    ScheduleService,
    ScheduleStore,
    WorkItem,
    WorkStatus,
    WorkStore,
)


def _open_store(tmp_path: Path) -> WorkStore:
    return WorkStore(tmp_path / "work.db")


def test_due_items_execute_and_bound_concurrency(tmp_path: Path) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            for index in range(4):
                store.accept(f"任务{index}", idempotency_key=f"key-{index}")

            active = 0
            peak = 0

            async def execute(item: WorkItem) -> None:
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.02)
                store.mark(item.id, WorkStatus.COMPLETED)
                active -= 1

            scheduler = Scheduler(store, max_concurrency=2)
            outcomes = await scheduler.run_due(execute)

            assert len(outcomes) == 4
            assert peak <= 2
            assert all(o.status is WorkStatus.COMPLETED for o in outcomes)
            assert store.count_by_status(WorkStatus.COMPLETED) == 4

    asyncio.run(scenario())


def test_future_due_items_are_skipped(tmp_path: Path) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            due = store.accept("到期任务", idempotency_key="key-due")
            later = store.accept(
                "未来任务",
                idempotency_key="key-later",
                due_at="2099-01-01T00:00:00+00:00",
            )

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED)

            scheduler = Scheduler(store, max_concurrency=1)
            outcomes = await scheduler.run_due(execute)

            assert [o.id for o in outcomes] == [due.id]
            assert store.get(later.id) == later

    asyncio.run(scenario())


def test_scheduler_preserves_schedule_metadata(tmp_path: Path) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            item = store.accept(
                "计划任务",
                idempotency_key="schedule:s1:2026-12-06T09:00:00+00:00",
                thread_id="thread-s1",
                schedule_id="s1",
                occurrence_index=2,
                scheduled_for="2026-12-06T09:00:00+00:00",
            )

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED)

            outcomes = await Scheduler(store, max_concurrency=1).run_due(execute)

            assert len(outcomes) == 1
            outcome = outcomes[0]
            assert outcome.thread_id == "thread-s1"
            assert outcome.schedule_id == "s1"
            assert outcome.occurrence_index == 2
            assert outcome.scheduled_for == "2026-12-06T09:00:00+00:00"
            assert store.get(item.id) == outcome

    asyncio.run(scenario())


def test_executor_return_with_persisted_outcome_is_kept(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            item = store.accept("任务A", idempotency_key="key-1")

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED, result_summary="ok")

            scheduler = Scheduler(store, max_concurrency=1)
            outcomes = await scheduler.run_due(execute)

            assert len(outcomes) == 1
            assert outcomes[0].status is WorkStatus.COMPLETED
            assert outcomes[0].attempts == 1
            assert store.get(item.id) == outcomes[0]

    asyncio.run(scenario())


def test_executor_incomplete_marks_failed(tmp_path: Path) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            store.accept("任务A", idempotency_key="key-1")

            async def execute(item: WorkItem) -> None:
                del item  # returns without persisting any outcome

            scheduler = Scheduler(store, max_concurrency=1)
            outcomes = await scheduler.run_due(execute)

            assert outcomes[0].status is WorkStatus.FAILED
            assert outcomes[0].failure_category == "executor_incomplete"

    asyncio.run(scenario())


def test_executor_exception_marks_failed_with_category(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            store.accept("任务A", idempotency_key="key-1")
            store.accept("任务B", idempotency_key="key-2")

            async def execute(item: WorkItem) -> None:
                if item.idempotency_key == "key-1":
                    msg = "boom"
                    raise ValueError(msg)
                store.mark(item.id, WorkStatus.COMPLETED)

            scheduler = Scheduler(store, max_concurrency=2)
            outcomes = await scheduler.run_due(execute)

            by_key = {o.idempotency_key: o for o in outcomes}
            assert by_key["key-1"].status is WorkStatus.FAILED
            assert by_key["key-1"].failure_category == "ValueError"
            assert by_key["key-2"].status is WorkStatus.COMPLETED

    asyncio.run(scenario())


def test_deadline_expiry_marks_failed_and_releases_slot(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            store.accept("慢任务", idempotency_key="key-slow")
            store.accept("快任务", idempotency_key="key-fast")

            async def execute(item: WorkItem) -> None:
                if item.idempotency_key == "key-slow":
                    await asyncio.sleep(0.5)
                store.mark(item.id, WorkStatus.COMPLETED)

            scheduler = Scheduler(store, max_concurrency=1, deadline_seconds=0.05)
            outcomes = await scheduler.run_due(execute)

            by_key = {o.idempotency_key: o for o in outcomes}
            assert by_key["key-slow"].status is WorkStatus.FAILED
            assert by_key["key-slow"].failure_category == "deadline"
            assert by_key["key-fast"].status is WorkStatus.COMPLETED

    asyncio.run(scenario())


def test_parent_cancellation_requeues_and_propagates(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            item = store.accept("阻塞任务", idempotency_key="key-1")

            started = asyncio.Event()

            async def execute(item: WorkItem) -> None:
                started.set()
                await asyncio.Event().wait()

            scheduler = Scheduler(store, max_concurrency=1)
            task = asyncio.create_task(scheduler.run_due(execute))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            recovered = store.get(item.id)
            assert recovered is not None
            assert recovered.status is WorkStatus.QUEUED
            assert recovered.attempts == 1

    asyncio.run(scenario())


def test_recover_interrupted_requeues_running_exactly_once(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            first = store.accept("中断A", idempotency_key="key-a")
            second = store.accept("中断B", idempotency_key="key-b")
            store.mark(first.id, WorkStatus.RUNNING)
            store.mark(second.id, WorkStatus.RUNNING)
            waiting = store.accept("待审批", idempotency_key="key-w")
            store.mark(waiting.id, WorkStatus.RUNNING)
            waiting_item = store.mark(waiting.id, WorkStatus.WAITING_APPROVAL)

            scheduler = Scheduler(store, max_concurrency=1)
            requeued = await scheduler.recover_interrupted()

            assert {item.id for item in requeued} == {first.id, second.id}
            assert all(o.status is WorkStatus.QUEUED for o in requeued)
            assert await scheduler.recover_interrupted() == []

            executed: list[str] = []

            async def execute(item: WorkItem) -> None:
                executed.append(item.id)
                store.mark(item.id, WorkStatus.COMPLETED)

            outcomes = await scheduler.run_due(execute)

            assert sorted(executed) == sorted([first.id, second.id])
            assert all(o.status is WorkStatus.COMPLETED for o in outcomes)
            assert store.get(waiting.id) == waiting_item

    asyncio.run(scenario())


def test_scheduler_rejects_invalid_bounds(tmp_path: Path) -> None:
    with _open_store(tmp_path) as store:
        with pytest.raises(HostSchedulingError, match="max_concurrency"):
            Scheduler(store, max_concurrency=0)
        with pytest.raises(HostSchedulingError, match="deadline_seconds"):
            Scheduler(store, max_concurrency=1, deadline_seconds=0.0)


def test_waiting_approval_items_are_not_picked(tmp_path: Path) -> None:
    async def scenario() -> None:
        with _open_store(tmp_path) as store:
            waiting = store.accept("待审批", idempotency_key="key-w")
            store.mark(waiting.id, WorkStatus.RUNNING)
            waiting_item = store.mark(waiting.id, WorkStatus.WAITING_APPROVAL)

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED)

            scheduler = Scheduler(store, max_concurrency=1)
            outcomes = await scheduler.run_due(execute)

            assert outcomes == []
            assert store.get(waiting.id) == waiting_item

    asyncio.run(scenario())


def test_scheduled_occurrence_runs_and_records_ok(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            schedule = schedules.add(
                "计划任务",
                kind=ScheduleKind.EVERY,
                series_key="scheduled",
                every_seconds=3600,
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED, result_summary="scheduled ok")

            service = ScheduleService(schedules, store)
            scheduler = Scheduler(store, max_concurrency=1, schedule_service=service)
            outcomes = await scheduler.run_due(execute, now="2026-01-01T01:00:00+00:00")

            assert len(outcomes) == 1
            assert outcomes[0].schedule_id == schedule.id
            updated = schedules.get(schedule.id)
            assert updated is not None
            assert updated.last_status == "ok"
            assert updated.last_result == "scheduled ok"
            assert updated.last_run_at is not None
            recorded = datetime.fromisoformat(updated.last_run_at)
            assert recorded >= datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
            assert recorded <= datetime.now(UTC)
            assert updated.next_run_at == "2026-01-01T02:00:00+00:00"

    asyncio.run(scenario())


def test_schedule_integration_normalizes_non_utc_now(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            schedules.add(
                "时区任务",
                kind=ScheduleKind.EVERY,
                series_key="offset",
                every_seconds=3600,
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED)

            outcomes = await Scheduler(
                store,
                max_concurrency=1,
                schedule_service=ScheduleService(schedules, store),
            ).run_due(execute, now="2026-01-01T09:00:00+08:00")
            assert len(outcomes) == 1
            assert outcomes[0].scheduled_for == "2026-01-01T01:00:00+00:00"

    asyncio.run(scenario())


def test_scheduled_failure_records_error_and_keeps_next_run(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            schedule = schedules.add(
                "失败任务",
                kind=ScheduleKind.CRON,
                series_key="failing",
                cron_expr="0 * * * *",
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )

            async def execute(item: WorkItem) -> None:
                raise RuntimeError("boom")

            service = ScheduleService(schedules, store)
            outcomes = await Scheduler(
                store, max_concurrency=1, schedule_service=service
            ).run_due(execute, now="2026-01-01T01:00:00+00:00")

            assert len(outcomes) == 1
            assert outcomes[0].status is WorkStatus.FAILED
            updated = schedules.get(schedule.id)
            assert updated is not None
            assert updated.last_status == "error"
            assert updated.last_error == "RuntimeError"
            assert updated.next_run_at == "2026-01-01T02:00:00+00:00"

    asyncio.run(scenario())


def test_cancelled_scheduled_occurrence_records_skipped(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            schedule = schedules.add(
                "取消任务",
                kind=ScheduleKind.EVERY,
                series_key="cancelled",
                every_seconds=3600,
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )

            async def execute(item: WorkItem) -> None:
                store.mark(
                    item.id, WorkStatus.CANCELLED, failure_category="user_cancel"
                )

            outcomes = await Scheduler(
                store,
                max_concurrency=1,
                schedule_service=ScheduleService(schedules, store),
            ).run_due(execute, now="2026-01-01T01:00:00+00:00")

            assert outcomes[0].status is WorkStatus.CANCELLED
            updated = schedules.get(schedule.id)
            assert updated is not None
            assert updated.last_status == "skipped"

    asyncio.run(scenario())


def test_removed_schedule_does_not_fail_running_occurrence(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            schedule = schedules.add(
                "移除任务",
                kind=ScheduleKind.EVERY,
                series_key="removed",
                every_seconds=3600,
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )
            service = ScheduleService(schedules, store)
            service.tick(now=datetime(2026, 1, 1, 1, 0, tzinfo=UTC))
            assert schedules.remove(schedule.id) is True

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED, result_summary="done")

            outcomes = await Scheduler(
                store, max_concurrency=1, schedule_service=service
            ).run_due(execute, now="2026-01-01T01:00:00+00:00")
            assert len(outcomes) == 1
            assert outcomes[0].status is WorkStatus.COMPLETED

    asyncio.run(scenario())


def test_parent_cancellation_records_completed_sibling(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            fast = schedules.add(
                "快速任务",
                kind=ScheduleKind.EVERY,
                series_key="fast",
                every_seconds=3600,
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )
            slow = schedules.add(
                "慢速任务",
                kind=ScheduleKind.EVERY,
                series_key="slow",
                every_seconds=3600,
                timezone="UTC",
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )
            fast_done = asyncio.Event()
            slow_started = asyncio.Event()

            async def execute(item: WorkItem) -> None:
                if item.schedule_id == fast.id:
                    store.mark(item.id, WorkStatus.COMPLETED, result_summary="fast")
                    fast_done.set()
                else:
                    slow_started.set()
                    await asyncio.Event().wait()

            scheduler = Scheduler(
                store,
                max_concurrency=2,
                schedule_service=ScheduleService(schedules, store),
            )
            task = asyncio.create_task(
                scheduler.run_due(execute, now="2026-01-01T01:00:00+00:00")
            )
            await asyncio.wait_for(fast_done.wait(), timeout=5)
            await asyncio.wait_for(slow_started.wait(), timeout=5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            recorded = schedules.get(fast.id)
            assert recorded is not None and recorded.last_status == "ok"
            interrupted = schedules.get(slow.id)
            assert interrupted is not None and interrupted.last_status is None
            queued = [item for item in store.list_all() if item.schedule_id == slow.id]
            assert len(queued) == 1
            assert queued[0].status is WorkStatus.QUEUED

    asyncio.run(scenario())


def test_schedule_deadline_is_enforced_per_occurrence(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):
            schedule = schedules.add(
                "限时任务",
                kind=ScheduleKind.EVERY,
                series_key="deadline",
                every_seconds=3600,
                timezone="UTC",
                deadline_seconds=0.05,
                now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            )

            async def execute(item: WorkItem) -> None:
                await asyncio.sleep(0.2)
                store.mark(item.id, WorkStatus.COMPLETED)

            outcomes = await Scheduler(
                store,
                max_concurrency=1,
                schedule_service=ScheduleService(schedules, store),
            ).run_due(execute, now="2026-01-01T01:00:00+00:00")

            assert outcomes[0].status is WorkStatus.FAILED
            assert outcomes[0].failure_category == "deadline"
            updated = schedules.get(schedule.id)
            assert updated is not None
            assert updated.last_status == "error"
            assert updated.last_error == "deadline"

    asyncio.run(scenario())


def test_schedule_integration_rejects_naive_now(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            ScheduleStore(tmp_path / "schedules.db") as schedules,
            WorkStore(tmp_path / "work.db") as store,
        ):

            async def execute(item: WorkItem) -> None:
                store.mark(item.id, WorkStatus.COMPLETED)

            scheduler = Scheduler(
                store,
                max_concurrency=1,
                schedule_service=ScheduleService(schedules, store),
            )
            with pytest.raises(HostSchedulingError, match="timezone"):
                await scheduler.run_due(execute, now="2026-01-01T01:00:00")

    asyncio.run(scenario())
