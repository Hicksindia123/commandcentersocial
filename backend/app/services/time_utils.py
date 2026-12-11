"""Timezone conversion utilities (UTC <-> IST Asia/Kolkata)."""

from datetime import datetime, timedelta, timezone

IST_TZ = timezone(timedelta(hours=5, minutes=30))


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def to_utc_iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 UTC string (`YYYY-MM-DDTHH:MM:SSZ`)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now_iso() -> str:
    """Return current UTC timestamp string."""
    return to_utc_iso(utc_now())


def parse_iso_utc(raw_ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string into timezone-aware UTC datetime."""
    cleaned = raw_ts.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def utc_to_ist_date(raw_ts: str) -> str:
    """Convert an ISO-8601 UTC timestamp to `YYYY-MM-DD` in IST (UTC+05:30)."""
    dt_utc = parse_iso_utc(raw_ts)
    return dt_utc.astimezone(IST_TZ).strftime("%Y-%m-%d")
