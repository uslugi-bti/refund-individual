"""
Асинхронное подключение к БД через SQLAlchemy 2.0.
Движок, фабрика сессий, инициализация схемы, зависимость для хэндлеров.

Система кредитов:
  • Таблица users пересоздаётся под новую схему (credits_balance + demo_*).
  • Таблица payments пересоздаётся под заявки на пополнение баланса.
  • Старые таблицы подписок и докупок дропаются как legacy.

Миграции идемпотентны — повторный запуск ничего не меняет.

Система ИИ:
  • Новая таблица ai_generations создаётся автоматически через create_all.
  • Новые услуги photo и video в service_prices (по умолчанию создаются в queries.py).
"""

import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from config import settings


# ─── Базовый класс моделей ─────────────────────────────────────
class Base(DeclarativeBase):
    """Базовый класс для всех ORM-моделей."""
    pass


# ─── Движок и фабрика сессий ───────────────────────────────────
engine: AsyncEngine = create_async_engine(
    settings.DB_URL,
    echo=False,          # True — если нужно видеть SQL в логах
    future=True,
)

async_session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,   # объекты остаются живыми после commit
    autoflush=False,
)


# ═══════════════════════════════════════════════════════════════
# LEGACY-ТАБЛИЦЫ (подлежат удалению при миграции)
# ═══════════════════════════════════════════════════════════════

_LEGACY_TABLES_TO_DROP: list[str] = [
    "subscription_packages",   # система подписок
    "package_prices",          # цены пакетов
    "addon_prices",            # цены докупок
    "removals",                # лог снятий подписки
    "reminder_log",            # лог напоминаний о подписке
    "prices",                  # совсем старая таблица
]


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ ДЛЯ PRAGMA
# ═══════════════════════════════════════════════════════════════

async def _get_existing_columns(conn, table_name: str) -> set[str]:
    """Возвращает множество колонок, существующих в таблице (SQLite)."""
    result = await conn.execute(text(f"PRAGMA table_info({table_name})"))
    return {row[1] for row in result.fetchall()}


async def _get_table_info(conn, table_name: str) -> list[tuple]:
    """
    Возвращает полную информацию о колонках таблицы (SQLite PRAGMA).
    Формат строки: (cid, name, type, notnull, dflt_value, pk)
    Пустой список — таблицы нет.
    """
    result = await conn.execute(text(f"PRAGMA table_info({table_name})"))
    return result.fetchall()


async def _table_exists(conn, table_name: str) -> bool:
    """Проверяет существование таблицы."""
    result = await conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name=:name"),
        {"name": table_name},
    )
    return result.scalar_one_or_none() is not None


# ═══════════════════════════════════════════════════════════════
# МИГРАЦИЯ: users
# ═══════════════════════════════════════════════════════════════

