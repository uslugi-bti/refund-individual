"""
Админский раздел «💰 Кредиты».

Функционал:
  • 💵 Курс кредита (USDT)  — редактирование.
  • 📋 Прайс на услуги       — редактирование цен в кредитах.
  • 🧾 Заявки на пополнение  — приём/отклонение заявок.

При принятии заявки:
  • начисляются кредиты юзеру (kind='purchase' в credit_transactions),
  • помечается payment как 'approved',
  • уведомляется юзер.

Роутер защищён IsAdmin (регистрация в main.py).
"""

from aiogram import Router, F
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
    SERVICE_POSTAL,
    SERVICE_CODES,
    MIN_CREDITS_PER_PURCHASE,
    MAX_CREDITS_PER_PURCHASE,
)
from keyboards.admin_kb import (
    admin_credits_menu_inline,
    admin_credits_edit_cancel_inline,
    admin_service_prices_inline,
    pending_payment_inline,
    CALLBACK_CREDITS_MENU,
    CALLBACK_CREDITS_EDIT_PRICE,
    CALLBACK_CREDITS_PRICES,
    CALLBACK_CREDITS_EDIT_SERVICE_PREFIX,
    CALLBACK_CREDITS_PENDING,
)
from services import credits_service
from states.states import AdminStates
from utils.logger import logger
from utils.formatters import display_name, format_datetime
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="admin_credits")


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

SERVICE_LABELS: dict[str, str] = {
    SERVICE_CHECKS: "🧾 Чек",
    SERVICE_POA: "📝 Доверенность",
    SERVICE_POLICY: "📄 Полис",
    SERVICE_PHOTO: "📷 Фото (ИИ)",
    SERVICE_VIDEO: "🎬 Видео (ИИ)",
    SERVICE_POSTAL: "📮 Почтовый чек",
}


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


async def _credits_menu_text(session: AsyncSession) -> str:
    """Текст меню «💰 Кредиты»."""
    credit_price = await q.get_credit_price_usdt(session)
    prices = await q.get_all_service_prices(session)
    by_resource = {sp.resource: sp.price_credits for sp in prices}

    def _fmt(resource: str) -> str:
        label = SERVICE_LABELS.get(resource, resource)
        p = by_resource.get(resource, 0)
        if p <= 0:
            return f"• {label} — <i>бесплатно</i>"
        return f"• {label} — <b>{p} {_plural_credits(p)}</b>"

    if credit_price > 0:
        rate_line = f"💵 <b>Курс:</b> 1 кредит = <b>{credit_price} USDT</b>"
    else:
        rate_line = "💵 <b>Курс:</b> <i>не установлен</i>"

    # Строим список услуг
    services_lines = []
    for resource in SERVICE_CODES:
        services_lines.append(_fmt(resource))

    return (
        "💰 <b>Управление кредитами</b>\n\n"
        f"{rate_line}\n\n"
        "<b>Прайс на услуги:</b>\n"
        + "\n".join(services_lines) +
        "\n\nВыберите действие:"
    )


# ═══════════════════════════════════════════════════════════════
# ВХОД: меню «💰 Кредиты»
# ═══════════════════════════════════════════════════════════════

async def send_credits_menu(message: Message, session: AsyncSession) -> None:
    """
    Публичная функция — вызывается из admin_panel.py при нажатии
    «💰 Кредиты».
    """
    # Гарантируем, что все услуги (включая photo/video) есть в БД
    await q.ensure_default_service_prices(session)
    await session.commit()

    await message.answer(
        await _credits_menu_text(session),
        parse_mode="HTML",
        reply_markup=admin_credits_menu_inline(),
    )


