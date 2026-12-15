"""
Фоновая задача: опрос Crypto Pay для проверки статусов инвойсов.

Запускается через APScheduler каждые CRYPTOPAY_POLL_INTERVAL секунд.

Логика:
  1. Берём все pending-заявки с provider='cryptopay' из БД.
  2. Одним запросом получаем их статусы из Crypto Pay.
  3. Для каждого инвойса:
       • 'paid'    → начисляем кредиты, status='approved',
                     уведомляем юзера и админа.
       • 'expired' → status='expired',
                     уведомляем юзера.
       • 'active'  → пропускаем.
       • не найден → пропускаем (залогируем).

Гарантии:
  • Каждый инвойс обрабатывается в отдельной транзакции.
  • Идемпотентно: если в БД уже 'approved' — пропускаем.
  • Если Crypto Pay отключён (is_enabled()=False) — задача ничего не делает.
"""

from __future__ import annotations

from typing import Optional

from aiogram import Bot

from config import settings
from database.db import get_session
from database import queries as q
from database.models import Payment, User
from services import cryptopay_client, credits_service
from utils.logger import logger
from utils.formatters import display_name


# ═══════════════════════════════════════════════════════════════
# ОСНОВНАЯ ЗАДАЧА
# ═══════════════════════════════════════════════════════════════

async def poll_cryptopay_invoices(bot: Bot) -> None:
    """
    Опрашивает Crypto Pay и обновляет статусы pending-инвойсов.

    Вызывается планировщиком каждые CRYPTOPAY_POLL_INTERVAL секунд.
    """
    if not cryptopay_client.is_enabled():
        return  # Crypto Pay отключён — ничего не делаем

    # ─── 1. Забираем pending-заявки из БД ───
    async with get_session() as session:
        pending = await q.get_pending_cryptopay_payments(session)
        if not pending:
            return

        # Готовим снимок данных для обработки:
        # (id, user_id, invoice_id, credits_amount, amount, asset)
        snapshot = [
            {
                "payment_id": p.id,
                "user_id": p.user_id,
                "invoice_id": p.invoice_id,
                "credits_amount": p.credits_amount,
                "amount_usdt": p.amount,
            }
            for p in pending
            if p.invoice_id is not None
        ]

    if not snapshot:
        return

    # ─── 2. Получаем статусы из Crypto Pay ───
    invoice_ids = [item["invoice_id"] for item in snapshot]
    statuses = await cryptopay_client.get_invoices_by_ids(invoice_ids)

    if not statuses:
        return  # пусто — нечего обновлять

    logger.debug(
        "Crypto Pay polling: проверено {} инвойсов, найдено {}",
        len(invoice_ids), len(statuses),
    )

    # ─── 3. Обрабатываем каждый ───
    for item in snapshot:
        invoice_id = item["invoice_id"]
        invoice = statuses.get(invoice_id)

        if invoice is None:
            logger.debug(
                "Crypto Pay polling: инвойс #{} не найден в Crypto Pay",
                invoice_id,
            )
            continue

        status = invoice.get("status")
        if status == "paid":
            await _handle_paid(bot, item, invoice)
        elif status == "expired":
            await _handle_expired(bot, item)


# ═══════════════════════════════════════════════════════════════
# ОБРАБОТКА: PAID
# ═══════════════════════════════════════════════════════════════

