"""离线循环计划演示：fake clock、合并、重启、DST 与非法计划。"""

from __future__ import annotations

import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from spawn_join_personal_agent import (
    HostRecurringScheduleError,
    ScheduleKind,
    ScheduleService,
    ScheduleStore,
    WorkItem,
    WorkStatus,
    WorkStore,
)


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")


def _complete(work: WorkStore, item: WorkItem, summary: str) -> None:
    work.mark(item.id, WorkStatus.RUNNING)
    work.mark(item.id, WorkStatus.COMPLETED, result_summary=summary)


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="spawn-join-schedule-") as temporary:
        root = Path(temporary)
        schedules_path = root / "schedules.db"
        work_path = root / "work.db"
        now = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
        with (
            ScheduleStore(schedules_path) as schedules,
            WorkStore(work_path) as work,
        ):
            service = ScheduleService(schedules, work)
            weekly = schedules.add(
                "整理周报",
                kind=ScheduleKind.EVERY,
                series_key="weekly",
                every_seconds=3600,
                timezone="Asia/Shanghai",
                now=now,
            )
            _say(f"schedule: added {weekly.id} kind=every next={weekly.next_run_at}")
            first = service.tick(now=now + timedelta(hours=1))
            assert len(first) == 1
            _complete(work, first[0], "weekly report")
            service.record_result(
                weekly.id,
                status="ok",
                result="weekly report",
                when=now + timedelta(hours=1),
            )
            after_first = schedules.get(weekly.id)
            assert after_first is not None
            _say(f"run 1: completed next={after_first.next_run_at}")

            later = now + timedelta(hours=6)
            catchup = service.tick(now=later)
            assert len(catchup) == 1
            _complete(work, catchup[0], "catch-up report")
            service.record_result(
                weekly.id,
                status="ok",
                result="catch-up report",
                when=later,
            )
            after_coalesce = schedules.get(weekly.id)
            assert after_coalesce is not None
            _say(
                "coalesce: created=1 "
                f"skipped={after_coalesce.skipped_count} "
                f"occurrence={catchup[0].occurrence_index} "
                f"next={after_coalesce.next_run_at}"
            )

        with (
            ScheduleStore(schedules_path) as schedules,
            WorkStore(work_path) as work,
        ):
            service = ScheduleService(schedules, work)
            assert service.tick(now=later) == []
            _say(f"restart: no duplicate items={len(work.list_all())}")
            schedules.remove(weekly.id)

            at_now = datetime(2026, 4, 1, 0, 0, tzinfo=UTC)
            once = schedules.add(
                "一次性提醒",
                kind=ScheduleKind.AT,
                series_key="once",
                at_time=(at_now + timedelta(hours=1)).isoformat(),
                timezone="UTC",
                now=at_now,
            )
            created = service.tick(now=at_now + timedelta(hours=1))
            assert len(created) == 1
            _complete(work, created[0], "one-shot done")
            service.record_result(
                once.id,
                status="ok",
                result="one-shot done",
                when=at_now + timedelta(hours=1),
            )
            after_at = schedules.get(once.id)
            assert after_at is not None
            _say(
                f"at: completed enabled={int(after_at.enabled)} "
                f"next={after_at.next_run_at or '-'}"
            )

            dst_now = datetime(2026, 3, 6, 0, 0, tzinfo=UTC)
            daily = schedules.add(
                "DST 演示",
                kind=ScheduleKind.CRON,
                series_key="dst",
                cron_expr="0 9 * * *",
                timezone="America/New_York",
                now=dst_now,
            )
            day_one = daily.next_after(dst_now)
            day_two = daily.next_after(day_one) if day_one is not None else None
            day_three = daily.next_after(day_two) if day_two is not None else None
            assert day_one is not None and day_two is not None and day_three is not None
            _say(
                "dst: spring-forward "
                f"first={day_one.isoformat()} "
                f"third={day_three.isoformat()} "
                f"delta={int((day_three - day_two).total_seconds() // 3600)}h"
            )

            try:
                schedules.add(
                    "bad cron",
                    kind=ScheduleKind.CRON,
                    series_key="invalid",
                    cron_expr="61 9 * * *",
                    timezone="UTC",
                    now=dst_now,
                )
            except HostRecurringScheduleError as exc:
                _say(f"invalid: {exc}")
            else:
                raise AssertionError("invalid cron was accepted")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_demo())
