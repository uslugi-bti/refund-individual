"""
Сервис-слой для работы с кредитами и бесплатным доступом.

Функции:
  • consume_or_fail       — списать за услугу (демо / кредиты / доступ).
  • can_afford            — проверить без списания.
  • grant_credits         — начислить кредиты (админ / покупка / refund).
  • revoke_credits        — списать кредиты админом.
  • get_balance           — текущий баланс.
  • get_price             — цена услуги в кредитах.
  • format_price_credits  — «2 кредита» / «бесплатно».
  • pluralize_credits     — склонение слова «кредит».

Приоритет источника при списании:
  1. Демо (только checks/poa, если не потрачено).
  2. Кредиты (если хватает на балансе).
  3. Бесплатный доступ (если free_<resource>=True).
  4. Отказ.

Коммит — на вызывающем.

ВАЖНО (фикс бага «кредиты не списываются»):
  db_user приходит из middleware как DETACHED-объект (сессия middleware
  уже закрыта). Изменения на нём SQLAlchemy не видит и в БД не сохраняет.
  Поэтому перед любой мутацией юзера мы ПЕРЕЗАГРУЖАЕМ его в текущей
  сессии через session.get(..., populate_existing=True).

  Дополнительно: убран ручной инкремент user.demo_*_used в check_and_consume,
  потому что q.consume_demo_limit УЖЕ инкрементит поле в БД. Раньше это
  приводило к двойному списанию демо в памяти.
"""

from __future__ import annotations

from typing import Optional

from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import (
    User,
    SERVICE_CHECKS,
    SERVICE_POA,
    SERVICE_POLICY,
    SERVICE_POSTAL,
    SERVICE_CODES,
)
from keyboards.user_kb import CALLBACK_CREDITS_TOPUP
from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ИСТОЧНИКИ
# ═══════════════════════════════════════════════════════════════

SOURCE_DEMO = "demo"
SOURCE_CREDITS = "credits"
SOURCE_FREE_ACCESS = "free_access"


# ═══════════════════════════════════════════════════════════════
# НАЗВАНИЯ УСЛУГ (для UI)
# ═══════════════════════════════════════════════════════════════

SERVICE_LABELS: dict[str, str] = {
    SERVICE_CHECKS: "🧾 Чек",
    SERVICE_POA: "📝 Доверенность",
    SERVICE_POLICY: "📄 Полис",
    SERVICE_POSTAL: "📮 Почтовый чек",
}


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def pluralize_credits(n: int) -> str:
    """
    Склонение слова «кредит»:
      1 кредит, 2 кредита, 5 кредитов.
    """
    n = abs(int(n))
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        word = "кредит"
    elif mod10 in (2, 3, 4) and mod100 not in (12, 13, 14):
        word = "кредита"
    else:
        word = "кредитов"
    return f"{n} {word}"


def format_price_credits(price: int) -> str:
    """
    Цена услуги в кредитах для UI.
    0 → 'бесплатно'
    >0 → '2 кредита'
    """
    if price <= 0:
        return "бесплатно"
    return pluralize_credits(price)


def get_balance(user: User) -> int:
    """Текущий баланс кредитов."""
    return user.credits_balance


async def get_price(
    session: AsyncSession,
    resource: str,
) -> int:
    """Цена услуги в кредитах (из БД). 0, если не задана."""
    sp = await q.get_service_price(session, resource)
    return sp.price_credits if sp is not None else 0


async def _reload_user_in_session(
    session: AsyncSession,
    user_id: int,
) -> Optional[User]:
    """
    Перезагружает User в ТЕКУЩЕЙ сессии.

    КРИТИЧНО: db_user из middleware — detached. Изменения на нём
    не сохраняются. Эта функция возвращает объект, привязанный
    к `session`, — с ним можно работать и flush/commit зафиксирует.
    """
    return await session.get(User, user_id, populate_existing=True)


# ═══════════════════════════════════════════════════════════════
# ПРОВЕРКА БЕЗ СПИСАНИЯ
# ═══════════════════════════════════════════════════════════════

def has_demo(user: User, resource: str) -> bool:
    """
    Есть ли демо-единица для этого ресурса.
    Демо есть только для checks / poa.
    """
    if resource == SERVICE_CHECKS:
        return user.demo_checks_remaining > 0
    if resource == SERVICE_POA:
        return user.demo_poa_remaining > 0
    return False


def has_free_access(user: User, resource: str) -> bool:
    """
    Есть ли у юзера бесплатный доступ к ресурсу.
    resource: 'checks' | 'poa' | 'policy' | 'photo' | 'video'
    """
    return user.has_free(resource)


