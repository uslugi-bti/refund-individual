"""
Обёртка над fal.ai для генерации ФОТО и ВИДЕО.

Отвечает за:
  • Инициализацию клиента (проверка API-ключа).
  • Генерацию фото (Nano Banana / nano-banana/edit).
  • Генерацию видео (MiniMax Hailuo 02 / image-to-video).
  • Обработку ошибок (retries, таймауты).

Если FAL_API_KEY пустой или AI_GENERATION_ENABLED=False:
  • is_enabled() = False
  • generate_image / generate_video возвращают False.

Модели по умолчанию:
  • Фото:  fal-ai/nano-banana/edit
  • Видео: fal-ai/minimax/hailuo-02/standard/image-to-video
"""

from __future__ import annotations

import asyncio
import base64
import os
from pathlib import Path
from typing import Optional

import fal_client

from config import settings
from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ГЛОБАЛЬНЫЙ ФЛАГ
# ═══════════════════════════════════════════════════════════════

_client_initialized: bool = False


# ═══════════════════════════════════════════════════════════════
# ЖИЗНЕННЫЙ ЦИКЛ
# ═══════════════════════════════════════════════════════════════

async def start_client() -> None:
    """Инициализирует fal.ai клиент (проверяет ключ)."""
    global _client_initialized
    if _client_initialized:
        return

    if not settings.AI_GENERATION_ENABLED:
        logger.warning("ИИ-генерация отключена (AI_GENERATION_ENABLED=False).")
        return

    token = (settings.FAL_API_KEY or "").strip()
    if not token:
        logger.warning("FAL_API_KEY не задан. ИИ-генерация отключена.")
        return

    try:
        os.environ["FAL_KEY"] = token
        _client_initialized = True
        logger.info(
            "fal.ai клиент инициализирован (image={}, video={})",
            settings.FAL_IMAGE_MODEL,
            settings.FAL_VIDEO_MODEL,
        )
    except Exception as e:
        _client_initialized = False
        logger.error("Не удалось инициализировать fal.ai: {}", e)


async def stop_client() -> None:
    """Сброс клиента при остановке бота."""
    global _client_initialized
    _client_initialized = False


def is_enabled() -> bool:
    """True, если fal.ai готов к работе."""
    return _client_initialized


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _image_to_data_url(image_path: Path) -> Optional[str]:
    """
    Читает файл изображения и возвращает data-URL (base64).

    :param image_path: путь к изображению.
    :return: строка вида data:image/jpeg;base64,... или None при ошибке.
    """
    try:
        raw = image_path.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        ext = image_path.suffix.lower()
        mime = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }.get(ext, "image/jpeg")
        return f"data:{mime};base64,{b64}"
    except Exception as e:
        logger.error("Не удалось прочитать изображение {}: {}", image_path, e)
        return None


def _extract_url(result: dict, key: str = "image") -> Optional[str]:
    """
    Извлекает URL из ответа fal.ai.

    Поддерживает форматы:
      • { "image": { "url": "..." } }        — одиночное
      • { "images": [{ "url": "..." }] }     — список (Nano Banana)
      • { "video": { "url": "..." } }
      • { "output": { ... } }
    """
    if not isinstance(result, dict):
        return None

    # ─── 1. Список (например, "images": [...]) ───
    list_key = f"{key}s"  # "image" → "images", "video" → "videos"
    items = result.get(list_key)
    if isinstance(items, list) and items:
        first = items[0]
        if isinstance(first, dict) and first.get("url"):
            return first["url"]
        if isinstance(first, str) and first.startswith("http"):
            return first

    # ─── 2. Прямой объект { "image": { "url": ... } } ───
    obj = result.get(key)
    if isinstance(obj, dict) and obj.get("url"):
        return obj["url"]
    if isinstance(obj, str) and obj.startswith("http"):
        return obj

    # ─── 3. Внутри output ───
    output = result.get("output")
    if isinstance(output, dict):
        # Проверяем список внутри output
        items = output.get(list_key)
        if isinstance(items, list) and items:
            first = items[0]
            if isinstance(first, dict) and first.get("url"):
                return first["url"]
            if isinstance(first, str) and first.startswith("http"):
                return first
        # Проверяем объект внутри output
        obj = output.get(key)
        if isinstance(obj, dict) and obj.get("url"):
            return obj["url"]
        if isinstance(obj, str) and obj.startswith("http"):
            return obj

    # ─── 4. Прямые ключи ───
    for k in ("url", f"{key}_url"):
        val = result.get(k)
        if isinstance(val, str) and val.startswith("http"):
            return val

    return None


async def _download_file(url: str, output_path: Path) -> bool:
    """
    Скачивает файл по URL и сохраняет на диск.

    :return: True, если успешно.
    """
    import aiohttp

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiohttp.ClientSession() as http:
            async with http.get(url) as resp:
                if resp.status != 200:
                    logger.warning("fal.ai: ошибка скачивания (HTTP {})", resp.status)
                    return False
                data = await resp.read()

        with open(output_path, "wb") as f:
            f.write(data)
        return True
    except Exception as e:
        logger.error("fal.ai: ошибка скачивания файла: {}", e)
        return False


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ФОТО (Nano Banana)
# ═══════════════════════════════════════════════════════════════

