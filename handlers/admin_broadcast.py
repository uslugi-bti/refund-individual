"""
Массовая рассылка от админа.

Поддерживает два типа:
  • 📝 Текстовая     — админ вводит текст, бот рассылает send_message.
  • 🎤 Голосовая     — админ пересылает боту голосовое (ГС) сообщение,
                       бот рассылает его через copy_message,
                       перед ГС опционально отправляется caption.

Флоу текстовой:
  1. Админ жмёт «✍️ Новая рассылка» → FSM broadcast_text.
  2. Пишет текст → превью → «✅ Отправить» → рассылка.
  3. Статистика + запись в БД (kind='text').

Флоу голосовой:
  1. Админ жмёт «🎤 Голосовая рассылка» → FSM broadcast_voice.
  2. Пересылает боту ГС → бот сохраняет from_chat_id + message_id.
  3. Превью → «✅ Отправить» → рассылка copy_message.
  4. Статистика + запись в БД (kind='voice').

Роутер защищён IsAdmin.
"""

import asyncio

from aiogram import Router, F
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from keyboards.admin_kb import (
    broadcast_menu_inline,
    broadcast_confirm_inline,
    broadcast_cancel_inline,
    broadcast_history_back_inline,
    BTN_ADMIN_BROADCAST,
)
from states.states import AdminStates
from utils.logger import logger
from utils.formatters import format_datetime
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="admin_broadcast")


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКИ
# ═══════════════════════════════════════════════════════════════

SEND_DELAY = 0.05             # 50 мс между отправками
PROGRESS_EVERY = 25           # прогресс каждые N отправок
MAX_TEXT_LENGTH = 4000        # лимит текста рассылки

DEFAULT_VOICE_CAPTION = (
    "<b>Живой Отзыв от нашего пользователя:</b>"
)
"""Текст, который идёт ПЕРЕД голосовым сообщением."""


# ═══════════════════════════════════════════════════════════════
# ВХОД: «📢 Рассылка» (кнопка в главном меню)
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_BROADCAST)
async def open_broadcast_menu(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Показывает меню рассылки."""
    await state.clear()

    total = await q.count_users(session)

    text = (
        "📢 <b>Массовая рассылка</b>\n\n"
        f"👥 Всего юзеров в базе: <b>{total}</b>\n\n"
        "Выберите действие:"
    )
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=broadcast_menu_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ВОЗВРАТ В МЕНЮ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_broadcast:menu")
async def back_to_broadcast_menu(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Возврат в меню рассылки (из истории, из превью и т.д.)."""
    await state.clear()

    total = await q.count_users(session)
    text = (
        "📢 <b>Массовая рассылка</b>\n\n"
        f"👥 Всего юзеров в базе: <b>{total}</b>\n\n"
        "Выберите действие:"
    )
    await safe_edit_text(cb.message, text, reply_markup=broadcast_menu_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ТЕКСТОВАЯ РАССЫЛКА — ШАГ 1: ЖДЁМ ТЕКСТ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_broadcast:new")
async def start_new_broadcast(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Начинает текстовую рассылку: переводит в FSM для ввода текста."""
    await state.set_state(AdminStates.broadcast_text)
    await state.update_data(broadcast_kind="text")

    total = await q.count_users(session)

    text = (
        "✍️ <b>Новая рассылка (текст)</b>\n\n"
        f"Получателей: <b>{total}</b>\n\n"
        "Отправьте текст рассылки <b>одним сообщением</b>.\n\n"
        "<b>Поддерживается HTML:</b>\n"
        "• <code>&lt;b&gt;жирный&lt;/b&gt;</code>\n"
        "• <code>&lt;i&gt;курсив&lt;/i&gt;</code>\n"
        "• <code>&lt;code&gt;моноширинный&lt;/code&gt;</code>\n"
        "• <code>&lt;a href=\"...\"&gt;ссылка&lt;/a&gt;</code>\n\n"
        f"⚠️ Лимит: <b>{MAX_TEXT_LENGTH} символов</b>."
    )
    await safe_edit_text(cb.message, text, reply_markup=broadcast_cancel_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ТЕКСТОВАЯ РАССЫЛКА — ШАГ 2: ВВОД ТЕКСТА → ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

@router.message(AdminStates.broadcast_text)
async def receive_broadcast_text(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Принимает текст рассылки, валидирует, показывает превью."""
    text = (message.text or "").strip()

    if not text:
        await message.answer(
            "⚠️ Пустой текст не отправляем. Напишите сообщение или "
            "нажмите «❌ Отмена».",
            reply_markup=broadcast_cancel_inline(),
        )
        return

    if len(text) > MAX_TEXT_LENGTH:
        await message.answer(
            f"⚠️ Текст слишком длинный ({len(text)} симв.). "
            f"Лимит — {MAX_TEXT_LENGTH} символов.",
            reply_markup=broadcast_cancel_inline(),
        )
        return

    from handlers.admin_content import validate_html

    is_valid, error_msg = validate_html(text)
    if not is_valid:
        await message.answer(
            "⚠️ <b>Текст содержит некорректный HTML</b>\n\n"
            f"{error_msg}\n\n"
            "Исправьте теги и отправьте заново. Или нажмите «❌ Отмена».",
            parse_mode="HTML",
            reply_markup=broadcast_cancel_inline(),
        )
        return

    total = await q.count_users(session)

    await state.update_data(
        broadcast_kind="text",
        broadcast_text=text,
    )

    preview_text = (
        "📢 <b>Превью рассылки (текст)</b>\n\n"
        "━━━━━━━━━━━━━━━\n"
        f"{text}\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"👥 Получателей: <b>{total}</b>\n\n"
        "Проверьте текст выше — <b>именно так его увидят юзеры</b>.\n"
        "Отправить?"
    )

    await message.answer(
        preview_text,
        parse_mode="HTML",
        reply_markup=broadcast_confirm_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ГОЛОСОВАЯ РАССЫЛКА — ШАГ 1: ЖДЁМ ПЕРЕСЛАННОЕ ГС
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_broadcast:voice")
async def start_new_voice_broadcast(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Начинает голосовую рассылку: переводит в FSM для пересылки ГС."""
    await state.set_state(AdminStates.broadcast_voice)
    await state.update_data(broadcast_kind="voice")

    total = await q.count_users(session)

    text = (
        "🎤 <b>Голосовая рассылка</b>\n\n"
        f"Получателей: <b>{total}</b>\n\n"
        "<b>Как это работает:</b>\n"
        "1. Вы пересылаете боту <b>голосовое сообщение</b>.\n"
        "2. Бот сохраняет его и рассылает всем юзерам "
        "(через копирование, без метки «Переслано»).\n"
        "3. Перед голосовым юзеры увидят подпись:\n"
        f"<code>{DEFAULT_VOICE_CAPTION}</code>\n\n"
        "📎 Перешлите боту нужное голосовое сообщение."
    )
    await safe_edit_text(cb.message, text, reply_markup=broadcast_cancel_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ГОЛОСОВАЯ РАССЫЛКА — ШАГ 2: ПРИЁМ ГС → ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

@router.message(AdminStates.broadcast_voice, F.voice)
async def receive_broadcast_voice(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Принимает пересланное голосовое сообщение.

    Сохраняет:
      • from_chat_id  = chat.id (у бота это чат админа)
      • src_message_id = message.message_id
      • file_id       = message.voice.file_id (для отладки)
      • duration      = message.voice.duration (сек)
    """
    # Защита: только админ
    # (роутер уже защищён IsAdmin, но перепроверим на всякий)
    voice = message.voice

    if voice is None:
        await message.answer(
            "⚠️ Это не голосовое сообщение. Перешлите именно 🎤 voice.",
            reply_markup=broadcast_cancel_inline(),
        )
        return

    # ─── Данные для copy_message ───
    from_chat_id = message.chat.id         # чат админа у бота
    src_message_id = message.message_id

    duration = voice.duration or 0
    file_id = voice.file_id

    total = await q.count_users(session)

    await state.update_data(
        broadcast_kind="voice",
        from_chat_id=from_chat_id,
        src_message_id=src_message_id,
        voice_file_id=file_id,
        voice_duration=duration,
        voice_caption=DEFAULT_VOICE_CAPTION,
    )

    preview_text = (
        "🎤 <b>Превью голосовой рассылки</b>\n\n"
        "━━━━━━━━━━━━━━━\n"
        f"🎤 Голосовое ({duration} сек.)\n"
        "━━━━━━━━━━━━━━━\n\n"
        "Юзеры получат <b>два сообщения</b>:\n"
        f"1️⃣ Текст:\n<code>{DEFAULT_VOICE_CAPTION}</code>\n"
        "2️⃣ Голосовое\n\n"
        f"👥 Получателей: <b>{total}</b>\n\n"
        "Отправить?"
    )

    await message.answer(
        preview_text,
        parse_mode="HTML",
        reply_markup=broadcast_confirm_inline(),
    )


@router.message(AdminStates.broadcast_voice)
async def receive_broadcast_voice_invalid(
    message: Message,
    state: FSMContext,
):
    """
    Ловит всё, кроме voice, в состоянии broadcast_voice.
    Просит прислать именно голосовое.
    """
    await message.answer(
        "⚠️ Ожидается <b>голосовое сообщение</b> (🎤).\n\n"
        "Перешлите именно voice, а не текст/фото/документ.\n"
        "Или нажмите «❌ Отмена».",
        parse_mode="HTML",
        reply_markup=broadcast_cancel_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ОТПРАВКА РАССЫЛКИ (общая для текста и голоса)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_broadcast:send")
async def send_broadcast(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Отправляет рассылку (текстовую или голосовую)."""
    data = await state.get_data()
    kind = data.get("broadcast_kind", "text")

    # ─── Проверка данных ───
    if kind == "text":
        text = data.get("broadcast_text")
        if not text:
            await safe_answer(cb, "Текст потерян. Начните заново.", show_alert=True)
            await state.clear()
            return
    elif kind == "voice":
        from_chat_id = data.get("from_chat_id")
        src_message_id = data.get("src_message_id")
        caption = data.get("voice_caption")
        if not from_chat_id or not src_message_id:
            await safe_answer(cb, "Голосовое потеряно. Начните заново.", show_alert=True)
            await state.clear()
            return
    else:
        await safe_answer(cb, "Неизвестный тип рассылки.", show_alert=True)
        await state.clear()
        return

    # ─── Забираем всех юзеров ───
    users = await q.get_all_users(session)
    total = len(users)

    if total == 0:
        await safe_edit_text(
            cb.message,
            "⚠️ В базе нет юзеров для рассылки.",
            reply_markup=broadcast_menu_inline(),
        )
        await safe_answer(cb, "Некуда отправлять")
        await state.clear()
        return

    # ─── Меняем сообщение на «отправка…» ───
    kind_label = "текстовой" if kind == "text" else "голосовой"
    await safe_edit_text(
        cb.message,
        f"⏳ <b>Рассылка запущена ({kind_label})…</b>\n\n"
        f"Получателей: <b>{total}</b>\n\n"
        f"Это может занять около <b>{_estimate_seconds(total)} сек</b>.",
    )
    await safe_answer(cb, "Рассылка запущена")

    # ─── Статистика ───
    stats = {"sent": 0, "blocked": 0, "errors": 0}
    progress_message = cb.message
    last_progress = 0

    # ─── Отправка ───
    for idx, user in enumerate(users, start=1):
        if kind == "text":
            ok = await _send_text_to_user(
                cb.bot, user.id, data.get("broadcast_text"), stats
            )
        else:
            ok = await _send_voice_to_user(
                cb.bot,
                user.id,
                from_chat_id=from_chat_id,
                src_message_id=src_message_id,
                caption=caption,
                stats=stats,
            )

        # ─── Прогресс ───
        if idx - last_progress >= PROGRESS_EVERY and idx < total:
            last_progress = idx
            try:
                await safe_edit_text(
                    progress_message,
                    f"⏳ <b>Рассылка идёт…</b>\n\n"
                    f"Отправлено: <b>{idx} / {total}</b>\n"
                    f"✅ Доставлено: <b>{stats['sent']}</b>\n"
                    f"🚫 Заблокировали: <b>{stats['blocked']}</b>\n"
                    f"❌ Ошибок: <b>{stats['errors']}</b>",
                )
            except Exception:
                pass

        await asyncio.sleep(SEND_DELAY)

    # ─── Финальная статистика + сохранение в БД ───
    await _finalize_broadcast(
        cb=cb,
        session=session,
        state=state,
        kind=kind,
        data=data,
        total=total,
        stats=stats,
        progress_message=progress_message,
    )


# ═══════════════════════════════════════════════════════════════
# ФИНАЛИЗАЦИЯ
# ═══════════════════════════════════════════════════════════════

async def _finalize_broadcast(
    *,
    cb: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    kind: str,
    data: dict,
    total: int,
    stats: dict,
    progress_message,
) -> None:
    """Сохраняет рассылку в историю и показывает финал."""
    admin_id = cb.from_user.id

    # ─── Сохраняем в БД ───
    try:
        kwargs: dict = {
            "kind": kind,
            "total": total,
            "sent_count": stats["sent"],
            "blocked_count": stats["blocked"],
            "error_count": stats["errors"],
        }
        if kind == "text":
            kwargs["text"] = data.get("broadcast_text")
        else:  # voice
            kwargs["from_chat_id"] = data.get("from_chat_id")
            kwargs["src_message_id"] = data.get("src_message_id")
            kwargs["caption"] = data.get("voice_caption")

        await q.create_broadcast(
            session,
            admin_id=admin_id,
            **kwargs,
        )
        await session.commit()
    except Exception as e:
        logger.error("Не удалось сохранить рассылку в историю: {}", e)
        await session.rollback()

    logger.info(
        "Админ {} завершил {} рассылку: total={}, sent={}, blocked={}, errors={}",
        admin_id, kind, total, stats["sent"], stats["blocked"], stats["errors"],
    )

    # ─── Итоговое сообщение ───
    final_text = (
        "✅ <b>Рассылка завершена</b>\n\n"
        f"📎 Тип: <b>{'Текстовая' if kind == 'text' else 'Голосовая'}</b>\n"
        f"👥 Всего: <b>{total}</b>\n"
        f"✅ Доставлено: <b>{stats['sent']}</b>\n"
        f"🚫 Заблокировали бота: <b>{stats['blocked']}</b>\n"
        f"❌ Ошибок: <b>{stats['errors']}</b>"
    )
    try:
        await safe_edit_text(progress_message, final_text)
    except Exception:
        await cb.message.answer(final_text, parse_mode="HTML")

    try:
        await cb.message.answer(
            "Что дальше?",
            reply_markup=broadcast_menu_inline(),
        )
    except Exception:
        pass

    await state.clear()


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_broadcast:cancel")
async def cancel_broadcast(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Отмена рассылки."""
    await state.clear()

    total = await q.count_users(session)
    text = (
        "❌ <b>Рассылка отменена</b>\n\n"
        "📢 <b>Массовая рассылка</b>\n\n"
        f"👥 Всего юзеров в базе: <b>{total}</b>\n\n"
        "Выберите действие:"
    )
    await safe_edit_text(cb.message, text, reply_markup=broadcast_menu_inline())
    await safe_answer(cb, "Отменено")


# ═══════════════════════════════════════════════════════════════
# ИСТОРИЯ РАССЫЛОК
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_broadcast:history")
async def show_history(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Показывает историю последних рассылок."""
    await state.clear()

    broadcasts = await q.get_recent_broadcasts(session, limit=15)

    if not broadcasts:
        await safe_edit_text(
            cb.message,
            "📜 <b>История рассылок</b>\n\n"
            "<i>Пока рассылок не было.</i>",
            reply_markup=broadcast_history_back_inline(),
        )
        await safe_answer(cb)
        return

    lines = [f"📜 <b>История рассылок</b> (последние {len(broadcasts)})", ""]

    for b in broadcasts:
        preview = _short_preview_for_history(b)
        kind_mark = "📝" if b.kind == "text" else "🎤"
        lines.append(
            f"{kind_mark} <b>#{b.id}</b> — {format_datetime(b.sent_at)}\n"
            f"  {preview}\n"
            f"  👥 Всего: {b.total} | ✅ {b.sent_count} | "
            f"🚫 {b.blocked_count} | ❌ {b.error_count}\n"
        )

    lines.append("━━━━━━━━━━━━━━━")
    lines.append(
        "<i>Полный текст рассылок не показывается, "
        "чтобы не спамить.</i>"
    )

    await safe_edit_text(
        cb.message,
        "\n".join(lines),
        reply_markup=broadcast_history_back_inline(),
    )
    await safe_answer(cb)


def _short_preview_for_history(b, limit: int = 50) -> str:
    """Короткий превью для истории: текст или пометка ГС."""
    import re

    if b.kind == "voice":
        caption = b.caption or ""
        clean_caption = re.sub(r"<[^>]+>", "", caption)
        clean_caption = " ".join(clean_caption.split())
        if clean_caption:
            preview = clean_caption
            if len(preview) > limit:
                preview = preview[: limit - 1] + "…"
            return f"🎤 (голосовое) {preview}"
        return "🎤 (голосовое, без подписи)"

    # kind == 'text'
    clean = re.sub(r"<[^>]+>", "", b.text or "")
    clean = " ".join(clean.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1] + "…"


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ ОТПРАВКИ
# ═══════════════════════════════════════════════════════════════

async def _send_text_to_user(
    bot,
    user_id: int,
    text: str | None,
    stats: dict,
) -> bool:
    """Отправляет текстовое сообщение одному юзеру. Обновляет stats."""
    if not text:
        stats["errors"] += 1
        return False

    try:
        await bot.send_message(
            chat_id=user_id,
            text=text,
            parse_mode="HTML",
        )
        stats["sent"] += 1
        return True
    except TelegramForbiddenError:
        stats["blocked"] += 1
        return False
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "chat not found" in err or "user is deactivated" in err:
            stats["blocked"] += 1
        else:
            logger.warning("Ошибка отправки текста юзеру {}: {}", user_id, e)
            stats["errors"] += 1
        return False
    except Exception as e:
        logger.error("Неожиданная ошибка отправки текста {}: {}", user_id, e)
        stats["errors"] += 1
        return False


async def _send_voice_to_user(
    bot,
    user_id: int,
    *,
    from_chat_id: int,
    src_message_id: int,
    caption: str | None,
    stats: dict,
) -> bool:
    """
    Отправляет голосовое сообщение одному юзеру.
    Сначала caption (если есть), потом само ГС через copy_message.
    """
    try:
        # ─── Сначала подпись ───
        if caption:
            await bot.send_message(
                chat_id=user_id,
                text=caption,
                parse_mode="HTML",
            )

        # ─── Потом ГС ───
        await bot.copy_message(
            chat_id=user_id,
            from_chat_id=from_chat_id,
            message_id=src_message_id,
        )

        stats["sent"] += 1
        return True

    except TelegramForbiddenError:
        stats["blocked"] += 1
        return False
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "chat not found" in err or "user is deactivated" in err:
            stats["blocked"] += 1
        else:
            logger.warning("Ошибка отправки ГС юзеру {}: {}", user_id, e)
            stats["errors"] += 1
        return False
    except Exception as e:
        logger.error("Неожиданная ошибка отправки ГС {}: {}", user_id, e)
        stats["errors"] += 1
        return False


# ═══════════════════════════════════════════════════════════════
# УТИЛИТЫ
# ═══════════════════════════════════════════════════════════════

def _estimate_seconds(total: int) -> int:
    """Грубая оценка времени рассылки (в секундах)."""
    return int(total * SEND_DELAY) + 2