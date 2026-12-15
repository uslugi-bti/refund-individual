"""
Конфигурация бота (индивидуальная версия).
Все параметры — в .env.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Telegram ---
    BOT_TOKEN: str = Field(..., description="Токен бота от @BotFather")
    OWNER_ID: int = Field(..., description="Telegram ID владельца бота")

    # --- База данных ---
    DB_URL: str = Field(
        default="sqlite+aiosqlite:///data/bot.db",
        description="URL подключения к БД (SQLAlchemy async)",
    )

    # --- Пути ---
    DATA_DIR: str = Field(default="data")
    EXPORT_DIR: str = Field(default="data/exports")

    # --- Часовой пояс ---
    TIMEZONE: str = Field(default="Europe/Kyiv")

    # --- Удаление метаданных ---
    TMP_DIR: str = Field(
        default="data/tmp",
        description="Временная папка для файлов при удалении метаданных",
    )

    MAX_FILE_SIZE_PHOTO_MB: int = Field(default=20)
    MAX_FILE_SIZE_VIDEO_MB: int = Field(default=20)
    MAX_FILE_SIZE_DOC_MB: int = Field(default=20)
    MAX_FILES_PER_BATCH: int = Field(default=10)

    # --- Telegram Bot API base URL ---
    BOT_API_BASE_URL: str = Field(
        default="https://api.telegram.org/bot",
        description="Base URL Telegram Bot API.",
    )

    # --- Прочее ---
    LOG_LEVEL: str = Field(default="INFO")


settings = Settings()
