"""
Точка входа блока «📄 Создать полис».

Флоу:
  1. Юзер жмёт reply-кнопку «📄 Создать полис».
  2. Показываем inline-выбор: Legit / Fake (список всегда доступен).
  3. После выбора — inline-выбор: Германия / Нидерланды.
  4. Передаём управление в handlers/policies/<country>.py.

Списание кредитов (или бесплатно, если цена = 0) происходит
в момент генерации PDF в render_pdf через credits_service.
Демо-доступа для полисов НЕТ.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup,
)
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User, SERVICE_POLICY
from keyboards.user_kb import (
    BTN_POLICY_DOC,
    CALLBACK_POLICY_VARIANT_PREFIX,
    CALLBACK_POLICY_COUNTRY_PREFIX,
    CALLBACK_POLICY_BACK,
    CALLBACK_POLICY_CANCEL,
    policy_variant_inline,
    policy_country_inline,
    topup_prompt_inline,
)
from services import credits_service
from states.states import PolicyStates
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="policies_entry")


# ═══════════════════════════════════════════════════════════════
# ВХОД: «📄 Создать полис»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_POLICY_DOC)
async def cmd_create_policy(
    message: Message,
    db_user: User,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Показывает выбор варианта (legit / fake).

    Витрина доступна всегда. Цена и баланс показываются в шапке.
    При нехватке кредитов — добавляем кнопку пополнения.
    """
    await state.clear()

    # ─── Цена и что у юзера есть ───
    price = await credits_service.get_price(session, SERVICE_POLICY)
    ok, _source = await credits_service.can_afford(
        session, db_user, SERVICE_POLICY
    )

    # ─── Шапка ───
    if price <= 0:
        price_line = "<b>Стоимость:</b> бесплатно"
    else:
        price_line = f"<b>Стоимость:</b> {credits_service.format_price_credits(price)}"

    if ok and price > 0:
        availability_line = (
            f"💰 Баланс: <b>{credits_service.pluralize_credits(db_user.credits_balance)}</b>"
        )
    elif ok and price <= 0:
        availability_line = "✅ Услуга бесплатна"
    else:
        availability_line = (
            f"⚠️ <b>Недостаточно кредитов</b>\n"
            f"💰 Баланс: <b>{credits_service.pluralize_credits(db_user.credits_balance)}</b>"
        )

    text = (
        "📄 <b>Создание полиса</b>\n\n"
        f"{price_line}\n"
        f"{availability_line}\n\n"
        "Выберите тип полиса:\n\n"
        "• ✅ <b>Legit</b> — настоящий документ.\n"
        "  Будет готов в течение <b>12 часов</b>.\n\n"
        "• ⚡️ <b>Fake</b> — шаблонный документ.\n"
        "  Генерируется мгновенно."
    )

    await state.set_state(PolicyStates.choosing_variant)

    # ─── Inline ───
    kb = policy_variant_inline()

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
        "User {} открыл выбор типа полиса (баланс={}, ok={})",
        db_user.id, db_user.credits_balance, ok,
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ВЫБОР ВАРИАНТА (legit / fake)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PolicyStates.choosing_variant,
    F.data.startswith(CALLBACK_POLICY_VARIANT_PREFIX),
)
async def choose_variant(
    cb: CallbackQuery,
    state: FSMContext,
):
    variant = cb.data[len(CALLBACK_POLICY_VARIANT_PREFIX):]  # 'legit' | 'fake'

    if variant not in ("legit", "fake"):
        await safe_answer(cb, "Неизвестный вариант", show_alert=True)
        return

    await state.update_data(variant=variant)
    await state.set_state(PolicyStates.choosing_country)

    variant_label = "✅ Legit" if variant == "legit" else "⚡️ Fake"

    text = (
        f"📄 <b>Создание полиса</b>\n"
        f"Тип: <b>{variant_label}</b>\n\n"
        "🌍 Выберите страну:"
    )

    await safe_edit_text(cb.message, text, reply_markup=policy_country_inline())
    await safe_answer(cb)
    logger.info("User {} выбрал вариант полиса: {}", cb.from_user.id, variant)


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: ВЫБОР СТРАНЫ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PolicyStates.choosing_country,
    F.data.startswith(CALLBACK_POLICY_COUNTRY_PREFIX),
)
async def choose_country(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    country = cb.data[len(CALLBACK_POLICY_COUNTRY_PREFIX):]

    if country not in ("germany", "netherlands"):
        await safe_answer(cb, "Неизвестная страна", show_alert=True)
        return

    await state.update_data(country=country)

    # ─── Роутинг в анкету выбранной страны ───
    if country == "germany":
        from handlers.policies.germany import begin_germany
        await begin_germany(cb, state, db_user)
    else:
        from handlers.policies.netherlands import begin_netherlands
        await begin_netherlands(cb, state, db_user)


# ═══════════════════════════════════════════════════════════════
# НАЗАД: со страны → к выбору варианта
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POLICY_BACK)
async def back_to_variant(
    cb: CallbackQuery,
    state: FSMContext,
):
    await state.set_state(PolicyStates.choosing_variant)

    text = (
        "📄 <b>Создание полиса</b>\n\n"
        "Выберите тип полиса:\n\n"
        "• ✅ <b>Legit</b> — настоящий документ.\n"
        "  Будет готов в течение <b>12 часов</b>.\n\n"
        "• ⚡️ <b>Fake</b> — шаблонный документ.\n"
        "  Генерируется мгновенно."
    )

    await safe_edit_text(cb.message, text, reply_markup=policy_variant_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POLICY_CANCEL)
async def cancel_policy(
    cb: CallbackQuery,
    state: FSMContext,
):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание полиса отменено.")
    await safe_answer(cb)