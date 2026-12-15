"""
Блок «Удалить метаданные» — точка входа.

Показывает меню из трёх типов:
  • 📷 Фото
  • 🎬 Видео
  • 📄 Документы

При выборе типа роутит в handlers/metadata/cleaner.py, где
запускается FSM для обработки одного файла.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from database.models import User
from keyboards.user_kb import (
    BTN_CLEAN_META,
    CALLBACK_META_TYPE_PREFIX,
    CALLBACK_META_CANCEL,
    metadata_types_inline,
    main_menu,
)
from states.states import MetadataCleanerStates
from utils.logger import logger
from utils.media_types import (
    ALL_CATEGORIES,
    category_extensions_str,
)
from utils.telegram_helpers import safe_answer


router = Router(name="metadata_entry")


# ═══════════════════════════════════════════════════════════════
# ТЕКСТ МЕНЮ
# ═══════════════════════════════════════════════════════════════

def _menu_text() -> str:
    """Текст меню выбора типа."""
    lines = [
        "🧹 <b>Удаление метаданных</b>",
        "",
        "Выберите тип файлов:",
        "",
        "• 📷 <b>Фото</b> — " + category_extensions_str("photo"),
        "• 🎬 <b>Видео</b> — " + category_extensions_str("video"),
        "• 📄 <b>Документы</b> — " + category_extensions_str("document"),
        "",
        "<i>Метаданные — это скрытая информация внутри файла: "
        "EXIF, GPS-координаты, дата съёмки, устройство, автор "
        "и т.п. Мы удалим их, оставив само содержимое нетронутым.</i>",
    ]
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════
# ВХОД: «🧹 Удалить метаданные»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_CLEAN_META)
async def cmd_clean_meta(
    message: Message,
    db_user: User,
    state: FSMContext,
):
    """Показывает меню выбора типа файлов."""
    await state.clear()
    await state.set_state(MetadataCleanerStates.choosing_type)

    await message.answer(
        _menu_text(),
        parse_mode="HTML",
        reply_markup=metadata_types_inline(),
    )
    logger.info("User {} открыл меню удаления метаданных", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ВЫБОР ТИПА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    MetadataCleanerStates.choosing_type,
    F.data.startswith(CALLBACK_META_TYPE_PREFIX),
)
async def choose_type(
    cb: CallbackQuery,
    db_user: User,
    state: FSMContext,
):
    """
    Юзер выбрал тип (photo / video / document).
    Роутим в cleaner.py — там начнётся приём файла.
    """
    category = cb.data[len(CALLBACK_META_TYPE_PREFIX):]

    if category not in ALL_CATEGORIES:
        await safe_answer(cb, "Неизвестный тип", show_alert=True)
        return

    logger.info(
        "User {} выбрал тип метаданных: {}",
        db_user.id, category,
    )

    # ─── Передаём управление в cleaner.py ───
    from handlers.metadata.cleaner import begin_upload
    await begin_upload(cb, state, db_user, category=category)


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_META_CANCEL)
async def cancel_clean_meta(
    cb: CallbackQuery,
    state: FSMContext,
):
    """
    Отменяет удаление метаданных (из меню выбора типа).
    Удаляет inline-сообщение и возвращает главную клавиатуру.
    """
    await state.clear()

    # ─── Удаляем inline-сообщение с меню типов ───
    try:
        await cb.message.delete()
    except Exception:
        pass

    # ─── Возвращаем главную reply-клавиатуру ───
    await cb.message.answer(
        "❌ Удаление метаданных отменено.",
        reply_markup=main_menu(),
    )
    await safe_answer(cb)