async def generate_image(
    input_image_path: Path,
    prompt: str,
    output_path: Path,
) -> bool:
    """
    Генерирует изображение через fal.ai (Nano Banana).
    """
    if not is_enabled():
        logger.warning("generate_image: fal.ai клиент не инициализирован")
        return False

    if not os.environ.get("FAL_KEY"):
        os.environ["FAL_KEY"] = (settings.FAL_API_KEY or "").strip()

    if len(prompt) > 2000:
        logger.warning(
            "Промпт слишком длинный ({} символов, максимум 2000). Обрезаем.",
            len(prompt),
        )
        prompt = prompt[:1997] + "..."

    image_data_url = _image_to_data_url(input_image_path)
    if not image_data_url:
        return False

    for attempt in range(1, settings.FAL_MAX_RETRIES + 1):
        try:
            logger.info("fal.ai: генерация ФОТО (попытка {}/{})", attempt, settings.FAL_MAX_RETRIES)

            result = await asyncio.wait_for(
                fal_client.subscribe_async(
                    settings.FAL_IMAGE_MODEL,
                    arguments={
                        "image_urls": [image_data_url],
                        "prompt": prompt,
                    },
                    with_logs=False,
                ),
                timeout=settings.FAL_TIMEOUT_SEC,
            )

            if not result:
                logger.warning("fal.ai: пустой результат (попытка {})", attempt)
                continue

            image_url = _extract_url(result, key="image")
            if not image_url:
                logger.warning("fal.ai: в ответе нет URL изображения. Ответ: {}", result)
                continue

            logger.info("fal.ai: URL изображения получен, скачиваем...")
            if not await _download_file(image_url, output_path):
                continue

            logger.info("Изображение сгенерировано через fal.ai: {}", output_path.name)
            return True

        except asyncio.TimeoutError:
            logger.warning("fal.ai: таймаут фото (попытка {}/{})", attempt, settings.FAL_MAX_RETRIES)
            if attempt == settings.FAL_MAX_RETRIES:
                return False

        except Exception as e:
            err_msg = str(e).lower()
            if "content policy" in err_msg or "blocked" in err_msg or "safety" in err_msg:
                logger.warning("fal.ai: контент-политика (фото): {}", e)
                return False

            logger.warning("Ошибка fal.ai фото (попытка {}/{}): {}", attempt, settings.FAL_MAX_RETRIES, e)
            if attempt == settings.FAL_MAX_RETRIES:
                return False
            await asyncio.sleep(5)

    return False

# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ВИДЕО (MiniMax Hailuo 02)
# ═══════════════════════════════════════════════════════════════

async def generate_video(
    input_image_path: Path,
    prompt: str,
    output_path: Path,
) -> bool:
    """
    Генерирует видео через fal.ai (MiniMax Hailuo 02).

    :param input_image_path: путь к исходному изображению.
    :param prompt:           английский промпт.
    :param output_path:      куда сохранить результат (MP4).
    :return: True, если успешно.
    """
    if not is_enabled():
        logger.warning("generate_video: fal.ai клиент не инициализирован")
        return False

    if not os.environ.get("FAL_KEY"):
        os.environ["FAL_KEY"] = (settings.FAL_API_KEY or "").strip()

    # ─── Проверка длины промпта ───
    if len(prompt) > 2000:
        logger.warning(
            "Промпт слишком длинный ({} символов, максимум 2000). Обрезаем.",
            len(prompt),
        )
        prompt = prompt[:1997] + "..."

    # ─── Кодируем изображение ───
    image_data_url = _image_to_data_url(input_image_path)
    if not image_data_url:
        return False

    # ─── Ретраи ───
    for attempt in range(1, settings.FAL_MAX_RETRIES + 1):
        try:
            logger.info("fal.ai: генерация ВИДЕО (попытка {}/{})", attempt, settings.FAL_MAX_RETRIES)

            result = await asyncio.wait_for(
                fal_client.subscribe_async(
                    settings.FAL_VIDEO_MODEL,
                    arguments={
                        "image_url": image_data_url,
                        "prompt": prompt,
                        "duration": 6,        # модель поддерживает только "6" или "10"
                        "resolution": "1080p",   # регистр важен: "768P"
                    },
                    with_logs=False,
                ),
                timeout=settings.FAL_TIMEOUT_SEC,
            )

            if not result:
                logger.warning("fal.ai: пустой результат (попытка {})", attempt)
                continue

            video_url = _extract_url(result, key="video")
            if not video_url:
                logger.warning("fal.ai: в ответе нет URL видео. Ответ: {}", result)
                continue

            logger.info("fal.ai: URL видео получен, скачиваем...")
            if not await _download_file(video_url, output_path):
                continue

            logger.info("Видео сгенерировано через fal.ai: {}", output_path.name)
            return True

        except asyncio.TimeoutError:
            logger.warning("fal.ai: таймаут видео (попытка {}/{})", attempt, settings.FAL_MAX_RETRIES)
            if attempt == settings.FAL_MAX_RETRIES:
                return False

        except Exception as e:
            err_msg = str(e).lower()
            if "content policy" in err_msg or "blocked" in err_msg or "safety" in err_msg:
                logger.warning("fal.ai: контент-политика (видео): {}", e)
                return False

            logger.warning("Ошибка fal.ai видео (попытка {}/{}): {}", attempt, settings.FAL_MAX_RETRIES, e)
            if attempt == settings.FAL_MAX_RETRIES:
                return False
            await asyncio.sleep(5)

    return False