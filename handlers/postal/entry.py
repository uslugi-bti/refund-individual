"""
Блок «Почтовые чеки» — точка входа.

Показывает список почтовых сервисов. При выборе роутит
в подроутер handlers/postal/<service>.py.

Список доступен всем всегда (витрина). Цена чека показана
в шапке. Списание кредитов происходит в начале генерации
через credits_service.consume_or_fail.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User, SERVICE_POSTAL   # ← ИЗМЕНЕНО
from keyboards.user_kb import (
    BTN_POSTAL_RECEIPTS,
    CALLBACK_POSTAL_SERVICE_PREFIX,
    CALLBACK_POSTAL_CANCEL,
    postal_services_inline,
    topup_prompt_inline,
)
from services import credits_service
from states.states import PostalStates
from utils.logger import logger
from utils.postal_data import get_postal_label, is_valid_postal_service
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="postal_entry")


# ─── Реализованные сервисы (у которых есть свой FSM-роутер) ───
IMPLEMENTED_POSTAL: set[str] = {
    "dhl_de",
}


# ═══════════════════════════════════════════════════════════════
# ВХОД: «📮 Почтовые чеки»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_POSTAL_RECEIPTS)
async def cmd_postal_receipts(
    message: Message,
    db_user: User,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Показывает список почтовых сервисов.

    Витрина доступна всегда, даже если кредитов 0.
    Цена и текущий остаток показываются в шапке.
    """
    await state.clear()

    price = await credits_service.get_price(session, SERVICE_POSTAL)          # ← ИЗМЕНЕНО
    ok, source = await credits_service.can_afford(session, db_user, SERVICE_POSTAL)  # ← ИЗМЕНЕНО

    # ─── Шапка ───
    if price <= 0:
        price_line = "<b>Стоимость:</b> бесплатно"
    else:
        price_line = f"<b>Стоимость:</b> {credits_service.format_price_credits(price)}"

    # ─── Строка про доступность ───
    if ok and source == credits_service.SOURCE_CREDITS:
        if price <= 0:
            availability_line = "✅ Услуга бесплатна"
        else:
            availability_line = (
                f"💰 Баланс: <b>{credits_service.pluralize_credits(db_user.credits_balance)}</b>"
            )
    else:
        availability_line = (
            f"⚠️ <b>Недостаточно кредитов</b>\n"
            f"💰 Баланс: <b>{credits_service.pluralize_credits(db_user.credits_balance)}</b>"
        )

    text = (
        "📮 <b>Почтовые чеки</b>\n\n"
        f"{price_line}\n"
        f"{availability_line}\n\n"
        "Выберите сервис из списка ниже 👇"
    )

    await state.set_state(PostalStates.choosing_service)

    # ─── Inline ───
    kb = postal_services_inline()

    if not ok:
        topup_kb = topup_prompt_inline()
        combined_rows = list(kb.inline_keyboard) + list(topup_kb.inline_keyboard)
        kb = InlineKeyboardMarkup(inline_keyboard=combined_rows)

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=kb,
    )
    logger.info(
        "User {} открыл список почтовых чеков (баланс={}, ok={}, source={})",
        db_user.id, db_user.credits_balance, ok, source,
    )


# ═══════════════════════════════════════════════════════════════
# ВЫБОР СЕРВИСА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PostalStates.choosing_service,
    F.data.startswith(CALLBACK_POSTAL_SERVICE_PREFIX),
)
async def choose_service(
    cb: CallbackQuery,
    db_user: User,
    state: FSMContext,
):
    """
    Юзер выбрал почтовый сервис.
    Роутинг в подроутер. Кредиты проверит consume_or_fail
    в начале генерации.
    """
    service_code = cb.data[len(CALLBACK_POSTAL_SERVICE_PREFIX):]

    if not is_valid_postal_service(service_code):
        await safe_answer(cb, "Неизвестный сервис", show_alert=True)
        return

    label = get_postal_label(service_code) or service_code

    # ─── Реализованный сервис ───
    if service_code in IMPLEMENTED_POSTAL:
        logger.info(
            "User {} выбрал сервис '{}' ({})",
            db_user.id, label, service_code,
        )

        if service_code == "dhl_de":
            from handlers.postal.dhl_de import begin_dhl_de
            await begin_dhl_de(cb, state, db_user)
        return

    # ─── Не реализован (заглушка) ───
    logger.info(
        "User {} выбрал сервис '{}' ({}) — в разработке",
        db_user.id, label, service_code,
    )

    await safe_edit_text(
        cb.message,
        (
            f"📮 <b>Почтовые чеки</b>\n\n"
            f"Сервис: <b>{label}</b>\n\n"
            "⚙️ Этот сервис находится в разработке.\n"
            "Скоро здесь можно будет ввести данные и получить чек."
        ),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POSTAL_CANCEL)
async def cancel_postal(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Отменяет создание почтового чека."""
    await state.clear()

    await safe_edit_text(
        cb.message,
        "❌ Создание почтового чека отменено.",
    )
    await safe_answer(cb)