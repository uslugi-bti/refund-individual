"""
CRUD-операции для всех сущностей.

Все функции принимают AsyncSession первым аргументом.

Система кредитов:
  • Работа с прайсом услуг (service_prices).
  • Работа с курсом кредита (Setting credit_price_usdt).
  • Работа с балансом юзера через credits_service (не здесь).
  • Заявки на пополнение (payments, kind='credits').

Демо-лимиты:
  • grant_demo_limits — выдать (идемпотентно).
  • consume_demo_limit — списать.
  • has_demo_remaining — проверить.

ИИ-генерация:
  • create_ai_generation — создать лог-запись.
  • update_ai_generation — обновить статус.
  • get_user_ai_generations — история юзера.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    User,
    Payment,
    Setting,
    ServicePrice,
    CreditTransaction,
    Broadcast,
    LegitPolicyRequest,
    AIGeneration,
    ExampleWork,
    SERVICE_CHECKS,
    SERVICE_POA,
    SERVICE_POLICY,
    SERVICE_PHOTO,
    SERVICE_VIDEO,
    SERVICE_CODES,
    DEMO_CHECKS_LIMIT,
    DEMO_POA_LIMIT,
    SETTING_CREDIT_PRICE,
)
from utils.datetime_utils import ensure_aware, utc_now


# ─── naive-UTC для SQL-запросов (SQLite не хранит tz) ─────────
def _naive_utc_now() -> datetime:
    """Naive UTC для сравнения с полями в SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ═══════════════════════════════════════════════════════════════
# USERS
# ═══════════════════════════════════════════════════════════════

async def get_user(session: AsyncSession, user_id: int) -> Optional[User]:
    return await session.get(User, user_id)


async def get_or_create_user(
    session: AsyncSession,
    user_id: int,
    username: Optional[str] = None,
    full_name: Optional[str] = None,
) -> tuple[User, bool]:
    """
    Возвращает (user, created).
    Если юзер существует — обновляет username/full_name, если изменились.
    """
    user = await session.get(User, user_id)
    if user is None:
        user = User(id=user_id, username=username, full_name=full_name)
        session.add(user)
        await session.flush()
        return user, True

    changed = False
    if username is not None and user.username != username:
        user.username = username
        changed = True
    if full_name is not None and user.full_name != full_name:
        user.full_name = full_name
        changed = True

    if changed:
        await session.flush()

    return user, False


async def get_all_users(
    session: AsyncSession,
    only_banned: bool = False,
) -> Sequence[User]:
    stmt = select(User)
    if only_banned:
        stmt = stmt.where(User.is_banned.is_(True))
    stmt = stmt.order_by(User.registered_at.desc())
    result = await session.execute(stmt)
    return result.scalars().all()


async def count_users(session: AsyncSession) -> int:
    result = await session.execute(select(func.count(User.id)))
    return result.scalar_one()


# ═══════════════════════════════════════════════════════════════
# БЕСПЛАТНЫЙ ДОСТУП (free_*)
# ═══════════════════════════════════════════════════════════════
#
# Флаги в users: free_checks, free_poa, free_policy, free_photo, free_video.
# Админ включает/выключает их из карточки юзера.
#
# Приоритет списания в credits_service:
#   1. Демо (checks / poa)
#   2. Кредиты
#   3. Бесплатный доступ (если free_<resource>=True)
#   4. Отказ
#
# Все функции не коммитят — коммит делает вызывающий.

FREE_RESOURCES: tuple[str, ...] = ("checks", "poa", "policy", "photo", "video")
"""Все ресурсы, у которых может быть бесплатный доступ."""


async def set_free_access(
    session: AsyncSession,
    user_id: int,
    resource: str,
    value: bool,
) -> tuple[bool, Optional[User]]:
    """
    Устанавливает флаг free_<resource> у юзера.

    :param value: True — включить, False — выключить.
    :return: (changed, user), где changed=True — если значение изменилось.

    Не коммитит — коммит делает вызывающий.
    """
    if resource not in FREE_RESOURCES:
        raise ValueError(f"Неизвестный ресурс: {resource}")

    user = await session.get(User, user_id)
    if user is None:
        return False, None

    attr = f"free_{resource}"
    old_value = bool(getattr(user, attr))
    new_value = bool(value)

    if old_value == new_value:
        return False, user

    setattr(user, attr, new_value)
    await session.flush()
    return True, user


