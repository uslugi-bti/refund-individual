"""
Точка входа бота (индивидуальная версия).

Упрощённая версия:
  - без админ-панели
  - без системы кредитов/оплаты
  - без ИИ-генерации
  - без планировщика/банов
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

from handlers import (
    start as h_start,
    user_commands as h_user_commands,
    receipts as h_receipts,
)
from handlers.receipts import receipts_router as h_receipts_stores

from handlers.poa import router as h_poa_entry
from handlers.poa import poa_router as h_poa_types
from handlers.metadata import router as h_meta_entry
from handlers.metadata import metadata_router as h_meta_cleaner

from handlers.policies import router as h_policies_entry
from handlers.policies import policy_router as h_policies_countries

from handlers.postal import router as h_postal_entry
from handlers.postal import postal_router as h_postal_services

from services.pdf_render import start_playwright, stop_playwright


# --- MIDDLEWARE: СЕССИЯ БД ---

class DbSessionMiddleware:
    async def __call__(self, handler, event, data):
        async for session in session_dependency():
            data["session"] = session
            return await handler(event, data)


# --- КОМАНДЫ БОТА ---

async def set_bot_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="help", description="Помощь"),
    ]
    await bot.set_my_commands(commands)


# --- ИНИЦИАЛИЗАЦИЯ БД ---

async def bootstrap_db() -> None:
    await init_db()
    async with get_session() as session:
        await q.ensure_default_settings(session)
        await session.commit()
    logger.info("БД инициализирована")


def cleanup_tmp_dir() -> None:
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


# --- СБОРКА ДИСПЕТЧЕРА ---

def build_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(DbSessionMiddleware())

    dp.include_router(h_start.router)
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


# --- MAIN ---

async def main() -> None:
    setup_logger()
    logger.info("Запуск бота...")

    if not settings.BOT_TOKEN:
        logger.error("BOT_TOKEN не задан в .env")
        sys.exit(1)

    # --- БД ---
    await bootstrap_db()
    cleanup_tmp_dir()

    # --- Playwright (Chromium) для рендера PDF ---
    try:
        await start_playwright()
    except Exception as e:
        logger.error("Не удалось запустить Playwright: {}", e)
        sys.exit(1)

    # --- Bot / Dispatcher ---
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher()

    await set_bot_commands(bot)

    me = await bot.get_me()
    logger.info("Бот @{} (id={}) готов к работе", me.username, me.id)

    # --- Polling ---
    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        logger.info("Остановка...")
        await stop_playwright()
        await close_db()
        await bot.session.close()
        logger.info("Остановлено корректно")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Процесс завершён")
