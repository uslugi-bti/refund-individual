"""
Форматирование данных для отображения в сообщениях:
даты, времени, длительностей, статусов, username.

Всё с учётом settings.TIMEZONE.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from config import settings
from utils.datetime_utils import ensure_aware, utc_now


# ─── Часовой пояс бота ─────────────────────────────────────────
BOT_TZ = ZoneInfo(settings.TIMEZONE)


# ═══════════════════════════════════════════════════════════════
# ДАТА / ВРЕМЯ
# ═══════════════════════════════════════════════════════════════

def to_local(dt: datetime | None) -> datetime | None:
    """
    Переводит datetime в локальный часовой пояс бота.
    Naive → считаем UTC.
    """
    if dt is None:
        return None
    return ensure_aware(dt).astimezone(BOT_TZ)


def format_datetime(dt: datetime | None, with_time: bool = True) -> str:
    """
    '15.03.2025 14:30' или '15.03.2025'.
    None → '—'.
    """
    local = to_local(dt)
    if local is None:
        return "—"
    return local.strftime("%d.%m.%Y %H:%M") if with_time else local.strftime("%d.%m.%Y")


def format_date(dt: datetime | None) -> str:
    """Короткая дата без времени."""
    return format_datetime(dt, with_time=False)


# ═══════════════════════════════════════════════════════════════
# ДЛИТЕЛЬНОСТЬ
# ═══════════════════════════════════════════════════════════════

def humanize_delta(delta: timedelta) -> str:
    """
    '3 дн. 5 ч.' / '5 ч. 20 мин.' / 'меньше минуты'.
    """
    total_seconds = int(delta.total_seconds())
    if total_seconds <= 0:
        return "истёк"

    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60

    parts = []
    if days:
        parts.append(f"{days} дн.")
    if hours:
        parts.append(f"{hours} ч.")
    if minutes and not days:
        parts.append(f"{minutes} мин.")

    return " ".join(parts) if parts else "меньше минуты"


def format_time_left(until: datetime | None) -> str:
    """
    Сколько осталось до даты: 'осталось 3 дн. 5 ч.' / 'истёк' / '—'.
    Aware-safe. Используется только для бана.
    """
    if until is None:
        return "—"
    until_aware = ensure_aware(until)
    now = utc_now()
    if until_aware <= now:
        return "истёк"
    return f"осталось {humanize_delta(until_aware - now)}"


def format_days_left(until: datetime | None) -> str:
    """
    Количество дней до даты (округление вниз).
    Для бана. Aware-safe.
    """
    if until is None:
        return "—"
    until_aware = ensure_aware(until)
    now = utc_now()
    delta = until_aware - now
    if delta.total_seconds() <= 0:
        return "0 дней"
    return pluralize_days(delta.days)


def pluralize_days(n: int) -> str:
    """1 день / 2 дня / 5 дней."""
    n = abs(n)
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        word = "день"
    elif mod10 in (2, 3, 4) and mod100 not in (12, 13, 14):
        word = "дня"
    else:
        word = "дней"
    return f"{n} {word}"


# ═══════════════════════════════════════════════════════════════
# СТАТУСЫ
# ═══════════════════════════════════════════════════════════════

def format_ban_status(user) -> str:
    """
    '🚫 Забанен навсегда (причина: ...)'
    '🚫 Забанен до 01.05.2025 12:00 (осталось 7 дн.)'
    '✅ Не забанен'
    """
    if user is None or not user.is_banned:
        return "✅ Не забанен"
    reason = user.ban_reason or "не указана"
    if user.ban_until is None:
        return f"🚫 Забанен навсегда\n   Причина: {reason}"
    return (
        f"🚫 Забанен до {format_datetime(user.ban_until)} "
        f"({format_time_left(user.ban_until)})\n   Причина: {reason}"
    )


def payment_status_label(status: str) -> str:
    """'pending' → '⏳ Ожидает'."""
    return {
        "pending": "⏳ Ожидает",
        "approved": "✅ Принята",
        "rejected": "❌ Отклонена",
        "expired": "⌛️ Истёк",
    }.get(status, status)


# ═══════════════════════════════════════════════════════════════
# ЮЗЕР
# ═══════════════════════════════════════════════════════════════

def display_name(user) -> str:
    """
    'Иван (@ivan)' / 'Иван' / '@ivan' / 'ID 123456789'
    """
    if user is None:
        return "—"
    name = user.full_name
    username = f"@{user.username}" if user.username else None
    if name and username:
        return f"{name} ({username})"
    if name:
        return name
    if username:
        return username
    return f"ID {user.id}"


def escape_md(text: str) -> str:
    """
    Экранирование для MarkdownV2.
    """
    if not text:
        return ""
    special = r"_*[]()~`>#+-=|{}.!\\"
    return "".join("\\" + c if c in special else c for c in text)