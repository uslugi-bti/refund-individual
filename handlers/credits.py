"""
Раздел «Кредиты»: мой баланс и пополнение через Crypto Pay.

Функционал:
  • 💰 Мой баланс  — баланс, курс, прайс на услуги (включая ИИ).
  • 💳 Пополнить   — FSM: ввод числа кредитов → создание инвойса
                     через Crypto Pay → экран оплаты.

Флоу оплаты:
  1. Юзер вводит N кредитов.
  2. Бот создаёт инвойс через Crypto Pay на сумму N × курс.
  3. Создаёт Payment(provider='cryptopay', status='pending').
  4. Показывает экран с pay_url + кнопки «🔗 Оплатить» / «🔄 Проверить оплату».
  5. Polling (каждые 15 сек) или ручная проверка ловят оплату.
  6. Кредиты начисляются автоматически.

Если Crypto Pay отключён — экран пополнения показывает
«Пополнение временно недоступно».
"""

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import (
    User,
    SERVICE_CHECKS,
    SERVICE_POA,
    SERVICE_POLICY,
    SERVICE_PHOTO,
    SERVICE_VIDEO,
    MIN_CREDITS_PER_PURCHASE,
    MAX_CREDITS_PER_PURCHASE,
)
from keyboards.user_kb import (
    BTN_MY_BALANCE,
    BTN_TOPUP,
    CALLBACK_CREDITS_BALANCE,
    CALLBACK_CREDITS_TOPUP,
    CALLBACK_CREDITS_TOPUP_CANCEL,
    CALLBACK_CREDITS_CANCEL,
    CALLBACK_CREDITS_CHECK,
    credits_balance_inline,
    credits_topup_inline,
    credits_payment_inline,
)
from services import cryptopay_client, credits_service
from states.states import CreditsStates
from utils.logger import logger
from utils.formatters import display_name
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="credits")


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


async def _build_balance_text(session: AsyncSession, user: User) -> str:
    """Текст экрана «💰 Мой баланс»."""
    credit_price = await q.get_credit_price_usdt(session)
    prices = await q.get_all_service_prices(session)
    by_resource = {sp.resource: sp.price_credits for sp in prices}

    def _fmt(resource: str, label: str) -> str:
        p = by_resource.get(resource, 0)
        if p <= 0:
            return f"• {label} — <b>бесплатно</b>"
        return f"• {label} — <b>{p} {_plural_credits(p)}</b>"

    balance_line = (
        f"💰 <b>Баланс:</b> <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>"
    )

    if credit_price > 0:
        rate_line = f"📊 <b>Курс:</b> 1 кредит = <b>{credit_price} USDT</b>"
    else:
        rate_line = "📊 <b>Курс:</b> <i>не установлен администратором</i>"

    return (
        f"💰 <b>Мой баланс</b>\n\n"
        f"{balance_line}\n"
        f"{rate_line}\n\n"
        f"<b>Прайс на услуги:</b>\n"
        f"{_fmt(SERVICE_CHECKS, '🧾 Чек')}\n"
        f"{_fmt(SERVICE_POA, '📝 Доверенность')}\n"
        f"{_fmt(SERVICE_POLICY, '📄 Полис')}\n"
        f"{_fmt(SERVICE_PHOTO, '📷 Фото (ИИ)')}\n"
        f"{_fmt(SERVICE_VIDEO, '🎬 Видео (ИИ)')}\n\n"
        f"<i>Удаление метаданных — бесплатно и безлимитно.</i>"
    )


async def _show_balance(
    event: Message | CallbackQuery,
    session: AsyncSession,
    user: User,
    *,
    edit: bool = False,
) -> None:
    """Показывает экран «💰 Мой баланс»."""
    text = await _build_balance_text(session, user)
    kb = credits_balance_inline()

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        if edit and event.message is not None:
            ok = await safe_edit_text(event.message, text, reply_markup=kb)
            if not ok and event.message is not None:
                await event.message.answer(text, parse_mode="HTML", reply_markup=kb)
        elif event.message is not None:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb)
        await safe_answer(event)


