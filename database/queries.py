"""
CRUD-операции (индивидуальная версия).

Только User и Setting.
"""

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User, Setting
from utils.datetime_utils import utc_now


# --- USERS ---

async def get_user(session: AsyncSession, user_id: int) -> Optional[User]:
    return await session.get(User, user_id)


async def get_or_create_user(
    session: AsyncSession,
    user_id: int,
    username: Optional[str] = None,
    full_name: Optional[str] = None,
) -> tuple[User, bool]:
    user = await session.get(User, user_id)
    if user is None:
        user = User(id=user_id, username=username, full_name=full_name)
        session.add(user)
        await session.flush()
        return user, True

    changed = False
    if username is not None and user.username != username:
        user.username = username
        changed = True
    if full_name is not None and user.full_name != full_name:
        user.full_name = full_name
        changed = True

    if changed:
        await session.flush()

    return user, False


# --- SETTINGS ---

async def get_setting(session: AsyncSession, key: str) -> Optional[str]:
    setting = await session.get(Setting, key)
    return setting.value if setting else None


async def set_setting(session: AsyncSession, key: str, value: str) -> Setting:
    setting = await session.get(Setting, key)
    if setting is None:
        setting = Setting(key=key, value=value)
        session.add(setting)
    else:
        setting.value = value
        setting.updated_at = utc_now()
    await session.flush()
    return setting


async def ensure_default_settings(session: AsyncSession) -> None:
    defaults = {
        "instructions": "Инструкции пока не заполнены.",
        "rules": "Правила пока не заполнены.",
        "policy": "Политика конфиденциальности пока не заполнена.",
    }
    for key, value in defaults.items():
        existing = await session.get(Setting, key)
        if existing is None:
            session.add(Setting(key=key, value=value))
    await session.flush()
