"""
Блок «Создать доверенность» — точка входа.

Показывает список типов доверенностей. При выборе роутит
в подроутер handlers/poa/<type>.py.

Список доступен всем всегда (витрина). Цена доверенности показана
в шапке. Списание кредитов (или демо) происходит в render_pdf
через credits_service.consume_or_fail.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup,
)
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User, SERVICE_POA
from keyboards.user_kb import (
    BTN_POWER_OF_ATTORNEY,
    CALLBACK_POA_TYPE_PREFIX,
    CALLBACK_POA_CANCEL,
    poa_types_inline,
    topup_prompt_inline,
)
from services import credits_service
from states.states import PoaChooseTypeStates
from utils.logger import logger
from utils.poa_data import get_poa_label, is_valid_poa
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="poa_entry")


# ─── Реализованные типы ПОА (у которых есть свой FSM-роутер) ───
IMPLEMENTED_POA: set[str] = {
    "gls_vollmacht",
}


# ═══════════════════════════════════════════════════════════════
# ВХОД: «📝 Создать доверенность»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_POWER_OF_ATTORNEY)
async def cmd_create_poa(
    message: Message,
    db_user: User,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Показывает список типов доверенностей.

    Витрина доступна всегда, даже если кредитов 0.
    Цена и текущий остаток показываются в шапке.
    """
    await state.clear()

    # ─── Цена и что у юзера есть ───
    price = await credits_service.get_price(session, SERVICE_POA)
    ok, source = await credits_service.can_afford(session, db_user, SERVICE_POA)

    # ─── Шапка ───
    if price <= 0:
        price_line = "<b>Стоимость:</b> бесплатно"
    else:
        price_line = f"<b>Стоимость:</b> {credits_service.format_price_credits(price)}"

    # ─── Строка про доступность ───
    if ok and source == credits_service.SOURCE_DEMO:
        availability_line = (
            f"🎁 Доступно по <b>демо</b>: "
            f"<b>{db_user.demo_poa_remaining}</b> шт."
        )
    elif ok and source == credits_service.SOURCE_CREDITS:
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
        "📝 <b>Создание доверенности</b>\n\n"
        f"{price_line}\n"
        f"{availability_line}\n\n"
        "Выберите тип доверенности из списка ниже 👇\n\n"
        "<i>Если не нашли нужный тип — напишите сюда: "
        "@manager_yurkov</i>"
    )

    await state.set_state(PoaChooseTypeStates.choosing)

    # ─── Inline ───
    kb = poa_types_inline()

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
        "User {} открыл список ПОА (баланс={}, демо={}, ok={}, source={})",
        db_user.id,
        db_user.credits_balance,
        db_user.demo_poa_remaining,
        ok, source,
    )


# ═══════════════════════════════════════════════════════════════
# ВЫБОР ТИПА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PoaChooseTypeStates.choosing,
    F.data.startswith(CALLBACK_POA_TYPE_PREFIX),
)
async def choose_poa_type(
    cb: CallbackQuery,
    db_user: User,
    state: FSMContext,
):
    """
    Юзер выбрал тип ПОА.
    Роутинг в подроутер. Кредиты проверит consume_or_fail
    в render_pdf.
    """
    code = cb.data[len(CALLBACK_POA_TYPE_PREFIX):]

    if not is_valid_poa(code):
        await safe_answer(cb, "Неизвестный тип", show_alert=True)
        return

    label = get_poa_label(code) or code

    # ─── Реализованный тип ───
    if code in IMPLEMENTED_POA:
        logger.info(
            "User {} выбрал тип ПОА '{}' ({})",
            db_user.id, label, code,
        )

        if code == "gls_vollmacht":
            from handlers.poa.gls_vollmacht import begin_gls_vollmacht
            await begin_gls_vollmacht(cb, state, db_user)
        return

    # ─── Тип не реализован (заглушка) ───
    logger.info(
        "User {} выбрал тип ПОА '{}' ({}) — в разработке",
        db_user.id, label, code,
    )

    await safe_edit_text(
        cb.message,
        (
            f"📝 <b>Создание доверенности</b>\n\n"
            f"Тип: <b>{label}</b>\n\n"
            "⚙️ Этот тип доверенности находится в разработке.\n"
            "Скоро здесь можно будет ввести данные и получить PDF."
        ),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POA_CANCEL)
async def cancel_poa(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Отменяет создание ПОА."""
    await state.clear()

    await safe_edit_text(
        cb.message,
        "❌ Создание доверенности отменено.",
    )
    await safe_answer(cb)