# ═══════════════════════════════════════════════════════════════
# ЭКРАН «МОЙ БАЛАНС»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_MY_BALANCE)
@router.message(Command("balance"))
async def cmd_my_balance(
    message: Message,
    session: AsyncSession,
    db_user: User,
):
    await _show_balance(message, session, db_user, edit=False)


@router.callback_query(F.data == CALLBACK_CREDITS_BALANCE)
async def cb_my_balance(
    cb: CallbackQuery,
    session: AsyncSession,
    db_user: User,
):
    await _show_balance(cb, session, db_user, edit=True)


# ═══════════════════════════════════════════════════════════════
# ЭКРАН «ПОПОЛНИТЬ БАЛАНС» — НАЧАЛО
# ═══════════════════════════════════════════════════════════════

async def _start_topup(
    event: Message | CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    user: User,
    *,
    edit: bool = False,
) -> None:
    """
    Открывает экран ввода числа кредитов.

    Проверки:
      • Crypto Pay включён?
      • Курс кредита установлен?
    """
    # ─── Crypto Pay включён? ───
    if not cryptopay_client.is_enabled():
        text = (
            "⚠️ <b>Пополнение временно недоступно</b>\n\n"
            "Платёжная система не настроена. "
            "Попробуйте позже или свяжитесь с поддержкой."
        )
        if isinstance(event, Message):
            await event.answer(text, parse_mode="HTML")
        else:
            if edit and event.message is not None:
                await safe_edit_text(event.message, text)
            elif event.message is not None:
                await event.message.answer(text, parse_mode="HTML")
            await safe_answer(event)
        return

    # ─── Курс установлен? ───
    credit_price = await q.get_credit_price_usdt(session)
    if credit_price <= 0:
        text = (
            "⚠️ <b>Пополнение временно недоступно</b>\n\n"
            "Администратор ещё не установил курс кредита.\n"
            "Попробуйте позже или свяжитесь с поддержкой."
        )
        if isinstance(event, Message):
            await event.answer(text, parse_mode="HTML")
        else:
            if edit and event.message is not None:
                await safe_edit_text(event.message, text)
            elif event.message is not None:
                await event.message.answer(text, parse_mode="HTML")
            await safe_answer(event)
        return

    # ─── Начинаем FSM ───
    await state.set_state(CreditsStates.enter_amount)
    await state.update_data(credit_price=credit_price)

    text = (
        f"💳 <b>Пополнение баланса</b>\n\n"
        f"📊 Курс: <b>1 кредит = {credit_price} USDT</b>\n\n"
        f"Введите, сколько кредитов хотите купить.\n\n"
        f"Диапазон: от <b>{MIN_CREDITS_PER_PURCHASE}</b> "
        f"до <b>{MAX_CREDITS_PER_PURCHASE}</b> кредитов.\n"
        f"Например: <code>10</code>"
    )

    if isinstance(event, Message):
        await event.answer(
            text,
            parse_mode="HTML",
            reply_markup=credits_topup_inline(),
        )
    else:
        if edit and event.message is not None:
            await safe_edit_text(
                event.message, text, reply_markup=credits_topup_inline()
            )
        elif event.message is not None:
            await event.message.answer(
                text,
                parse_mode="HTML",
                reply_markup=credits_topup_inline(),
            )
        await safe_answer(event)


