"""
Настройка логирования через loguru.
Пишем в консоль (красиво) + в файл с ротацией.
"""

import sys
from pathlib import Path

from loguru import logger

from config import settings


# ─── Директория для логов ──────────────────────────────────────
LOG_DIR = Path(settings.DATA_DIR) / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOG_FILE = LOG_DIR / "bot.log"


# ═══════════════════════════════════════════════════════════════
# ФОРМАТЫ
# ═══════════════════════════════════════════════════════════════

CONSOLE_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> — "
    "<level>{message}</level>"
)

FILE_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | "
    "{level: <8} | "
    "{name}:{function}:{line} — "
    "{message}"
)


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКА
# ═══════════════════════════════════════════════════════════════

def setup_logger() -> None:
    """
    Инициализация логгера.
    Вызывается один раз в main.py перед запуском бота.
    """
    # Убираем дефолтный хэндлер loguru
    logger.remove()

    # ─── Консоль ───
    logger.add(
        sys.stdout,
        level=settings.LOG_LEVEL,
        format=CONSOLE_FORMAT,
        colorize=True,
        backtrace=True,
        diagnose=False,   # diagnose=True показывает значения переменных — не для прода
        enqueue=True,     # безопасно при многопоточности/async
    )

    # ─── Файл (ротация + сжатие) ───
    logger.add(
        LOG_FILE,
        level=settings.LOG_LEVEL,
        format=FILE_FORMAT,
        rotation="10 MB",       # новый файл каждые 10 МБ
        retention="14 days",    # хранить 14 дней
        compression="zip",      # архивировать старые
        encoding="utf-8",
        backtrace=True,
        diagnose=False,
        enqueue=True,
    )

    # ─── Отдельный файл под ошибки ───
    logger.add(
        LOG_DIR / "errors.log",
        level="ERROR",
        format=FILE_FORMAT,
        rotation="10 MB",
        retention="30 days",
        compression="zip",
        encoding="utf-8",
        backtrace=True,
        diagnose=True,   # для ошибок — полезно видеть переменные
        enqueue=True,
    )

    logger.info("Логгер инициализирован. Уровень: {}", settings.LOG_LEVEL)


# ═══════════════════════════════════════════════════════════════
# ЭКСПОРТ
# ═══════════════════════════════════════════════════════════════

__all__ = ["logger", "setup_logger"]