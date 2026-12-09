"""循环计划定义、持久化与下一次运行计算。

本模块拥有用户创建的 ``at``/``every``/``cron`` 计划：计划数据独立存于
``data/schedules.db``，到期后由 ``ScheduleService``（后续切片）创建普通
work item。时间计算只依赖 UTC 与 IANA 时区，``every`` 以固定节拍锚点
计算，不随实际执行时长漂移。

``cron`` 使用 croniter 的本地墙钟语义：春季不存在的当地时间顺延到下一个
有效时刻；秋季重复的当地时间各生成一次不同的 UTC occurrence。
"""

from __future__ import annotations

import math
import sqlite3
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import tzlocal
from croniter import croniter

from .errors import HostRecurringScheduleError
from .work.models import WorkItem, WorkStatus
from .work.store import WorkStore

_MIN_EVERY_SECONDS = 0.000001
_RESULT_LIMIT = 200

_UNFINISHED_STATUSES = frozenset(
    {WorkStatus.QUEUED, WorkStatus.RUNNING, WorkStatus.WAITING_APPROVAL}
)

_COLUMNS = (
    "id, series_key, goal, kind, at_time, every_seconds, cron_expr, "
    "timezone, anchor_at, next_run_at, enabled, created_at, updated_at, "
    "last_run_at, last_status, last_error, last_result, skipped_count, "
    "deadline_seconds"
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    series_key TEXT NOT NULL UNIQUE,
    goal TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('at', 'every', 'cron')),
    at_time TEXT,
    every_seconds REAL,
    cron_expr TEXT,
    timezone TEXT NOT NULL,
    anchor_at TEXT NOT NULL,
    next_run_at TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_run_at TEXT,
    last_status TEXT,
    last_error TEXT,
    last_result TEXT,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    deadline_seconds REAL
);
CREATE INDEX IF NOT EXISTS idx_schedules_due
    ON schedules (enabled, next_run_at);