async def can_afford(
    session: AsyncSession,
    user: User,
    resource: str,
) -> tuple[bool, str]:
    """
    Проверяет без списания, может ли юзер выполнить услугу.

    Возвращает (ok, source):
      • (True, 'demo')        — сработает демо
      • (True, 'credits')     — хватит кредитов
      • (True, 'free_access') — есть бесплатный доступ
      • (False, '')           — нет ни демо, ни кредитов, ни доступа
    """
    # 1. Демо
    if has_demo(user, resource):
        return True, SOURCE_DEMO

    # 2. Кредиты
    price = await get_price(session, resource)
    if price == 0:
        # Услуга бесплатная — можно всегда.
        return True, SOURCE_CREDITS

    if user.credits_balance >= price:
        return True, SOURCE_CREDITS

    # 3. Бесплатный доступ
    if has_free_access(user, resource):
        return True, SOURCE_FREE_ACCESS

    return False, ""


# ═══════════════════════════════════════════════════════════════
# ОПРЕДЕЛЕНИЕ ИСТОЧНИКА
# ═══════════════════════════════════════════════════════════════

def resolve_source(user: User, resource: str, price: int) -> str:
    """
    Определяет источник для списания. Приоритет:
      1. Демо (checks / poa)
      2. Кредиты
      3. Бесплатный доступ
      4. Пустая строка — нет доступа ни к чему
    """
    # 1. Демо
    if has_demo(user, resource):
        return SOURCE_DEMO

    # 2. Кредиты (если цена > 0 и хватает)
    if price > 0 and user.credits_balance >= price:
        return SOURCE_CREDITS
    if price == 0:
        return SOURCE_CREDITS

    # 3. Бесплатный доступ
    if has_free_access(user, resource):
        return SOURCE_FREE_ACCESS

    return ""


# ═══════════════════════════════════════════════════════════════
# СПИСАНИЕ
# ═══════════════════════════════════════════════════════════════

async def check_and_consume(
    session: AsyncSession,
    user: User,
    resource: str,
    *,
    source: Optional[str] = None,
) -> tuple[bool, str]:
    """
    Списывает единицу ресурса из указанного источника.

    :param source: 'demo' / 'credits' / 'free_access' / None (автоопределение)
    :return: (ok, source_used), где source_used:
        'demo' | 'credits' | 'free_access' | ''

    ВАЖНО: не коммитит — коммит делает вызывающий.
    """
    # ─── КРИТИЧНО: перезагружаем юзера в ТЕКУЩЕЙ сессии ───
    # db_user из middleware — detached. Без этой строки
    # user.credits_balance -= price не сохранится в БД.
    user = await _reload_user_in_session(session, user.id)
    if user is None:
        return False, ""

    if source is None:
        ok, source = await can_afford(session, user, resource)
        if not ok:
            return False, ""

    # ─── Демо ───
    if source == SOURCE_DEMO:
        if not has_demo(user, resource):
            return False, ""

        ok_demo = await q.consume_demo_limit(session, user.id, resource, 1)
        if not ok_demo:
            return False, ""

        # УБРАНО: ручное user.demo_*_used += 1
        # q.consume_demo_limit уже инкрементит поле в БД через session.get.
        # Двойной инкремент приводил к «−2 демо за одну услугу» в памяти.

        await q.add_credit_transaction(
            session,
            user_id=user.id,
            kind="demo",
            amount=0,
            resource=resource,
            comment="Демо-доступ",
        )
        return True, SOURCE_DEMO

    # ─── Кредиты ───
    if source == SOURCE_CREDITS:
        price = await get_price(session, resource)

        if price == 0:
            await q.add_credit_transaction(
                session,
                user_id=user.id,
                kind="spend",
                amount=0,
                resource=resource,
                comment="Бесплатная услуга",
            )
            return True, SOURCE_CREDITS

        if user.credits_balance < price:
            return False, ""

        user.credits_balance -= price        # ← теперь в session, сохранится
        await q.add_credit_transaction(
            session,
            user_id=user.id,
            kind="spend",
            amount=-price,
            resource=resource,
            comment=f"Списано за услугу: {SERVICE_LABELS.get(resource, resource)}",
        )
        await session.flush()
        return True, SOURCE_CREDITS

    # ─── Бесплатный доступ ───
    if source == SOURCE_FREE_ACCESS:
        if not has_free_access(user, resource):
            return False, ""

        await q.add_credit_transaction(
            session,
            user_id=user.id,
            kind="free_access",
            amount=0,
            resource=resource,
            comment="По бесплатному доступу",
        )
        return True, SOURCE_FREE_ACCESS

    return False, ""


