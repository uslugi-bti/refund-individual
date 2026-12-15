"""
Бизнес-логика ИИ-генерации (фото и видео) через fal.ai.

Функции:
  • generate_photo  — генерация фото (Nano Banana) + списание кредитов.
  • generate_video  — генерация видео (MiniMax Hailuo) + списание кредитов.
  • get_prompt      — чтение промпта из файла.
  • is_ai_enabled   — проверка доступности ИИ (в целом).
  • is_photo_enabled — доступна ли генерация фото.
  • is_video_enabled — доступна ли генерация видео.

Принципы:
  • Кредиты списываются ТОЛЬКО после успешной генерации.
  • Результаты НЕ хранятся на сервере (удаляются после отправки).
  • Все ошибки логируются в таблицу ai_generations.
  • При контент-политике кредиты не списываются.

Логика списания:
  1. Хэндлер проверяет can_afford ДО генерации (чтобы не тратить деньги).
  2. Генерация.
  3. После успеха — check_and_consume (списание).
  4. Если списание не удалось (race condition — баланс изменился) —
     всё равно отправляем результат, но логируем warning.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from aiogram import Bot
from aiogram.types import FSInputFile
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import queries as q
from database.models import (
    User,
    AIGeneration,
    SERVICE_PHOTO,
    SERVICE_VIDEO,
)
from services import credits_service, fal_client
from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "assets" / "prompts"
PHOTO_PROMPTS_DIR = PROMPTS_DIR / "photo"
VIDEO_PROMPTS_DIR = PROMPTS_DIR / "video"
AI_EXPORT_DIR = Path(settings.EXPORT_DIR) / "ai"


# ═══════════════════════════════════════════════════════════════
# ПРОВЕРКИ ДОСТУПНОСТИ
# ═══════════════════════════════════════════════════════════════

def is_ai_enabled() -> bool:
    """Включена ли ИИ-генерация в принципе."""
    return settings.AI_GENERATION_ENABLED


def is_photo_enabled() -> bool:
    """Доступна ли генерация фото (флаг + fal.ai клиент)."""
    return settings.AI_GENERATION_ENABLED and fal_client.is_enabled()


def is_video_enabled() -> bool:
    """Доступна ли генерация видео (флаг + fal.ai клиент)."""
    return settings.AI_GENERATION_ENABLED and fal_client.is_enabled()


# ═══════════════════════════════════════════════════════════════
# ВСПОМОГАТЕЛЬНЫЕ
# ═══════════════════════════════════════════════════════════════

async def get_prompt(kind: str, damage_type: Optional[str] = None) -> Optional[str]:
    """
    Читает промпт из файла.

    :param kind: 'photo' | 'video'
    :param damage_type: для фото — 'transport' | 'overheat'.
    :return: текст промпта или None, если файл не найден.
    """
    if kind == "photo":
        if damage_type not in ("transport", "overheat"):
            return None
        path = PHOTO_PROMPTS_DIR / f"{damage_type}.txt"
    elif kind == "video":
        path = VIDEO_PROMPTS_DIR / "default.txt"
    else:
        return None

    if not path.is_file():
        logger.error("Файл промпта не найден: {}", path)
        return None

    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception as e:
        logger.error("Не удалось прочитать промпт {}: {}", path, e)
        return None


def _ensure_export_dir() -> None:
    """Создаёт папку для результатов ИИ."""
    AI_EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def _user_tmp_filename(user_id: int, ext: str) -> Path:
    """Путь для временного результата генерации."""
    _ensure_export_dir()
    import uuid
    return AI_EXPORT_DIR / f"{user_id}_{uuid.uuid4().hex}{ext}"


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ФОТО
# ═══════════════════════════════════════════════════════════════

async def generate_photo(
    bot: Bot,
    session: AsyncSession,
    user: User,
    input_image_path: Path,
    damage_type: str,
    *,
    chat_id: int,
    progress_message_id: Optional[int] = None,
) -> bool:
    """
    Генерирует фото через fal.ai (Nano Banana), списывает кредиты,
    отправляет результат.

    :param input_image_path:  путь к загруженному юзером фото.
    :param damage_type:       'transport' | 'overheat'.
    :param chat_id:           куда отправлять результат.
    :param progress_message_id: ID сообщения «Генерация идёт...».
    :return: True, если успешно.
    """
    if not is_photo_enabled():
        logger.warning("generate_photo: генерация фото отключена")
        return False

    # ─── 1. Читаем промпт ───
    prompt = await get_prompt("photo", damage_type=damage_type)
    if not prompt:
        logger.error("Не удалось прочитать промпт для фото ({})", damage_type)
        return False

    # ─── 2. Создаём запись в БД (pending) ───
    record: AIGeneration = await q.create_ai_generation(
        session,
        user_id=user.id,
        kind="photo",
        model=settings.FAL_IMAGE_MODEL,
        damage_type=damage_type,
        status="pending",
    )
    await session.commit()

    # ─── 3. Генерируем ───
    output_path = _user_tmp_filename(user.id, ".png")

    try:
        success = await fal_client.generate_image(
            input_image_path=input_image_path,
            prompt=prompt,
            output_path=output_path,
        )

        if not success:
            logger.warning("generate_photo: генерация не удалась для user_id={}", user.id)
            await q.update_ai_generation(
                session,
                generation_id=record.id,
                status="failed",
                error_message="Генерация не удалась (API вернул ошибку)",
            )
            await session.commit()
            return False

        # ─── 4. Списываем кредиты (ТОЛЬКО после успеха) ───
        price = await credits_service.get_price(session, SERVICE_PHOTO)
        spent = 0

        if price > 0:
            try:
                ok, source = await credits_service.check_and_consume(
                    session, user, SERVICE_PHOTO
                )
                if ok:
                    spent = price
                    await session.commit()
                else:
                    logger.warning(
                        "generate_photo: не удалось списать кредиты user_id={} "
                        "(баланс изменился во время генерации)",
                        user.id,
                    )
            except Exception as e:
                logger.error(
                    "generate_photo: ошибка списания кредитов user_id={}: {}",
                    user.id, e
                )

        # ─── 5. Отправляем результат ───
        try:
            await bot.send_document(
                chat_id=chat_id,
                document=FSInputFile(str(output_path), filename=f"damaged_{damage_type}.png"),
                caption=(
                    "📷 <b>Фото сгенерировано</b>\n\n"
                    f"Тип дефекта: <b>{_damage_label(damage_type)}</b>"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.error(
                "generate_photo: не удалось отправить фото user_id={}: {}",
                user.id, e
            )
            if spent > 0:
                await _refund_if_needed(session, user.id, SERVICE_PHOTO)
            await q.update_ai_generation(
                session,
                generation_id=record.id,
                status="failed",
                error_message="Не удалось отправить результат юзеру",
            )
            await session.commit()
            return False

        # ─── 6. Обновляем запись ───
        await q.update_ai_generation(
            session,
            generation_id=record.id,
            status="ok",
            credits_spent=spent,
        )
        await session.commit()

        logger.info(
            "generate_photo: успех user_id={}, damage={}, credits={}",
            user.id, damage_type, spent
        )
        return True

    except Exception as e:
        logger.exception("generate_photo: критическая ошибка: {}", e)
        await q.update_ai_generation(
            session,
            generation_id=record.id,
            status="failed",
            error_message=str(e)[:500],
        )
        await session.commit()
        return False

    finally:
        try:
            output_path.unlink(missing_ok=True)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ВИДЕО
# ═══════════════════════════════════════════════════════════════

async def generate_video(
    bot: Bot,
    session: AsyncSession,
    user: User,
    input_image_path: Path,
    *,
    chat_id: int,
    progress_message_id: Optional[int] = None,
) -> bool:
    """
    Генерирует видео через fal.ai (MiniMax Hailuo), списывает кредиты,
    отправляет результат.

    :param input_image_path:  путь к загруженному юзером фото.
    :param chat_id:           куда отправлять результат.
    :param progress_message_id: ID сообщения «Генерация идёт...».
    :return: True, если успешно.
    """
    if not is_video_enabled():
        logger.warning("generate_video: генерация видео отключена")
        return False

    # ─── 1. Читаем промпт ───
    prompt = await get_prompt("video")
    if not prompt:
        logger.error("Не удалось прочитать промпт для видео")
        return False

    # ─── 2. Создаём запись в БД (pending) ───
    record: AIGeneration = await q.create_ai_generation(
        session,
        user_id=user.id,
        kind="video",
        model=settings.FAL_VIDEO_MODEL,
        status="pending",
    )
    await session.commit()

    # ─── 3. Генерируем ───
    output_path = _user_tmp_filename(user.id, ".mp4")

    try:
        success = await fal_client.generate_video(
            input_image_path=input_image_path,
            prompt=prompt,
            output_path=output_path,
        )

        if not success:
            logger.warning("generate_video: генерация не удалась для user_id={}", user.id)
            await q.update_ai_generation(
                session,
                generation_id=record.id,
                status="failed",
                error_message="Генерация не удалась (API вернул ошибку)",
            )
            await session.commit()
            return False

        # ─── 4. Списываем кредиты (ТОЛЬКО после успеха) ───
        price = await credits_service.get_price(session, SERVICE_VIDEO)
        spent = 0

        if price > 0:
            try:
                ok, source = await credits_service.check_and_consume(
                    session, user, SERVICE_VIDEO
                )
                if ok:
                    spent = price
                    await session.commit()
                else:
                    logger.warning(
                        "generate_video: не удалось списать кредиты user_id={}",
                        user.id,
                    )
            except Exception as e:
                logger.error(
                    "generate_video: ошибка списания кредитов user_id={}: {}",
                    user.id, e
                )

        # ─── 5. Отправляем результат ───
        try:
            await bot.send_video(
                chat_id=chat_id,
                video=FSInputFile(str(output_path), filename="generated_video.mp4"),
                caption="🎬 <b>Видео сгенерировано</b>",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.error(
                "generate_video: не удалось отправить видео user_id={}: {}",
                user.id, e
            )
            if spent > 0:
                await _refund_if_needed(session, user.id, SERVICE_VIDEO)
            await q.update_ai_generation(
                session,
                generation_id=record.id,
                status="failed",
                error_message="Не удалось отправить результат юзеру",
            )
            await session.commit()
            return False

        # ─── 6. Обновляем запись ───
        await q.update_ai_generation(
            session,
            generation_id=record.id,
            status="ok",
            credits_spent=spent,
        )
        await session.commit()

        logger.info(
            "generate_video: успех user_id={}, credits={}",
            user.id, spent
        )
        return True

    except Exception as e:
        logger.exception("generate_video: критическая ошибка: {}", e)
        await q.update_ai_generation(
            session,
            generation_id=record.id,
            status="failed",
            error_message=str(e)[:500],
        )
        await session.commit()
        return False

    finally:
        try:
            output_path.unlink(missing_ok=True)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════
# ВСПОМОГАТЕЛЬНЫЕ
# ═══════════════════════════════════════════════════════════════

def _damage_label(damage_type: str) -> str:
    """Человекочитаемое название дефекта."""
    return {
        "transport": "Дефект при транспортировке",
        "overheat": "Дефект при перегреве",
    }.get(damage_type, damage_type)


async def _refund_if_needed(
    session: AsyncSession,
    user_id: int,
    resource: str,
) -> None:
    """
    Возвращает кредиты, если они были списаны, но результат не доставлен.
    """
    try:
        from services.refund_service import refund_for_resource
        await refund_for_resource(
            session,
            user_id=user_id,
            resource=resource,
            reason="Результат ИИ-генерации не доставлен",
        )
    except Exception as e:
        logger.warning("_refund_if_needed: не удалось вернуть кредиты: {}", e)