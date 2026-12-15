"""
Сервис почтовых чеков — заглушка.

Оригинальный сервис использовал fal.ai (ИИ-генерацию).
ИИ-генерация удалена, поэтому генерация почтовых чеков недоступна.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User
from utils.logger import logger


async def generate_postal_receipt(
    session: AsyncSession,
    user: User,
    **kwargs,
) -> Optional[Path]:
    logger.warning("generate_postal_receipt: ИИ-генерация отключена")
    return None


def generate_receipt_id() -> str:
    return str(random.randint(10_000_000, 99_999_999))


def generate_sendungsnummer() -> str:
    return str(random.randint(100_000_000_000, 999_999_999_999))
