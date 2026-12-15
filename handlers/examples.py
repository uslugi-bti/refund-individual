"""
Юзер-сторона: просмотр примеров работ (портфолио).

Функционал:
  • Команда /examples.
  • Кнопка «📸 Примеры работ» (из ИИ-меню).
  • Подменю: 🖼 Фото / 🎬 Видео / ⬅️ Назад.
  • Отправка альбомов фото и поштучно видео.
"""

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import User
from keyboards.user_kb import (
    CALLBACK_EXAMPLES_MENU,
    CALLBACK_EXAMPLES_PHOTO,
    CALLBACK_EXAMPLES_VIDEO,
    CALLBACK_EXAMPLES_BACK,
    examples_menu_inline,
    examples_back_inline,
)
from services import example_service
from utils.logger import logger
from utils.telegram_helpers import safe_answer, safe_edit_text


router = Router(name="examples")


# ═══════════════════════════════════════════════════════════════
# ВХОД: команда /examples и кнопка «📸 Примеры работ»
# ═══════════════════════════════════════════════════════════════

@router.message(Command("examples"))
async def cmd_examples(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Показывает меню примеров работ."""
    await state.clear()

    # ─── Считаем, что вообще есть ───
    total_photo = await q.count_example_works(session, kind="photo")
    total_video = await q.count_example_works(session, kind="video")

    if total_photo == 0 and total_video == 0:
        await message.answer(
            "📸 <b>Примеры работ</b>\n\n"
            "<i>Пока примеров нет. Администратор скоро добавит.</i>",
            parse_mode="HTML",
        )
        return

    text = (
        "📸 <b>Примеры работ</b>\n\n"
        "Здесь вы можете посмотреть примеры генерации ИИ:\n"
        f"• 🖼 Фото: <b>{total_photo}</b>\n"
        f"• 🎬 Видео: <b>{total_video}</b>\n\n"
        "Выберите, что хотите посмотреть:"
    )

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=examples_menu_inline(
            has_photo=total_photo > 0,
            has_video=total_video > 0,
        ),
    )


# ═══════════════════════════════════════════════════════════════
# ПРОСМОТР ФОТО
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_PHOTO)
async def cb_examples_photo(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Отправляет альбомы с фото-примерами."""
    await state.clear()

    examples = await q.get_example_works(session, kind="photo", limit=100)

    if not examples:
        await safe_answer(cb, "Фото-примеров пока нет", show_alert=True)
        return

    await safe_answer(cb, "📸 Загружаю фото...")

    try:
        await example_service.send_examples(
            bot=cb.bot,
            chat_id=cb.message.chat.id,
            examples=examples,
        )
    except Exception as e:
        logger.error("Не удалось отправить фото-примеры: {}", e)
        await cb.message.answer("❌ Не удалось загрузить фото. Попробуйте позже.")
        return

    # ─── Кнопка «⬅️ Назад» ───
    await cb.message.answer(
        "⬅️ Вернуться в меню?",
        reply_markup=examples_back_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ПРОСМОТР ВИДЕО
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_VIDEO)
async def cb_examples_video(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Отправляет видео-примеры поштучно."""
    await state.clear()

    examples = await q.get_example_works(session, kind="video", limit=20)

    if not examples:
        await safe_answer(cb, "Видео-примеров пока нет", show_alert=True)
        return

    await safe_answer(cb, "🎬 Загружаю видео...")

    try:
        await example_service.send_examples(
            bot=cb.bot,
            chat_id=cb.message.chat.id,
            examples=examples,
        )
    except Exception as e:
        logger.error("Не удалось отправить видео-примеры: {}", e)
        await cb.message.answer("❌ Не удалось загрузить видео. Попробуйте позже.")
        return

    # ─── Кнопка «⬅️ Назад» ───
    await cb.message.answer(
        "⬅️ Вернуться в меню?",
        reply_markup=examples_back_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# НАЗАД В МЕНЮ ПРИМЕРОВ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_BACK)
async def cb_examples_back(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Возврат в меню примеров."""
    await state.clear()

    total_photo = await q.count_example_works(session, kind="photo")
    total_video = await q.count_example_works(session, kind="video")

    text = (
        "📸 <b>Примеры работ</b>\n\n"
        f"• 🖼 Фото: <b>{total_photo}</b>\n"
        f"• 🎬 Видео: <b>{total_video}</b>\n\n"
        "Выберите, что хотите посмотреть:"
    )

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=examples_menu_inline(
            has_photo=total_photo > 0,
            has_video=total_video > 0,
        ),
    )
    await safe_answer(cb)