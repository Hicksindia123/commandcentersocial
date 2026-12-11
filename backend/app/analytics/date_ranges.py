"""IST date-range presets and comparison window resolution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from app.services.time_utils import IST_TZ

SUPPORTED_PRESETS = {
    "today",
    "yesterday",
    "last_7_days",
    "last_30_days",
    "mtd",
    "previous_month",
    "qtd",
    "ytd",
    "custom",
}


@dataclass(frozen=True)
class DateWindow:
    """Resolved inclusive IST date window plus matched prior comparison window."""

    preset: str
    start_date: str
    end_date: str
    prev_start_date: str
    prev_end_date: str
    days_count: int


def resolve_date_window(
    preset: str = "last_30_days",
    custom_start: Optional[str] = None,
    custom_end: Optional[str] = None,
    today_override: Optional[date] = None,
) -> DateWindow:
    """Resolve preset or custom IST dates and a matching previous-period window."""
    key = (preset or "last_30_days").strip().lower()
    if key not in SUPPORTED_PRESETS:
        raise ValueError(f"Unsupported date preset '{preset}'. Allowed: {sorted(SUPPORTED_PRESETS)}")

    today = today_override or datetime.now(IST_TZ).date()

    if key == "today":
        start, end = today, today
    elif key == "yesterday":
        y = today - timedelta(days=1)
        start, end = y, y
    elif key == "last_7_days":
        end = today
        start = today - timedelta(days=6)
    elif key == "last_30_days":
        end = today
        start = today - timedelta(days=29)
    elif key == "mtd":
        start = today.replace(day=1)
        end = today
    elif key == "previous_month":
        first_this = today.replace(day=1)
        end = first_this - timedelta(days=1)
        start = end.replace(day=1)
    elif key == "qtd":
        q_start_month = ((today.month - 1) // 3) * 3 + 1
        start = date(today.year, q_start_month, 1)
        end = today
    elif key == "ytd":
        start = date(today.year, 1, 1)
        end = today
    else:  # custom
        if not custom_start or not custom_end:
            raise ValueError("custom_start and custom_end are required for 'custom' date preset.")
        start = date.fromisoformat(custom_start)
        end = date.fromisoformat(custom_end)
        if start > end:
            raise ValueError("start_date must be <= end_date.")

    days_count = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days_count - 1)

    return DateWindow(
        preset=key,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        prev_start_date=prev_start.isoformat(),
        prev_end_date=prev_end.isoformat(),
        days_count=days_count,
    )
