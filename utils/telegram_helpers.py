"""
Хелперы для работы с Telegram API.
Убирают шум от частых «безопасных» ошибок.
"""

from typing import Optional

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup, Message, CallbackQuery

from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# EDIT TEXT
# ═══════════════════════════════════════════════════════════════

async def safe_edit_text(
    message: Message,
    text: str,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> bool:
    """
    Пытается отредактировать сообщение.
    Если контент не изменился — молча игнорирует.
    Возвращает True, если удалось, False — если сообщение не изменено.

    Если упадёт другая ошибка — логирует и возвращает False (не роняет бота).
    """
    try:
        await message.edit_text(
            text,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
        return True
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "message is not modified" in err:
            # содержимое не изменилось — не ошибка, просто скипаем
            return False
        # что-то другое — логируем и не роняем бота
        logger.warning("edit_text failed: {}", e)
        return False
    except Exception as e:
        logger.warning("edit_text unexpected error: {}", e)
        return False


# ═══════════════════════════════════════════════════════════════
# ANSWER CALLBACK
# ═══════════════════════════════════════════════════════════════

async def safe_answer(
    cb: CallbackQuery,
    text: Optional[str] = None,
    show_alert: bool = False,
) -> bool:
    """
    Безопасный ответ на callback_query.

    Глотает ожидаемые ошибки:
      - «query is too old»
      - «query ID is invalid»
      - «response timeout expired»

    Возвращает True, если ответ доставлен, иначе False.
    """
    try:
        await cb.answer(text=text, show_alert=show_alert)
        return True
    except TelegramBadRequest as e:
        err = str(e).lower()
        if (
            "query is too old" in err
            or "query id is invalid" in err
            or "response timeout expired" in err
        ):
            # колбэк устарел — не ошибка для нас, просто скипаем
            return False
        logger.warning("callback.answer failed: {}", e)
        return False
    except Exception as e:
        logger.warning("callback.answer unexpected error: {}", e)
        return False


# ═══════════════════════════════════════════════════════════════
# DELETE MESSAGE
# ═══════════════════════════════════════════════════════════════

async def safe_delete(message: Message) -> bool:
    """
    Безопасно удаляет сообщение.

    Глотает ожидаемые ошибки:
      - «message can't be deleted»
      - «message to delete not found»

    Возвращает True, если удалено, иначе False.
    """
    try:
        await message.delete()
        return True
    except TelegramBadRequest as e:
        err = str(e).lower()
        if (
            "message can't be deleted" in err
            or "message to delete not found" in err
        ):
            return False
        logger.warning("message.delete failed: {}", e)
        return False
    except Exception as e:
        logger.warning("message.delete unexpected error: {}", e)
        return False


# ═══════════════════════════════════════════════════════════════
# SEND MESSAGE (НОВОЕ)
# ═══════════════════════════════════════════════════════════════

async def safe_send_message(
    bot,
    chat_id: int,
    text: str,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Optional[Message]:
    """
    Безопасно отправляет сообщение.

    Глотает:
      - TelegramForbiddenError (юзер заблокировал бота)
      - TelegramBadRequest (chat not found, user is deactivated)

    Возвращает Message или None при ошибке.
    """
    try:
        return await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
    except TelegramForbiddenError:
        logger.debug("safe_send_message: юзер {} заблокировал бота", chat_id)
        return None
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "chat not found" in err or "user is deactivated" in err:
            logger.debug("safe_send_message: чат {} недоступен", chat_id)
            return None
        logger.warning("safe_send_message failed: {}", e)
        return None
    except Exception as e:
        logger.warning("safe_send_message unexpected error: {}", e)
        return None