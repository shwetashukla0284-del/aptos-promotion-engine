from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC now, consistent with the naive DateTime columns used
    throughout this project (SQLite has no timezone-aware storage)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
