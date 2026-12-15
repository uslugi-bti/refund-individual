"""
Блок «Создать доверенность» — точка входа (индивидуальная версия).
Без кредитов.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from database.models import User
from keyboards.user_kb import (
    BTN_POWER_OF_ATTORNEY,
    CALLBACK_POA_TYPE_PREFIX,
    CALLBACK_POA_CANCEL,
    poa_types_inline,
)
from states.states import PoaChooseTypeStates
from utils.logger import logger
from utils.poa_data import get_poa_label, is_valid_poa
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="poa_entry")

IMPLEMENTED_POA: set[str] = {"gls_vollmacht"}


@router.message(F.text == BTN_POWER_OF_ATTORNEY)
async def cmd_create_poa(
    message: Message,
    db_user: User,
    state: FSMContext,
):
    await state.clear()

    text = (
        "📝 <b>Создание доверенности</b>\n\n"
        "Выберите тип доверенности из списка ниже 👇"
    )

    await state.set_state(PoaChooseTypeStates.choosing)
    await message.answer(text, parse_mode="HTML", reply_markup=poa_types_inline())
    logger.info("User {} открыл список ПОА", db_user.id)


@router.callback_query(
    PoaChooseTypeStates.choosing,
    F.data.startswith(CALLBACK_POA_TYPE_PREFIX),
)
async def choose_poa_type(cb: CallbackQuery, db_user: User, state: FSMContext):
    code = cb.data[len(CALLBACK_POA_TYPE_PREFIX):]

    if not is_valid_poa(code):
        await safe_answer(cb, "Неизвестный тип", show_alert=True)
        return

    label = get_poa_label(code) or code

    if code in IMPLEMENTED_POA:
        logger.info("User {} выбрал тип ПОА '{}' ({})", db_user.id, label, code)
        if code == "gls_vollmacht":
            from handlers.poa.gls_vollmacht import begin_gls_vollmacht
            await begin_gls_vollmacht(cb, state, db_user)
        return

    await safe_edit_text(
        cb.message,
        f"📝 <b>Создание доверенности</b>\n\nТип: <b>{label}</b>\n\n⚙️ В разработке.",
    )
    await safe_answer(cb)


@router.callback_query(F.data == CALLBACK_POA_CANCEL)
async def cancel_poa(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание доверенности отменено.")
    await safe_answer(cb)
