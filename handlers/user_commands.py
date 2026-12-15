"""
Функционал пользователя: удаление метаданных (заглушка).

Создание чека вынесено в handlers/receipts.py.
Создание полиса — в handlers/policies/.
Создание доверенности — в handlers/poa/.

Все команды защищены middleware subscription_check —
если у юзера нет активной подписки, сюда запрос не дойдёт.

Коммитов нет: хэндлеры ничего не пишут в БД.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from database.models import User
from states.states import UserStates
from utils.logger import logger
from utils.telegram_helpers import safe_answer


router = Router(name="user_commands")


# ═══════════════════════════════════════════════════════════════
# ЗАГЛУШКА: ПРИЁМ ЛЮБОГО СООБЩЕНИЯ В СОСТОЯНИИ uploading_file
# ═══════════════════════════════════════════════════════════════

@router.message(UserStates.uploading_file)
async def handle_file_stub(
    message: Message,
    db_user: User,
    state: FSMContext,
):
    """
    Ловит все сообщения в состоянии uploading_file.
    Используется как fallback для функций в разработке.
    """
    data = await state.get_data()
    action = data.get("action", "unknown")

    await message.answer(
        "⚙️ <b>Функция в разработке</b>\n\n"
        f"Действие: <code>{action}</code>\n\n"
        "Мы уже работаем над этим. Скоро всё заработает.",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "user_cancel")
async def cancel_action(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("❌ Действие отменено.")
    await safe_answer(cb)