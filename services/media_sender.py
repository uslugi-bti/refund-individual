"""
Отправка файлов юзеру: альбомами (фото/видео) и документами.

Стратегия:
  ─ ФОТО:      send_media_group, до 10 в альбоме.
               Файлы ≤ 10 МБ — как InputMediaPhoto (Telegram сожмёт).
               Файлы > 10 МБ — как InputMediaDocument (без сжатия).
  ─ ВИДЕО:     send_media_group, до 10 в альбоме.
               Файлы ≤ 50 МБ — как InputMediaVideo.
               Файлы > 50 МБ — как InputMediaDocument.
  ─ ДОКУМЕНТЫ: send_document по одному (альбомы документов не поддерживаются).

Если альбом по какой-то причине не отправился — fallback на send_document поштучно.

Точка входа:
    send_files(bot, chat_id, files, category) -> None
"""

from __future__ import annotations

from pathlib import Path

from aiogram import Bot
from aiogram.types import (
    InputMediaPhoto,
    InputMediaVideo,
    InputMediaDocument,
    FSInputFile,
    Message,
)

from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ЛИМИТЫ TELEGRAM
# ═══════════════════════════════════════════════════════════════

ALBUM_MAX_ITEMS = 10
"""Максимум элементов в одном медиагрупповом сообщении."""

PHOTO_INLINE_MAX_MB = 10
"""Фото до 10 МБ включительно можно отправить как сжатое фото."""

VIDEO_INLINE_MAX_MB = 50
"""Видео до 50 МБ включительно можно отправить как видео."""


# ═══════════════════════════════════════════════════════════════
# ТОЧКА ВХОДА
# ═══════════════════════════════════════════════════════════════

async def send_files(
    bot: Bot,
    chat_id: int,
    files: list[Path],
    category: str,
    *,
    caption: str | None = None,
) -> None:
    """
    Отправляет файлы в чат.

    :param bot: aiogram Bot
    :param chat_id: куда отправлять
    :param files: список путей к файлам
    :param category: 'photo' / 'video' / 'document'
    :param caption: подпись (только для последнего сообщения или единственного файла)
    """
    if not files:
        logger.warning("send_files: пустой список файлов")
        return

    if category == "document":
        await _send_documents_one_by_one(bot, chat_id, files, caption=caption)
        return

    # ─── ФОТО и ВИДЕО — альбомами ───
    # Разбиваем на группы по ALBUM_MAX_ITEMS
    for i in range(0, len(files), ALBUM_MAX_ITEMS):
        chunk = files[i:i + ALBUM_MAX_ITEMS]
        is_last_chunk = (i + ALBUM_MAX_ITEMS >= len(files))
        chunk_caption = caption if (is_last_chunk and len(files) == len(chunk)) else None

        try:
            await _send_album(bot, chat_id, chunk, category, caption=chunk_caption)
        except Exception as e:
            logger.warning(
                "Альбом не отправился ({}), fallback на документы: {}",
                category, e,
            )
            await _send_documents_one_by_one(bot, chat_id, chunk, caption=chunk_caption)


# ═══════════════════════════════════════════════════════════════
# АЛЬБОМЫ (ФОТО / ВИДЕО)
# ═══════════════════════════════════════════════════════════════

async def _send_album(
    bot: Bot,
    chat_id: int,
    files: list[Path],
    category: str,
    *,
    caption: str | None = None,
) -> None:
    """
    Отправляет группу файлов одним альбомом.

    Для фото и видео выбор media-type зависит от размера:
      • Фото ≤ 10 МБ → InputMediaPhoto
      • Фото > 10 МБ → InputMediaDocument
      • Видео ≤ 50 МБ → InputMediaVideo
      • Видео > 50 МБ → InputMediaDocument

    ВАЖНО: если в одном альбоме смешиваются типы (photo + document) —
    Telegram требует, чтобы все элементы были одного типа. Поэтому если
    хотя бы один файл превышает inline-лимит, ВСЕ файлы идут как документы.
    """
    media_list = []

    if category == "photo":
        any_oversized = any(_size_mb(p) > PHOTO_INLINE_MAX_MB for p in files)
        use_document = any_oversized
        for idx, path in enumerate(files):
            item_caption = caption if idx == len(files) - 1 else None
            if use_document:
                media_list.append(InputMediaDocument(
                    media=FSInputFile(str(path), filename=path.name),
                    caption=item_caption,
                ))
            else:
                media_list.append(InputMediaPhoto(
                    media=FSInputFile(str(path), filename=path.name),
                    caption=item_caption,
                ))

    elif category == "video":
        any_oversized = any(_size_mb(p) > VIDEO_INLINE_MAX_MB for p in files)
        use_document = any_oversized
        for idx, path in enumerate(files):
            item_caption = caption if idx == len(files) - 1 else None
            if use_document:
                media_list.append(InputMediaDocument(
                    media=FSInputFile(str(path), filename=path.name),
                    caption=item_caption,
                ))
            else:
                media_list.append(InputMediaVideo(
                    media=FSInputFile(str(path), filename=path.name),
                    caption=item_caption,
                ))
    else:
        raise ValueError(f"Альбом не поддерживает категорию: {category}")

    # ─── Отправляем ───
    if len(media_list) == 1:
        # send_media_group с 1 элементом Telegram не принимает — отправляем как обычное сообщение
        single = media_list[0]
        if isinstance(single, InputMediaPhoto):
            await bot.send_photo(chat_id=chat_id, photo=single.media, caption=single.caption)
        elif isinstance(single, InputMediaVideo):
            await bot.send_video(chat_id=chat_id, video=single.media, caption=single.caption)
        else:
            await bot.send_document(chat_id=chat_id, document=single.media, caption=single.caption)
        return

    await bot.send_media_group(chat_id=chat_id, media=media_list)
    logger.debug("Альбом отправлен: {} элементов ({})", len(media_list), category)


# ═══════════════════════════════════════════════════════════════
# ДОКУМЕНТЫ (по одному)
# ═══════════════════════════════════════════════════════════════

async def _send_documents_one_by_one(
    bot: Bot,
    chat_id: int,
    files: list[Path],
    *,
    caption: str | None = None,
) -> None:
    """
    Отправляет файлы поштучно как документы.
    Используется для документов и как fallback для фото/видео.
    """
    for idx, path in enumerate(files):
        item_caption = caption if idx == len(files) - 1 else None
        try:
            await bot.send_document(
                chat_id=chat_id,
                document=FSInputFile(str(path), filename=path.name),
                caption=item_caption,
            )
        except Exception as e:
            logger.error("Не удалось отправить {}: {}", path.name, e)
            # Не падаем — продолжаем отправлять остальные


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _size_mb(path: Path) -> float:
    """Размер файла в мегабайтах."""
    try:
        return path.stat().st_size / (1024 * 1024)
    except OSError:
        return 0.0