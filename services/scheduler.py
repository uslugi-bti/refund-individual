"""
Планировщик задач (APScheduler).

Задачи:
  1. Ежедневный авто-разбан тех, у кого истёк срок временного бана
     (cron, settings.DAILY_CHECK_HOUR:DAILY_CHECK_MINUTE).
  2. Опрос Crypto Pay — проверка статусов pending-инвойсов
     (interval, settings.CRYPTOPAY_POLL_INTERVAL секунд).

Если Crypto Pay отключён (CRYPTOPAY_NETWORK=disabled или нет токена),
задача опроса не регистрируется.

Запускается в main.py при старте бота.
"""

from datetime import datetime, timezone

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from config import settings
from database.db import get_session
from database import queries as q
from services import cryptopay_client
from services.cryptopay_poller import poll_cryptopay_invoices
from utils.logger import logger


scheduler = AsyncIOScheduler(timezone=settings.TIMEZONE)


# ═══════════════════════════════════════════════════════════════
# ЗАДАЧА: АВТО-РАЗБАН
# ═══════════════════════════════════════════════════════════════

async def unban_expired() -> int:
    """
    Снимает временные баны, у которых истёк срок.
    Возвращает количество разбаненных.

    Открывает свою сессию и коммитит сама.
    """
    async with get_session() as session:
        expired = await q.get_expired_bans(session)
        for user in expired:
            await q.unban_user(session, user.id)
            logger.info("Авто-разбан: user_id={}", user.id)
        await session.commit()
    return len(expired)


async def daily_maintenance(bot: Bot) -> None:
    """
    Единая ежедневная задача: авто-разбан.
    Параметр `bot` оставлен, чтобы можно было добавить уведомления
    без переделки регистрации задачи.
    """
    started_at = datetime.now(timezone.utc)
    logger.info("⏰ Ежедневное обслуживание запущено")

    try:
        unbanned_count = await unban_expired()

        duration = (datetime.now(timezone.utc) - started_at).total_seconds()
        logger.info(
            "✅ Обслуживание завершено за {:.2f}с: разбанено={}",
            duration, unbanned_count,
        )
    except Exception:
        logger.exception("Ошибка в ежедневном обслуживании")


# ═══════════════════════════════════════════════════════════════
# ЗАДАЧА: ОПРОС CRYPTO PAY
# ═══════════════════════════════════════════════════════════════

async def cryptopay_polling_job(bot: Bot) -> None:
    """
    Обёртка над poll_cryptopay_invoices для APScheduler.
    Ловит исключения, чтобы не ронять планировщик.
    """
    try:
        await poll_cryptopay_invoices(bot)
    except Exception:
        logger.exception("Crypto Pay polling: необработанная ошибка")


# ═══════════════════════════════════════════════════════════════
# УПРАВЛЕНИЕ
# ═══════════════════════════════════════════════════════════════

def start_scheduler(bot: Bot) -> None:
    """Регистрирует задачи и запускает планировщик."""

    # ─── 1. Ежедневный авто-разбан ───
    scheduler.add_job(
        daily_maintenance,
        trigger=CronTrigger(
            hour=settings.DAILY_CHECK_HOUR,
            minute=settings.DAILY_CHECK_MINUTE,
            timezone=settings.TIMEZONE,
        ),
        args=[bot],
        id="daily_maintenance",
        name="Ежедневное обслуживание (авто-разбан)",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # ─── 2. Опрос Crypto Pay ───
    if cryptopay_client.is_enabled():
        interval = max(5, int(settings.CRYPTOPAY_POLL_INTERVAL or 15))
        scheduler.add_job(
            cryptopay_polling_job,
            trigger=IntervalTrigger(seconds=interval),
            args=[bot],
            id="cryptopay_polling",
            name="Crypto Pay polling",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        logger.info(
            "Crypto Pay polling зарегистрирован (каждые {} сек)", interval,
        )
    else:
        logger.warning(
            "Crypto Pay polling НЕ зарегистрирован (Crypto Pay отключён).",
        )

    scheduler.start()
    logger.info(
        "Планировщик запущен (TZ={}, ежедневно в {:02d}:{:02d})",
        settings.TIMEZONE,
        settings.DAILY_CHECK_HOUR,
        settings.DAILY_CHECK_MINUTE,
    )


def shutdown_scheduler() -> None:
    """
    Останавливает планировщик.
    Закрытие Crypto Pay клиента делает main.py — там явно вызывается
    cryptopay_client.stop_client() в finally.
    """
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Планировщик остановлен")