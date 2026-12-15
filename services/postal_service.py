"""
Сервис-слой для генерации почтовых чеков (DHL DE).

Логика:
  1. Загружаем шаблон промпта из assets/prompts/postal/dhl_de_template.txt.
  2. Подставляем в него значения через .format().
  3. Отправляем шаблон (фото из assets) + промпт в fal.ai.
  4. Получаем сгенерированное изображение.
  5. Возвращаем финальный путь к файлу.

QR-код:
  • Генерируется самой моделью (Nano Banana) как часть дизайна чека.
  • Отдельно мы его НЕ накладываем (чтобы не портить перспективу и текстуру).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database.models import User
from services import fal_client
from utils.logger import logger
from utils.postal_data import (
    POSTAL_TITLE,
    DHL_FOOTER_TEXT,
    DHL_UST_ID,
)


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "assets" / "postal" / "dhl_de"
TEMPLATE_IMAGE_PATH = TEMPLATE_DIR / "template.jpg"

PROMPT_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[1]
    / "assets" / "prompts" / "postal" / "dhl_de_template.txt"
)

POSTAL_EXPORT_DIR = Path(settings.EXPORT_DIR) / "postal"


# ═══════════════════════════════════════════════════════════════
# КЭШ ПРОМПТА
# ═══════════════════════════════════════════════════════════════

_prompt_template_cache: Optional[str] = None


def _load_prompt_template() -> str:
    global _prompt_template_cache
    if _prompt_template_cache is not None:
        return _prompt_template_cache

    if not PROMPT_TEMPLATE_PATH.is_file():
        raise FileNotFoundError(f"Файл промпта не найден: {PROMPT_TEMPLATE_PATH}")

    _prompt_template_cache = PROMPT_TEMPLATE_PATH.read_text(encoding="utf-8")
    logger.info("Промпт загружен: {}", PROMPT_TEMPLATE_PATH.name)
    return _prompt_template_cache


# ═══════════════════════════════════════════════════════════════
# СБОРКА ПРОМПТА
# ═══════════════════════════════════════════════════════════════

def build_prompt(
    *,
    date_str: str,
    time_str: str,
    receipt_id: str,
    sendungsnummer: str,
    tariff: str,
    poststation_address: str,
) -> str:
    """
    Собирает промпт для fal.ai (Nano Banana).
    """
    clean_address = " ".join(poststation_address.split()).strip()
    template = _load_prompt_template()

    return template.format(
        date_str=date_str,
        time_str=time_str,
        receipt_id=receipt_id,
        sendungsnummer=sendungsnummer,
        tariff=tariff,
        poststation_address=clean_address,
        ust_id=DHL_UST_ID,
        postal_title=POSTAL_TITLE,
        footer_text=DHL_FOOTER_TEXT,
    )


# ═══════════════════════════════════════════════════════════════
# ОСНОВНАЯ ФУНКЦИЯ ГЕНЕРАЦИИ
# ═══════════════════════════════════════════════════════════════

async def generate_postal_receipt(
    session: AsyncSession,
    user: User,
    *,
    date_str: str,
    time_str: str,
    receipt_id: str,
    sendungsnummer: str,
    tariff: str,
    poststation_address: str,
) -> Optional[Path]:
    """Полный цикл генерации почтового чека."""
    if not fal_client.is_enabled():
        logger.warning("generate_postal_receipt: fal.ai отключён")
        return None

    if not TEMPLATE_IMAGE_PATH.is_file():
        logger.error(
            "Шаблон почтового чека не найден: {}",
            TEMPLATE_IMAGE_PATH,
        )
        return None

    try:
        prompt = build_prompt(
            date_str=date_str,
            time_str=time_str,
            receipt_id=receipt_id,
            sendungsnummer=sendungsnummer,
            tariff=tariff,
            poststation_address=poststation_address,
        )
    except FileNotFoundError as e:
        logger.error("Не удалось загрузить промпт: {}", e)
        return None

    POSTAL_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    unique_id = uuid.uuid4().hex[:12]

    final_output = POSTAL_EXPORT_DIR / f"postal_{user.id}_{unique_id}.png"

    try:
        logger.info(
            "Генерация почтового чека: user_id={}, sendungsnummer={}",
            user.id, sendungsnummer,
        )

        success = await fal_client.generate_image(
            input_image_path=TEMPLATE_IMAGE_PATH,
            prompt=prompt,
            output_path=final_output,
        )

        if not success or not final_output.is_file():
            logger.warning(
                "fal.ai не смог сгенерировать чек для user_id={}",
                user.id,
            )
            return None

        logger.info(
            "Почтовый чек готов: user_id={}, файл={}",
            user.id, final_output.name,
        )
        return final_output

    except Exception as e:
        logger.exception(
            "Ошибка генерации почтового чека для user_id={}: {}",
            user.id, e,
        )
        return None

    finally:
        # Ничего не удаляем здесь — файл отдаётся хэндлеру,
        # хэндлер сам его удалит после отправки.
        pass


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ВСПОМОГАТЕЛЬНЫХ ДАННЫХ
# ═══════════════════════════════════════════════════════════════

def generate_receipt_id() -> str:
    """8-значный идентификатор квитанции (как на фото)."""
    import random
    return str(random.randint(10_000_000, 99_999_999))


def generate_sendungsnummer() -> str:
    """12-значный Sendungsnummer (как на фото)."""
    import random
    return str(random.randint(100_000_000_000, 999_999_999_999))