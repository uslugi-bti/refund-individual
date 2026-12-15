"""
Сервис-слой для работы с примерами работ (портфолио).

Функции:
  • save_example_file      — скачать файл от Telegram и сохранить на диск.
  • delete_example_file    — удалить файл с диска.
  • delete_all_files       — удалить все файлы из папки examples.
  • send_examples          — отправить примеры юзеру (альбомами/поштучно).
  • build_examples_folder  — создать папку, если её нет.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Optional, Sequence

from aiogram import Bot
from aiogram.types import FSInputFile, InputMediaPhoto, InputMediaVideo

from config import settings
from database.models import ExampleWork
from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

EXAMPLES_DIR = Path(settings.DATA_DIR) / "examples"


def build_examples_folder() -> Path:
    """Создаёт папку для примеров, если её нет. Возвращает путь."""
    EXAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    return EXAMPLES_DIR


# ═══════════════════════════════════════════════════════════════
# СОХРАНЕНИЕ ФАЙЛА
# ═══════════════════════════════════════════════════════════════

async def save_example_file(
    bot: Bot,
    file_id: str,
    kind: str,
    original_ext: str = "",
) -> Optional[Path]:
    """
    Скачивает файл от Telegram и сохраняет в data/examples/.

    :param bot:         Bot instance
    :param file_id:     Telegram file_id
    :param kind:        'photo' | 'video'
    :param original_ext: расширение (например, '.jpg', '.mp4'). Если пусто — по kind.
    :return: путь к сохранённому файлу или None при ошибке.
    """
    build_examples_folder()

    # ─── Определяем расширение ───
    if not original_ext:
        original_ext = ".jpg" if kind == "photo" else ".mp4"

    # ─── Имя файла ───
    filename = f"{kind}_{uuid.uuid4().hex}{original_ext}"
    file_path = EXAMPLES_DIR / filename

    try:
        tg_file = await bot.get_file(file_id)
        await bot.download_file(tg_file.file_path, destination=file_path)
        logger.info("Сохранён пример работы: {}", file_path.name)
        return file_path
    except Exception as e:
        logger.error("Не удалось скачать файл примера {}: {}", file_id, e)
        return None


# ═══════════════════════════════════════════════════════════════
# УДАЛЕНИЕ ФАЙЛОВ
# ═══════════════════════════════════════════════════════════════

def delete_example_file(file_path: str) -> bool:
    """
    Удаляет файл с диска.

    :param file_path: путь к файлу (может быть относительным).
    :return: True, если удалено (или не было), False при ошибке.
    """
    try:
        path = Path(file_path)
        if path.is_file():
            path.unlink()
            logger.debug("Удалён файл примера: {}", path.name)
        return True
    except Exception as e:
        logger.warning("Не удалось удалить файл {}: {}", file_path, e)
        return False


def delete_all_files() -> int:
    """
    Полностью очищает папку data/examples/.

    :return: количество удалённых файлов.
    """
    if not EXAMPLES_DIR.exists():
        return 0

    count = 0
    try:
        for f in EXAMPLES_DIR.rglob("*"):
            if f.is_file():
                try:
                    f.unlink()
                    count += 1
                except Exception as e:
                    logger.warning("Не удалось удалить {}: {}", f, e)
        logger.info("Удалено файлов примеров: {}", count)
    except Exception as e:
        logger.warning("Не удалось очистить папку примеров: {}", e)

    return count


# ═══════════════════════════════════════════════════════════════
# ОТПРАВКА ПРИМЕРОВ
# ═══════════════════════════════════════════════════════════════

async def send_examples(
    bot: Bot,
    chat_id: int,
    examples: Sequence[ExampleWork],
    *,
    album_size: int = 10,
) -> None:
    """
    Отправляет примеры юзеру.

    Логика:
      • Фото — альбомами (до 10 в одном).
      • Видео — поштучно (альбомы видео Telegram поддерживает,
        но с разными размерами могут быть проблемы).
      • Если файл не найден — пропускаем с warning.

    :param bot:        Bot instance
    :param chat_id:    куда отправлять
    :param examples:   список ExampleWork
    :param album_size: размер альбома (только для фото)
    """
    if not examples:
        return

    photos = [e for e in examples if e.kind == "photo"]
    videos = [e for e in examples if e.kind == "video"]

    # ─── ФОТО: альбомами ───
    if photos:
        for i in range(0, len(photos), album_size):
            chunk = photos[i:i + album_size]
            media = []
            for e in chunk:
                path = Path(e.file_path)
                if not path.is_file():
                    logger.warning("Файл примера не найден: {}", e.file_path)
                    continue
                media.append(
                    InputMediaPhoto(
                        media=FSInputFile(str(path)),
                        caption=e.caption,
                        parse_mode="HTML" if e.caption else None,
                    )
                )

            if not media:
                continue

            try:
                if len(media) == 1:
                    # send_media_group не принимает 1 элемент
                    await bot.send_photo(
                        chat_id=chat_id,
                        photo=media[0].media,
                        caption=media[0].caption,
                        parse_mode="HTML" if media[0].caption else None,
                    )
                else:
                    await bot.send_media_group(chat_id=chat_id, media=media)
            except Exception as e:
                logger.warning("Не удалось отправить альбом фото: {}", e)

    # ─── ВИДЕО: поштучно ───
    for e in videos:
        path = Path(e.file_path)
        if not path.is_file():
            logger.warning("Файл примера не найден: {}", e.file_path)
            continue

        try:
            await bot.send_video(
                chat_id=chat_id,
                video=FSInputFile(str(path)),
                caption=e.caption,
                parse_mode="HTML" if e.caption else None,
            )
        except Exception as e:
            logger.warning("Не удалось отправить видео {}: {}", e.file_path, e)