async def grant_free_access(
    session: AsyncSession,
    user_id: int,
    resource: str,
) -> tuple[bool, Optional[User]]:
    """
    Включает бесплатный доступ к ресурсу.
    Идемпотентно: если уже был включён — вернёт (False, user).

    :return: (changed, user)
    """
    return await set_free_access(session, user_id, resource, True)


async def revoke_free_access(
    session: AsyncSession,
    user_id: int,
    resource: str,
) -> tuple[bool, Optional[User]]:
    """
    Выключает бесплатный доступ к ресурсу.
    Идемпотентно: если уже был выключен — вернёт (False, user).

    :return: (changed, user)
    """
    return await set_free_access(session, user_id, resource, False)


def get_free_resources(user: User) -> list[str]:
    """
    Список ресурсов, к которым у юзера открыт бесплатный доступ.
    Порядок: checks, poa, policy, photo, video.
    """
    return [r for r in FREE_RESOURCES if getattr(user, f"free_{r}", False)]

# ═══════════════════════════════════════════════════════════════
# БАЛАНС КРЕДИТОВ (raw-доступ)
# ═══════════════════════════════════════════════════════════════
#
# Более высокоуровневые функции (grant_credits / revoke_credits /
# consume_credits) живут в services/credits_service.py, потому что
# они работают со связанной таблицей credit_transactions.

async def set_user_credits_balance(
    session: AsyncSession,
    user_id: int,
    new_balance: int,
) -> Optional[User]:
    """
    Прямая установка баланса (без записи в credit_transactions).
    Используй ТОЛЬКО через credits_service — там пишется лог.
    """
    user = await session.get(User, user_id)
    if user is None:
        return None
    user.credits_balance = max(0, new_balance)
    await session.flush()
    return user


# ═══════════════════════════════════════════════════════════════
# ПРАЙС УСЛУГ
# ═══════════════════════════════════════════════════════════════

async def get_service_price(
    session: AsyncSession,
    resource: str,
) -> Optional[ServicePrice]:
    return await session.get(ServicePrice, resource)


async def get_all_service_prices(
    session: AsyncSession,
) -> Sequence[ServicePrice]:
    stmt = select(ServicePrice).order_by(ServicePrice.resource.asc())
    result = await session.execute(stmt)
    return result.scalars().all()


async def set_service_price(
    session: AsyncSession,
    resource: str,
    price_credits: int,
) -> ServicePrice:
    """
    Устанавливает цену на услугу в кредитах.
    Если записи нет — создаёт.
    """
    existing = await session.get(ServicePrice, resource)
    if existing is None:
        sp = ServicePrice(resource=resource, price_credits=price_credits)
        session.add(sp)
        await session.flush()
        return sp

    existing.price_credits = price_credits
    existing.updated_at = utc_now()
    await session.flush()
    return existing


async def ensure_default_service_prices(session: AsyncSession) -> None:
    """
    Создаёт записи для всех услуг, если их нет.
    Цена по умолчанию = 0 (услуга формально бесплатна, пока админ
    не установит цену).
    Идемпотентно.
    """
    for resource in SERVICE_CODES:
        existing = await session.get(ServicePrice, resource)
        if existing is None:
            session.add(ServicePrice(resource=resource, price_credits=0))
    await session.flush()


# ═══════════════════════════════════════════════════════════════
# КУРС КРЕДИТА (Setting credit_price_usdt)
# ═══════════════════════════════════════════════════════════════

async def get_credit_price_usdt(session: AsyncSession) -> int:
    """
    Возвращает текущий курс 1 кредита в USDT.
    Если не задан — 0.
    """
    raw = await get_setting(session, SETTING_CREDIT_PRICE)
    if not raw:
        return 0
    try:
        return int(raw)
    except (ValueError, TypeError):
        return 0


async def set_credit_price_usdt(
    session: AsyncSession,
    usdt: int,
) -> Setting:
    """Сохраняет курс 1 кредита в USDT (целое число >= 0)."""
    return await set_setting(session, SETTING_CREDIT_PRICE, str(int(usdt)))