async def _migrate_users_table(conn) -> None:
    """
    Пересоздаёт таблицу users под новую схему (кредиты).

    SQLite не умеет DROP COLUMN, поэтому обходим:
      1. Создаём users_new с нужной схемой.
      2. Копируем сохраняемые поля.
      3. Дропаем старую users.
      4. Переименовываем users_new → users.
      5. Восстанавливаем индексы.

    Идемпотентно: если в users уже есть credits_balance и нет
    subscription_until — миграция не выполняется.
    """
    if not await _table_exists(conn, "users"):
        # Чистая БД — create_all создаст сразу правильную схему.
        return

    existing = await _get_existing_columns(conn, "users")

    # Уже новой схемы — пропускаем.
    if "credits_balance" in existing and "subscription_until" not in existing:
        return

    # Определяем, какие поля есть в старой БД, чтобы копировать корректно.
    has_demo = "demo_checks_limit" in existing
    has_last_reminder = "last_reminder_sent_at" in existing

    # ─── Строим список полей для INSERT SELECT ───
    target_cols = [
        "id", "username", "full_name", "registered_at",
        "credits_balance",
        "demo_checks_limit", "demo_checks_used",
        "demo_poa_limit", "demo_poa_used",
        "is_banned", "ban_until", "ban_reason",
        "last_reminder_sent_at",
    ]

    # Заглушки для полей, которых нет в старой БД.
    select_exprs: list[str] = []
    for col in target_cols:
        if col == "credits_balance":
            select_exprs.append("0")
        elif col in ("demo_checks_limit", "demo_checks_used",
                     "demo_poa_limit", "demo_poa_used"):
            select_exprs.append(col if has_demo else "0")
        elif col == "last_reminder_sent_at":
            select_exprs.append(
                "last_reminder_sent_at" if has_last_reminder else "NULL"
            )
        else:
            # id, username, full_name, registered_at, is_banned, ban_until, ban_reason
            select_exprs.append(col)

    # ─── Создаём users_new ───
    await conn.execute(text("""
        CREATE TABLE users_new (
            id INTEGER PRIMARY KEY,
            username VARCHAR(64),
            full_name VARCHAR(255),
            registered_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            credits_balance INTEGER NOT NULL DEFAULT 0,
            demo_checks_limit INTEGER NOT NULL DEFAULT 0,
            demo_checks_used INTEGER NOT NULL DEFAULT 0,
            demo_poa_limit INTEGER NOT NULL DEFAULT 0,
            demo_poa_used INTEGER NOT NULL DEFAULT 0,
            is_banned BOOLEAN NOT NULL DEFAULT 0,
            ban_until DATETIME,
            ban_reason TEXT,
            last_reminder_sent_at DATETIME
        )
    """))

    # ─── Копируем данные ───
    await conn.execute(text(f"""
        INSERT INTO users_new ({", ".join(target_cols)})
        SELECT {", ".join(select_exprs)}
        FROM users
    """))

    # ─── Дроп старой и переименование ───
    await conn.execute(text("DROP TABLE users"))
    await conn.execute(text("ALTER TABLE users_new RENAME TO users"))


# ═══════════════════════════════════════════════════════════════
# МИГРАЦИЯ: users — бесплатный доступ (free_*)
# ═══════════════════════════════════════════════════════════════

async def _migrate_users_free_access(conn) -> None:
    """
    Добавляет в users поля бесплатного доступа:
      • free_checks
      • free_poa
      • free_policy
      • free_photo
      • free_video

    Все BOOLEAN NOT NULL DEFAULT 0.

    Идемпотентно: добавляет только те колонки, которых нет.
    SQLite поддерживает ADD COLUMN — пересоздание не требуется.
    """
    if not await _table_exists(conn, "users"):
        return

    existing = await _get_existing_columns(conn, "users")

    new_cols: list[str] = [
        "free_checks",
        "free_poa",
        "free_policy",
        "free_photo",
        "free_video",
    ]

    for col_name in new_cols:
        if col_name in existing:
            continue
        await conn.execute(text(
            f"ALTER TABLE users ADD COLUMN {col_name} "
            f"BOOLEAN NOT NULL DEFAULT 0"
        ))

# ═══════════════════════════════════════════════════════════════
# МИГРАЦИЯ: payments
# ═══════════════════════════════════════════════════════════════

