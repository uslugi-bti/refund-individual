"""
Точка входа бота.

Собирает всё вместе:
  • конфиг, логгер, БД;
  • Crypto Pay клиент (start / stop);
  • fal.ai клиент (start / stop) — для фото и видео;
  • Bot / Dispatcher;
  • middleware (ban_check, DbSessionMiddleware);
  • роутеры (админские и юзерские);
  • планировщик (авто-разбан + Crypto Pay polling);
  • Playwright (Chromium) для рендера PDF.

Порядок инициализации:
  1. bootstrap_db         — таблицы + дефолтные данные.
  2. cleanup_tmp_dir      — очистка временных файлов.
  3. start_playwright     — браузер для PDF.
  4. start_client         — Crypto Pay (может быть отключён).
  5. start_fal            — fal.ai (может быть отключён).
  6. set_bot_commands     — меню команд Telegram.
  7. start_scheduler      — планировщик (проверяет is_enabled()).
"""

import asyncio
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from config import settings
from utils.logger import logger, setup_logger
from database.db import init_db, close_db, session_dependency, get_session
from database import queries as q

from handlers.postal import router as h_postal_entry
from handlers.postal import postal_router as h_postal_services

from middlewares.ban_check import BanCheckMiddleware

from handlers import (
    start as h_start,
    credits as h_credits,
    user_commands as h_user_commands,
    receipts as h_receipts,
    demo as h_demo,
    ai_generation as h_ai_generation,
    examples as h_examples,
    admin_panel as h_admin_panel,
    admin_credits as h_admin_credits,
    admin_content as h_admin_content,
    admin_users as h_admin_users,
    admin_export as h_admin_export,
    admin_broadcast as h_admin_broadcast,
    admin_ai as h_admin_ai,
    admin_examples as h_admin_examples,
)
from handlers.receipts import receipts_router as h_receipts_stores

from handlers.poa import router as h_poa_entry
from handlers.poa import poa_router as h_poa_types
from handlers.metadata import router as h_meta_entry
from handlers.metadata import metadata_router as h_meta_cleaner

from handlers.policies import router as h_policies_entry
from handlers.policies import policy_router as h_policies_countries
from handlers import admin_legit_policies as h_admin_legit_policies

from utils.filters import IsAdmin, IsNotAdmin
from services.scheduler import start_scheduler, shutdown_scheduler
from services.pdf_render import start_playwright, stop_playwright
from services import cryptopay_client
from services import fal_client


# ═══════════════════════════════════════════════════════════════
# MIDDLEWARE: СЕССИЯ БД
# ═══════════════════════════════════════════════════════════════

class DbSessionMiddleware:
    """
    Обёртка над session_dependency.
    Кладёт в data['session'] AsyncSession для всех хэндлеров,
    которые её запросят.

    ВАЖНО: session_dependency НЕ коммитит автоматически.
    Коммит делает хэндлер, когда изменения завершены.
    При исключении — rollback (внутри session_dependency).
    """

    async def __call__(self, handler, event, data):
        async for session in session_dependency():
            data["session"] = session
            return await handler(event, data)


# ═══════════════════════════════════════════════════════════════
# КОМАНДЫ БОТА (для меню Telegram)
# ═══════════════════════════════════════════════════════════════

async def set_bot_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="start", description="Запустить бота"),
        BotCommand(command="balance", description="Мой баланс кредитов"),
        BotCommand(command="examples", description="📸 Примеры работ"),
        BotCommand(command="help", description="Помощь"),
    ]
    await bot.set_my_commands(commands)


# ═══════════════════════════════════════════════════════════════
# ИНИЦИАЛИЗАЦИЯ БД
# ═══════════════════════════════════════════════════════════════

async def bootstrap_db() -> None:
    """
    Создаёт таблицы + дефолтные данные:
      • прайс на услуги (5 записей по 0 кредитов),
      • курс кредита (0 USDT),
      • настройки (реквизиты / инструкции / правила / политика).
    """
    await init_db()
    async with get_session() as session:
        await q.ensure_default_service_prices(session)
        await q.ensure_default_credit_price(session)
        await q.ensure_default_settings(session)
        await session.commit()
    logger.info("БД инициализирована")


def cleanup_tmp_dir() -> None:
    """
    Полностью очищает папку TMP_DIR при старте бота.
    """
    import shutil
    from pathlib import Path

    tmp_dir = Path(settings.TMP_DIR)

    if tmp_dir.exists():
        try:
            file_count = sum(1 for _ in tmp_dir.rglob("*") if _.is_file())
            shutil.rmtree(tmp_dir, ignore_errors=True)
            logger.info(
                "Временная папка {} очищена (удалено файлов: {})",
                tmp_dir, file_count,
            )
        except Exception as e:
            logger.warning("Не удалось очистить {}: {}", tmp_dir, e)

    tmp_dir.mkdir(parents=True, exist_ok=True)


