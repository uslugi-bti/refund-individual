"""
Блок «Почтовые чеки» — точка входа (индивидуальная версия).
Без кредитов.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from database.models import User
from keyboards.user_kb import (
    BTN_POSTAL_RECEIPTS,
    CALLBACK_POSTAL_SERVICE_PREFIX,
    CALLBACK_POSTAL_CANCEL,
    postal_services_inline,
)
from states.states import PostalStates
from utils.logger import logger
from utils.postal_data import get_postal_label, is_valid_postal_service
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="postal_entry")

IMPLEMENTED_POSTAL: set[str] = {"dhl_de"}


@router.message(F.text == BTN_POSTAL_RECEIPTS)
async def cmd_postal_receipts(
    message: Message,
    db_user: User,
    state: FSMContext,
):
    await state.clear()

    text = (
        "📮 <b>Почтовые чеки</b>\n\n"
        "Выберите сервис из списка ниже 👇"
    )

    await state.set_state(PostalStates.choosing_service)
    await message.answer(text, parse_mode="HTML", reply_markup=postal_services_inline())
    logger.info("User {} открыл список почтовых чеков", db_user.id)


@router.callback_query(
    PostalStates.choosing_service,
    F.data.startswith(CALLBACK_POSTAL_SERVICE_PREFIX),
)
async def choose_service(cb: CallbackQuery, db_user: User, state: FSMContext):
    service_code = cb.data[len(CALLBACK_POSTAL_SERVICE_PREFIX):]

    if not is_valid_postal_service(service_code):
        await safe_answer(cb, "Неизвестный сервис", show_alert=True)
        return

    label = get_postal_label(service_code) or service_code

    if service_code in IMPLEMENTED_POSTAL:
        logger.info("User {} выбрал сервис '{}' ({})", db_user.id, label, service_code)
        if service_code == "dhl_de":
            from handlers.postal.dhl_de import begin_dhl_de
            await begin_dhl_de(cb, state, db_user)
        return

    await safe_edit_text(
        cb.message,
        f"📮 <b>Почтовые чеки</b>\n\nСервис: <b>{label}</b>\n\n⚙️ В разработке.",
    )
    await safe_answer(cb)


@router.callback_query(F.data == CALLBACK_POSTAL_CANCEL)
async def cancel_postal(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание почтового чека отменено.")
    await safe_answer(cb)
