"""
Конфигурация бота.
Все секреты и изменяемые параметры — в .env (см. .env.example).

Система кредитов:
  • Платёжный провайдер — Crypto Pay (Crypto Bot / CryptoTestnetBot).
  • Режим (testnet / mainnet / disabled) задаётся через CRYPTOPAY_NETWORK.
  • Если CRYPTOPAY_TOKEN пустой ИЛИ CRYPTOPAY_NETWORK=disabled — пополнение
    баланса отключено, бот продолжает работать без него.

Система ИИ (всё через fal.ai):
  • Фото: Nano Banana (fal-ai/nano-banana/edit).
  • Видео: MiniMax Hailuo 02 (fal-ai/minimax/hailuo-02/standard/image-to-video).
  • Если FAL_API_KEY пустой ИЛИ AI_GENERATION_ENABLED=False —
    функции генерации отключены.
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

    # ─── Telegram ───────────────────────────────────────────────
    BOT_TOKEN: str = Field(..., description="Токен бота от @BotFather")
    ADMIN_ID: int = Field(..., description="Telegram ID администратора")

    # ─── База данных ────────────────────────────────────────────
    DB_URL: str = Field(
        default="sqlite+aiosqlite:///data/bot.db",
        description="URL подключения к БД (SQLAlchemy async)",
    )

    # ─── Пути ───────────────────────────────────────────────────
    DATA_DIR: str = Field(default="data")
    EXPORT_DIR: str = Field(default="data/exports")
    CONTENT_DIR: str = Field(default="content")

    # ─── Бизнес-логика ──────────────────────────────────────────
    TIMEZONE: str = Field(default="Europe/Kyiv")
    DAILY_CHECK_HOUR: int = Field(
        default=10,
        description="Час, в который запускается ежедневная проверка (авто-разбан)",
    )
    DAILY_CHECK_MINUTE: int = Field(default=0)

    # ─── Удаление метаданных ────────────────────────────────────
    TMP_DIR: str = Field(
        default="data/tmp",
        description="Временная папка для файлов при удалении метаданных",
    )

    MAX_FILE_SIZE_PHOTO_MB: int = Field(
        default=20,
        description="Максимальный размер одного фото (МБ). Telegram Bot API: 20 МБ",
    )
    MAX_FILE_SIZE_VIDEO_MB: int = Field(
        default=20,
        description=(
            "Максимальный размер одного видео (МБ). "
            "Telegram Bot API: 20 МБ без Local Bot API Server"
        ),
    )
    MAX_FILE_SIZE_DOC_MB: int = Field(
        default=20,
        description="Максимальный размер одного документа (МБ). Telegram Bot API: 20 МБ",
    )

    MAX_FILES_PER_BATCH: int = Field(
        default=10,
        description="Максимум файлов за один сеанс удаления метаданных",
    )

    # ─── Telegram Bot API base URL ──────────────────────────────
    BOT_API_BASE_URL: str = Field(
        default="https://api.telegram.org/bot",
        description=(
            "Base URL Telegram Bot API. "
            "Для Local Bot API Server: http://localhost:8081/bot"
        ),
    )

    # ─── Crypto Pay ─────────────────────────────────────────────
    CRYPTOPAY_TOKEN: str = Field(
        default="",
        description=(
            "API-токен Crypto Pay. "
            "Testnet: получить у @CryptoTestnetBot. "
            "Mainnet: получить у @CryptoBot. "
            "Пустая строка = пополнение баланса отключено."
        ),
    )

    CRYPTOPAY_NETWORK: str = Field(
        default="testnet",
        description=(
            "Режим работы Crypto Pay: "
            "'testnet' | 'mainnet' | 'disabled'. "
            "Если 'disabled' — пополнение отключено независимо от токена."
        ),
    )

    CRYPTOPAY_POLL_INTERVAL: int = Field(
        default=15,
        description=(
            "Интервал опроса Crypto Pay (в секундах) для проверки "
            "статусов pending-инвойсов. По умолчанию 15."
        ),
    )

    CRYPTOPAY_INVOICE_TTL: int = Field(
        default=3600,
        description=(
            "Срок жизни инвойса в Crypto Pay (в секундах). "
            "По умолчанию 3600 (1 час). После истечения инвойс "
            "переходит в статус 'expired'."
        ),
    )

    CRYPTOPAY_ASSET: str = Field(
        default="USDT",
        description=(
            "Валюта инвойса. По умолчанию 'USDT' (TRC20/BEP20 — на усмотрение "
            "Crypto Pay). Другие варианты: 'TON', 'BTC', 'ETH', 'TRX', и др."
        ),
    )

    # ─── fal.ai (ВСЁ: фото и видео) ─────────────────────────────
    FAL_API_KEY: str = Field(
        default="",
        description="API-ключ fal.ai для генерации фото и видео.",
    )

    FAL_IMAGE_MODEL: str = Field(
        default="fal-ai/nano-banana/edit",
        description="Модель для генерации/редактирования фото (Nano Banana).",
    )

    FAL_VIDEO_MODEL: str = Field(
        default="fal-ai/minimax/hailuo-02/standard/image-to-video",
        description=(
            "Модель видео на fal.ai. По умолчанию — MiniMax Hailuo 02 Standard "
            "(он же MiniMax H3 Max, 6 секунд, 768P)."
        ),
    )

    FAL_TIMEOUT_SEC: int = Field(
        default=1200,
        description="Таймаут на одну генерацию (в секундах). По умолчанию 20 минут.",
    )

    FAL_MAX_RETRIES: int = Field(
        default=3,
        description="Количество попыток при ошибках fal.ai (сеть, таймаут).",
    )

    # ─── Глобальный флаг ────────────────────────────────────────
    AI_GENERATION_ENABLED: bool = Field(
        default=True,
        description="Глобальный флаг для включения/отключения ИИ-генерации.",
    )

    # ─── Прочее ─────────────────────────────────────────────────
    LOG_LEVEL: str = Field(default="INFO")


settings = Settings()