async def ensure_default_credit_price(session: AsyncSession) -> None:
    """
    Инициализирует курс кредита, если настройки ещё нет.
    Идемпотентно.
    """
    existing = await session.get(Setting, SETTING_CREDIT_PRICE)
    if existing is None:
        session.add(Setting(key=SETTING_CREDIT_PRICE, value="0"))
        await session.flush()


# ═══════════════════════════════════════════════════════════════
# ДЕМО-ЛИМИТЫ
# ═══════════════════════════════════════════════════════════════

async def grant_demo_limits(
    session: AsyncSession,
    user_id: int,
) -> bool:
    """
    Выдаёт демо-лимиты юзеру, если ещё не выданы.

    Идемпотентно: если `demo_checks_limit` уже > 0 — ничего не делаем.
    Возвращает True, если выдали СЕЙЧАС (первый раз), False если уже было.

    Демо-лимиты НЕ обнуляются и выдаются один раз на аккаунт.

    Не коммитит — коммит делает вызывающий.
    """
    user = await session.get(User, user_id)
    if user is None:
        return False

    # Уже выдавалось — ничего не делаем.
    if user.demo_checks_limit > 0 or user.demo_poa_limit > 0:
        return False

    user.demo_checks_limit = DEMO_CHECKS_LIMIT
    user.demo_checks_used = 0
    user.demo_poa_limit = DEMO_POA_LIMIT
    user.demo_poa_used = 0

    await session.flush()
    return True


async def consume_demo_limit(
    session: AsyncSession,
    user_id: int,
    resource: str,
    amount: int = 1,
) -> bool:
    """
    Списывает amount единиц ДЕМО-ресурса. Возвращает True/False.

    resource: 'checks' | 'poa'

    Поддерживаются только эти два ресурса — демо-лимиты есть только
    на чеки и доверенности.

    Не коммитит — коммит делает вызывающий.
    """
    if resource not in (SERVICE_CHECKS, SERVICE_POA):
        raise ValueError(f"Демо-ресурс не поддерживается: {resource}")

    user = await session.get(User, user_id)
    if user is None:
        return False

    limit_attr = f"demo_{resource}_limit"
    used_attr = f"demo_{resource}_used"

    limit = getattr(user, limit_attr)
    used = getattr(user, used_attr)

    if limit - used < amount:
        return False

    setattr(user, used_attr, used + amount)
    await session.flush()
    return True


async def has_demo_remaining(
    session: AsyncSession,
    user_id: int,
    resource: str,
) -> bool:
    """
    Проверяет, есть ли неиспользованный демо-ресурс.
    Без списания.

    resource: 'checks' | 'poa'
    """
    if resource not in (SERVICE_CHECKS, SERVICE_POA):
        raise ValueError(f"Демо-ресурс не поддерживается: {resource}")

    user = await session.get(User, user_id)
    if user is None:
        return False

    limit = getattr(user, f"demo_{resource}_limit")
    used = getattr(user, f"demo_{resource}_used")
    return (limit - used) > 0


# ═══════════════════════════════════════════════════════════════
# CREDIT TRANSACTIONS (лог операций)
# ═══════════════════════════════════════════════════════════════

async def add_credit_transaction(
    session: AsyncSession,
    user_id: int,
    kind: str,
    amount: int,
    *,
    resource: Optional[str] = None,
    comment: Optional[str] = None,
    admin_id: Optional[int] = None,
    related_payment_id: Optional[int] = None,
) -> CreditTransaction:
    """
    Записывает операцию в лог credit_transactions.
    Не коммитит — коммит делает вызывающий.
    """
    tr = CreditTransaction(
        user_id=user_id,
        kind=kind,
        amount=amount,
        resource=resource,
        comment=comment,
        admin_id=admin_id,
        related_payment_id=related_payment_id,
    )
    session.add(tr)
    await session.flush()
    return tr


