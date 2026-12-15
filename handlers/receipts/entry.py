"""
Блок «Создать чек» — точка входа.
Индивидуальная версия — без кредитов.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User
from keyboards.user_kb import (
    BTN_CHECK,
    CALLBACK_RECEIPT_STORE_PREFIX,
    CALLBACK_RECEIPT_CANCEL,
    receipt_stores_inline,
)
from states.states import UserStates
from utils.logger import logger
from utils.receipt_data import get_store_label, is_valid_store
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="receipts_entry")


IMPLEMENTED_STORES: set[str] = {
    "amazon_de", "amazon_gb", "amazon_be", "amazon_ae",
    "amazon_ca", "amazon_ie", "amazon_se", "amazon_es",
    "mediamarkt_de", "mediamarkt_nl", "saturn_de", "otto_de",
    "galaxus_at", "mediaexpert_pl", "mielectro_es", "fnac_es",
}


@router.message(F.text == BTN_CHECK)
async def cmd_create_check(
    message: Message,
    db_user: User,
    state: FSMContext,
    session: AsyncSession,
):
    await state.clear()

    text = (
        "🧾 <b>Создание чека</b>\n\n"
        "Выберите магазин из списка ниже 👇"
    )

    await state.set_state(UserStates.receipt_choose_store)
    await message.answer(text, parse_mode="HTML", reply_markup=receipt_stores_inline())
    logger.info("User {} открыл список магазинов", db_user.id)


@router.callback_query(
    UserStates.receipt_choose_store,
    F.data.startswith(CALLBACK_RECEIPT_STORE_PREFIX),
)
async def choose_store(
    cb: CallbackQuery,
    db_user: User,
    state: FSMContext,
):
    code = cb.data[len(CALLBACK_RECEIPT_STORE_PREFIX):]

    if not is_valid_store(code):
        await safe_answer(cb, "Неизвестный магазин", show_alert=True)
        return

    label = get_store_label(code) or code

    if code in IMPLEMENTED_STORES:
        logger.info("User {} выбрал магазин '{}' ({})", db_user.id, label, code)

        if code == "amazon_de":
            from handlers.receipts.amazon_de import begin_amazon_de
            await begin_amazon_de(cb, state, db_user)
        elif code == "amazon_gb":
            from handlers.receipts.amazon_gb import begin_amazon_gb
            await begin_amazon_gb(cb, state, db_user)
        elif code == "amazon_be":
            from handlers.receipts.amazon_be import begin_amazon_be
            await begin_amazon_be(cb, state, db_user)
        elif code == "amazon_ae":
            from handlers.receipts.amazon_ae import begin_amazon_ae
            await begin_amazon_ae(cb, state, db_user)
        elif code == "amazon_ca":
            from handlers.receipts.amazon_ca import begin_amazon_ca
            await begin_amazon_ca(cb, state, db_user)
        elif code == "amazon_ie":
            from handlers.receipts.amazon_ie import begin_amazon_ie
            await begin_amazon_ie(cb, state, db_user)
        elif code == "amazon_se":
            from handlers.receipts.amazon_se import begin_amazon_se
            await begin_amazon_se(cb, state, db_user)
        elif code == "amazon_es":
            from handlers.receipts.amazon_es import begin_amazon_es
            await begin_amazon_es(cb, state, db_user)
        elif code == "mediamarkt_de":
            from handlers.receipts.mediamarkt_de import begin_mediamarkt_de
            await begin_mediamarkt_de(cb, state, db_user)
        elif code == "mediamarkt_nl":
            from handlers.receipts.mediamarkt_nl import begin_mediamarkt_nl
            await begin_mediamarkt_nl(cb, state, db_user)
        elif code == "saturn_de":
            from handlers.receipts.saturn_de import begin_saturn_de
            await begin_saturn_de(cb, state, db_user)
        elif code == "otto_de":
            from handlers.receipts.otto_de import begin_otto_de
            await begin_otto_de(cb, state, db_user)
        elif code == "galaxus_at":
            from handlers.receipts.galaxus_at import begin_galaxus_at
            await begin_galaxus_at(cb, state, db_user)
        elif code == "mediaexpert_pl":
            from handlers.receipts.mediaexpert_pl import begin_mediaexpert_pl
            await begin_mediaexpert_pl(cb, state, db_user)
        elif code == "mielectro_es":
            from handlers.receipts.mielectro_es import begin_mielectro_es
            await begin_mielectro_es(cb, state, db_user)
        elif code == "fnac_es":
            from handlers.receipts.fnac_es import begin_fnac_es
            await begin_fnac_es(cb, state, db_user)
        return

    await state.set_state(UserStates.receipt_waiting_data)
    await state.update_data(receipt_store=code)

    await safe_edit_text(
        cb.message,
        (
            f"🧾 <b>Создание чека</b>\n\n"
            f"Магазин: <b>{label}</b>\n\n"
            "⚙️ Функция в разработке."
        ),
    )
    await safe_answer(cb)


@router.callback_query(F.data == CALLBACK_RECEIPT_CANCEL)
async def cancel_receipt(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)
