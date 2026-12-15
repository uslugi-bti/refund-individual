"""
Заглушка credits_service.

Все проверки всегда разрешают доступ.
Списания и начисления — no-op.
"""

from __future__ import annotations

from typing import Optional

from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User


SOURCE_DEMO = "demo"
SOURCE_CREDITS = "credits"
SOURCE_FREE_ACCESS = "free_access"


def pluralize_credits(n: int) -> str:
    return ""


def format_price_credits(price: int) -> str:
    return "бесплатно"


def get_balance(user: User) -> int:
    return 0


async def get_price(session: AsyncSession, resource: str) -> int:
    return 0


async def can_afford(
    session: AsyncSession,
    user: User,
    resource: str,
) -> tuple[bool, str]:
    return True, SOURCE_FREE_ACCESS


async def check_and_consume(
    session: AsyncSession,
    user: User,
    resource: str,
    *,
    source: Optional[str] = None,
) -> tuple[bool, str]:
    return True, SOURCE_FREE_ACCESS


async def consume_or_fail(
    cb: CallbackQuery,
    session: AsyncSession,
    user: User,
    resource: str,
) -> bool:
    return True


async def grant_credits(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    kind: str = "grant",
    comment: Optional[str] = None,
    admin_id: Optional[int] = None,
    related_payment_id: Optional[int] = None,
) -> Optional[User]:
    return None


async def revoke_credits(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    admin_id: int,
    comment: Optional[str] = None,
) -> Optional[User]:
    return None
