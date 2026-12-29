"""Public value objects for bounded reads of durable attempt metadata."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .errors import WorkConfigurationError
from .models import _require_non_empty

_MAX_CURSOR_NUMBER = (1 << 63) - 1


class AttemptReceiptPhase(StrEnum):
    """Transition that recorded the receipt."""

    CLAIM = "claim"
    FINISH = "finish"


class AttemptReceiptResultCode(StrEnum):
    """Persisted transition result, without business or executor data."""

    CLAIMED = "claimed"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD = "dead"
    RETRY_SCHEDULED = "retry_scheduled"
    DEFERRED = "deferred"


def _require_receipt_work_id(work_id: str) -> None:
    _require_non_empty("work_id", work_id)
    try:
        work_id.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise WorkConfigurationError("work_id: must be valid UTF-8 text") from exc


def _require_receipt_integer(label: str, value: object, maximum: int) -> None:
    if type(value) is not int or not 1 <= value <= maximum:
        raise WorkConfigurationError(
            f"{label}: must be an integer between 1 and {maximum}"
        )


@dataclass(frozen=True, slots=True)
class AttemptReceipt:
    """A recorded claim or finish; not a complete execution transcript."""

    work_id: str
    attempt_no: int
    sequence: int
    phase: AttemptReceiptPhase
    recorded_at: datetime
    result_code: AttemptReceiptResultCode


@dataclass(frozen=True, slots=True)
class AttemptReceiptCursor:
    """Exclusive position at an existing receipt, scoped to one work item."""

    work_id: str
    attempt_no: int
    sequence: int

    def __post_init__(self) -> None:
        _require_receipt_work_id(self.work_id)
        _require_receipt_integer(
            "cursor.attempt_no", self.attempt_no, _MAX_CURSOR_NUMBER
        )
        _require_receipt_integer("cursor.sequence", self.sequence, _MAX_CURSOR_NUMBER)


@dataclass(frozen=True, slots=True)
class AttemptReceiptPage:
    """One bounded read; ``next_cursor`` is set only if more rows were visible."""

    receipts: tuple[AttemptReceipt, ...]
    next_cursor: AttemptReceiptCursor | None