# ═══════════════════════════════════════════════════════════════
# СБОРКА ДИСПЕТЧЕРА
# ═══════════════════════════════════════════════════════════════

def build_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(BanCheckMiddleware())
        observer.outer_middleware(DbSessionMiddleware())

    # ─── Админ-роутеры: IsAdmin ───
    for r in (
        h_admin_panel.router,
        h_admin_credits.router,
        h_admin_content.router,
        h_admin_users.router,
        h_admin_export.router,
        h_admin_broadcast.router,
        h_admin_legit_policies.router,
        h_admin_ai.router,
        h_admin_examples.router,
    ):
        r.message.filter(IsAdmin())
        r.callback_query.filter(IsAdmin())

    # ─── Юзерские роутеры: IsNotAdmin ───
    for r in (
        h_start.router,
        h_credits.router,
        h_demo.router,
        h_ai_generation.router,
        h_examples.router,
        h_receipts.router,
        h_receipts_stores,
        h_poa_entry,
        h_poa_types,
        h_meta_entry,
        h_meta_cleaner,
        h_policies_entry,
        h_policies_countries,
        h_postal_entry,
        h_postal_services, 
        h_user_commands.router,
    ):
        r.message.filter(IsNotAdmin())
        r.callback_query.filter(IsNotAdmin())

    # ─── Регистрация ───
    dp.include_router(h_admin_panel.router)
    dp.include_router(h_admin_credits.router)
    dp.include_router(h_admin_users.router)
    dp.include_router(h_admin_content.router)
    dp.include_router(h_admin_export.router)
    dp.include_router(h_admin_broadcast.router)
    dp.include_router(h_admin_legit_policies.router)
    dp.include_router(h_admin_ai.router)
    dp.include_router(h_admin_examples.router)

    dp.include_router(h_start.router)
    dp.include_router(h_credits.router)
    dp.include_router(h_demo.router)
    dp.include_router(h_ai_generation.router)
    dp.include_router(h_examples.router)
    dp.include_router(h_receipts.router)
    dp.include_router(h_receipts_stores)
    dp.include_router(h_poa_entry)
    dp.include_router(h_poa_types)
    dp.include_router(h_meta_entry)
    dp.include_router(h_meta_cleaner)
    dp.include_router(h_policies_entry)
    dp.include_router(h_policies_countries)
    dp.include_router(h_postal_entry)
    dp.include_router(h_postal_services)
    dp.include_router(h_user_commands.router)

    return dp


# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════

async def main() -> None:
    setup_logger()
    logger.info("🚀 Запуск бота…")

    # ─── Валидация конфига ───
    if not settings.BOT_TOKEN:
        logger.error("BOT_TOKEN не задан в .env")
        sys.exit(1)
    if not settings.ADMIN_ID:
        logger.error("ADMIN_ID не задан в .env")
        sys.exit(1)

    # ─── БД ───
    await bootstrap_db()
    cleanup_tmp_dir()

    # ─── Playwright (Chromium) для рендера PDF ───
    try:
        await start_playwright()
    except Exception as e:
        logger.error("Не удалось запустить Playwright: {}", e)
        sys.exit(1)

    # ─── Crypto Pay клиент ───
    await cryptopay_client.start_client()

    # ─── fal.ai клиент (ИИ: фото и видео) ───
    await fal_client.start_client()

    # ─── Bot / Dispatcher ───
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher()

    # ─── Меню команд ───
    await set_bot_commands(bot)

    # ─── Планировщик ───
    start_scheduler(bot)

    # ─── Инфо о старте ───
    me = await bot.get_me()
    logger.info("Бот @{} (id={}) готов к работе", me.username, me.id)
    logger.info("Админ: {}", settings.ADMIN_ID)
    logger.info(
        "Crypto Pay: {}",
        "включён" if cryptopay_client.is_enabled() else "ОТКЛЮЧЁН",
    )
    logger.info(
        "fal.ai (ИИ): {}",
        "включён" if fal_client.is_enabled() else "ОТКЛЮЧЁН",
    )

    # ─── Уведомить админа о старте ───
    try:
        cryptopay_status = (
            "✅ включён" if cryptopay_client.is_enabled()
            else "⚠️ отключён"
        )
        fal_status = (
            "✅ включён" if fal_client.is_enabled()
            else "⚠️ отключён"
        )
        await bot.send_message(
            settings.ADMIN_ID,
            "✅ <b>Бот запущен</b>\n\n"
            f"⚡️ Crypto Pay: {cryptopay_status}\n"
            f"🤖 fal.ai (ИИ): {fal_status}\n\n"
            "Админ-панель: /admin",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить админа о старте: {}", e)

    # ─── Polling ───
    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        logger.info("Остановка…")
        shutdown_scheduler()
        await cryptopay_client.stop_client()
        await fal_client.stop_client()
        await stop_playwright()
        await close_db()
        await bot.session.close()
        logger.info("Остановлено корректно")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Процесс завершён")