@router.message(F.text == BTN_TOPUP)
async def cmd_topup(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    await _start_topup(message, state, session, db_user, edit=False)


@router.callback_query(F.data == CALLBACK_CREDITS_TOPUP)
async def cb_topup(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    await _start_topup(cb, state, session, db_user, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ: ВВОД ЧИСЛА КРЕДИТОВ → СОЗДАНИЕ ИНВОЙСА
# ═══════════════════════════════════════════════════════════════

@router.message(CreditsStates.enter_amount)
async def step_enter_amount(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """
    Принимает число кредитов, создаёт инвойс через Crypto Pay,
    показывает экран оплаты.
    """
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            f"⚠️ Введите целое число от {MIN_CREDITS_PER_PURCHASE} "
            f"до {MAX_CREDITS_PER_PURCHASE}.\n"
            f"Например: <code>10</code>",
            parse_mode="HTML",
            reply_markup=credits_topup_inline(),
        )
        return

    amount = int(raw)

    if amount < MIN_CREDITS_PER_PURCHASE or amount > MAX_CREDITS_PER_PURCHASE:
        await message.answer(
            f"⚠️ Можно купить от <b>{MIN_CREDITS_PER_PURCHASE}</b> "
            f"до <b>{MAX_CREDITS_PER_PURCHASE}</b> кредитов за раз.\n\n"
            f"Вы ввели: <b>{amount}</b>.",
            parse_mode="HTML",
            reply_markup=credits_topup_inline(),
        )
        return

    data = await state.get_data()
    credit_price = data.get("credit_price", 0)
    if credit_price <= 0:
        await state.clear()
        await message.answer(
            "⚠️ Не удалось получить курс кредита. Откройте пополнение заново.",
        )
        return

    total_usdt = amount * credit_price

    # ─── Проверка: Crypto Pay всё ещё доступен? ───
    if not cryptopay_client.is_enabled():
        await state.clear()
        await message.answer(
            "⚠️ Платёжная система недоступна. Попробуйте позже.",
        )
        return

    # ─── Создаём инвойс в Crypto Pay ───
    invoice = await cryptopay_client.create_invoice(
        amount_usdt=total_usdt,
        credits_amount=amount,
        user_id=db_user.id,
    )

    if invoice is None:
        await state.clear()
        await message.answer(
            "❌ Не удалось создать инвойс. Попробуйте позже или "
            "свяжитесь с поддержкой @manager_yurkov.",
            parse_mode="HTML",
        )
        logger.warning(
            "Не удалось создать Crypto Pay инвойс: user_id={}, credits={}, usdt={}",
            db_user.id, amount, total_usdt,
        )
        return

    # ─── Создаём запись Payment в БД ───
    payment = await q.create_cryptopay_payment(
        session,
        user_id=db_user.id,
        credits_amount=amount,
        amount_usdt=total_usdt,
        invoice_id=invoice["invoice_id"],
        pay_url=invoice["pay_url"] or "",
        asset=invoice["asset"],
    )
    await session.commit()

    logger.info(
        "Создан инвойс Crypto Pay: payment_id={}, invoice_id={}, "
        "user_id={}, credits={}, usdt={}",
        payment.id, invoice["invoice_id"], db_user.id, amount, total_usdt,
    )

    # ─── Показываем экран оплаты ───
    text = (
        "💳 <b>Оплата кредитов</b>\n\n"
        f"🧮 Кредитов: <b>{amount} {_plural_credits(amount)}</b>\n"
        f"📊 Курс: 1 кредит = {credit_price} USDT\n"
        f"💰 Итого: <b>{total_usdt} USDT</b>\n"
        f"🪙 Валюта: {invoice['asset']}\n\n"
        f"Нажмите <b>«🔗 Оплатить»</b> — откроется страница оплаты.\n"
        f"После оплаты кредиты зачислятся <b>автоматически</b> "
        f"(обычно в течение минуты).\n\n"
        f"Если оплатили, но кредиты не пришли — нажмите "
        f"<b>«🔄 Проверить оплату»</b>."
    )

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=credits_payment_inline(
            credits_amount=amount,
            pay_url=invoice["pay_url"] or "",
        ),
    )

    # ─── Переводим FSM в ожидание оплаты ───
    await state.set_state(CreditsStates.waiting_cryptopay_payment)
    await state.update_data(
        payment_id=payment.id,
        invoice_id=invoice["invoice_id"],
        credits_amount=amount,
        total_usdt=total_usdt,
    )


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА ВВОДА (на этапе enter_amount)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_CREDITS_TOPUP_CANCEL)
async def cb_topup_cancel(
    cb: CallbackQuery,
    state: FSMContext,
):
    await state.clear()
    await safe_edit_text(
        cb.message,
        "❌ Пополнение отменено.",
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# «🔄 ПРОВЕРИТЬ ОПЛАТУ»
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_CREDITS_CHECK)
async def cb_check_payment(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """
    Ручная проверка статуса инвойса. Не ждём polling.
    """
    data = await state.get_data()
    payment_id = data.get("payment_id")
    invoice_id = data.get("invoice_id")
    credits_amount = data.get("credits_amount")

    if not payment_id or not invoice_id:
        await safe_answer(
            cb, "Данные потеряны. Откройте пополнение заново.", show_alert=True,
        )
        await state.clear()
        return

    # ─── Проверка: Crypto Pay доступен? ───
    if not cryptopay_client.is_enabled():
        await safe_answer(
            cb, "Платёжная система недоступна. Попробуйте позже.",
            show_alert=True,
        )
        return

    # ─── Запрос статуса ───
    invoice = await cryptopay_client.get_invoice_status(invoice_id)

    if invoice is None:
        await safe_answer(
            cb, "Не удалось получить статус. Попробуйте ещё раз через минуту.",
            show_alert=True,
        )
        return

    status = invoice.get("status")

    # ─── Уже оплачено ───
    if status == "paid":
        # Проверяем, не начислено ли уже (polling мог опередить)
        payment = await q.get_payment(session, payment_id)
        if payment is not None and payment.status == "pending":
            # Начисляем вручную — polling мог не сработать
            try:
                user = await credits_service.grant_credits(
                    session,
                    user_id=db_user.id,
                    amount=payment.credits_amount,
                    kind="purchase",
                    comment=f"Crypto Pay (инвойс #{invoice_id}, ручная проверка)",
                    admin_id=None,
                    related_payment_id=payment.id,
                )
                await q.mark_payment_approved_cryptopay(session, payment.id)
                await session.commit()

                new_balance = user.credits_balance if user else 0

                logger.info(
                    "Crypto Pay: ручная проверка — инвойс #{} оплачен, "
                    "user_id={}, +{} кр., баланс={}",
                    invoice_id, db_user.id, payment.credits_amount, new_balance,
                )

                await safe_edit_text(
                    cb.message,
                    "🎉 <b>Баланс пополнен!</b>\n\n"
                    f"🧮 Зачислено: <b>+{payment.credits_amount} "
                    f"{_plural_credits(payment.credits_amount)}</b>\n"
                    f"💰 Текущий баланс: <b>{new_balance} "
                    f"{_plural_credits(new_balance)}</b>",
                )
                await safe_answer(cb, "✅ Кредиты зачислены")
                await state.clear()
                return

            except Exception as e:
                logger.exception(
                    "Crypto Pay: ошибка ручного начисления для payment_id={}: {}",
                    payment_id, e,
                )
                await session.rollback()
                await safe_answer(
                    cb, "Ошибка при начислении. Обратитесь в поддержку.",
                    show_alert=True,
                )
                return
        else:
            # Уже начислено (polling опередил)
            await safe_edit_text(
                cb.message,
                "✅ <b>Оплата уже зачислена</b>\n\n"
                "Проверьте баланс в «💰 Мой баланс».",
            )
            await safe_answer(cb, "Уже зачислено")
            await state.clear()
            return

    # ─── Истёк ───
    if status == "expired":
        payment = await q.get_payment(session, payment_id)
        if payment is not None and payment.status == "pending":
            await q.mark_payment_expired(session, payment_id)
            await session.commit()

        await safe_edit_text(
            cb.message,
            "⏳ <b>Инвойс истёк</b>\n\n"
            "Время оплаты прошло. Создайте новый инвойс через "
            "«💳 Пополнить баланс».",
        )
        await safe_answer(cb, "Инвойс истёк")
        await state.clear()
        return

    # ─── Ещё не оплачен ───
    await safe_answer(
        cb,
        "⏳ Платёж ещё не поступил. Подождите немного и проверьте снова.",
        show_alert=True,
    )


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА ОПЛАТЫ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_CREDITS_CANCEL)
async def cb_credits_cancel(
    cb: CallbackQuery,
    state: FSMContext,
):
    """
    Отмена экрана оплаты.

    Заявка остаётся в БД со статусом 'pending' — polling будет
    её проверять до истечения инвойса. Если юзер оплатит после
    закрытия — кредиты всё равно зачислятся.
    """
    await state.clear()
    await safe_edit_text(
        cb.message,
        "❌ Экран оплаты закрыт.\n\n"
        "<i>Если вы уже оплатили — кредиты зачислятся автоматически "
        "в течение минуты. Проверить баланс: «💰 Мой баланс».</i>",
    )
    await safe_answer(cb)