async def _migrate_payments_table(conn) -> None:
    """
    Пересоздаёт таблицу payments под новую схему (покупка кредитов).

    Идемпотентно: если в payments уже есть credits_amount и нет
    period — миграция не выполняется.
    """
    if not await _table_exists(conn, "payments"):
        return

    existing = await _get_existing_columns(conn, "payments")

    # Уже новой схемы — пропускаем.
    if "credits_amount" in existing and "period" not in existing:
        return

    # ─── Создаём payments_new ───
    await conn.execute(text("""
        CREATE TABLE payments_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id BIGINT NOT NULL,
            kind VARCHAR(16) NOT NULL DEFAULT 'credits',
            credits_amount INTEGER NOT NULL DEFAULT 0,
            amount INTEGER NOT NULL DEFAULT 0,
            payment_comment VARCHAR(32),
            status VARCHAR(16) NOT NULL DEFAULT 'pending',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            processed_at DATETIME,
            processed_by BIGINT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
    """))

    # ─── Копируем данные (только pending/approved/rejected по кредитам, если были) ───
    #
    # Старые заявки на подписку/докупки нам не нужны — их нельзя
    # корректно перенести. Переносим только те, у которых kind='credits',
    # но таких записей в старой БД не было, поэтому копируем "по нулям":
    # можно оставить старые заявки как "историю", но проще их не тащить.
    #
    # Решение: НЕ копируем старые заявки вообще. Схема полностью новая.

    # ─── Дроп старой и переименование ───
    await conn.execute(text("DROP TABLE payments"))
    await conn.execute(text("ALTER TABLE payments_new RENAME TO payments"))

    # ─── Индексы ───
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_payments_user_id ON payments (user_id)"
    ))
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_payments_status ON payments (status)"
    ))
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_payments_kind ON payments (kind)"
    ))

# ═══════════════════════════════════════════════════════════════
# МИГРАЦИЯ: payments — поля Crypto Pay
# ═══════════════════════════════════════════════════════════════

async def _migrate_payments_cryptopay(conn) -> None:
    """
    Добавляет в payments поля для Crypto Pay:
      • provider       — 'manual' | 'cryptopay' (default 'manual')
      • invoice_id     — ID инвойса в Crypto Pay
      • pay_url        — ссылка на оплату
      • asset          — валюта ('USDT', 'TON', ...)

    Идемпотентно: добавляет только те колонки, которых нет.
    SQLite поддерживает ADD COLUMN — пересоздание не требуется.
    """
    if not await _table_exists(conn, "payments"):
        return

    existing = await _get_existing_columns(conn, "payments")

    new_cols: list[tuple[str, str]] = [
        ("provider", "VARCHAR(16) NOT NULL DEFAULT 'manual'"),
        ("invoice_id", "INTEGER"),
        ("pay_url", "VARCHAR(512)"),
        ("asset", "VARCHAR(16)"),
    ]

    for col_name, col_def in new_cols:
        if col_name in existing:
            continue
        await conn.execute(text(
            f"ALTER TABLE payments ADD COLUMN {col_name} {col_def}"
        ))

    # ─── Индексы на новые поля (идемпотентно) ───
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_payments_provider "
        "ON payments (provider)"
    ))
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_payments_invoice_id "
        "ON payments (invoice_id)"
    ))

# ═══════════════════════════════════════════════════════════════
# МИГРАЦИЯ: broadcasts
# ═══════════════════════════════════════════════════════════════

async def _migrate_broadcasts_table(conn) -> None:
    """
    Пересоздаёт таблицу broadcasts под новую схему (голосовые рассылки).

    Новые поля:
      • kind           — 'text' | 'voice'
      • from_chat_id   — для kind='voice'
      • src_message_id — для kind='voice'
      • caption        — текст перед ГС
      • text           — теперь nullable

    Идемпотентно: если в broadcasts уже есть kind — пропускаем.
    """
    if not await _table_exists(conn, "broadcasts"):
        return

    existing = await _get_existing_columns(conn, "broadcasts")

    # Уже новой схемы — пропускаем.
    if "kind" in existing:
        return

    # ─── Создаём broadcasts_new ───
    await conn.execute(text("""
        CREATE TABLE broadcasts_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id BIGINT NOT NULL,
            kind VARCHAR(16) NOT NULL DEFAULT 'text',
            text TEXT,
            from_chat_id BIGINT,
            src_message_id INTEGER,
            caption TEXT,
            sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            total INTEGER NOT NULL DEFAULT 0,
            sent_count INTEGER NOT NULL DEFAULT 0,
            blocked_count INTEGER NOT NULL DEFAULT 0,
            error_count INTEGER NOT NULL DEFAULT 0
        )
    """))

    # ─── Копируем данные (старые рассылки — все текстовые) ───
    await conn.execute(text("""
        INSERT INTO broadcasts_new
            (id, admin_id, kind, text, sent_at,
             total, sent_count, blocked_count, error_count)
        SELECT id, admin_id, 'text', text, sent_at,
               total, sent_count, blocked_count, error_count
        FROM broadcasts
    """))

    # ─── Дроп старой и переименование ───
    await conn.execute(text("DROP TABLE broadcasts"))
    await conn.execute(text("ALTER TABLE broadcasts_new RENAME TO broadcasts"))

    # ─── Индексы ───
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_broadcasts_admin_id "
        "ON broadcasts (admin_id)"
    ))
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_broadcasts_kind "
        "ON broadcasts (kind)"
    ))
    await conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_broadcasts_sent_at "
        "ON broadcasts (sent_at)"
    ))