async def consume_or_fail(
    cb: CallbackQuery,
    session: AsyncSession,
    user: User,
    resource: str,
) -> bool:
    """
    Списывает единицу ресурса, автоматически выбирая источник:
      • демо (для checks / poa, если не потрачено) → demo
      • кредиты (если хватает на балансе)          → credits
      • бесплатный доступ (если free_<resource>)   → free_access
      • иначе — alert «недостаточно кредитов» + inline «пополнить»

    ВАЖНО: НЕ коммитит — коммит делает вызывающий.
    """
    from utils.telegram_helpers import safe_answer

    ok, source_used = await check_and_consume(session, user, resource)

    if ok:
        # ─── Синхронизируем поля в объект хэндлера ───
        # check_and_consume перезагрузил user в session — но это ДРУГОЙ
        # Python-объект. Обновляем поля у пришедшего сюда db_user, чтобы
        # хэндлер видел свежий баланс.
        fresh = await _reload_user_in_session(session, user.id)
        if fresh is not None:
            user.credits_balance = fresh.credits_balance
            user.demo_checks_used = fresh.demo_checks_used
            user.demo_poa_used = fresh.demo_poa_used

        if source_used == SOURCE_DEMO:
            logger.info(
                "Списано ДЕМО: user_id={}, resource={}, осталось демо={}",
                user.id, resource, _demo_remaining_str(user, resource),
            )
        elif source_used == SOURCE_CREDITS:
            logger.info(
                "Списаны КРЕДИТЫ: user_id={}, resource={}, баланс={}",
                user.id, resource, user.credits_balance,
            )
        elif source_used == SOURCE_FREE_ACCESS:
            logger.info(
                "По БЕСПЛАТНОМУ ДОСТУПУ: user_id={}, resource={}",
                user.id, resource,
            )
        return True

    # ─── Не хватило ничего ───
    price = await get_price(session, resource)
    label = SERVICE_LABELS.get(resource, resource)

    text = (
        f"⚠️ <b>Недостаточно кредитов</b>\n\n"
        f"{label} стоит: <b>{format_price_credits(price)}</b>\n"
        f"💰 Ваш баланс: <b>{pluralize_credits(user.credits_balance)}</b>\n\n"
        f"Пополните баланс, чтобы продолжить."
    )

    await safe_answer(cb, "⚠️ Недостаточно кредитов", show_alert=True)

    try:
        from keyboards.user_kb import topup_prompt_inline
        await cb.message.answer(
            text,
            parse_mode="HTML",
            reply_markup=topup_prompt_inline(),
        )
    except Exception as e:
        logger.warning("Не удалось показать сообщение о нехватке кредитов: {}", e)

    return False


def _demo_remaining_str(user: User, resource: str) -> str:
    """Короткая строка «N/M» для логов."""
    if resource == SERVICE_CHECKS:
        return f"{user.demo_checks_remaining}/{user.demo_checks_limit}"
    if resource == SERVICE_POA:
        return f"{user.demo_poa_remaining}/{user.demo_poa_limit}"
    return "—"


# ═══════════════════════════════════════════════════════════════
# НАЧИСЛЕНИЕ
# ═══════════════════════════════════════════════════════════════

async def grant_credits(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    kind: str = "grant",
    comment: Optional[str] = None,
    admin_id: Optional[int] = None,
    related_payment_id: Optional[int] = None,
) -> Optional[User]:
    """
    Начисляет кредиты юзеру. Пишет в credit_transactions.

    :param kind: 'grant' | 'purchase' | 'refund'
    :param amount: положительное целое. Валидация: <= 0 → ValueError.

    Не коммитит — коммит делает вызывающий.
    """
    if amount <= 0:
        raise ValueError("Сумма начисления должна быть > 0")

    user = await session.get(User, user_id)
    if user is None:
        return None

    user.credits_balance += amount
    await session.flush()

    await q.add_credit_transaction(
        session,
        user_id=user_id,
        kind=kind,
        amount=amount,
        comment=comment,
        admin_id=admin_id,
        related_payment_id=related_payment_id,
    )

    logger.info(
        "Начислены кредиты: user_id={}, amount={}, kind={}, admin_id={}, "
        "payment_id={}, новый баланс={}",
        user_id, amount, kind, admin_id, related_payment_id, user.credits_balance,
    )
    return user


# ═══════════════════════════════════════════════════════════════
# СПИСАНИЕ АДМИНОМ
# ═══════════════════════════════════════════════════════════════

async def revoke_credits(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    admin_id: int,
    comment: Optional[str] = None,
) -> Optional[User]:
    """
    Списывает кредиты у юзера (админ вручную).
    Баланс не уходит в минус: списывается не больше, чем есть.

    Пишет в credit_transactions (kind='revoke').

    Не коммитит — коммит делает вызывающий.
    """
    if amount <= 0:
        raise ValueError("Сумма списания должна быть > 0")

    user = await session.get(User, user_id)
    if user is None:
        return None

    actual = min(amount, user.credits_balance)
    if actual <= 0:
        return user  # списывать нечего

    user.credits_balance -= actual
    await session.flush()

    await q.add_credit_transaction(
        session,
        user_id=user_id,
        kind="revoke",
        amount=-actual,
        comment=comment,
        admin_id=admin_id,
    )

    logger.info(
        "Списаны кредиты админом: user_id={}, запрошено={}, списано={}, "
        "admin_id={}, новый баланс={}",
        user_id, amount, actual, admin_id, user.credits_balance,
    )
    return user