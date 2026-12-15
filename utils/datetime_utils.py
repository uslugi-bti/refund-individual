"""
Хелперы для работы с datetime.
SQLite возвращает naive datetime — приводим их к UTC-aware.
"""

from datetime import datetime, timezone


def ensure_aware(dt: datetime | None) -> datetime | None:
    """
    Приводит datetime к aware (UTC).
    - None → None
    - naive → считаем UTC
    - aware → возвращаем как есть (в UTC)
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def utc_now() -> datetime:
    """Текущее время в UTC, aware."""
    return datetime.now(timezone.utc)


def is_future(dt: datetime | None, now: datetime | None = None) -> bool:
    """True, если dt в будущем. Учитывает naive/aware."""
    if dt is None:
        return False
    now_aware = ensure_aware(now) or utc_now()
    return ensure_aware(dt) > now_aware


def is_past(dt: datetime | None, now: datetime | None = None) -> bool:
    """True, если dt в прошлом. Учитывает naive/aware."""
    if dt is None:
        return False
    now_aware = ensure_aware(now) or utc_now()
    return ensure_aware(dt) <= now_aware