async def get_user_credit_transactions(
    session: AsyncSession,
    user_id: int,
    limit: int = 50,
) -> Sequence[CreditTransaction]:
    """История операций юзера (свежие сверху)."""
    stmt = (
        select(CreditTransaction)
        .where(CreditTransaction.user_id == user_id)
        .order_by(CreditTransaction.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()


# ═══════════════════════════════════════════════════════════════
# БАН
# ═══════════════════════════════════════════════════════════════

async def ban_user(
    session: AsyncSession,
    user_id: int,
    reason: str,
    until: Optional[datetime] = None,
) -> Optional[User]:
    """
    until=None → бан навсегда.
    until=datetime → бан до указанной даты.
    """
    user = await session.get(User, user_id)
    if user is None:
        return None

    user.is_banned = True
    user.ban_reason = reason
    user.ban_until = until
    await session.flush()
    return user


async def unban_user(session: AsyncSession, user_id: int) -> Optional[User]:
    user = await session.get(User, user_id)
    if user is None:
        return None

    user.is_banned = False
    user.ban_reason = None
    user.ban_until = None
    await session.flush()
    return user


async def get_expired_bans(session: AsyncSession) -> Sequence[User]:
    """Юзеры с истёкшим временным баном."""
    now_naive = _naive_utc_now()
    stmt = select(User).where(
        and_(
            User.is_banned.is_(True),
            User.ban_until.is_not(None),
            User.ban_until <= now_naive,
        )
    )
    result = await session.execute(stmt)
    return result.scalars().all()


# ═══════════════════════════════════════════════════════════════
# PAYMENTS (заявки на пополнение баланса)
# ═══════════════════════════════════════════════════════════════

async def create_credits_payment(
    session: AsyncSession,
    user_id: int,
    credits_amount: int,
    amount_usdt: int,
    comment: Optional[str] = None,
) -> Payment:
    """
    Создаёт заявку на пополнение баланса (ручная, provider='manual').
    Оставлено для совместимости. Новые заявки идут через
    create_cryptopay_payment.

    :param credits_amount: сколько кредитов покупает юзер
    :param amount_usdt:    сколько USDT за это (снимок курса)
    :param comment:        сгенерированный комментарий к оплате
    """
    payment = Payment(
        user_id=user_id,
        provider="manual",
        kind="credits",
        credits_amount=credits_amount,
        amount=amount_usdt,
        payment_comment=comment,
        status="pending",
    )
    session.add(payment)
    await session.flush()
    return payment

async def create_cryptopay_payment(
    session: AsyncSession,
    user_id: int,
    credits_amount: int,
    amount_usdt: int,
    invoice_id: int,
    pay_url: str,
    asset: str,
) -> Payment:
    """
    Создаёт заявку на пополнение через Crypto Pay (provider='cryptopay').

    :param credits_amount: сколько кредитов покупает юзер
    :param amount_usdt:    сколько USDT за это
    :param invoice_id:     ID инвойса в Crypto Pay
    :param pay_url:        ссылка на оплату
    :param asset:          валюта инвойса ('USDT' | 'TON' | ...)

    Не коммитит — коммит делает вызывающий.
    """
    payment = Payment(
        user_id=user_id,
        provider="cryptopay",
        kind="credits",
        credits_amount=credits_amount,
        amount=amount_usdt,
        invoice_id=invoice_id,
        pay_url=pay_url,
        asset=asset,
        status="pending",
    )
    session.add(payment)
    await session.flush()
    return payment


async def get_pending_cryptopay_payments(
    session: AsyncSession,
) -> Sequence[Payment]:
    """
    Все pending-заявки через Crypto Pay.
    Для фонового polling: проверяем их статусы в Crypto Pay.
    """
    stmt = (
        select(Payment)
        .where(
            and_(
                Payment.provider == "cryptopay",
                Payment.status == "pending",
                Payment.invoice_id.is_not(None),
            )
        )
        .order_by(Payment.created_at.asc())
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_payment_by_invoice_id(
    session: AsyncSession,
    invoice_id: int,
) -> Optional[Payment]:
    """
    Находит заявку по invoice_id из Crypto Pay.
    Используется, когда polling получил ответ по списку инвойсов
    и нужно найти соответствующую запись в БД.
    """
    stmt = select(Payment).where(Payment.invoice_id == invoice_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def mark_payment_approved_cryptopay(
    session: AsyncSession,
    payment_id: int,
) -> Optional[Payment]:
    """
    Помечает заявку как approved (для provider='cryptopay').
    processed_at = now, processed_by = NULL (авто).

    Не коммитит — коммит делает вызывающий.
    """
    payment = await session.get(Payment, payment_id)
    if payment is None:
        return None

    payment.status = "approved"
    payment.processed_at = utc_now()
    payment.processed_by = None
    await session.flush()
    return payment


async def mark_payment_expired(
    session: AsyncSession,
    payment_id: int,
) -> Optional[Payment]:
    """
    Помечает заявку как expired (для provider='cryptopay').
    processed_at = now, processed_by = NULL (авто).

    Не коммитит — коммит делает вызывающий.
    """
    payment = await session.get(Payment, payment_id)
    if payment is None:
        return None

    payment.status = "expired"
    payment.processed_at = utc_now()
    payment.processed_by = None
    await session.flush()
    return payment

async def get_payment(session: AsyncSession, payment_id: int) -> Optional[Payment]:
    return await session.get(Payment, payment_id)


async def update_payment_status(
    session: AsyncSession,
    payment_id: int,
    status: str,
    admin_id: int,
) -> Optional[Payment]:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        return None

    payment.status = status
    payment.processed_at = utc_now()
    payment.processed_by = admin_id
    await session.flush()
    return payment

async def get_pending_payments(session: AsyncSession) -> Sequence[Payment]:
    """
    Pending-заявки РУЧНЫЕ (provider='manual').
    Используется в админском разделе «Заявки на пополнение» —
    заявки через Crypto Pay обрабатываются автоматически
    и админу не показываются.
    """
    stmt = (
        select(Payment)
        .where(
            and_(
                Payment.status == "pending",
                Payment.provider == "manual",
            )
        )
        .order_by(Payment.created_at.asc())
    )
    result = await session.execute(stmt)
    return result.scalars().all()

async def get_user_payments(
    session: AsyncSession,
    user_id: int,
    limit: int = 20,
) -> Sequence[Payment]:
    stmt = (
        select(Payment)
        .where(Payment.user_id == user_id)
        .order_by(Payment.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()


# ═══════════════════════════════════════════════════════════════
# SETTINGS
# ═══════════════════════════════════════════════════════════════

SETTING_KEYS = ("requisites", "instructions", "rules", "policy")


async def get_setting(session: AsyncSession, key: str) -> Optional[str]:
    setting = await session.get(Setting, key)
    return setting.value if setting else None


async def set_setting(session: AsyncSession, key: str, value: str) -> Setting:
    setting = await session.get(Setting, key)
    if setting is None:
        setting = Setting(key=key, value=value)
        session.add(setting)
    else:
        setting.value = value
        setting.updated_at = utc_now()
    await session.flush()
    return setting


async def ensure_default_settings(session: AsyncSession) -> None:
    defaults = {
        "requisites": "Реквизиты пока не заполнены администратором.",
        "instructions": "Инструкции пока не заполнены.",
        "rules": "Правила пока не заполнены.",
        "policy": "Политика конфиденциальности пока не заполнена.",
    }
    for key, value in defaults.items():
        existing = await session.get(Setting, key)
        if existing is None:
            session.add(Setting(key=key, value=value))
    await session.flush()


# ═══════════════════════════════════════════════════════════════
# BROADCASTS (история рассылок)
# ═══════════════════════════════════════════════════════════════

async def create_broadcast(
    session: AsyncSession,
    admin_id: int,
    total: int,
    sent_count: int,
    blocked_count: int,
    error_count: int,
    *,
    kind: str = "text",
    text: Optional[str] = None,
    from_chat_id: Optional[int] = None,
    src_message_id: Optional[int] = None,
    caption: Optional[str] = None,
) -> Broadcast:
    """
    Сохраняет запись о рассылке.

    Вызывается ПОСЛЕ завершения рассылки — с финальной статистикой.

    :param kind: 'text' | 'voice'
    :param text: для kind='text' — сам текст.
    :param from_chat_id: для kind='voice' — чат-источник ГС.
    :param src_message_id: для kind='voice' — ID сообщения с ГС.
    :param caption: для kind='voice' — текст, отправленный ПЕРЕД ГС.
    """
    broadcast = Broadcast(
        admin_id=admin_id,
        kind=kind,
        text=text,
        from_chat_id=from_chat_id,
        src_message_id=src_message_id,
        caption=caption,
        total=total,
        sent_count=sent_count,
        blocked_count=blocked_count,
        error_count=error_count,
    )
    session.add(broadcast)
    await session.flush()
    return broadcast


async def get_recent_broadcasts(
    session: AsyncSession,
    limit: int = 20,
) -> Sequence[Broadcast]:
    """
    Последние N рассылок (свежие сверху).
    Для экрана «📢 История рассылок» в админке.
    """
    stmt = (
        select(Broadcast)
        .order_by(Broadcast.sent_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_broadcast(
    session: AsyncSession,
    broadcast_id: int,
) -> Optional[Broadcast]:
    """Одна рассылка по ID."""
    return await session.get(Broadcast, broadcast_id)


async def count_broadcasts(session: AsyncSession) -> int:
    """Сколько всего рассылок было."""
    result = await session.execute(select(func.count(Broadcast.id)))
    return result.scalar_one()


# ═══════════════════════════════════════════════════════════════
# LEGIT POLICY REQUESTS
# ═══════════════════════════════════════════════════════════════

async def create_legit_policy_request(
    session: AsyncSession,
    user_id: int,
    country: str,
    payload_json: str,
) -> LegitPolicyRequest:
    """
    Создаёт заявку на legit-полис.
    Все данные анкеты передаются как JSON-строка (payload_json).

    Коммит делает вызывающий.
    """
    req = LegitPolicyRequest(
        user_id=user_id,
        country=country,
        variant="legit",
        payload_json=payload_json,
        status="pending",
    )
    session.add(req)
    await session.flush()
    return req


async def get_legit_policy_request(
    session: AsyncSession,
    request_id: int,
) -> Optional[LegitPolicyRequest]:
    """Получить заявку по ID."""
    return await session.get(LegitPolicyRequest, request_id)


async def get_pending_legit_policy_requests(
    session: AsyncSession,
) -> Sequence[LegitPolicyRequest]:
    """
    Все pending-заявки (свежие сверху).
    Для раздела «📋 Заявки Legit Полисы» в админке.
    """
    stmt = (
        select(LegitPolicyRequest)
        .where(LegitPolicyRequest.status == "pending")
        .order_by(LegitPolicyRequest.created_at.asc())
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def count_pending_legit_policy_requests(
    session: AsyncSession,
) -> int:
    """Сколько pending-заявок сейчас."""
    stmt = select(func.count(LegitPolicyRequest.id)).where(
        LegitPolicyRequest.status == "pending"
    )
    result = await session.execute(stmt)
    return result.scalar_one()


async def get_user_legit_policy_requests(
    session: AsyncSession,
    user_id: int,
    limit: int = 20,
) -> Sequence[LegitPolicyRequest]:
    """Заявки конкретного юзера (свежие сверху)."""
    stmt = (
        select(LegitPolicyRequest)
        .where(LegitPolicyRequest.user_id == user_id)
        .order_by(LegitPolicyRequest.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def complete_legit_policy_request(
    session: AsyncSession,
    request_id: int,
    legit_number: str,
    processed_by: int,
    pdf_path: Optional[str] = None,
) -> Optional[LegitPolicyRequest]:
    """
    Помечает заявку как выполненную.
    Записывает номер, админа, время, путь к PDF (если есть).

    Коммит делает вызывающий.
    """
    req = await session.get(LegitPolicyRequest, request_id)
    if req is None:
        return None

    req.status = "completed"
    req.legit_number = legit_number
    req.processed_at = utc_now()
    req.processed_by = processed_by
    if pdf_path is not None:
        req.pdf_path = pdf_path

    await session.flush()
    return req


async def fail_legit_policy_request(
    session: AsyncSession,
    request_id: int,
    processed_by: int,
) -> Optional[LegitPolicyRequest]:
    """
    Помечает заявку как failed (например, не удалось доставить PDF).
    Коммит делает вызывающий.
    """
    req = await session.get(LegitPolicyRequest, request_id)
    if req is None:
        return None

    req.status = "failed"
    req.processed_at = utc_now()
    req.processed_by = processed_by
    await session.flush()
    return req


# ═══════════════════════════════════════════════════════════════
# AI GENERATIONS (история ИИ-генераций)
# ═══════════════════════════════════════════════════════════════

async def create_ai_generation(
    session: AsyncSession,
    user_id: int,
    kind: str,
    model: str,
    *,
    damage_type: Optional[str] = None,
    status: str = "pending",
    credits_spent: int = 0,
    error_message: Optional[str] = None,
) -> AIGeneration:
    """
    Создаёт запись в логе ИИ-генераций.
    Не коммитит — коммит делает вызывающий.
    """
    record = AIGeneration(
        user_id=user_id,
        kind=kind,
        damage_type=damage_type,
        model=model,
        status=status,
        credits_spent=credits_spent,
        error_message=error_message,
    )
    session.add(record)
    await session.flush()
    return record


async def update_ai_generation(
    session: AsyncSession,
    generation_id: int,
    *,
    status: Optional[str] = None,
    credits_spent: Optional[int] = None,
    error_message: Optional[str] = None,
) -> Optional[AIGeneration]:
    """
    Обновляет статус/кредиты/ошибку в логе ИИ-генераций.
    Не коммитит — коммит делает вызывающий.
    """
    record = await session.get(AIGeneration, generation_id)
    if record is None:
        return None

    if status is not None:
        record.status = status
        if status in ("ok", "failed"):
            record.completed_at = utc_now()
    if credits_spent is not None:
        record.credits_spent = credits_spent
    if error_message is not None:
        record.error_message = error_message

    await session.flush()
    return record


async def get_user_ai_generations(
    session: AsyncSession,
    user_id: int,
    limit: int = 20,
) -> Sequence[AIGeneration]:
    """История ИИ-генераций юзера (свежие сверху)."""
    stmt = (
        select(AIGeneration)
        .where(AIGeneration.user_id == user_id)
        .order_by(AIGeneration.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_all_ai_generations(
    session: AsyncSession,
    limit: int = 50,
) -> Sequence[AIGeneration]:
    """Вся история ИИ-генераций (для админки, свежие сверху)."""
    stmt = (
        select(AIGeneration)
        .order_by(AIGeneration.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()

# ═══════════════════════════════════════════════════════════════
# ПРИМЕРЫ РАБОТ (ПОРТФОЛИО)
# ═══════════════════════════════════════════════════════════════

async def create_example_work(
    session: AsyncSession,
    kind: str,
    file_path: str,
    *,
    caption: Optional[str] = None,
    sort_order: int = 0,
    created_by: Optional[int] = None,
) -> ExampleWork:
    """
    Создаёт запись о примере работы.

    :param kind: 'photo' | 'video'
    :param file_path: путь к файлу на диске
    :param caption: подпись (опционально)
    :param sort_order: порядок сортировки
    :param created_by: Telegram ID админа
    """
    record = ExampleWork(
        kind=kind,
        file_path=file_path,
        caption=caption,
        sort_order=sort_order,
        created_by=created_by,
    )
    session.add(record)
    await session.flush()
    return record


async def get_example_works(
    session: AsyncSession,
    kind: Optional[str] = None,
    limit: int = 100,
) -> Sequence[ExampleWork]:
    """
    Возвращает список примеров работ.

    :param kind: 'photo' | 'video' | None (все)
    :param limit: максимум записей
    """
    stmt = select(ExampleWork)

    if kind is not None:
        stmt = stmt.where(ExampleWork.kind == kind)

    stmt = stmt.order_by(
        ExampleWork.sort_order.asc(),
        ExampleWork.created_at.desc(),
    ).limit(limit)

    result = await session.execute(stmt)
    return result.scalars().all()


async def get_example_work(
    session: AsyncSession,
    example_id: int,
) -> Optional[ExampleWork]:
    """Один пример по ID."""
    return await session.get(ExampleWork, example_id)


async def count_example_works(
    session: AsyncSession,
    kind: Optional[str] = None,
) -> int:
    """
    Считает количество примеров.

    :param kind: 'photo' | 'video' | None (все)
    """
    stmt = select(func.count(ExampleWork.id))

    if kind is not None:
        stmt = stmt.where(ExampleWork.kind == kind)

    result = await session.execute(stmt)
    return result.scalar_one()


async def delete_example_work(
    session: AsyncSession,
    example_id: int,
) -> Optional[ExampleWork]:
    """
    Удаляет запись о примере (файл удаляет вызывающий).

    Возвращает удалённую запись (чтобы знать путь к файлу) или None.
    """
    record = await session.get(ExampleWork, example_id)
    if record is None:
        return None

    await session.delete(record)
    await session.flush()
    return record


async def delete_all_example_works(
    session: AsyncSession,
) -> int:
    """
    Удаляет все записи о примерах.

    Возвращает количество удалённых.
    """
    from sqlalchemy import delete as sql_delete

    stmt = sql_delete(ExampleWork)
    result = await session.execute(stmt)
    await session.flush()
    return result.rowcount