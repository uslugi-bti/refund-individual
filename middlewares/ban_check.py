"""
Middleware проверки бана.

Срабатывает ДО всех хэндлеров.
Единственный middleware для блокировки — subscription_check удалён
(в системе кредитов функционал доступен всем, а списание происходит
в момент генерации через credits_service.consume_or_fail).

Логика:
  1. Всегда создаёт/обновляет db_user и кладёт в data.
  2. Автоматически снимает истёкший временный бан (ban_until <= now).
  3. Забаненным (кроме админа) блокирует всё, кроме /start.
  4. Админ всегда пропускается, но db_user всё равно создаётся.
"""

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject

from config import settings
from database.db import get_session
from database import queries as q
from utils.logger import logger
from utils.formatters import format_ban_status
from utils.datetime_utils import ensure_aware, utc_now


# ─── Команды/колбэки, которые пропускаем даже при бане ────────
ALWAYS_ALLOWED_COMMANDS: set[str] = {"/start"}
ALWAYS_ALLOWED_CALLBACKS: set[str] = set()


class BanCheckMiddleware(BaseMiddleware):
    """
    Кладёт в data['db_user'] актуальный объект User.
    Забаненных (кроме админа) блокирует везде, кроме /start.

    Работает с get_session (без автокоммита) — коммитим сами,
    чтобы фиксировать создание юзера и авто-разбан до передачи
    управления дальше по цепочке.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None:
            return await handler(event, data)

        # ─── Всегда заводим/обновляем юзера в БД ───
        async with get_session() as session:
            user, _ = await q.get_or_create_user(
                session,
                user_id=tg_user.id,
                username=tg_user.username,
                full_name=tg_user.full_name,
            )

            # ─── Авто-разбан при истёкшем сроке (aware-safe) ───
            if user.is_banned and user.ban_until is not None:
                ban_until_aware = ensure_aware(user.ban_until)
                if ban_until_aware is not None and ban_until_aware <= utc_now():
                    logger.info(
                        "Авто-разбан user_id={} (истёк срок {})",
                        user.id, user.ban_until,
                    )
                    await q.unban_user(session, user.id)
                    user.is_banned = False
                    user.ban_until = None
                    user.ban_reason = None

            await session.commit()

        # ─── Кладём db_user в data для всех хэндлеров ───
        data["db_user"] = user

        # ─── Админ всегда пропускается ───
        if tg_user.id == settings.ADMIN_ID:
            return await handler(event, data)

        # ─── Забаненный ───
        if user.is_banned:
            if not self._is_allowed(event):
                await self._reject(event, user)
                return None

        return await handler(event, data)

    @staticmethod
    def _is_allowed(event: TelegramObject) -> bool:
        if isinstance(event, Message):
            text = (event.text or "").strip()
            cmd = text.split()[0] if text else ""
            if cmd.startswith("/start"):
                return True
            return cmd in ALWAYS_ALLOWED_COMMANDS

        if isinstance(event, CallbackQuery):
            cb_data = event.data or ""
            for allowed in ALWAYS_ALLOWED_CALLBACKS:
                if cb_data.startswith(allowed):
                    return True
            return False

        return False

    @staticmethod
    async def _reject(event: TelegramObject, user) -> None:
        text = (
            "🚫 <b>Вы забанены</b>\n\n"
            f"{format_ban_status(user)}\n\n"
            "Если считаете это ошибкой — свяжитесь с администратором."
        )
        try:
            if isinstance(event, Message):
                await event.answer(text, parse_mode="HTML")
            elif isinstance(event, CallbackQuery):
                await event.answer("🚫 Вы забанены", show_alert=True)
        except Exception as e:
            logger.warning("Не удалось отправить отказ забаненному {}: {}", user.id, e)