"""
Заглушка refund_service.

Возвраты не нужны, т.к. кредитов нет.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession


async def refund_for_resource(
    session: AsyncSession,
    user_id: int,
    resource: str,
    *,
    reason: str,
    admin_id: Optional[int] = None,
) -> int:
    return 0


async def refund_amount(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    reason: str,
    resource: Optional[str] = None,
    admin_id: Optional[int] = None,
) -> int:
    return 0


def refund_message(
    *,
    resource: Optional[str] = None,
    refunded: int = 0,
) -> str:
    return "❌ <b>Не удалось доставить документ</b>\n\nПопробуйте создать заново."