async def _handle_paid(bot: Bot, item: dict, invoice: dict) -> None:
    """
    Инвойс оплачен: начисляем кредиты, уведомляем.
    Идемпотентно: если заявка уже approved — пропускаем.
    """
    payment_id = item["payment_id"]
    user_id = item["user_id"]
    credits_amount = item["credits_amount"]
    amount_usdt = item["amount_usdt"]

    try:
        async with get_session() as session:
            # ─── Проверка: не обработана ли уже ───
            payment = await q.get_payment(session, payment_id)
            if payment is None:
                logger.warning(
                    "Crypto Pay polling: заявка #{} не найдена в БД",
                    payment_id,
                )
                return
            if payment.status != "pending":
                logger.debug(
                    "Crypto Pay polling: заявка #{} уже {} — пропускаем",
                    payment_id, payment.status,
                )
                return

            # ─── Начисляем кредиты ───
            user = await credits_service.grant_credits(
                session,
                user_id=user_id,
                amount=credits_amount,
                kind="purchase",
                comment=f"Crypto Pay (инвойс #{invoice.get('invoice_id')})",
                admin_id=None,
                related_payment_id=payment_id,
            )

            if user is None:
                logger.error(
                    "Crypto Pay polling: не удалось начислить кредиты — "
                    "user_id={} не найден",
                    user_id,
                )
                return

            # ─── Помечаем заявку approved ───
            await q.mark_payment_approved_cryptopay(session, payment_id)

            await session.commit()

            new_balance = user.credits_balance
            username = display_name(user)

        logger.info(
            "Crypto Pay: инвойс #{} ОПЛАЧЕН. user_id={}, +{} кр., баланс={}",
            invoice.get("invoice_id"), user_id, credits_amount, new_balance,
        )

        # ─── Уведомляем юзера ───
        try:
            await bot.send_message(
                chat_id=user_id,
                text=(
                    "🎉 <b>Баланс пополнен!</b>\n\n"
                    f"🧮 Зачислено: <b>+{credits_amount} "
                    f"{_plural_credits(credits_amount)}</b>\n"
                    f"💰 Текущий баланс: <b>{new_balance} "
                    f"{_plural_credits(new_balance)}</b>\n\n"
                    "Приятной работы!"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(
                "Crypto Pay: не удалось уведомить юзера {}: {}", user_id, e,
            )

        # ─── Уведомляем админа ───
        try:
            await bot.send_message(
                chat_id=settings.ADMIN_ID,
                text=(
                    "💰 <b>Crypto Pay: оплата получена</b>\n\n"
                    f"👤 {username}\n"
                    f"🆔 <code>{user_id}</code>\n"
                    f"🧮 Кредитов: <b>+{credits_amount}</b>\n"
                    f"💵 Сумма: <b>{amount_usdt} USDT</b>\n"
                    f"🧾 Инвойс: <code>#{invoice.get('invoice_id')}</code>"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(
                "Crypto Pay: не удалось уведомить админа: {}", e,
            )

    except Exception:
        logger.exception(
            "Crypto Pay polling: критическая ошибка обработки paid "
            "для payment_id={}",
            payment_id,
        )


# ═══════════════════════════════════════════════════════════════
# ОБРАБОТКА: EXPIRED
# ═══════════════════════════════════════════════════════════════

async def _handle_expired(bot: Bot, item: dict) -> None:
    """Инвойс истёк: помечаем, уведомляем юзера."""
    payment_id = item["payment_id"]
    user_id = item["user_id"]

    try:
        async with get_session() as session:
            payment = await q.get_payment(session, payment_id)
            if payment is None:
                return
            if payment.status != "pending":
                return

            await q.mark_payment_expired(session, payment_id)
            await session.commit()

        logger.info(
            "Crypto Pay: инвойс #{} истёк (payment_id={}, user_id={})",
            item.get("invoice_id"), payment_id, user_id,
        )

        # ─── Уведомляем юзера ───
        try:
            await bot.send_message(
                chat_id=user_id,
                text=(
                    "⏳ <b>Время оплаты истекло</b>\n\n"
                    "Инвойс больше не действителен.\n"
                    "Откройте «💳 Пополнить баланс» и создайте новый."
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(
                "Crypto Pay: не удалось уведомить об истечении user_id={}: {}",
                user_id, e,
            )

    except Exception:
        logger.exception(
            "Crypto Pay polling: ошибка обработки expired "
            "для payment_id={}",
            payment_id,
        )


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _plural_credits(n: int) -> str:
    """1 кредит / 2 кредита / 5 кредитов."""
    n = abs(int(n))
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        return "кредит"
    if mod10 in (2, 3, 4) and mod100 not in (12, 13, 14):
        return "кредита"
    return "кредитов"