"""
FSM-хэндлер удаления метаданных. Простая схема: ОДИН файл — ОДИН цикл.

Флоу:
  1.  Юзер выбрал тип (photo / video / document) — в entry.py.
  2.  begin_upload() — бот просит прислать ОДИН файл.
  3.  Юзер присылает файл → бот:
      • валидирует (тип, размер),
      • скачивает,
      • сразу обрабатывает,
      • отправляет результат,
      • показывает inline-кнопки «📤 Отправить ещё» / «🏠 В меню».
  4.  «📤 Отправить ещё» → снова ждём ОДИН файл.
      «🏠 В меню» → возврат в главное меню.

АЛЬБОМЫ: если юзер присылает несколько файлов одним сообщением —
обрабатывается ТОЛЬКО ПЕРВЫЙ файл. Остальные игнорируются. Юзер
об этом предупреждён в тексте инструкции.

Обработка ошибок:
  • Неверный тип — сообщаем, ждём правильный.
  • Слишком большой — сообщаем лимит.
  • Ошибка обработки — показываем ошибку и предлагаем попробовать ещё.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from config import settings
from database.models import User
from states.states import MetadataCleanerStates
from keyboards.user_kb import (
    CALLBACK_META_SEND_MORE,
    CALLBACK_META_BACK_MENU,
    metadata_result_inline,
    main_menu,
)
from services.metadata_cleaner import clean_metadata
from services.media_sender import send_files
from utils.logger import logger
from utils.media_types import (
    CATEGORY_PHOTO,
    CATEGORY_VIDEO,
    CATEGORY_DOCUMENT,
    category_display_name,
    category_extensions_str,
    detect_category,
    category_matches,
)
from utils.telegram_helpers import safe_answer


router = Router(name="metadata_cleaner")


# ═══════════════════════════════════════════════════════════════
# ЗАЩИТА ОТ АЛЬБОМОВ
# ═══════════════════════════════════════════════════════════════

_processed_albums: set[str] = set()
"""
media_group_id уже обработанных альбомов.
Защита от повторной обработки каждого файла из альбома.
"""

_MAX_ALBUMS_MEMORY = 10_000
"""При превышении этого количества — сбрасываем кэш (защита от утечки памяти)."""


def _is_first_file_of_album(media_group_id: str | None) -> bool:
    """
    Возвращает True, если файл можно обработать (не из уже обработанного альбома).

    Если media_group_id=None (одиночный файл) — всегда True.
    Если альбом — True только для первого файла группы.
    """
    if media_group_id is None:
        return True

    if media_group_id in _processed_albums:
        return False

    _processed_albums.add(media_group_id)

    # Защита от утечки памяти
    if len(_processed_albums) > _MAX_ALBUMS_MEMORY:
        logger.debug(
            "Сброс _processed_albums (было {} элементов)",
            len(_processed_albums),
        )
        _processed_albums.clear()

    return True


# ═══════════════════════════════════════════════════════════════
# ВСПОМОГАТЕЛЬНОЕ
# ═══════════════════════════════════════════════════════════════

def _user_tmp_dir(user_id: int) -> Path:
    """Папка для временных файлов конкретного юзера."""
    d = Path(settings.TMP_DIR) / str(user_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _max_size_mb(category: str) -> int:
    """Лимит размера (в МБ) для категории."""
    return {
        CATEGORY_PHOTO: settings.MAX_FILE_SIZE_PHOTO_MB,
        CATEGORY_VIDEO: settings.MAX_FILE_SIZE_VIDEO_MB,
        CATEGORY_DOCUMENT: settings.MAX_FILE_SIZE_DOC_MB,
    }.get(category, 20)

async def _delete_silent(message: Message) -> None:
    """Удаляет сообщение, не роняя бота при ошибке."""
    try:
        await message.delete()
    except Exception as e:
        logger.debug("Не удалось удалить сообщение: {}", e)

def _unlink_silent(path: str | Path) -> None:
    """Удаляет файл, не роняя бота при ошибке."""
    try:
        Path(path).unlink(missing_ok=True)
    except Exception as e:
        logger.warning("Не удалось удалить {}: {}", path, e)


# ═══════════════════════════════════════════════════════════════
# СТАРТ ПРИЁМА
# ═══════════════════════════════════════════════════════════════

async def begin_upload(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    *,
    category: str,
) -> None:
    """
    Публичная функция старта FSM. Вызывается из entry.py
    после выбора типа.
    """
    await state.clear()
    await state.set_state(MetadataCleanerStates.waiting_file)
    await state.update_data(category=category)

    category_label = category_display_name(category)
    exts = category_extensions_str(category)
    limit_mb = _max_size_mb(category)

    text = (
        f"🧹 <b>Удаление метаданных: {category_label}</b>\n\n"
        f"📤 Отправьте <b>ОДИН файл</b>.\n\n"
        f"Поддерживаются: {exts}\n"
        f"Лимит размера: <b>{limit_mb} МБ</b>.\n\n"
        "⚠️ Отправляйте <b>по одному</b> файлу. "
        "Если отправите альбом — обработается только первый файл.\n\n"
        "Отправляйте файл как <b>документ</b> "
        "(скрепка → Файл)."
    )

    await cb.message.edit_text(text, parse_mode="HTML")
    await safe_answer(cb)
    logger.info(
        "User {} начал удаление метаданных ({})",
        db_user.id, category,
    )

@router.message(MetadataCleanerStates.waiting_file, F.document)
async def handle_one_file(
    message: Message,
    state: FSMContext,
    db_user: User,
):
    """
    Принимает ОДИН документ, сразу обрабатывает.

    Если пришёл альбом — обрабатывается ТОЛЬКО ПЕРВЫЙ файл.
    Остальные файлы игнорируются молча (без ответа).

    Показывает «⏳ Идёт обработка…», удаляет его после завершения.
    """
    # ─── Защита от альбомов ───
    if not _is_first_file_of_album(message.media_group_id):
        logger.debug(
            "Пропущен файл из уже обработанного альбома: {}",
            message.media_group_id,
        )
        return

    doc = message.document
    user_id = db_user.id

    # ─── Извлекаем данные ───
    file_name = doc.file_name or f"file_{doc.file_id}"
    mime_type = doc.mime_type or ""
    file_size = doc.file_size or 0

    data = await state.get_data()
    expected_category = data.get("category")

    # ─── Категория ───
    actual_category = detect_category(filename=file_name, mime_type=mime_type)
    if actual_category is None:
        await message.answer(
            "⚠️ Формат файла не поддерживается.\n\n"
            f"Поддерживаются: {category_extensions_str(expected_category)}",
        )
        return

    if not category_matches(expected_category, filename=file_name, mime_type=mime_type):
        expected_label = category_display_name(expected_category)
        actual_label = category_display_name(actual_category)
        await message.answer(
            f"⚠️ Вы выбрали «{expected_label}», а прислали «{actual_label}».\n\n"
            f"Отправьте файл категории <b>{expected_label}</b>.",
            parse_mode="HTML",
        )
        return

    # ─── Размер ───
    max_mb = _max_size_mb(expected_category)
    max_bytes = max_mb * 1024 * 1024
    if file_size > max_bytes:
        size_mb = round(file_size / (1024 * 1024), 1)
        await message.answer(
            f"⚠️ Файл слишком большой: <b>{size_mb} МБ</b>.\n\n"
            f"Максимум: <b>{max_mb} МБ</b>. Попробуйте сжать.",
            parse_mode="HTML",
        )
        return

    # ─── Меняем состояние на «обработка» ───
    await state.set_state(MetadataCleanerStates.processing)

    # ─── Сразу показываем «Идёт обработка…» ───
    processing_msg = await message.answer(
        f"⏳ <b>Идёт обработка…</b>\n\n"
        f"Файл: <code>{file_name}</code>",
        parse_mode="HTML",
    )

    # ─── Скачиваем ───
    tmp_dir = _user_tmp_dir(user_id)
    ext = Path(file_name).suffix.lower() or ".bin"
    tmp_path = tmp_dir / f"{uuid.uuid4().hex}{ext}"

    try:
        tg_file = await message.bot.get_file(doc.file_id)
        await message.bot.download_file(tg_file.file_path, destination=tmp_path)
    except Exception as e:
        logger.error("Не удалось скачать {}: {}", file_name, e)
        await _delete_silent(processing_msg)
        await message.answer("❌ Не удалось скачать файл. Попробуйте ещё раз.")
        _unlink_silent(tmp_path)
        await state.set_state(MetadataCleanerStates.waiting_file)
        return

    # ─── Обрабатываем ───
    cleaned_path = tmp_path.parent / f"{tmp_path.stem}_clean{tmp_path.suffix}"

    try:
        result_path = await clean_metadata(tmp_path, cleaned_path)
    except Exception as e:
        logger.exception("Ошибка очистки {}: {}", file_name, e)
        await _delete_silent(processing_msg)
        await message.answer(
            "❌ Не удалось обработать файл.\n\n"
            "Попробуйте другой файл или отправьте ещё раз.",
        )
        _unlink_silent(tmp_path)
        _unlink_silent(cleaned_path)
        await state.set_state(MetadataCleanerStates.waiting_file)
        return

    # ─── Отправляем результат ───
    try:
        await send_files(
            bot=message.bot,
            chat_id=message.chat.id,
            files=[result_path],
            category=expected_category,
        )
    except Exception as e:
        logger.exception("Ошибка отправки {}: {}", file_name, e)
        await _delete_silent(processing_msg)
        await message.answer("⚠️ Не удалось отправить результат. Попробуйте ещё раз.")
        _unlink_silent(tmp_path)
        _unlink_silent(result_path)
        await state.set_state(MetadataCleanerStates.waiting_file)
        return

    # ─── Удаляем «Идёт обработка…» ───
    await _delete_silent(processing_msg)

    # ─── Меню после результата ───
    await message.answer(
        "✅ <b>Готово.</b>\n\n"
        "Что дальше?",
        parse_mode="HTML",
        reply_markup=metadata_result_inline(),
    )

    # ─── Очистка временных файлов ───
    _unlink_silent(tmp_path)
    _unlink_silent(result_path)

    # ─── Снова готовы принимать файл ───
    await state.set_state(MetadataCleanerStates.waiting_file)

    logger.info(
        "User {} обработал файл: {} ({} → {})",
        user_id, file_name, tmp_path.name, result_path.name,
    )

@router.message(MetadataCleanerStates.waiting_file)
async def handle_not_document(
    message: Message,
    state: FSMContext,
):
    """
    Ловит всё, что не document в состоянии waiting_file.
    Просит прислать файл как документ.
    """
    await message.answer(
        "⚠️ Отправьте файл как <b>документ</b> "
        "(скрепка → Файл), а не как фото или видео из галереи.\n\n"
        "Это нужно, чтобы Telegram не сжимал файл и не портил метаданные.",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# «📤 ОТПРАВИТЬ ЕЩЁ» — остаёмся в том же режиме
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_META_SEND_MORE)
async def send_more(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Пользователь нажал «Отправить ещё» — просим следующий файл."""
    data = await state.get_data()
    category = data.get("category")

    if not category:
        await safe_answer(
            cb,
            "Начните заново через «🧹 Удалить метаданные».",
            show_alert=True,
        )
        await state.clear()
        return

    await state.set_state(MetadataCleanerStates.waiting_file)

    category_label = category_display_name(category)
    exts = category_extensions_str(category)
    limit_mb = _max_size_mb(category)

    await cb.message.edit_text(
        f"🧹 <b>Удаление метаданных: {category_label}</b>\n\n"
        f"📤 Отправьте <b>ОДИН файл</b>.\n\n"
        f"Поддерживаются: {exts}\n"
        f"Лимит размера: <b>{limit_mb} МБ</b>.\n\n"
        "⚠️ Отправляйте <b>по одному</b> файлу. "
        "Если отправите альбом — обработается только первый файл.",
        parse_mode="HTML",
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# «🏠 В МЕНЮ» — возврат в главное меню
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_META_BACK_MENU)
async def back_to_menu(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Возврат в главное меню."""
    await state.clear()

    try:
        await cb.message.delete()
    except Exception:
        pass

    await cb.message.answer(
        "🏠 Главное меню:",
        reply_markup=main_menu(),
    )
    await safe_answer(cb)