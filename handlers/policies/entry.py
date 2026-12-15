"""
Точка входа блока «📄 Создать полис» (индивидуальная версия).

Флоу:
  1. Юзер жмёт «📄 Создать полис».
  2. Выбор страны: Германия / Нидерланды.
  3. Передаём управление в handlers/policies/<country>.py.

Вариант всегда fake (мгновенная генерация). Legit убран.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from database.models import User
from keyboards.user_kb import (
    BTN_POLICY_DOC,
    CALLBACK_POLICY_VARIANT_PREFIX,
    CALLBACK_POLICY_COUNTRY_PREFIX,
    CALLBACK_POLICY_BACK,
    CALLBACK_POLICY_CANCEL,
    policy_variant_inline,
    policy_country_inline,
)
from states.states import PolicyStates
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="policies_entry")


@router.message(F.text == BTN_POLICY_DOC)
async def cmd_create_policy(
    message: Message,
    db_user: User,
    state: FSMContext,
):
    await state.clear()
    await state.update_data(variant="fake")
    await state.set_state(PolicyStates.choosing_country)

    text = (
        "📄 <b>Создание полиса</b>\n\n"
        "🌍 Выберите страну:"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=policy_country_inline())
    logger.info("User {} открыл выбор страны для полиса", db_user.id)


@router.callback_query(
    PolicyStates.choosing_variant,
    F.data.startswith(CALLBACK_POLICY_VARIANT_PREFIX),
)
async def choose_variant(cb: CallbackQuery, state: FSMContext):
    await state.update_data(variant="fake")
    await state.set_state(PolicyStates.choosing_country)

    text = (
        "📄 <b>Создание полиса</b>\n\n"
        "🌍 Выберите страну:"
    )
    await safe_edit_text(cb.message, text, reply_markup=policy_country_inline())
    await safe_answer(cb)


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

    if country == "germany":
        from handlers.policies.germany import begin_germany
        await begin_germany(cb, state, db_user)
    else:
        from handlers.policies.netherlands import begin_netherlands
        await begin_netherlands(cb, state, db_user)


@router.callback_query(F.data == CALLBACK_POLICY_BACK)
async def back_to_country(cb: CallbackQuery, state: FSMContext):
    await state.set_state(PolicyStates.choosing_country)
    await state.update_data(variant="fake")

    text = (
        "📄 <b>Создание полиса</b>\n\n"
        "🌍 Выберите страну:"
    )
    await safe_edit_text(cb.message, text, reply_markup=policy_country_inline())
    await safe_answer(cb)


@router.callback_query(F.data == CALLBACK_POLICY_CANCEL)
async def cancel_policy(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание полиса отменено.")
    await safe_answer(cb)