# ═══════════════════════════════════════════════════════════════
# МИГРАЦИЯ: дроп legacy-таблиц
# ═══════════════════════════════════════════════════════════════

async def _drop_legacy_tables(conn) -> None:
    """Удаляет устаревшие таблицы, оставшиеся от старой системы подписок."""
    for table_name in _LEGACY_TABLES_TO_DROP:
        await conn.execute(text(f"DROP TABLE IF EXISTS {table_name}"))


async def run_migrations() -> None:
    """
    Точечные миграции для существующих SQLite-БД.

    Порядок:
      1. Пересоздаём users (система кредитов).
      2. Добавляем в users поля бесплатного доступа (free_*).
      3. Пересоздаём payments (заявки на пополнение).
      4. Добавляем в payments поля Crypto Pay.
      5. Пересоздаём broadcasts (голосовые рассылки).
      6. Дропаем legacy-таблицы.

    Идемпотентна: повторный запуск ничего не меняет.
    """
    async with engine.begin() as conn:
        await _migrate_users_table(conn)
        await _migrate_users_free_access(conn)
        await _migrate_payments_table(conn)
        await _migrate_payments_cryptopay(conn)
        await _migrate_broadcasts_table(conn)
        await _drop_legacy_tables(conn)


# ═══════════════════════════════════════════════════════════════
# ИНИЦИАЛИЗАЦИЯ БД
# ═══════════════════════════════════════════════════════════════

async def init_db() -> None:
    """
    Создаёт папки, все таблицы, прогоняет точечные миграции.
    Вызывается один раз при старте бота.
    """
    # Гарантируем существование директорий (SQLite не создаёт их сам)
    os.makedirs(settings.DATA_DIR, exist_ok=True)
    os.makedirs(settings.EXPORT_DIR, exist_ok=True)

    # Импорт моделей нужен, чтобы Base.metadata знал о таблицах
    from database import models  # noqa: F401

    # 1. create_all — новые таблицы (service_prices, credit_transactions, ai_generations)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # 2. Миграции — пересоздание users / payments, дроп legacy.
    await run_migrations()


async def close_db() -> None:
    """Корректно закрывает пул соединений при остановке бота."""
    await engine.dispose()


# ═══════════════════════════════════════════════════════════════
# КОНТЕКСТНЫЙ МЕНЕДЖЕР СЕССИИ
# ═══════════════════════════════════════════════════════════════

@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Сессия с ручным управлением транзакцией.

    Использование в сервисах и планировщике:

        async with get_session() as session:
            ...  # изменения
            await session.commit()   # ← коммитим сами

    При исключении — автоматический rollback.
    """
    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


# ═══════════════════════════════════════════════════════════════
# ЗАВИСИМОСТЬ ДЛЯ AIOGRAM
# ═══════════════════════════════════════════════════════════════

async def session_dependency() -> AsyncGenerator[AsyncSession, None]:
    """
    Зависимость для внедрения сессии в хэндлеры через middleware:

        async def handler(message: Message, session: AsyncSession):
            ...
            await session.commit()   # ← коммитим сами

    Регистрируется в main.py как middleware.

    ВАЖНО: автокоммита здесь нет. Осознанное решение — коммит делает
    тот, кто знает, что изменения завершены (хэндлер или сервис).

    При исключении — rollback.
    """
    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise