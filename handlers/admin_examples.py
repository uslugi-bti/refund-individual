"""
Админ-панель: управление примерами работ (портфолио).

Функционал:
  • 📊 Статистика (сколько фото/видео).
  • ➕ Добавить пример (FSM: загрузка файла → подпись).
  • 📋 Список всех (с удалением).
  • 🗑 Удалить все (с подтверждением).
"""

from __future__ import annotations

from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import User
from keyboards.admin_kb import (
    BTN_ADMIN_EXAMPLES,
    CALLBACK_EXAMPLES_ADMIN_MENU,
    CALLBACK_EXAMPLES_ADD,
    CALLBACK_EXAMPLES_LIST,
    CALLBACK_EXAMPLES_DELETE_ALL,
    CALLBACK_EXAMPLES_DELETE_ALL_CONFIRM,
    CALLBACK_EXAMPLES_DELETE_PREFIX,
    examples_admin_menu_inline,
    examples_add_cancel_inline,
    examples_caption_choice_inline,
    examples_delete_all_confirm_inline,
    examples_list_inline,
)
from services import example_service
from states.states import AdminStates
from utils.logger import logger
from utils.telegram_helpers import safe_answer, safe_edit_text, safe_delete


router = Router(name="admin_examples")


# ═══════════════════════════════════════════════════════════════
# ВСПОМОГАТЕЛЬНЫЕ
# ═══════════════════════════════════════════════════════════════

async def _get_stats(session: AsyncSession) -> tuple[int, int]:
    """Возвращает (фото, видео)."""
    total_photo = await q.count_example_works(session, kind="photo")
    total_video = await q.count_example_works(session, kind="video")
    return total_photo, total_video


def _menu_text(total_photo: int, total_video: int) -> str:
    return (
        "📸 <b>Примеры работ</b>\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"• 🖼 Фото: <b>{total_photo}</b>\n"
        f"• 🎬 Видео: <b>{total_video}</b>\n\n"
        "Выберите действие:"
    )


# ═══════════════════════════════════════════════════════════════
# ВХОД: «📸 Примеры работ» (reply-кнопка)
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_EXAMPLES)
async def open_examples_menu(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Открывает меню управления примерами."""
    await state.clear()

    total_photo, total_video = await _get_stats(session)

    await message.answer(
        _menu_text(total_photo, total_video),
        parse_mode="HTML",
        reply_markup=examples_admin_menu_inline(),
    )


@router.callback_query(F.data == CALLBACK_EXAMPLES_ADMIN_MENU)
async def cb_examples_menu(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Возврат в меню управления примерами."""
    await state.clear()

    total_photo, total_video = await _get_stats(session)

    await safe_edit_text(
        cb.message,
        _menu_text(total_photo, total_video),
        reply_markup=examples_admin_menu_inline(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ДОБАВЛЕНИЕ: ШАГ 1 — ЖДЁМ ФАЙЛ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_ADD)
async def cb_add_example(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Начинает добавление: ждём фото или видео."""
    await state.set_state(AdminStates.example_waiting_file)

    text = (
        "➕ <b>Добавление примера</b>\n\n"
        "📤 Отправьте <b>фото</b> или <b>видео</b>.\n\n"
        "<i>Рекомендации:</i>\n"
        "• Фото: JPG/PNG, до 10 МБ\n"
        "• Видео: MP4, до 50 МБ\n"
        "• Длительность видео: 6–10 секунд"
    )

    await safe_edit_text(cb.message, text, reply_markup=examples_add_cancel_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ДОБАВЛЕНИЕ: ШАГ 2 — ПРИЁМ ФАЙЛА
# ═══════════════════════════════════════════════════════════════

# ─── PHOTO (из галереи) ───

@router.message(AdminStates.example_waiting_file, F.photo)
async def receive_photo(
    message: Message,
    state: FSMContext,
):
    """Принимает фото из галереи."""
    photo = message.photo[-1]  # самое большое
    file_id = photo.file_id

    await state.update_data(file_id=file_id, kind="photo", ext=".jpg")
    await state.set_state(AdminStates.example_choosing_caption)

    await message.answer(
        "✅ <b>Фото получено</b>\n\n"
        "Хотите добавить подпись (описание) к этому примеру?\n\n"
        "<i>Например: «Дефект при транспортировке — вмятина на углу»</i>",
        parse_mode="HTML",
        reply_markup=examples_caption_choice_inline(),
    )


# ─── VIDEO (из галереи) ───

@router.message(AdminStates.example_waiting_file, F.video)
async def receive_video(
    message: Message,
    state: FSMContext,
):
    """Принимает видео из галереи."""
    video = message.video

    if video.file_size and video.file_size > 50 * 1024 * 1024:
        await message.answer(
            "⚠️ Видео слишком большое. Максимум: <b>50 МБ</b>.",
            parse_mode="HTML",
        )
        return

    await state.update_data(file_id=video.file_id, kind="video", ext=".mp4")
    await state.set_state(AdminStates.example_choosing_caption)

    await message.answer(
        "✅ <b>Видео получено</b>\n\n"
        "Хотите добавить подпись (описание) к этому примеру?\n\n"
        "<i>Например: «Анимация дефекта — 6 секунд»</i>",
        parse_mode="HTML",
        reply_markup=examples_caption_choice_inline(),
    )


# ─── DOCUMENT (фото или видео, отправленные как файл) ───

@router.message(AdminStates.example_waiting_file, F.document)
async def receive_document(
    message: Message,
    state: FSMContext,
):
    """
    Принимает фото или видео, отправленные как документ.
    Определяет тип по mime_type и расширению.
    """
    doc = message.document
    if not doc:
        return

    mime = (doc.mime_type or "").lower()
    filename = (doc.file_name or "").lower()

    # ─── Определяем тип ───
    if mime.startswith("image/"):
        kind = "photo"
        ext = Path(filename).suffix.lower() or ".jpg"
    elif mime.startswith("video/"):
        kind = "video"
        ext = Path(filename).suffix.lower() or ".mp4"
    else:
        # Пробуем по расширению
        photo_exts = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
        video_exts = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".3gp", ".m4v"}
        suffix = Path(filename).suffix.lower()

        if suffix in photo_exts:
            kind = "photo"
            ext = suffix
        elif suffix in video_exts:
            kind = "video"
            ext = suffix
        else:
            await message.answer(
                "⚠️ Неизвестный формат файла.\n"
                "Отправьте изображение (JPG/PNG/WEBP) или видео (MP4/MOV).",
            )
            return

    # ─── Проверка размера ───
    max_mb = 10 if kind == "photo" else 50
    if doc.file_size and doc.file_size > max_mb * 1024 * 1024:
        await message.answer(
            f"⚠️ Файл слишком большой. Максимум для "
            f"{'фото' if kind == 'photo' else 'видео'}: <b>{max_mb} МБ</b>.",
            parse_mode="HTML",
        )
        return

    await state.update_data(file_id=doc.file_id, kind=kind, ext=ext)
    await state.set_state(AdminStates.example_choosing_caption)

    type_label = "🖼 Фото" if kind == "photo" else "🎬 Видео"
    await message.answer(
        f"✅ <b>{type_label} получено</b>\n\n"
        "Хотите добавить подпись (описание) к этому примеру?",
        parse_mode="HTML",
        reply_markup=examples_caption_choice_inline(),
    )


# ─── ВСЁ ОСТАЛЬНОЕ ───

@router.message(AdminStates.example_waiting_file)
async def receive_invalid(
    message: Message,
):
    """Ловит всё, кроме фото/видео/документа."""
    await message.answer(
        "⚠️ Отправьте <b>фото</b> или <b>видео</b> (можно как файл), "
        "либо нажмите «❌ Отмена».",
        parse_mode="HTML",
        reply_markup=examples_add_cancel_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ДОБАВЛЕНИЕ: ШАГ 3 — ПОДПИСЬ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    AdminStates.example_choosing_caption,
    F.data == "example_caption:yes",
)
async def caption_yes(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Админ хочет добавить подпись."""
    await state.set_state(AdminStates.example_entering_caption)
    await safe_edit_text(
        cb.message,
        "✏️ Введите <b>подпись</b> (описание) для примера.\n\n"
        "<i>Одно сообщение. Максимум 500 символов.</i>",
    )
    await safe_answer(cb)


@router.callback_query(
    AdminStates.example_choosing_caption,
    F.data == "example_caption:no",
)
async def caption_no(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Админ не хочет подпись — сохраняем сразу."""
    await _save_example(cb, state, session, db_user, caption=None)


@router.message(AdminStates.example_entering_caption)
async def apply_caption(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Принимает подпись и сохраняет пример."""
    caption = (message.text or "").strip()

    if not caption:
        await message.answer("⚠️ Пустая подпись. Введите текст или нажмите «❌ Отмена».")
        return

    if len(caption) > 500:
        await message.answer("⚠️ Слишком длинно (макс. 500 символов).")
        return

    # ─── Сохраняем ───
    data = await state.get_data()
    file_id = data.get("file_id")
    kind = data.get("kind")
    ext = data.get("ext", "")

    if not file_id or not kind:
        await state.clear()
        await message.answer("⚠️ Данные потеряны. Начните заново.")
        return

    # ─── Скачиваем файл ───
    file_path = await example_service.save_example_file(
        bot=message.bot,
        file_id=file_id,
        kind=kind,
        original_ext=ext,
    )

    if file_path is None:
        await state.clear()
        await message.answer("❌ Не удалось сохранить файл. Попробуйте ещё раз.")
        return

    # ─── Сохраняем в БД ───
    record = await q.create_example_work(
        session,
        kind=kind,
        file_path=str(file_path),
        caption=caption,
        created_by=db_user.id,
    )
    await session.commit()

    await state.clear()

    logger.info(
        "Админ {} добавил пример #{} (kind={}, caption={!r})",
        db_user.id, record.id, kind, caption,
    )

    await message.answer(
        f"✅ <b>Пример добавлен</b>\n\n"
        f"Тип: <b>{'🖼 Фото' if kind == 'photo' else '🎬 Видео'}</b>\n"
        f"Подпись: {caption}\n"
        f"ID: <code>{record.id}</code>",
        parse_mode="HTML",
    )

    # ─── Возврат в меню ───
    total_photo, total_video = await _get_stats(session)
    await message.answer(
        _menu_text(total_photo, total_video),
        parse_mode="HTML",
        reply_markup=examples_admin_menu_inline(),
    )


async def _save_example(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    caption: str | None,
):
    """Вспомогательная функция: сохраняет пример без подписи."""
    data = await state.get_data()
    file_id = data.get("file_id")
    kind = data.get("kind")
    ext = data.get("ext", "")

    if not file_id or not kind:
        await state.clear()
        await safe_answer(cb, "⚠️ Данные потеряны", show_alert=True)
        return

    file_path = await example_service.save_example_file(
        bot=cb.bot,
        file_id=file_id,
        kind=kind,
        original_ext=ext,
    )

    if file_path is None:
        await state.clear()
        await safe_answer(cb, "❌ Не удалось сохранить файл", show_alert=True)
        return

    record = await q.create_example_work(
        session,
        kind=kind,
        file_path=str(file_path),
        caption=caption,
        created_by=db_user.id,
    )
    await session.commit()
    await state.clear()

    logger.info(
        "Админ {} добавил пример #{} (kind={}, без подписи)",
        db_user.id, record.id, kind,
    )

    total_photo, total_video = await _get_stats(session)
    await safe_edit_text(
        cb.message,
        f"✅ <b>Пример добавлен</b>\n\n"
        f"Тип: <b>{'🖼 Фото' if kind == 'photo' else '🎬 Видео'}</b>\n"
        f"ID: <code>{record.id}</code>\n\n"
        + _menu_text(total_photo, total_video),
        reply_markup=examples_admin_menu_inline(),
    )
    await safe_answer(cb, "✅ Сохранено")


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА ДОБАВЛЕНИЯ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "example_add:cancel")
async def cb_add_cancel(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Отмена добавления."""
    await state.clear()
    total_photo, total_video = await _get_stats(session)
    await safe_edit_text(
        cb.message,
        "❌ Добавление отменено.\n\n" + _menu_text(total_photo, total_video),
        reply_markup=examples_admin_menu_inline(),
    )
    await safe_answer(cb, "Отменено")


# ═══════════════════════════════════════════════════════════════
# СПИСОК ВСЕХ ПРИМЕРОВ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_LIST)
async def cb_examples_list(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Показывает список всех примеров."""
    await state.clear()

    examples = await q.get_example_works(session, limit=100)

    if not examples:
        await safe_edit_text(
            cb.message,
            "📋 <b>Список примеров</b>\n\n<i>Пока пусто.</i>",
            reply_markup=examples_admin_menu_inline(),
        )
        await safe_answer(cb)
        return

    lines = [f"📋 <b>Список примеров</b> (всего: {len(examples)})", ""]
    for e in examples:
        icon = "🖼" if e.kind == "photo" else "🎬"
        caption = (e.caption or "<i>без подписи</i>")[:80]
        lines.append(f"{icon} <b>#{e.id}</b> — {caption}")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3900] + "\n\n<i>…список обрезан</i>"

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=examples_list_inline(examples),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# УДАЛЕНИЕ ОДНОГО ПРИМЕРА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith(CALLBACK_EXAMPLES_DELETE_PREFIX))
async def cb_delete_example(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Удаляет один пример (файл + запись)."""
    try:
        example_id = int(cb.data[len(CALLBACK_EXAMPLES_DELETE_PREFIX):])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    record = await q.delete_example_work(session, example_id)
    if record is None:
        await safe_answer(cb, "Пример не найден", show_alert=True)
        return

    await session.commit()

    # ─── Удаляем файл ───
    example_service.delete_example_file(record.file_path)

    logger.info(
        "Админ {} удалил пример #{} (kind={})",
        db_user.id, example_id, record.kind,
    )

    await safe_answer(cb, "🗑 Удалено")

    # ─── Возврат в список ───
    await cb_examples_list(cb, state, session)


# ═══════════════════════════════════════════════════════════════
# УДАЛЕНИЕ ВСЕХ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_DELETE_ALL)
async def cb_delete_all_prompt(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Спрашивает подтверждение."""
    await safe_edit_text(
        cb.message,
        "⚠️ <b>Удалить ВСЕ примеры?</b>\n\n"
        "Это действие удалит все файлы с диска и записи из БД.\n"
        "Восстановить нельзя.",
        reply_markup=examples_delete_all_confirm_inline(),
    )
    await safe_answer(cb)


@router.callback_query(F.data == CALLBACK_EXAMPLES_DELETE_ALL_CONFIRM)
async def cb_delete_all_confirm(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Удаляет все примеры."""
    await state.clear()

    # ─── Удаляем из БД ───
    count = await q.delete_all_example_works(session)
    await session.commit()

    # ─── Удаляем файлы ───
    file_count = example_service.delete_all_files()

    logger.info(
        "Админ {} удалил ВСЕ примеры: {} записей, {} файлов",
        db_user.id, count, file_count,
    )

    await safe_edit_text(
        cb.message,
        f"🗑 <b>Удалено всё</b>\n\n"
        f"Записей: <b>{count}</b>\n"
        f"Файлов: <b>{file_count}</b>",
        reply_markup=examples_admin_menu_inline(),
    )
    await safe_answer(cb, "✅ Удалено")