@router.callback_query(F.data == CALLBACK_CREDITS_MENU)
async def cb_credits_menu(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Возврат в меню «💰 Кредиты»."""
    await state.clear()
    await safe_edit_text(
        cb.message,
        await _credits_menu_text(session),
        reply_markup=admin_credits_menu_inline(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# КУРС КРЕДИТА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_CREDITS_EDIT_PRICE)
async def cb_edit_credit_price(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Открывает FSM для ввода нового курса кредита."""
    current = await q.get_credit_price_usdt(session)

    await state.set_state(AdminStates.edit_credit_price)

    current_str = f"{current} USDT" if current > 0 else "не установлен"

    text = (
        "💵 <b>Курс кредита</b>\n\n"
        f"Текущий: <b>{current_str}</b>\n\n"
        "Отправьте новое значение — <b>целое число USDT</b> за 1 кредит.\n\n"
        "Например: <code>5</code>\n\n"
        "<i>Значение 0 — курс не установлен, юзеры не смогут пополнять.</i>"
    )

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=admin_credits_edit_cancel_inline("menu"),
    )
    await safe_answer(cb)


@router.message(AdminStates.edit_credit_price)
async def apply_credit_price(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Сохраняет новый курс кредита."""
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "⚠️ Введите целое неотрицательное число.\n"
            "Например: <code>5</code>",
            parse_mode="HTML",
        )
        return

    amount = int(raw)
    if amount > 10_000:
        await message.answer(
            "⚠️ Слишком большое значение. Максимум: 10000 USDT.",
        )
        return

    await q.set_credit_price_usdt(session, amount)
    await session.commit()
    await state.clear()

    logger.info(
        "Админ {} установил курс кредита = {} USDT",
        message.from_user.id, amount,
    )

    if amount == 0:
        await message.answer(
            "⚠️ Курс установлен в <b>0 USDT</b>.\n\n"
            "Пополнение временно недоступно для юзеров.",
            parse_mode="HTML",
        )
    else:
        await message.answer(
            f"✅ Курс обновлён: <b>1 кредит = {amount} USDT</b>",
            parse_mode="HTML",
        )

    # ─── Возврат в меню «💰 Кредиты» ───
    await message.answer(
        await _credits_menu_text(session),
        parse_mode="HTML",
        reply_markup=admin_credits_menu_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ПРАЙС НА УСЛУГИ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_CREDITS_PRICES)
async def cb_show_prices(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Список услуг с ценами в кредитах."""
    await state.clear()

    # Гарантируем, что все услуги есть в БД
    await q.ensure_default_service_prices(session)
    await session.commit()

    prices = await q.get_all_service_prices(session)

    text = (
        "📋 <b>Прайс на услуги</b>\n\n"
        "Установите цену в кредитах для каждой услуги.\n\n"
        "<i>Значение 0 — услуга бесплатна.</i>\n\n"
        "Нажмите на услугу, чтобы изменить цену:"
    )

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=admin_service_prices_inline(prices),
    )
    await safe_answer(cb)


