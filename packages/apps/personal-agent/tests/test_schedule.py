"""ScheduleService occurrence creation, restart, overlap, and result tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from spawn_join_personal_agent import (
    HostRecurringScheduleError,
    ScheduleKind,
    ScheduleService,
    ScheduleStore,
    WorkStatus,
    WorkStore,
)

NOW = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _every(schedules: ScheduleStore):
    return schedules.add(
        "整理周报",
        kind=ScheduleKind.EVERY,
        series_key="weekly",
        every_seconds=3600,
        timezone="UTC",
        now=NOW,
    )


def _complete(work: WorkStore, item_id: str) -> None:
    work.mark(item_id, WorkStatus.RUNNING)
    work.mark(item_id, WorkStatus.COMPLETED, result_summary="done")


def test_tick_creates_latest_occurrence_and_counts_earlier_skipped(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = _every(schedules)
        service = ScheduleService(schedules, work)
        assert service.tick(now=NOW) == []
        created = service.tick(now=datetime(2026, 1, 1, 5, 0, tzinfo=UTC))
        assert len(created) == 1
        item = created[0]
        assert item.schedule_id == schedule.id
        assert item.occurrence_index == 5
        assert item.scheduled_for == "2026-01-01T05:00:00+00:00"
        assert item.due_at == item.scheduled_for
        assert item.status is WorkStatus.QUEUED
        assert item.idempotency_key == (
            f"schedule:{schedule.id}:2026-01-01T05:00:00+00:00"
        )
        updated = schedules.get(schedule.id)
        assert updated is not None
        assert updated.skipped_count == 4
        assert updated.next_run_at == "2026-01-01T06:00:00+00:00"
        assert work.count_by_status(WorkStatus.QUEUED) == 1


def test_tick_is_idempotent_across_restart_and_coalesces_after_overlap(
    tmp_path: Path,
) -> None:
    schedules_path = tmp_path / "schedules.db"
    work_path = tmp_path / "work.db"
    with (
        ScheduleStore(schedules_path) as schedules,
        WorkStore(work_path) as work,
    ):
        schedule = _every(schedules)
        first = ScheduleService(schedules, work).tick(
            now=datetime(2026, 1, 1, 5, 0, tzinfo=UTC)
        )
        assert len(first) == 1
    with (
        ScheduleStore(schedules_path) as schedules,
        WorkStore(work_path) as work,
    ):
        service = ScheduleService(schedules, work)
        assert service.tick(now=datetime(2026, 1, 1, 5, 0, tzinfo=UTC)) == []
        # The 05:00 item is unfinished, so the 06:00 due occurrence is blocked.
        assert service.tick(now=datetime(2026, 1, 1, 6, 0, tzinfo=UTC)) == []
        current = schedules.get(schedule.id)
        assert current is not None and current.next_run_at == (
            "2026-01-01T06:00:00+00:00"
        )
        assert work.count_by_status(WorkStatus.QUEUED) == 1
        _complete(work, first[0].id)
        created = service.tick(now=datetime(2026, 1, 1, 7, 0, tzinfo=UTC))
        assert len(created) == 1
        assert created[0].scheduled_for == "2026-01-01T07:00:00+00:00"
        current = schedules.get(schedule.id)
        assert current is not None
        assert current.skipped_count == 5
        assert current.next_run_at == "2026-01-01T08:00:00+00:00"
        assert work.count_by_status(WorkStatus.COMPLETED) == 1


def test_unfinished_occurrence_blocks_second_tick_until_completed(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = _every(schedules)
        service = ScheduleService(schedules, work)
        first = service.tick(now=datetime(2026, 1, 1, 1, 0, tzinfo=UTC))
        assert len(first) == 1
        assert service.tick(now=datetime(2026, 1, 1, 2, 0, tzinfo=UTC)) == []
        assert work.count_by_status(WorkStatus.QUEUED) == 1
        _complete(work, first[0].id)
        second = service.tick(now=datetime(2026, 1, 1, 2, 0, tzinfo=UTC))
        assert len(second) == 1
        assert second[0].scheduled_for == "2026-01-01T02:00:00+00:00"
        current = schedules.get(schedule.id)
        assert current is not None and current.skipped_count == 0


@pytest.mark.parametrize(
    ("terminal", "last_status"),
    [(WorkStatus.COMPLETED, "ok"), (WorkStatus.FAILED, "error")],
    ids=["completed", "failed"],
)
def test_at_stays_enabled_without_redispatch_until_terminal(
    tmp_path: Path, terminal: WorkStatus, last_status: str
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = schedules.add(
            "一次性",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time="2026-01-01T01:00:00+00:00",
            timezone="UTC",
            now=NOW,
        )
        service = ScheduleService(schedules, work)
        assert service.tick(now=datetime(2026, 1, 1, 0, 30, tzinfo=UTC)) == []
        first = service.tick(now=datetime(2026, 1, 1, 1, 0, tzinfo=UTC))
        assert len(first) == 1
        current = schedules.get(schedule.id)
        assert current is not None
        assert current.enabled is True
        assert current.next_run_at is None
        assert service.tick(now=datetime(2026, 1, 1, 2, 0, tzinfo=UTC)) == []
        work.mark(first[0].id, WorkStatus.RUNNING)
        assert service.tick(now=datetime(2026, 1, 1, 2, 0, tzinfo=UTC)) == []
        work.mark(first[0].id, WorkStatus.WAITING_APPROVAL)
        assert service.tick(now=datetime(2026, 1, 1, 3, 0, tzinfo=UTC)) == []
        current = schedules.get(schedule.id)
        assert current is not None and current.enabled and current.last_status is None
        assert len(work.list_all()) == 1

        work.mark(first[0].id, WorkStatus.RUNNING)
        item = work.mark(first[0].id, terminal)
        service.record_terminal(item)
        assert service.tick(now=datetime(2026, 1, 1, 3, 0, tzinfo=UTC)) == []
        current = schedules.get(schedule.id)
        assert current is not None and not current.enabled
        assert current.last_status == last_status
        assert work.list_all() == [item]


@pytest.mark.parametrize(
    "before_restart", ["active", "legacy", "paused-before-advance"]
)
def test_at_recovers_terminal_writeback_after_restart(
    tmp_path: Path, before_restart: str
) -> None:
    schedules_path = tmp_path / "schedules.db"
    work_path = tmp_path / "work.db"
    due = datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
    with ScheduleStore(schedules_path) as schedules, WorkStore(work_path) as work:
        schedule = schedules.add(
            "once",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time=due.isoformat(),
            timezone="UTC",
            now=NOW,
        )
        if before_restart == "paused-before-advance":
            # Simulate an interrupted dispatch before the schedule cursor was cleared.
            item = work.accept(
                schedule.goal,
                idempotency_key=f"schedule:{schedule.id}:{schedule.anchor_at}",
                schedule_id=schedule.id,
                due_at=schedule.anchor_at,
                scheduled_for=schedule.anchor_at,
                occurrence_index=1,
            )
            schedules.pause(schedule.id)
        else:
            item = ScheduleService(schedules, work).tick(now=due)[0]
        if before_restart == "legacy":
            # Older versions turned off an at plan before a result was available.
            schedules.advance(schedule.id, next_run_at=None, enabled=False)
        work.mark(item.id, WorkStatus.RUNNING)
        terminal = work.mark(item.id, WorkStatus.FAILED, failure_category="boom")
        current = schedules.get(schedule.id)
        assert current is not None and current.last_status is None
        if before_restart == "paused-before-advance":
            assert not current.enabled and current.next_run_at == due.isoformat()

    with ScheduleStore(schedules_path) as schedules, WorkStore(work_path) as work:
        service = ScheduleService(schedules, work)
        assert service.tick(now=due) == []
        result = schedules.get(schedule.id)
        assert result is not None and not result.enabled
        assert result.last_status == "error"
        assert result.last_error == "boom"
        assert result.last_run_at == terminal.updated_at
        assert service.tick(now=due) == []
        assert schedules.get(schedule.id) == result
        assert work.list_all() == [terminal]


def test_at_reuses_work_item_if_enqueue_preceded_cursor_write(tmp_path: Path) -> None:
    due = datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = schedules.add(
            "once",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time=due.isoformat(),
            timezone="UTC",
            now=NOW,
        )
        item = work.accept(
            schedule.goal,
            idempotency_key=f"schedule:{schedule.id}:{schedule.anchor_at}",
            schedule_id=schedule.id,
            due_at=schedule.anchor_at,
            scheduled_for=schedule.anchor_at,
            occurrence_index=1,
        )
        assert ScheduleService(schedules, work).tick(now=due) == []
        current = schedules.get(schedule.id)
        assert current is not None and current.enabled and current.next_run_at is None
        assert work.list_all() == [item]


def test_cron_tick_uses_latest_due_and_occurrence_index(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = schedules.add(
            "早报",
            kind=ScheduleKind.CRON,
            series_key="morning",
            cron_expr="0 9 * * *",
            timezone="Asia/Shanghai",
            now=datetime(2026, 1, 3, 0, 0, tzinfo=UTC),
        )
        service = ScheduleService(schedules, work)
        created = service.tick(now=datetime(2026, 1, 5, 2, 0, tzinfo=UTC))
        assert len(created) == 1
        item = created[0]
        assert item.scheduled_for == "2026-01-05T01:00:00+00:00"
        assert item.occurrence_index == 3
        current = schedules.get(schedule.id)
        assert current is not None
        assert current.skipped_count == 2
        assert current.next_run_at == "2026-01-06T01:00:00+00:00"


def test_record_result_truncates_and_validates_status(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = _every(schedules)
        service = ScheduleService(schedules, work)
        now = datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
        service.tick(now=now)
        updated = service.record_result(
            schedule.id, status="ok", result="x" * 300, when=now
        )
        assert updated.last_status == "ok"
        assert updated.last_result == "x" * 200
        assert updated.last_run_at == "2026-01-01T01:00:00+00:00"
        assert updated.last_error is None
        assert schedules.get(schedule.id) == updated
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            service.record_result(schedule.id, status="unknown", when=now)


def test_deadline_and_thread_metadata_are_propagated(tmp_path: Path) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = schedules.add(
            "预算",
            kind=ScheduleKind.EVERY,
            series_key="deadline",
            every_seconds=3600,
            timezone="UTC",
            deadline_seconds=45,
            now=NOW,
        )
        item = ScheduleService(schedules, work).tick(
            now=datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
        )[0]
        assert item.deadline_seconds == 45
        assert item.thread_id is None
        assert schedules.get(schedule.id) is not None


def test_paused_schedule_does_not_create_and_resume_uses_latest_due(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = _every(schedules)
        service = ScheduleService(schedules, work)
        schedules.pause(schedule.id)
        assert service.tick(now=datetime(2026, 1, 1, 3, 0, tzinfo=UTC)) == []
        schedules.resume(schedule.id)
        created = service.tick(now=datetime(2026, 1, 1, 3, 0, tzinfo=UTC))
        assert len(created) == 1
        assert created[0].scheduled_for == "2026-01-01T03:00:00+00:00"
        current = schedules.get(schedule.id)
        assert current is not None and current.skipped_count == 2


def test_completed_existing_occurrence_is_reused_after_restart(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = _every(schedules)
        scheduled_for = "2026-01-01T01:00:00+00:00"
        existing = work.accept(
            schedule.goal,
            idempotency_key=f"schedule:{schedule.id}:{scheduled_for}",
            due_at=scheduled_for,
            schedule_id=schedule.id,
            occurrence_index=1,
            scheduled_for=scheduled_for,
        )
        _complete(work, existing.id)
        created = ScheduleService(schedules, work).tick(
            now=datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
        )
        assert len(created) == 1
        assert created[0].id == existing.id
        assert work.count_by_status(WorkStatus.COMPLETED) == 1
        current = schedules.get(schedule.id)
        assert current is not None
        assert current.next_run_at == "2026-01-01T02:00:00+00:00"


def test_stale_cursor_does_not_count_already_accepted_terminal_occurrence(
    tmp_path: Path,
) -> None:
    with (
        ScheduleStore(tmp_path / "schedules.db") as schedules,
        WorkStore(tmp_path / "work.db") as work,
    ):
        schedule = _every(schedules)
        scheduled_for = "2026-01-01T05:00:00+00:00"
        # Simulate a crash after accept(05:00) but before advance: the schedule
        # cursor is still the anchor, while the occurrence already ran.
        existing = work.accept(
            schedule.goal,
            idempotency_key=f"schedule:{schedule.id}:{scheduled_for}",
            due_at=scheduled_for,
            schedule_id=schedule.id,
            occurrence_index=5,
            scheduled_for=scheduled_for,
        )
        _complete(work, existing.id)
        current = schedules.get(schedule.id)
        assert current is not None and current.next_run_at == (
            "2026-01-01T01:00:00+00:00"
        )
        created = ScheduleService(schedules, work).tick(
            now=datetime(2026, 1, 1, 7, 0, tzinfo=UTC)
        )
        assert len(created) == 1
        assert created[0].scheduled_for == "2026-01-01T07:00:00+00:00"
        assert created[0].occurrence_index == 7
        current = schedules.get(schedule.id)
        assert current is not None
        assert current.skipped_count == 5
        assert work.count_by_status(WorkStatus.COMPLETED) == 1
        assert work.count_by_status(WorkStatus.QUEUED) == 1


def test_completed_at_cannot_resume(tmp_path: Path) -> None:
    with ScheduleStore(tmp_path / "schedules.db") as schedules:
        item = schedules.add(
            "once",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time="2026-01-01T01:00:00+00:00",
            timezone="UTC",
            now=NOW,
        )
        schedules.record_result(item.id, status="ok")
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            schedules.resume(item.id)


@pytest.mark.parametrize("interval", [1e-12, 1e-308])
def test_extremely_small_every_interval_is_stable(
    tmp_path: Path, interval: float
) -> None:
    with ScheduleStore(tmp_path / "schedules.db") as schedules:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            schedules.add(
                "too fast",
                kind=ScheduleKind.EVERY,
                series_key="too-fast",
                every_seconds=interval,
                timezone="UTC",
                now=NOW,
            )
