"""
Сервис возврата кредитов.

Используется в хэндлерах, когда PDF/чек сгенерирован, кредиты списаны,
но доставить файл юзеру не удалось (Telegram отвалился, rate limit,
файл слишком большой, fal.ai упал и т.п.).

Логика:
  • refund_for_resource — возвращает кредиты по цене услуги (если цена > 0).
  • refund_amount       — возвращает конкретную сумму (если цена уже известна).

Принципы:
  • Пишет в credit_transactions с kind='refund'.
  • Не коммитит — коммит делает вызывающий (хэндлер).
  • Если цена услуги = 0, возврат не делается (нечего возвращать).
  • Если юзер не найден — пишет warning в лог, не бросает.
  • Если grant_credits бросит — ловим и логируем, не роняем хэндлер.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import (
    SERVICE_CODES,
    SERVICE_CHECKS,
    SERVICE_POA,
    SERVICE_POLICY,
    SERVICE_PHOTO,
    SERVICE_VIDEO,
    SERVICE_POSTAL,
)
from services import credits_service
from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ВОЗВРАТ ПО РЕСУРСУ
# ═══════════════════════════════════════════════════════════════

async def refund_for_resource(
    session: AsyncSession,
    user_id: int,
    resource: str,
    *,
    reason: str,
    admin_id: Optional[int] = None,
) -> int:
    """
    Возвращает кредиты юзеру за услугу `resource`.

    Цена берётся из текущего прайса (service_prices). Если цена = 0 —
    возврат не выполняется (возвращать нечего), функция возвращает 0.

    :param session:  сессия БД (не коммитится здесь)
    :param user_id:  Telegram ID юзера
    :param resource: код услуги
                     ('checks' / 'poa' / 'policy' / 'photo' / 'video')
    :param reason:   человекочитаемая причина для credit_transactions.comment
    :param admin_id: ID админа, если возврат инициирован админом (иначе None)
    :return: фактически возвращённая сумма кредитов (0, если возврат не нужен)
    """
    if resource not in SERVICE_CODES:
        logger.warning(
            "refund_for_resource: неизвестный ресурс '{}' для user_id={}",
            resource, user_id,
        )
        return 0

    price = await credits_service.get_price(session, resource)
    if price <= 0:
        logger.debug(
            "refund_for_resource: цена {} = 0, возврат не требуется "
            "(user_id={})",
            resource, user_id,
        )
        return 0

    return await refund_amount(
        session,
        user_id=user_id,
        amount=price,
        reason=reason,
        resource=resource,
        admin_id=admin_id,
    )


# ═══════════════════════════════════════════════════════════════
# ВОЗВРАТ КОНКРЕТНОЙ СУММЫ
# ═══════════════════════════════════════════════════════════════

async def refund_amount(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    reason: str,
    resource: Optional[str] = None,
    admin_id: Optional[int] = None,
) -> int:
    """
    Возвращает конкретную сумму кредитов юзеру.

    Используется, когда цена услуги уже известна (например, в
    admin_legit_policies при failed-доставке, где сумма списания
    могла отличаться от текущего прайса).

    :param amount:   сколько вернуть (положительное целое)
    :param reason:   причина для credit_transactions.comment
    :param resource: для какого ресурса возврат (для лога / истории)
    :return: фактически возвращённая сумма (0, если amount <= 0 или юзер не найден)
    """
    if amount <= 0:
        return 0

    comment = f"Возврат ({resource}): {reason}" if resource else f"Возврат: {reason}"

    try:
        user = await credits_service.grant_credits(
            session,
            user_id=user_id,
            amount=amount,
            kind="refund",
            comment=comment,
            admin_id=admin_id,
        )
    except Exception as e:
        logger.exception(
            "refund_amount: не удалось начислить возврат user_id={}, "
            "amount={}, reason='{}': {}",
            user_id, amount, reason, e,
        )
        return 0

    if user is None:
        logger.warning(
            "refund_amount: юзер user_id={} не найден, возврат {} кр. "
            "не выполнен (reason='{}')",
            user_id, amount, reason,
        )
        return 0

    logger.info(
        "Возврат кредитов: user_id={}, amount={}, resource={}, reason='{}', "
        "новый баланс={}",
        user_id, amount, resource, reason, user.credits_balance,
    )
    return amount


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕР: текст для юзера при возврате
# ═══════════════════════════════════════════════════════════════

def refund_message(
    *,
    resource: Optional[str] = None,
    refunded: int,
) -> str:
    """
    Готовый текст сообщения юзеру после возврата.

    Пример:
        "❌ Не удалось доставить документ.
         💰 Возвращено: 1 кредит."
    """
    if refunded <= 0:
        return "❌ Не удалось доставить документ. Обратитесь в поддержку."

    label = "кредит" if refunded == 1 else (
        "кредита" if 2 <= refunded <= 4 else "кредитов"
    )
    return (
        "❌ <b>Не удалось доставить документ</b>\n\n"
        f"💰 Возвращено: <b>{refunded} {label}</b>.\n"
        "Попробуйте создать заново."
    )