"""
Кастомные фильтры aiogram 3.x.
Используются для проверки прав, типа чата и т.п.
"""

from aiogram.filters import BaseFilter
from aiogram.types import Message, CallbackQuery, TelegramObject
from aiogram.filters.command import CommandObject

from config import settings


# ═══════════════════════════════════════════════════════════════
# IS ADMIN
# ═══════════════════════════════════════════════════════════════

class IsAdmin(BaseFilter):
    """
    Пропускает только сообщения/колбэки от администратора (settings.ADMIN_ID).

    Использование:
        @router.message(IsAdmin())
        async def admin_handler(message: Message): ...

        @router.callback_query(IsAdmin())
        async def admin_cb(cb: CallbackQuery): ...
    """

    async def __call__(self, event: TelegramObject) -> bool:
        user = getattr(event, "from_user", None)
        if user is None:
            return False
        return user.id == settings.ADMIN_ID


# ═══════════════════════════════════════════════════════════════
# IS NOT ADMIN
# ═══════════════════════════════════════════════════════════════

class IsNotAdmin(BaseFilter):
    """Пропускает всех, кроме админа."""

    async def __call__(self, event: TelegramObject) -> bool:
        user = getattr(event, "from_user", None)
        if user is None:
            return False
        return user.id != settings.ADMIN_ID


# ═══════════════════════════════════════════════════════════════
# IS PRIVATE
# ═══════════════════════════════════════════════════════════════

class IsPrivate(BaseFilter):
    """Пропускает события только из личных чатов."""

    async def __call__(self, event: TelegramObject) -> bool:
        chat = getattr(event, "chat", None)
        if chat is None and hasattr(event, "message") and event.message is not None:
            chat = event.message.chat
        if chat is None:
            return False
        return chat.type == "private"


# ═══════════════════════════════════════════════════════════════
# TEXT EQUALS (для reply-кнопок)
# ═══════════════════════════════════════════════════════════════

class TextEquals(BaseFilter):
    """
    Сравнение текста сообщения с одним из вариантов.
    Удобно для reply-кнопок:
        @router.message(TextEquals("💰 Цены"))
    """

    def __init__(self, *variants: str):
        self.variants = set(variants)

    async def __call__(self, message: Message) -> bool:
        return bool(message.text) and message.text in self.variants


# ═══════════════════════════════════════════════════════════════
# CALLBACK PREFIX (быстрый разбор callback_data)
# ═══════════════════════════════════════════════════════════════

class CallbackPrefix(BaseFilter):
    """
    Пропускает callback_query, у которого callback_data начинается с prefix.
    Опционально возвращает остаток строки в kwargs['callback_tail'].

    Использование:
        @router.callback_query(CallbackPrefix("adm_price_edit:"))
        async def edit_price(cb: CallbackQuery, callback_tail: str): ...
    """

    def __init__(self, prefix: str, capture_tail: bool = True):
        self.prefix = prefix
        self.capture_tail = capture_tail

    async def __call__(self, cb: CallbackQuery) -> bool | dict:
        if not cb.data or not cb.data.startswith(self.prefix):
            return False
        if not self.capture_tail:
            return True
        tail = cb.data[len(self.prefix):]
        return {"callback_tail": tail}


# ═══════════════════════════════════════════════════════════════
# HAS ACTIVE SUBSCRIPTION (для middleware / точечных хэндлеров)
# ═══════════════════════════════════════════════════════════════

class HasActiveSubscription(BaseFilter):
    """
    Фильтр по объекту User (не по telegram-событию).
    Используется в хэндлерах, куда User уже передан middleware.

    Пример:
        @router.message(HasActiveSubscription())
        async def func_cmd(message: Message, user: User): ...
    """

    async def __call__(self, event: TelegramObject, **kwargs) -> bool:
        # 'user' должен быть положен в kwargs middleware'ом
        user = kwargs.get("db_user")
        if user is None:
            return False
        if user.is_banned:
            return False
        return user.has_active_subscription


# ═══════════════════════════════════════════════════════════════
# COMMAND ALIASES
# ═══════════════════════════════════════════════════════════════

class CommandStart(BaseFilter):
    """
    Узкий фильтр именно /start (без аргументов и без /start@botname-мусора).
    В aiogram 3 встроенный Command('start') уже справляется, но иногда
    нужен строгий вариант.
    """

    async def __call__(self, message: Message) -> bool:
        if not message.text:
            return False
        text = message.text.strip()
        # /start или /start@botname
        return text == "/start" or text.startswith("/start@")