@router.callback_query(F.data.startswith(CALLBACK_CREDITS_EDIT_SERVICE_PREFIX))
async def cb_edit_service_price(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Открывает FSM для ввода новой цены услуги."""
    resource = cb.data[len(CALLBACK_CREDITS_EDIT_SERVICE_PREFIX):]

    # ─── ИСПРАВЛЕНО: используем SERVICE_CODES ───
    if resource not in SERVICE_CODES:
        await safe_answer(cb, "Неизвестная услуга", show_alert=True)
        return

    label = SERVICE_LABELS.get(resource, resource)
    sp = await q.get_service_price(session, resource)
    current = sp.price_credits if sp is not None else 0

    await state.set_state(AdminStates.edit_service_price)
    await state.update_data(resource=resource)

    current_str = (
        f"{current} {_plural_credits(current)}" if current > 0 else "бесплатно"
    )

    text = (
        f"📋 <b>Цена услуги</b>\n\n"
        f"{label}\n"
        f"Текущая цена: <b>{current_str}</b>\n\n"
        f"Отправьте новое значение — <b>целое число кредитов</b>.\n"
        f"Например: <code>2</code>\n\n"
        f"<i>Значение 0 — услуга бесплатна.</i>"
    )

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=admin_credits_edit_cancel_inline("prices"),
    )
    await safe_answer(cb)


@router.message(AdminStates.edit_service_price)
async def apply_service_price(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Сохраняет новую цену услуги."""
    data = await state.get_data()
    resource = data.get("resource")

    # ─── ИСПРАВЛЕНО: используем SERVICE_CODES ───
    if resource not in SERVICE_CODES:
        await state.clear()
        await message.answer("⚠️ Данные потеряны. Начните заново через /admin.")
        return

    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "⚠️ Введите целое неотрицательное число.\n"
            "Например: <code>2</code>",
            parse_mode="HTML",
        )
        return

    price = int(raw)
    if price > 10_000:
        await message.answer("⚠️ Слишком большое значение. Максимум: 10000.")
        return

    await q.set_service_price(session, resource, price)
    await session.commit()
    await state.clear()

    label = SERVICE_LABELS.get(resource, resource)
    logger.info(
        "Админ {} установил цену услуги {} = {} кредитов",
        message.from_user.id, resource, price,
    )

    price_str = (
        f"{price} {_plural_credits(price)}" if price > 0 else "бесплатно"
    )

    await message.answer(
        f"✅ Цена услуги обновлена:\n"
        f"{label} — <b>{price_str}</b>",
        parse_mode="HTML",
    )

    # ─── Возврат к списку прайсов ───
    prices = await q.get_all_service_prices(session)
    await message.answer(
        "📋 <b>Прайс на услуги</b>\n\n"
        "Нажмите на услугу, чтобы изменить цену:",
        parse_mode="HTML",
        reply_markup=admin_service_prices_inline(prices),
    )


