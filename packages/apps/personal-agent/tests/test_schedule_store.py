"""ScheduleStore、时区解析与 at/every/cron 时间计算的离线测试。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from spawn_join_personal_agent import (
    ScheduleKind,
    ScheduleService,
    ScheduleStore,
    WorkStatus,
    WorkStore,
)
from spawn_join_personal_agent import schedule as schedule_module
from spawn_join_personal_agent.errors import HostRecurringScheduleError

NOW = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _store(tmp_path: Path) -> ScheduleStore:
    return ScheduleStore(tmp_path / "schedules.db")


def _add_every(
    store: ScheduleStore,
    *,
    key: str = "series",
    now: datetime = NOW,
    interval: float = 3600,
    timezone: str | None = "Asia/Shanghai",
):
    return store.add(
        "整理周报",
        kind=ScheduleKind.EVERY,
        series_key=key,
        every_seconds=interval,
        timezone=timezone,
        now=now,
    )


def test_add_every_persists_schema_fields_and_duplicate_rejects(
    tmp_path: Path,
) -> None:
    db = tmp_path / "schedules.db"
    with ScheduleStore(db) as store:
        item = _add_every(store, key="weekly-report")
        assert item.kind is ScheduleKind.EVERY
        assert item.timezone == "Asia/Shanghai"
        assert item.anchor_at == "2026-01-01T01:00:00+00:00"
        assert item.next_run_at == item.anchor_at
        assert item.enabled is True
        assert item.every_seconds == 3600
        assert item.at_time is None and item.cron_expr is None
        assert store.get(item.id) == item
        assert store.get_by_series_key("weekly-report") == item
        assert store.list_all() == [item]
        with pytest.raises(HostRecurringScheduleError, match="schedule_duplicate"):
            _add_every(store, key="weekly-report")

    with sqlite3.connect(db) as connection:
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(schedules)")
        }
        indexes = {
            str(row[1]) for row in connection.execute("PRAGMA index_list(schedules)")
        }
    assert {
        "series_key",
        "kind",
        "timezone",
        "anchor_at",
        "next_run_at",
        "enabled",
        "last_status",
        "skipped_count",
    } <= columns
    assert "idx_schedules_due" in indexes


def test_pause_resume_remove_are_idempotent_and_keep_next_run(
    tmp_path: Path,
) -> None:
    with _store(tmp_path) as store:
        item = _add_every(store)
        paused = store.pause(item.id)
        assert paused.enabled is False
        assert paused.next_run_at == item.next_run_at
        assert store.pause(item.id) == paused
        assert store.list_enabled() == []
        resumed = store.resume(item.id)
        assert resumed.enabled is True
        assert resumed.next_run_at == item.next_run_at
        assert store.resume(item.id) == resumed
        assert store.remove(item.id) is True
        assert store.remove(item.id) is False
        assert store.get(item.id) is None
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.pause(item.id)


@pytest.mark.parametrize("kind", [ScheduleKind.EVERY, ScheduleKind.CRON])
def test_recurring_result_keeps_pause_and_cursor_from_another_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: ScheduleKind
) -> None:
    due = NOW + timedelta(hours=3)
    with (
        _store(tmp_path) as writer,
        _store(tmp_path) as cli,
        WorkStore(tmp_path / "work.db") as work,
    ):
        plan = writer.add(
            "repeat",
            kind=kind,
            series_key="repeat",
            every_seconds=3600 if kind is ScheduleKind.EVERY else None,
            cron_expr="0 * * * *" if kind is ScheduleKind.CRON else None,
            timezone="UTC",
            now=NOW,
        )

        def pause_before_write(name: str, value: datetime) -> datetime:
            if name == "when":
                cli.pause(plan.id)
                cli.advance(plan.id, next_run_at=due.isoformat())
            return value

        with monkeypatch.context() as patch:
            patch.setattr(schedule_module, "_require_aware", pause_before_write)
            recorded = writer.record_result(plan.id, status="ok", when=NOW)

        assert not recorded.enabled
        assert recorded.next_run_at == due.isoformat()
        assert recorded.last_status == "ok"
        assert writer.get(plan.id) == recorded

        service = ScheduleService(writer, work)
        assert service.tick(now=due + timedelta(hours=1)) == []
        assert work.list_all() == []


def test_terminal_result_tolerates_plan_removed_before_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        _store(tmp_path) as writer,
        _store(tmp_path) as cli,
        WorkStore(tmp_path / "work.db") as work,
    ):
        plan = _add_every(writer, timezone="UTC")
        service = ScheduleService(writer, work)
        [item] = service.tick(now=NOW + timedelta(hours=1))
        work.mark(item.id, WorkStatus.RUNNING)
        terminal = work.mark(item.id, WorkStatus.COMPLETED)

        def remove_before_write(name: str, value: datetime) -> datetime:
            if name == "when":
                assert cli.remove(plan.id)
            return value

        with monkeypatch.context() as patch:
            patch.setattr(schedule_module, "_require_aware", remove_before_write)
            service.record_terminal(terminal)

        assert writer.get(plan.id) is None
        assert work.list_all() == [terminal]
        assert service.record_result_if_present(plan.id, status="unknown") is None
        with pytest.raises(HostRecurringScheduleError, match="not found"):
            writer.record_result(plan.id, status="ok")


def test_at_requires_future_timezone_aware_iso_and_normalizes_utc(
    tmp_path: Path,
) -> None:
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "一次性",
                kind="at",
                series_key="naive",
                at_time="2026-01-02T00:00:00",
                timezone="Asia/Shanghai",
                now=NOW,
            )
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "过期",
                kind="at",
                series_key="past",
                at_time="2026-01-01T00:00:00+00:00",
                timezone="Asia/Shanghai",
                now=NOW,
            )
        item = store.add(
            "一次性",
            kind="at",
            series_key="future",
            at_time="2026-01-02T09:00:00+08:00",
            timezone="Asia/Shanghai",
            now=NOW,
        )
    assert item.at_time == "2026-01-02T01:00:00+00:00"
    assert item.anchor_at == item.at_time
    assert item.next_run_at == item.at_time
    assert item.every_seconds is None and item.cron_expr is None


def test_timezone_defaults_to_local_iana_and_explicit_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "spawn_join_personal_agent.schedule.tzlocal.get_localzone",
        lambda: ZoneInfo("Asia/Shanghai"),
    )
    with _store(tmp_path) as store:
        implicit = _add_every(store, key="implicit", timezone=None)
        explicit = _add_every(store, key="explicit", timezone="America/New_York")
    assert implicit.timezone == "Asia/Shanghai"
    assert explicit.timezone == "America/New_York"


def test_unresolvable_local_or_invalid_explicit_timezone_is_stable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class LocalKey:
        key = "local"

    monkeypatch.setattr(
        "spawn_join_personal_agent.schedule.tzlocal.get_localzone",
        lambda: LocalKey(),
    )
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_timezone"):
            _add_every(store, key="local", timezone=None)
        with pytest.raises(HostRecurringScheduleError, match="schedule_timezone"):
            _add_every(store, key="bad", timezone="Not/AZone")

    def boom() -> None:
        raise RuntimeError("no local zone")

    monkeypatch.setattr(
        "spawn_join_personal_agent.schedule.tzlocal.get_localzone", boom
    )
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_timezone"):
            _add_every(store, key="boom", timezone=None)


def test_kind_and_required_inputs_are_validated(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add("无输入", kind="every", series_key="none", now=NOW)
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "两个输入",
                kind="at",
                series_key="two",
                at_time="2026-01-02T00:00:00+00:00",
                every_seconds=60,
                now=NOW,
            )
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add("未知", kind="heartbeat", series_key="unknown", now=NOW)
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add("", kind="every", series_key="goal", every_seconds=60)
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add("空键", kind="every", series_key="", every_seconds=60)


def test_every_uses_fixed_anchor_and_latest_due(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = _add_every(store)
    assert item.latest_due(NOW) is None
    assert item.next_after(NOW) == datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
    assert item.latest_due(datetime(2026, 1, 1, 1, 0, tzinfo=UTC)) == datetime(
        2026, 1, 1, 1, 0, tzinfo=UTC
    )
    assert item.latest_due(datetime(2026, 1, 1, 5, 30, tzinfo=UTC)) == datetime(
        2026, 1, 1, 5, 0, tzinfo=UTC
    )
    assert item.next_after(datetime(2026, 1, 1, 5, 30, tzinfo=UTC)) == datetime(
        2026, 1, 1, 6, 0, tzinfo=UTC
    )


def test_every_microsecond_before_anchor_is_not_due(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = _add_every(store)
    before = datetime(2026, 1, 1, 0, 59, 59, 999999, tzinfo=UTC)
    assert item.latest_due(before) is None
    assert item.next_after(before) == datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
    after = datetime(2026, 1, 1, 1, 0, 0, 1, tzinfo=UTC)
    assert item.latest_due(after) == datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
    assert item.next_after(after) == datetime(2026, 1, 1, 2, 0, tzinfo=UTC)


def test_every_occurrences_cover_missed_window(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = _add_every(store)
    times = list(
        schedule_module.iter_occurrences(
            item,
            start=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            end=datetime(2026, 1, 1, 5, 0, tzinfo=UTC),
        )
    )
    assert times == [datetime(2026, 1, 1, hour, 0, tzinfo=UTC) for hour in range(1, 6)]


def test_cron_next_and_latest_use_configured_timezone(tmp_path: Path) -> None:
    monday = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)  # 08:00 Asia/Shanghai
    with _store(tmp_path) as store:
        item = store.add(
            "周一早报",
            kind="cron",
            series_key="monday",
            cron_expr="0 9 * * 1",
            timezone="Asia/Shanghai",
            now=monday,
        )
    assert item.anchor_at == "2026-01-05T01:00:00+00:00"
    assert item.next_run_at == item.anchor_at
    assert item.latest_due(datetime(2026, 1, 5, 0, 59, tzinfo=UTC)) is None
    assert item.latest_due(datetime(2026, 1, 5, 1, 0, tzinfo=UTC)) == datetime(
        2026, 1, 5, 1, 0, tzinfo=UTC
    )
    assert item.latest_due(datetime(2026, 1, 5, 3, 0, tzinfo=UTC)) == datetime(
        2026, 1, 5, 1, 0, tzinfo=UTC
    )
    assert item.next_after(datetime(2026, 1, 5, 3, 0, tzinfo=UTC)) == datetime(
        2026, 1, 12, 1, 0, tzinfo=UTC
    )


def test_cron_next_is_dst_aware_and_keeps_local_hour(tmp_path: Path) -> None:
    zone = ZoneInfo("America/New_York")
    now = datetime(2026, 3, 6, 0, 0, tzinfo=UTC)
    with _store(tmp_path) as store:
        item = store.add(
            "daily",
            kind="cron",
            series_key="dst",
            cron_expr="0 9 * * *",
            timezone="America/New_York",
            now=now,
        )
    first = item.next_after(now)
    second = item.next_after(first) if first is not None else None
    assert first == datetime(2026, 3, 6, 14, 0, tzinfo=UTC)
    assert second == datetime(2026, 3, 7, 14, 0, tzinfo=UTC)
    third = item.next_after(second) if second is not None else None
    assert third == datetime(2026, 3, 8, 13, 0, tzinfo=UTC)
    assert third is not None
    assert second is not None
    assert third.astimezone(zone).hour == 9
    assert (third - second) == timedelta(hours=23)


def test_cron_rejects_invalid_expression_and_six_fields(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "bad",
                kind="cron",
                series_key="bad-minute",
                cron_expr="61 9 * * *",
                timezone="Asia/Shanghai",
                now=NOW,
            )
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "six",
                kind="cron",
                series_key="six-fields",
                cron_expr="0 0 9 * * 1",
                timezone="Asia/Shanghai",
                now=NOW,
            )


def test_cron_occurrences_are_utc_and_ordered(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = store.add(
            "daily",
            kind="cron",
            series_key="daily",
            cron_expr="0 9 * * *",
            timezone="Asia/Shanghai",
            now=datetime(2026, 1, 3, 0, 0, tzinfo=UTC),
        )
    times = list(
        schedule_module.iter_occurrences(
            item,
            start=datetime(2026, 1, 3, 12, 0, tzinfo=UTC),
            end=datetime(2026, 1, 6, 0, 0, tzinfo=UTC),
        )
    )
    assert times == [
        datetime(2026, 1, 4, 1, 0, tzinfo=UTC),
        datetime(2026, 1, 5, 1, 0, tzinfo=UTC),
    ]


def test_cron_occurrences_do_not_predate_anchor(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = store.add(
            "monday",
            kind="cron",
            series_key="clamped",
            cron_expr="0 9 * * 1",
            timezone="Asia/Shanghai",
            now=datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
        )
    times = list(
        schedule_module.iter_occurrences(
            item,
            start=datetime(2025, 12, 28, 0, 0, tzinfo=UTC),
            end=datetime(2026, 1, 6, 0, 0, tzinfo=UTC),
        )
    )
    assert times == [datetime(2026, 1, 5, 1, 0, tzinfo=UTC)]


def test_deadline_roundtrips_and_must_be_positive(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = _add_every(store, key="deadline")
        assert item.deadline_seconds is None
        item = store.add(
            "带预算",
            kind="cron",
            series_key="budget",
            cron_expr="0 9 * * *",
            timezone="UTC",
            deadline_seconds=30,
            now=NOW,
        )
        assert item.deadline_seconds == 30
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "零预算",
                kind="every",
                series_key="zero",
                every_seconds=60,
                timezone="UTC",
                deadline_seconds=0,
                now=NOW,
            )


def test_schedule_store_does_not_touch_existing_work_database(
    tmp_path: Path,
) -> None:
    work_db = tmp_path / "work.db"
    with sqlite3.connect(work_db) as connection:
        connection.execute("CREATE TABLE work_items (id TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO work_items VALUES ('old')")
        connection.commit()
    before = work_db.read_bytes()
    with _store(tmp_path) as store:
        _add_every(store)
    assert work_db.read_bytes() == before


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf"), True])
def test_every_rejects_non_positive_or_non_finite_interval(
    tmp_path: Path, interval: float
) -> None:
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "bad interval",
                kind="every",
                series_key="bad-interval",
                every_seconds=interval,
                timezone="UTC",
                now=NOW,
            )


def test_every_too_large_is_stable_schedule_invalid(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            store.add(
                "too far",
                kind="every",
                series_key="too-far",
                every_seconds=1e20,
                timezone="UTC",
                now=NOW,
            )


def test_schedule_store_path_failure_is_stable(tmp_path: Path) -> None:
    parent_file = tmp_path / "not-a-directory"
    parent_file.write_text("x", encoding="utf-8")
    with pytest.raises(HostRecurringScheduleError, match="schedule_store"):
        ScheduleStore(parent_file / "schedules.db")


def test_explicit_timezone_is_trimmed(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = _add_every(store, timezone=" Asia/Shanghai ")
    assert item.timezone == "Asia/Shanghai"


def test_cron_fall_back_yields_both_utc_occurrences(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = store.add(
            "fall back",
            kind="cron",
            series_key="fall-back",
            cron_expr="30 1 * * *",
            timezone="America/New_York",
            now=datetime(2026, 10, 31, 0, 0, tzinfo=UTC),
        )
    times = list(
        schedule_module.iter_occurrences(
            item,
            start=datetime(2026, 11, 1, 0, 0, tzinfo=UTC),
            end=datetime(2026, 11, 2, 0, 0, tzinfo=UTC),
        )
    )
    assert times == [
        datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
        datetime(2026, 11, 1, 6, 30, tzinfo=UTC),
    ]


def test_cron_spring_gap_shifts_to_next_valid_local_time(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = store.add(
            "spring gap",
            kind="cron",
            series_key="spring-gap",
            cron_expr="30 2 * * *",
            timezone="America/New_York",
            now=datetime(2026, 3, 7, 0, 0, tzinfo=UTC),
        )
    times = list(
        schedule_module.iter_occurrences(
            item,
            start=datetime(2026, 3, 8, 0, 0, tzinfo=UTC),
            end=datetime(2026, 3, 9, 0, 0, tzinfo=UTC),
        )
    )
    assert times == [datetime(2026, 3, 8, 7, 0, tzinfo=UTC)]


def test_at_disabled_after_pause_has_no_due(tmp_path: Path) -> None:
    with _store(tmp_path) as store:
        item = store.add(
            "一次性",
            kind="at",
            series_key="once",
            at_time="2026-01-01T01:00:00+00:00",
            timezone="UTC",
            now=NOW,
        )
        assert item.latest_due(datetime(2026, 1, 1, 2, 0, tzinfo=UTC)) == datetime(
            2026, 1, 1, 1, 0, tzinfo=UTC
        )
        paused = store.pause(item.id)
    assert paused.latest_due(datetime(2026, 1, 1, 2, 0, tzinfo=UTC)) is None