"""


class ScheduleKind(StrEnum):
    """用户可创建的三种循环计划类型。"""

    AT = "at"
    EVERY = "every"
    CRON = "cron"


@dataclass(frozen=True, slots=True)
class Schedule:
    """一条持久化计划及其最近一次运行摘要。

    字段:
        id: store 分配的唯一标识（UUID hex）。
        series_key: 调用方幂等键；跨计划唯一。
        goal: 到期后交给 agent 的非空自然语言目标。
        kind: ``at`` / ``every`` / ``cron``。
        at_time: ``at`` 计划的带时区 ISO-8601 时间（UTC 存储）。
        every_seconds: ``every`` 计划的固定节拍秒数。
        cron_expr: ``cron`` 计划的 5 字段表达式。
        timezone: 解析后的 IANA 时区名称。
        anchor_at: 首个计划时间（UTC ISO），也是 ``every`` 的固定锚点。
        next_run_at: 下一次到期时间（UTC ISO）；暂停时保留，``at`` 完成后为 None。
        enabled: 是否参与 tick；``at`` 完成后置 False。
        created_at / updated_at: 计划记录的 UTC 时间戳。
        last_run_at / last_status / last_error / last_result: 最近运行摘要。
        skipped_count: 因停摆或重叠而合并的 occurrence 数。
        deadline_seconds: 可选 occurrence 执行预算，透传给 work item。
    """

    id: str
    series_key: str
    goal: str
    kind: ScheduleKind
    timezone: str
    anchor_at: str
    next_run_at: str | None
    enabled: bool
    created_at: str
    updated_at: str
    at_time: str | None = None
    every_seconds: float | None = None
    cron_expr: str | None = None
    last_run_at: str | None = None
    last_status: str | None = None
    last_error: str | None = None
    last_result: str | None = None
    skipped_count: int = 0
    deadline_seconds: float | None = None

    def latest_due(self, now: datetime) -> datetime | None:
        """返回 ``now`` 之前（含等于）最新的到期计划时间。"""

        return latest_due(self, now)

    def next_after(self, now: datetime) -> datetime | None:
        """返回 ``now`` 之后（不含）的下一次计划时间。"""

        return next_run(self, now)


def _category(category: str, detail: str) -> HostRecurringScheduleError:
    return HostRecurringScheduleError(f"{category}: {detail}")


def _require_path(value: object) -> Path:
    if not isinstance(value, Path):
        raise _category("schedule_store", "db_path: must be a pathlib.Path")
    return value


def _require_aware(label: str, value: object) -> datetime:
    if not isinstance(value, datetime):
        raise _category("schedule_invalid", f"{label}: must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise _category("schedule_invalid", f"{label}: must include a timezone")
    return value.astimezone(UTC)


def _require_non_empty(label: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _category("schedule_invalid", f"{label}: must be a non-empty string")
    return value


def _require_positive_seconds(label: str, value: object) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
        or float(value) <= 0
    ):
        raise _category("schedule_invalid", f"{label}: must be a positive number")
    return float(value)


def _require_optional_positive_seconds(label: str, value: object) -> float | None:
    if value is None:
        return None
    return _require_positive_seconds(label, value)


def _require_every_seconds(value: object) -> float:
    interval = _require_positive_seconds("every_seconds", value)
    if interval < _MIN_EVERY_SECONDS:
        raise _category(
            "schedule_invalid", "every_seconds: minimum resolution is one microsecond"
        )
    return interval


def parse_iso(value: object) -> datetime:
    """解析必须带时区的 ISO-8601 字符串并归一化为 UTC。"""

    if not isinstance(value, str) or not value.strip():
        raise _category("schedule_invalid", "time: must be a non-empty ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise _category("schedule_invalid", f"time: invalid ISO-8601: {value}") from exc
    return _require_aware("time", parsed)


def resolve_timezone(value: str | None) -> str:
    """解析显式或本机 IANA 时区；无法解析时返回稳定错误类别。"""

    if value is None:
        try:
            zone = tzlocal.get_localzone()
        except Exception as exc:  # tzlocal 可能抛出平台相关异常
            raise _category(
                "schedule_timezone", "cannot resolve local IANA timezone"
            ) from exc
        key = getattr(zone, "key", None) or str(zone)
    else:
        key = _require_non_empty("timezone", value).strip()
    if not key or key.lower() in {"local", "unknown"}:
        raise _category(
            "schedule_timezone", "local timezone is not an IANA name; pass --tz"
        )
    try:
        ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise _category("schedule_timezone", f"invalid IANA timezone: {key}") from exc
    return key


def _cron_expression(value: object) -> str:
    expression = _require_non_empty("cron_expr", value)
    if len(expression.split()) != 5:
        raise _category("schedule_invalid", "cron_expr: must have exactly 5 fields")
    try:
        # 只做语法校验；真正的时间计算在 below 的带时区上下文中执行。
        croniter(expression, datetime(2026, 1, 1, tzinfo=UTC))
    except Exception as exc:
        raise _category(
            "schedule_invalid", f"cron_expr: invalid: {expression}"
        ) from exc
    return expression


def _cron_next(expression: str, timezone: str, after: datetime) -> datetime:
    zone = ZoneInfo(timezone)
    local = after.astimezone(zone)
    try:
        value = croniter(expression, local).get_next(datetime)
    except Exception as exc:
        raise _category(
            "schedule_invalid", f"cron_expr: cannot compute: {exc}"
        ) from exc
    aware = value if value.tzinfo is not None else value.replace(tzinfo=zone)
    return aware.astimezone(UTC)


def _cron_latest(expression: str, timezone: str, now: datetime) -> datetime | None:
    zone = ZoneInfo(timezone)
    local = now.astimezone(zone)
    exact = local.replace(second=0, microsecond=0)
    try:
        if local.second == 0 and local.microsecond == 0:
            if croniter.match(expression, exact):
                return exact.astimezone(UTC)
        value = croniter(expression, local).get_prev(datetime)
    except Exception as exc:
        raise _category(
            "schedule_invalid", f"cron_expr: cannot compute: {exc}"
        ) from exc
    aware = value if value.tzinfo is not None else value.replace(tzinfo=zone)
    return aware.astimezone(UTC)


def _every_time(anchor: datetime, every_seconds: float, index: int) -> datetime:
    try:
        return anchor + timedelta(seconds=index * every_seconds)
    except OverflowError as exc:
        raise _category(
            "schedule_invalid", "every_seconds: interval is too large"
        ) from exc


def _every_latest(anchor: datetime, every_seconds: float, now: datetime) -> int | None:
    if now < anchor:
        return None
    elapsed = (now - anchor).total_seconds()
    try:
        index = int(math.floor(elapsed / every_seconds))
    except OverflowError as exc:
        raise _category(
            "schedule_invalid", "every_seconds: interval is too small"
        ) from exc
    candidate = _every_time(anchor, every_seconds, index)
    while candidate > now and index > 0:
        index -= 1
        candidate = _every_time(anchor, every_seconds, index)
    while _every_time(anchor, every_seconds, index + 1) <= now:
        index += 1
    return index


def latest_due(schedule: Schedule, now: datetime) -> datetime | None:
    """计算计划在 ``now`` 时最新到期的 occurrence 时间。"""

    current = _require_aware("now", now)
    if not schedule.enabled:
        return None
    if current < parse_iso(schedule.anchor_at):
        return None
    if schedule.kind is ScheduleKind.AT:
        at_time = parse_iso(schedule.at_time or "")
        return at_time if at_time <= current else None
    if schedule.kind is ScheduleKind.EVERY:
        interval = _require_every_seconds(schedule.every_seconds)
        anchor = parse_iso(schedule.anchor_at)
        index = _every_latest(anchor, interval, current)
        if index is None:
            return None
        return _every_time(anchor, interval, index)
    expression = _cron_expression(schedule.cron_expr)
    return _cron_latest(expression, schedule.timezone, current)


def next_run(schedule: Schedule, now: datetime) -> datetime | None:
    """计算计划在 ``now`` 之后的下一次运行时间；一次性完成后为 None。"""

    current = _require_aware("now", now)
    anchor = parse_iso(schedule.anchor_at)
    if current < anchor:
        return anchor
    if schedule.kind is ScheduleKind.AT:
        at_time = parse_iso(schedule.at_time or "")
        return at_time if at_time > current else None
    if schedule.kind is ScheduleKind.EVERY:
        interval = _require_every_seconds(schedule.every_seconds)
        anchor = parse_iso(schedule.anchor_at)
        if current < anchor:
            return anchor
        index = _every_latest(anchor, interval, current)
        assert index is not None
        return _every_time(anchor, interval, index + 1)
    expression = _cron_expression(schedule.cron_expr)
    return _cron_next(expression, schedule.timezone, current)


def initial_anchor(
    *,
    kind: ScheduleKind,
    timezone: str,
    now: datetime,
    at_time: str | None = None,
    every_seconds: float | None = None,
    cron_expr: str | None = None,
) -> datetime:
    """计算新计划的锚点与首次运行时间。"""

    current = _require_aware("now", now)
    if kind is ScheduleKind.AT:
        parsed = parse_iso(at_time or "")
        if parsed <= current:
            raise _category("schedule_invalid", "at_time: must be later than now")
        return parsed
    if kind is ScheduleKind.EVERY:
        interval = _require_every_seconds(every_seconds)
        try:
            return current + timedelta(seconds=interval)
        except OverflowError as exc:
            raise _category(
                "schedule_invalid", "every_seconds: interval is too large"
            ) from exc
    expression = _cron_expression(cron_expr)
    return _cron_next(expression, timezone, current)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _schedule_from_row(row: sqlite3.Row) -> Schedule:
    at_time = row["at_time"]
    every_seconds = row["every_seconds"]
    cron_expr = row["cron_expr"]
    next_run_at = row["next_run_at"]
    last_run_at = row["last_run_at"]
    last_status = row["last_status"]
    last_error = row["last_error"]
    last_result = row["last_result"]
    deadline = row["deadline_seconds"]
    return Schedule(
        id=str(row["id"]),
        series_key=str(row["series_key"]),
        goal=str(row["goal"]),
        kind=ScheduleKind(str(row["kind"])),
        timezone=str(row["timezone"]),
        anchor_at=str(row["anchor_at"]),
        next_run_at=str(next_run_at) if next_run_at is not None else None,
        enabled=bool(int(row["enabled"])),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        at_time=str(at_time) if at_time is not None else None,
        every_seconds=float(every_seconds) if every_seconds is not None else None,
        cron_expr=str(cron_expr) if cron_expr is not None else None,
        last_run_at=str(last_run_at) if last_run_at is not None else None,
        last_status=str(last_status) if last_status is not None else None,
        last_error=str(last_error) if last_error is not None else None,
        last_result=str(last_result) if last_result is not None else None,
        skipped_count=int(row["skipped_count"]),
        deadline_seconds=float(deadline) if deadline is not None else None,
    )


class ScheduleStore:
    """基于单个 sqlite3 连接的循环计划存储。"""

    def __init__(self, db_path: Path) -> None:
        path = _require_path(db_path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = sqlite3.connect(path)
            self._connection.row_factory = sqlite3.Row
            self._connection.executescript(_SCHEMA)
            self._connection.commit()
        except (OSError, sqlite3.Error) as exc:
            raise _category(
                "schedule_store", f"cannot open or initialize {path}: {exc}"
            ) from exc

    def __enter__(self) -> ScheduleStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """关闭底层连接；可重复调用。"""

        self._connection.close()

    def add(
        self,
        goal: str,
        *,
        kind: ScheduleKind | str,
        series_key: str,
        at_time: str | None = None,
        every_seconds: float | None = None,
        cron_expr: str | None = None,
        timezone: str | None = None,
        deadline_seconds: float | None = None,
        now: datetime | None = None,
    ) -> Schedule:
        """校验并插入一条计划；重复 ``series_key`` 返回稳定错误。"""

        goal_value = _require_non_empty("goal", goal)
        key = _require_non_empty("series_key", series_key)
        try:
            kind_value = kind if isinstance(kind, ScheduleKind) else ScheduleKind(kind)
        except ValueError as exc:
            raise _category("schedule_invalid", f"kind: unknown: {kind}") from exc
        supplied = {
            ScheduleKind.AT: at_time is not None,
            ScheduleKind.EVERY: every_seconds is not None,
            ScheduleKind.CRON: cron_expr is not None,
        }
        if sum(supplied.values()) != 1 or not supplied[kind_value]:
            raise _category(
                "schedule_invalid",
                "exactly one of at_time, every_seconds, or cron_expr is required",
            )
        current = _require_aware("now", now) if now is not None else datetime.now(UTC)
        zone = resolve_timezone(timezone)
        parsed_at: str | None = None
        interval = (
            _require_every_seconds(every_seconds)
            if kind_value is ScheduleKind.EVERY
            else None
        )
        expression: str | None = None
        if kind_value is ScheduleKind.AT:
            parsed_at = _iso(parse_iso(at_time or ""))
        elif kind_value is ScheduleKind.CRON:
            expression = _cron_expression(cron_expr)
        deadline = _require_optional_positive_seconds(
            "deadline_seconds", deadline_seconds
        )
        anchor = initial_anchor(
            kind=kind_value,
            timezone=zone,
            now=current,
            at_time=parsed_at,
            every_seconds=interval,
            cron_expr=expression,
        )
        if kind_value is ScheduleKind.EVERY and interval is not None:
            # 拒绝会立即越过 datetime 上限的间隔，而不是在首次 tick 才失败。
            _every_time(anchor, interval, 1)
        timestamp = _iso(current)
        schedule = Schedule(
            id=uuid.uuid4().hex,
            series_key=key,
            goal=goal_value,
            kind=kind_value,
            timezone=zone,
            anchor_at=_iso(anchor),
            next_run_at=_iso(anchor),
            enabled=True,
            created_at=timestamp,
            updated_at=timestamp,
            at_time=parsed_at,
            every_seconds=interval,
            cron_expr=expression,
            deadline_seconds=deadline,
        )
        try:
            with self._connection:
                self._connection.execute(
                    f"INSERT INTO schedules ({_COLUMNS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    self._values(schedule),
                )
        except sqlite3.IntegrityError as exc:
            raise _category(
                "schedule_duplicate", f"series_key already exists: {key}"
            ) from exc
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"add failed: {exc}") from exc
        return schedule

    def get(self, schedule_id: str) -> Schedule | None:
        """按 id 返回计划；不存在返回 None。"""

        return self._select_one("id = ?", (schedule_id,))

    def get_by_series_key(self, series_key: str) -> Schedule | None:
        """按调用方幂等键返回计划。"""

        return self._select_one("series_key = ?", (series_key,))

    def list_all(self) -> list[Schedule]:
        """按创建顺序返回全部计划。"""

        return self._select_all("1 = 1", ())

    def list_enabled(self) -> list[Schedule]:
        """返回当前启用的计划。"""

        return self._select_all("enabled = 1", ())

    def list_for_tick(self) -> list[Schedule]:
        """读取启用计划与可能需要补写终态的旧版或已暂停的一次性计划。"""

        return self._select_all(
            "enabled = 1 OR (kind = 'at' AND last_status IS NULL)",
            (),
        )

    def pause(self, schedule_id: str) -> Schedule:
        """暂停计划；重复暂停仍返回当前记录。"""

        return self._set_enabled(schedule_id, False)

    def resume(self, schedule_id: str) -> Schedule:
        """恢复计划；保留 next_run_at，让 tick 按漏跑策略处理。

        已派发但未完成的 ``at`` 计划可以撤销暂停，游标保持为空。已记录
        终态的 ``at`` 计划不能重新启用。
        """

        current = self.get(schedule_id)
        if current is None:
            raise _category("schedule_invalid", f"not found: {schedule_id}")
        if current.kind is ScheduleKind.AT and current.last_status is not None:
            raise _category(
                "schedule_invalid",
                f"at plan already completed; add a new plan: {schedule_id}",
            )
        return self._set_enabled(schedule_id, True)

    def remove(self, schedule_id: str) -> bool:
        """删除计划；已不存在时返回 False（CLI 视为幂等成功）。"""

        try:
            with self._connection:
                cursor = self._connection.execute(
                    "DELETE FROM schedules WHERE id = ?", (schedule_id,)
                )
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"remove failed: {exc}") from exc
        return cursor.rowcount > 0

    def advance(
        self,
        schedule_id: str,
        *,
        next_run_at: str | None,
        skipped_delta: int = 0,
        enabled: bool | None = None,
        now: datetime | None = None,
    ) -> Schedule:
        """在创建 occurrence 后推进游标并累计合并数量。

        ``next_run_at`` 为 None 表示没有下一次派发（``at`` 已入队）。调用方
        负责只推进一次；本方法不创建 work item。
        """

        if type(skipped_delta) is not int or skipped_delta < 0:
            raise _category("schedule_invalid", "skipped_delta: must be >= 0")
        current = self.get(schedule_id)
        if current is None:
            raise _category("schedule_invalid", f"not found: {schedule_id}")
        normalized = None if next_run_at is None else _iso(parse_iso(next_run_at))
        when = _require_aware("now", now) if now is not None else datetime.now(UTC)
        updated = replace(
            current,
            next_run_at=normalized,
            skipped_count=current.skipped_count + skipped_delta,
            enabled=current.enabled if enabled is None else enabled,
            updated_at=_iso(when),
        )
        try:
            with self._connection:
                self._connection.execute(
                    "UPDATE schedules SET next_run_at = ?, skipped_count = ?, "
                    "enabled = ?, updated_at = ? WHERE id = ?",
                    (
                        updated.next_run_at,
                        updated.skipped_count,
                        int(updated.enabled),
                        updated.updated_at,
                        schedule_id,
                    ),
                )
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"advance failed: {exc}") from exc
        return updated

    def record_result(
        self,
        schedule_id: str,
        *,
        status: str,
        result: str | None = None,
        error: str | None = None,
        when: datetime | None = None,
    ) -> Schedule:
        """记录终态结果；计划不存在时返回稳定错误。"""

        updated = self.record_result_if_present(
            schedule_id, status=status, result=result, error=error, when=when
        )
        if updated is None:
            raise _category("schedule_invalid", f"not found: {schedule_id}")
        return updated

    def record_result_if_present(
        self,
        schedule_id: str,
        *,
        status: str,
        result: str | None = None,
        error: str | None = None,
        when: datetime | None = None,
    ) -> Schedule | None:
        """在同一事务写回结果并停用 at，已删除的计划不会被补建。"""

        if status not in {"ok", "error", "skipped"}:
            raise _category("schedule_invalid", f"last_status: unknown: {status}")
        timestamp = _iso(
            _require_aware("when", when) if when is not None else datetime.now(UTC)
        )
        summary = result[:_RESULT_LIMIT] if result is not None else None
        try:
            with self._connection:
                # Recurring results must preserve any pause or cursor update
                # committed by another connection before this write.
                self._connection.execute(
                    "UPDATE schedules SET last_run_at = ?, last_status = ?, "
                    "last_result = ?, last_error = ?, updated_at = ?, "
                    "enabled = CASE WHEN kind = 'at' THEN 0 ELSE enabled END, "
                    "next_run_at = CASE WHEN kind = 'at' THEN NULL ELSE next_run_at END "
                    "WHERE id = ?",
                    (timestamp, status, summary, error, timestamp, schedule_id),
                )
                updated = self.get(schedule_id)
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"record_result failed: {exc}") from exc
        return updated

    def _set_enabled(self, schedule_id: str, enabled: bool) -> Schedule:
        current = self.get(schedule_id)
        if current is None:
            raise _category("schedule_invalid", f"not found: {schedule_id}")
        if current.enabled is enabled:
            return current
        updated = replace(
            current,
            enabled=enabled,
            updated_at=_iso(datetime.now(UTC)),
        )
        try:
            with self._connection:
                self._connection.execute(
                    "UPDATE schedules SET enabled = ?, updated_at = ? WHERE id = ?",
                    (int(enabled), updated.updated_at, schedule_id),
                )
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"update failed: {exc}") from exc
        return updated

    @staticmethod
    def _values(schedule: Schedule) -> tuple[object, ...]:
        return (
            schedule.id,
            schedule.series_key,
            schedule.goal,
            schedule.kind.value,
            schedule.at_time,
            schedule.every_seconds,
            schedule.cron_expr,
            schedule.timezone,
            schedule.anchor_at,
            schedule.next_run_at,
            int(schedule.enabled),
            schedule.created_at,
            schedule.updated_at,
            schedule.last_run_at,
            schedule.last_status,
            schedule.last_error,
            schedule.last_result,
            schedule.skipped_count,
            schedule.deadline_seconds,
        )

    def _select_one(
        self, where: str, parameters: tuple[object, ...]
    ) -> Schedule | None:
        try:
            cursor = self._connection.execute(
                f"SELECT {_COLUMNS} FROM schedules WHERE {where}", parameters
            )
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"select failed: {exc}") from exc
        row = cursor.fetchone()
        return None if row is None else _schedule_from_row(row)

    def _select_all(self, where: str, parameters: tuple[object, ...]) -> list[Schedule]:
        try:
            cursor = self._connection.execute(
                f"SELECT {_COLUMNS} FROM schedules WHERE {where} "
                "ORDER BY created_at, id",
                parameters,
            )
        except sqlite3.Error as exc:
            raise _category("schedule_store", f"select failed: {exc}") from exc
        return [_schedule_from_row(row) for row in cursor.fetchall()]


def _iter_every_occurrences(
    schedule: Schedule, first: datetime, last: datetime
) -> Iterable[datetime]:
    interval = _require_every_seconds(schedule.every_seconds)
    anchor = parse_iso(schedule.anchor_at)
    index = 0 if first < anchor else _every_latest(anchor, interval, first)
    assert index is not None
    candidate = _every_time(anchor, interval, index)
    if candidate <= first:
        index += 1
        candidate = _every_time(anchor, interval, index)
    while candidate <= last:
        yield candidate
        index += 1
        candidate = _every_time(anchor, interval, index)


def _iter_cron_occurrences(
    schedule: Schedule, first: datetime, last: datetime
) -> Iterable[datetime]:
    expression = _cron_expression(schedule.cron_expr)
    zone = ZoneInfo(schedule.timezone)
    anchor = parse_iso(schedule.anchor_at)
    if last < anchor:
        return
    if first < anchor:
        if anchor <= last:
            yield anchor
        current = _cron_next(expression, schedule.timezone, anchor)
    else:
        # 从 first 之后开始；若 first 恰好是 occurrence，调用方语义是开区间。
        current = _cron_next(expression, schedule.timezone, first)
    while current <= last:
        yield current
        current = _cron_next(expression, schedule.timezone, current.astimezone(zone))


def iter_occurrences(
    schedule: Schedule,
    *,
    start: datetime,
    end: datetime,
) -> Iterable[datetime]:
    """按计划顺序生成 ``(start, end]`` 区间内的 occurrence 时间。

    `start` 与 `end` 必须带时区；返回值均为 UTC。用于后续切片统计漏跑
    occurrence，不写数据库。
    """

    first = _require_aware("start", start)
    last = _require_aware("end", end)
    if last < first:
        raise _category("schedule_invalid", "end: must not be earlier than start")
    if schedule.kind is ScheduleKind.AT:
        at_time = parse_iso(schedule.at_time or "")
        if first < at_time <= last:
            yield at_time
        return
    if schedule.kind is ScheduleKind.EVERY:
        yield from _iter_every_occurrences(schedule, first, last)
        return
    yield from _iter_cron_occurrences(schedule, first, last)


def _occurrence_index(schedule: Schedule, scheduled_for: datetime) -> int:
    if schedule.kind is ScheduleKind.AT:
        return 1
    if schedule.kind is ScheduleKind.EVERY:
        interval = _require_every_seconds(schedule.every_seconds)
        anchor = parse_iso(schedule.anchor_at)
        index = _every_latest(anchor, interval, scheduled_for)
        if index is None:
            raise _category("schedule_invalid", "occurrence: before anchor")
        return index + 1
    anchor = parse_iso(schedule.anchor_at)
    count = sum(
        1
        for _ in _iter_cron_occurrences(
            schedule, anchor - timedelta(microseconds=1), scheduled_for
        )
    )
    if count < 1:
        raise _category("schedule_invalid", "occurrence: not a planned cron time")
    return count


def _count_occurrences(schedule: Schedule, start: datetime, end: datetime) -> int:
    """统计 ``[start, end)`` 区间内的计划 occurrence 数。"""

    if end <= start:
        return 0
    if schedule.kind is ScheduleKind.EVERY:
        interval = _require_every_seconds(schedule.every_seconds)
        anchor = parse_iso(schedule.anchor_at)
        start_index = _every_latest(anchor, interval, start)
        end_index = _every_latest(anchor, interval, end)
        if start_index is None or end_index is None:
            return 0
        return max(0, end_index - start_index)
    if schedule.kind is ScheduleKind.CRON:
        return sum(
            1
            for _ in _iter_cron_occurrences(
                schedule,
                start - timedelta(microseconds=1),
                end - timedelta(microseconds=1),
            )
        )
    return 0


class ScheduleService:
    """把到期计划转换为普通 work item 的宿主服务。

    tick 对每个启用计划最多创建一个 occurrence；同一计划已有未完成项时
    跳过本次 tick，等该项结束后的下一次 tick 再按最新 due 处理。被阻塞的
    tick 不推进游标也不累加 skipped；该 due 要么稍后补跑一次，要么在更新
    的 due 出现时作为被合并项恰好计数一次。转换使用计划 id 与计划时间组成
    幂等键，因此进程重启不会重复创建。
    """

    def __init__(self, schedules: ScheduleStore, work: WorkStore) -> None:
        self._schedules = schedules
        self._work = work

    def tick(self, *, now: datetime | None = None) -> list[WorkItem]:
        """推进启用计划并补写一次性计划的终态结果。"""

        current = _require_aware("now", now) if now is not None else datetime.now(UTC)
        created: list[WorkItem] = []
        for schedule in self._schedules.list_for_tick():
            item = self._tick_one(schedule, current)
            if item is not None:
                created.append(item)
        return created

    def resume(self, schedule_id: str) -> Schedule:
        """恢复前先核对一次性工作项是否已经进入终态。"""

        schedule = self._schedules.get(schedule_id)
        if schedule is not None and schedule.kind is ScheduleKind.AT:
            self._reconcile_at(schedule, datetime.now(UTC))
        return self._schedules.resume(schedule_id)

    def record_result(
        self,
        schedule_id: str,
        *,
        status: str,
        result: str | None = None,
        error: str | None = None,
        when: datetime | None = None,
    ) -> Schedule:
        """记录计划最近一次运行结果，供执行器收口时调用。"""

        return self._schedules.record_result(
            schedule_id, status=status, result=result, error=error, when=when
        )

    def record_result_if_present(
        self,
        schedule_id: str,
        *,
        status: str,
        result: str | None = None,
        error: str | None = None,
        when: datetime | None = None,
    ) -> Schedule | None:
        """计划被删除时安静跳过；已运行的 work item 仍正常收口。"""

        if self._schedules.get(schedule_id) is None:
            return None
        return self._schedules.record_result_if_present(
            schedule_id, status=status, result=result, error=error, when=when
        )

    def record_terminal(self, item: WorkItem) -> None:
        """将已持久化的工作项终态写回所属计划，忽略等待中的工作项。"""

        status = {
            WorkStatus.COMPLETED: "ok",
            WorkStatus.FAILED: "error",
            WorkStatus.CANCELLED: "skipped",
        }.get(item.status)
        if item.schedule_id is not None and status is not None:
            self.record_result_if_present(
                item.schedule_id,
                status=status,
                result=item.result_summary,
                error=item.failure_category,
                when=parse_iso(item.updated_at),
            )

    def _tick_one(self, schedule: Schedule, current: datetime) -> WorkItem | None:
        if schedule.kind is ScheduleKind.AT and self._reconcile_at(schedule, current):
            return None
        if not schedule.enabled or schedule.next_run_at is None:
            return None
        cursor = parse_iso(schedule.next_run_at)
        due = schedule.latest_due(current)
        if due is None or due < cursor:
            return None
        if self._has_unfinished(schedule.id):
            return None
        scheduled_for = _iso(due)
        key = f"schedule:{schedule.id}:{scheduled_for}"
        skipped = _count_occurrences(schedule, cursor, due)
        # accept 与 advance 之间崩溃时，已创建的终态 occurrence 不应再次计入
        # skipped；未完成的 occurrence 已在上面阻止本次 tick。
        skipped -= self._terminal_occurrences(schedule.id, cursor, due)
        skipped = max(0, skipped)
        next_at = schedule.next_after(due)
        item = self._work.get_by_idempotency_key(key)
        if item is None:
            item = self._work.accept(
                schedule.goal,
                idempotency_key=key,
                due_at=scheduled_for,
                deadline_seconds=schedule.deadline_seconds,
                schedule_id=schedule.id,
                occurrence_index=_occurrence_index(schedule, due),
                scheduled_for=scheduled_for,
            )
        self._schedules.advance(
            schedule.id,
            next_run_at=_iso(next_at) if next_at is not None else None,
            skipped_delta=skipped,
            now=current,
        )
        return item

    def _reconcile_at(self, schedule: Schedule, current: datetime) -> bool:
        """补齐分别提交到两个库的入队游标或终态，不重复派发。"""

        item = self._work.get_by_idempotency_key(
            f"schedule:{schedule.id}:{schedule.anchor_at}"
        )
        if item is None:
            return False
        if item.status in _UNFINISHED_STATUSES and schedule.next_run_at is not None:
            self._schedules.advance(schedule.id, next_run_at=None, now=current)
        else:
            self.record_terminal(item)
        return True

    def _has_unfinished(self, schedule_id: str) -> bool:
        return any(
            item.schedule_id == schedule_id and item.status in _UNFINISHED_STATUSES
            for item in self._work.list_all()
        )

    def _terminal_occurrences(
        self, schedule_id: str, start: datetime, end: datetime
    ) -> int:
        count = 0
        for item in self._work.list_all():
            if (
                item.schedule_id != schedule_id
                or item.scheduled_for is None
                or item.status in _UNFINISHED_STATUSES
            ):
                continue
            when = parse_iso(item.scheduled_for)
            if start <= when < end:
                count += 1
        return count