# ═══════════════════════════════════════════════════════════════
# ЗАЯВКИ НА ПОПОЛНЕНИЕ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_CREDITS_PENDING)
async def cb_show_pending(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Показывает список pending РУЧНЫХ заявок на пополнение.

    Заявки через Crypto Pay обрабатываются автоматически (polling)
    и здесь не показываются.
    """
    await state.clear()
    pending = await q.get_pending_payments(session)

    if not pending:
        await safe_edit_text(
            cb.message,
            "🧾 <b>Заявки на пополнение</b>\n\n"
            "<i>Ожидающих ручных заявок нет.</i>\n\n"
            "ℹ️ <i>Оплаты через Crypto Pay обрабатываются автоматически "
            "и здесь не отображаются.</i>",
            reply_markup=admin_credits_menu_inline(),
        )
        await safe_answer(cb)
        return

    await safe_edit_text(
        cb.message,
        f"🧾 <b>Заявки на пополнение (ручные)</b>\n\n"
        f"Ожидают: <b>{len(pending)}</b>\n\n"
        f"ℹ️ <i>Crypto Pay обрабатывается автоматически.</i>",
    )
    await safe_answer(cb)

    for payment in pending[:20]:
        user = await q.get_user(session, payment.user_id)
        text = _pending_payment_text(payment, user)
        await cb.message.answer(
            text,
            parse_mode="HTML",
            reply_markup=pending_payment_inline(payment.id),
        )


def _pending_payment_text(payment, user: User | None) -> str:
    """Текст карточки заявки на пополнение (ручной)."""
    name = display_name(user) if user else "—"

    comment_line = (
        f"📝 Комментарий: <code>{payment.payment_comment}</code>\n"
        if payment.payment_comment
        else "📝 Комментарий: <i>(не указан)</i>\n"
    )

    return (
        f"📥 <b>Заявка на пополнение</b> №<code>{payment.id}</code>\n\n"
        f"👤 {name}\n"
        f"🆔 <code>{payment.user_id}</code>\n"
        f"🧮 Кредитов: <b>{payment.credits_amount}</b>\n"
        f"💰 Сумма: <b>{payment.amount} USDT</b>\n"
        f"{comment_line}"
        f"🕒 Создана: {format_datetime(payment.created_at)}\n\n"
        "⚠️ Принимайте только после фактического поступления оплаты.\n"
        "⚠️ Проверьте, что комментарий совпадает."
    )


# ═══════════════════════════════════════════════════════════════
# ЗАЯВКИ — ПРИНЯТЬ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_pay_approve:"))
async def cb_approve_payment(
    cb: CallbackQuery,
    session: AsyncSession,
):
    """Принимает заявку и начисляет кредиты юзеру."""
    try:
        payment_id = int(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    payment = await q.get_payment(session, payment_id)
    if payment is None:
        await safe_answer(cb, "Заявка не найдена", show_alert=True)
        return
    if payment.status != "pending":
        await safe_answer(cb, "Заявка уже обработана", show_alert=True)
        return
    if payment.provider != "manual":
        await safe_answer(
            cb,
            "Эта заявка обрабатывается автоматически через Crypto Pay.",
            show_alert=True,
        )
        return

    admin_id = cb.from_user.id

    # ─── Начисляем кредиты ───
    try:
        await credits_service.grant_credits(
            session,
            user_id=payment.user_id,
            amount=payment.credits_amount,
            kind="purchase",
            comment=f"Пополнение баланса (заявка №{payment.id})",
            admin_id=admin_id,
            related_payment_id=payment.id,
        )
    except ValueError as e:
        await safe_answer(cb, f"Ошибка начисления: {e}", show_alert=True)
        return

    await q.update_payment_status(
        session, payment_id, status="approved", admin_id=admin_id,
    )
    await session.commit()

    user = await q.get_user(session, payment.user_id)

    logger.info(
        "Админ {} принял заявку №{}: user_id={}, +{} кредитов, новый баланс={}",
        admin_id, payment_id, payment.user_id, payment.credits_amount,
        user.credits_balance if user else "?",
    )

    await safe_answer(cb, "✅ Принято")

    # ─── Редактируем карточку ───
    try:
        await cb.message.edit_text(
            _pending_payment_text(payment, user) + "\n\n✅ <b>Принята</b>",
            parse_mode="HTML",
        )
    except Exception:
        pass

    # ─── Уведомляем юзера ───
    if user is not None:
        try:
            await cb.bot.send_message(
                chat_id=user.id,
                text=(
                    "🎉 <b>Баланс пополнен!</b>\n\n"
                    f"🧮 Зачислено: <b>+{payment.credits_amount} "
                    f"{_plural_credits(payment.credits_amount)}</b>\n"
                    f"💰 Текущий баланс: <b>{user.credits_balance} "
                    f"{_plural_credits(user.credits_balance)}</b>\n\n"
                    "Приятной работы!"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning("Не удалось уведомить {}: {}", user.id, e)


# ═══════════════════════════════════════════════════════════════
# ЗАЯВКИ — ОТКЛОНИТЬ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_pay_reject:"))
async def cb_reject_payment(
    cb: CallbackQuery,
    session: AsyncSession,
):
    """Отклоняет заявку. Кредиты НЕ начисляются."""
    try:
        payment_id = int(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    payment = await q.get_payment(session, payment_id)
    if payment is None:
        await safe_answer(cb, "Заявка не найдена", show_alert=True)
        return
    if payment.status != "pending":
        await safe_answer(cb, "Заявка уже обработана", show_alert=True)
        return

    admin_id = cb.from_user.id

    await q.update_payment_status(
        session, payment_id, status="rejected", admin_id=admin_id,
    )
    await session.commit()

    user = await q.get_user(session, payment.user_id)

    logger.info(
        "Админ {} отклонил заявку №{} (user_id={})",
        admin_id, payment_id, payment.user_id,
    )

    await safe_answer(cb, "❌ Отклонено")

    try:
        await cb.message.edit_text(
            _pending_payment_text(payment, user) + "\n\n❌ <b>Отклонена</b>",
            parse_mode="HTML",
        )
    except Exception:
        pass

    # ─── Уведомляем юзера ───
    if user is not None:
        try:
            await cb.bot.send_message(
                chat_id=user.id,
                text=(
                    "❌ <b>Заявка на пополнение отклонена</b>\n\n"
                    "Свяжитесь с администратором, если считаете это ошибкой."
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass