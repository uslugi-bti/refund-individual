"""
Хэндлеры ИИ-генерации: фото и видео.

Функционал:
  • 🤖 ИИ-генерация — открыть меню.
  • 📷 Сгенерировать фото — выбор типа дефекта, загрузка фото, генерация.
  • 🎬 Сгенерировать видео — загрузка фото, генерация.

Защита:
  • Проверка доступности ИИ (флаг + ключ).
  • Проверка баланса (цена услуги) ДО генерации.
  • Ограничение на размер файла (20 МБ).
  • Обработка ошибок (content policy, таймауты).

Логика списания:
  1. can_afford — проверка ДО генерации (чтобы не тратить деньги Google).
  2. Генерация.
  3. Списание — внутри ai_service ПОСЛЕ успеха.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import queries as q
from database.models import User, SERVICE_PHOTO, SERVICE_VIDEO
from keyboards.user_kb import (
    BTN_AI_GENERATION,
    CALLBACK_AI_MENU,
    CALLBACK_AI_PHOTO_START,
    CALLBACK_AI_VIDEO_START,
    CALLBACK_AI_DAMAGE_PREFIX,
    CALLBACK_AI_BACK_MENU,
    CALLBACK_AI_CANCEL,
    CALLBACK_EXAMPLES_MENU,
    CALLBACK_CREDITS_TOPUP,
    ai_menu_inline,
    ai_damage_types_inline,
    main_menu,
    topup_prompt_inline,
)
from services import credits_service, ai_service
from states.states import AIPhotoStates, AIVideoStates
from utils.ai_data import is_valid_damage, get_damage_label
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="ai_generation")


# ═══════════════════════════════════════════════════════════════
# ВСПОМОГАТЕЛЬНЫЕ
# ═══════════════════════════════════════════════════════════════

def _plural_credits(n: int) -> str:
    """1 кредит / 2 кредита / 5 кредитов."""
    n = abs(int(n))
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        return "кредит"
    if mod10 in (2, 3, 4) and mod100 not in (12, 13, 14):
        return "кредита"
    return "кредитов"


async def _check_ai_available(event, session: AsyncSession) -> bool:
    """
    Проверяет, доступна ли ИИ-генерация.
    Если нет — показывает сообщение и возвращает False.
    """
    if not ai_service.is_ai_enabled():
        text = (
            "🤖 <b>ИИ-генерация временно недоступна</b>\n\n"
            "Попробуйте позже или свяжитесь с администратором."
        )
        if isinstance(event, Message):
            await event.answer(text, parse_mode="HTML")
        else:
            await safe_answer(event, "ИИ-генерация недоступна", show_alert=True)
        return False
    return True


async def _send_ai_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    user: User,
    *,
    edit: bool = False,
) -> None:
    """Показывает меню ИИ-генерации."""
    price_photo = await credits_service.get_price(session, SERVICE_PHOTO)
    price_video = await credits_service.get_price(session, SERVICE_VIDEO)

    ok_photo, _ = await credits_service.can_afford(session, user, SERVICE_PHOTO)
    ok_video, _ = await credits_service.can_afford(session, user, SERVICE_VIDEO)

    def _price_line(price: int, ok: bool) -> str:
        if price <= 0:
            return "бесплатно"
        if not ok:
            return f"{price} {_plural_credits(price)} <i>(недостаточно)</i>"
        return f"{price} {_plural_credits(price)}"

    text = (
        "🤖 <b>ИИ-генерация</b>\n\n"
        "Выберите тип генерации:\n\n"
        f"📷 <b>Фото</b> — {_price_line(price_photo, ok_photo)}\n"
        f"🎬 <b>Видео</b> — {_price_line(price_video, ok_video)}\n\n"
        f"💰 Ваш баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>"
    )

    kb = ai_menu_inline()
    if not ok_photo or not ok_video:
        topup_kb = topup_prompt_inline()
        from aiogram.types import InlineKeyboardMarkup
        combined = list(kb.inline_keyboard) + list(topup_kb.inline_keyboard)
        kb = InlineKeyboardMarkup(inline_keyboard=combined)

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        if edit:
            await safe_edit_text(event.message, text, reply_markup=kb)
        else:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb)
        await safe_answer(event)


# ═══════════════════════════════════════════════════════════════
# ВХОД: «🤖 ИИ-генерация» (reply-кнопка)
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_AI_GENERATION)
async def cmd_ai_generation(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Открывает меню ИИ-генерации."""
    await state.clear()
    if not await _check_ai_available(message, session):
        return
    await _send_ai_menu(message, session, db_user, edit=False)


@router.callback_query(F.data == CALLBACK_AI_MENU)
async def cb_ai_menu(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Возврат в меню ИИ-генерации."""
    await state.clear()
    if not await _check_ai_available(cb, session):
        return
    await _send_ai_menu(cb, session, db_user, edit=True)


# ═══════════════════════════════════════════════════════════════
# ФОТО: ШАГ 1 — ВЫБОР ТИПА ДЕФЕКТА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_AI_PHOTO_START)
async def ai_photo_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Начинает генерацию фото: показывает выбор дефекта."""
    if not await _check_ai_available(cb, session):
        return

    price = await credits_service.get_price(session, SERVICE_PHOTO)
    ok, _ = await credits_service.can_afford(session, db_user, SERVICE_PHOTO)

    if not ok and price > 0:
        await safe_answer(
            cb,
            f"⚠️ Недостаточно кредитов. Нужно: {price} {_plural_credits(price)}",
            show_alert=True,
        )
        return

    await state.set_state(AIPhotoStates.choosing_damage)

    text = (
        "📷 <b>Генерация фото</b>\n\n"
        "Выберите тип дефекта:\n\n"
        "• 📦 <b>Дефект при транспортировке</b> — вмятина/скол на углу.\n"
        "• 🔥 <b>Дефект при перегреве</b> — копоть, оплавление.\n\n"
        "<i>Нет нужного дефекта? Напишите @manager_yurkov — мы добавим.</i>"
    )

    await safe_edit_text(cb.message, text, reply_markup=ai_damage_types_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ФОТО: ШАГ 2 — ВЫБОР ДЕФЕКТА → ЗАГРУЗКА ФОТО
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    AIPhotoStates.choosing_damage,
    F.data.startswith(CALLBACK_AI_DAMAGE_PREFIX),
)
async def ai_photo_choose_damage(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    """Юзер выбрал тип дефекта. Просим загрузить фото."""
    damage_type = cb.data[len(CALLBACK_AI_DAMAGE_PREFIX):]

    if not is_valid_damage(damage_type):
        await safe_answer(cb, "Неизвестный тип дефекта", show_alert=True)
        return

    await state.set_state(AIPhotoStates.waiting_photo)
    await state.update_data(damage_type=damage_type)

    label = get_damage_label(damage_type)
    text = (
        f"📷 <b>Генерация фото</b>\n"
        f"Дефект: <b>{label}</b>\n\n"
        f"📤 Отправьте <b>одно фото устройства</b> как документ.\n\n"
        f"• Форматы: JPG, PNG, WEBP\n"
        f"• Лимит: <b>20 МБ</b>\n\n"
        f"⚠️ Отправляйте файл как <b>документ</b> (скрепка → Файл), "
        f"чтобы Telegram не сжимал фото."
    )

    await safe_edit_text(cb.message, text)
    await safe_answer(cb)
    logger.info(
        "User {} начал генерацию фото (damage={})",
        db_user.id, damage_type,
    )


# ═══════════════════════════════════════════════════════════════
# ФОТО: ШАГ 3 — ПРИЁМ ФОТО → ГЕНЕРАЦИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(AIPhotoStates.waiting_photo, F.document)
async def ai_photo_receive(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Принимает фото, запускает генерацию."""
    doc = message.document

    # ─── Проверка типа ───
    mime = (doc.mime_type or "").lower()
    if not mime.startswith("image/"):
        await message.answer(
            "⚠️ Это не изображение. Отправьте JPG, PNG или WEBP.",
        )
        return

    # ─── Проверка размера ───
    max_bytes = settings.MAX_FILE_SIZE_DOC_MB * 1024 * 1024
    if (doc.file_size or 0) > max_bytes:
        size_mb = round((doc.file_size or 0) / (1024 * 1024), 1)
        await message.answer(
            f"⚠️ Файл слишком большой: <b>{size_mb} МБ</b>.\n"
            f"Максимум: <b>{settings.MAX_FILE_SIZE_DOC_MB} МБ</b>.",
            parse_mode="HTML",
        )
        return

    # ─── Проверка баланса (до генерации, чтобы не тратить деньги) ───
    price = await credits_service.get_price(session, SERVICE_PHOTO)
    ok, _ = await credits_service.can_afford(session, db_user, SERVICE_PHOTO)
    if not ok and price > 0:
        await message.answer(
            f"⚠️ <b>Недостаточно кредитов</b>\n\n"
            f"Генерация фото стоит: <b>{price} {_plural_credits(price)}</b>\n"
            f"💰 Ваш баланс: <b>{db_user.credits_balance} "
            f"{_plural_credits(db_user.credits_balance)}</b>",
            parse_mode="HTML",
            reply_markup=topup_prompt_inline(),
        )
        await state.clear()
        return

    data = await state.get_data()
    damage_type = data.get("damage_type", "transport")

    # ─── Скачиваем фото ───
    tmp_dir = Path(settings.TMP_DIR) / str(db_user.id)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(doc.file_name or "image.jpg").suffix.lower() or ".jpg"
    input_path = tmp_dir / f"ai_input_{uuid.uuid4().hex}{ext}"

    try:
        tg_file = await message.bot.get_file(doc.file_id)
        await message.bot.download_file(tg_file.file_path, destination=input_path)
    except Exception as e:
        logger.error("Не удалось скачать фото для ИИ: {}", e)
        await message.answer("❌ Не удалось скачать файл. Попробуйте ещё раз.")
        return

    # ─── Переводим в generating ───
    await state.set_state(AIPhotoStates.generating)

    progress = await message.answer(
        "⏳ <b>Генерация фото идёт…</b>\n\n"
        "Это может занять до <b>1 минуты</b>.\n"
        "Пожалуйста, подождите.",
        parse_mode="HTML",
    )

    try:
        success = await ai_service.generate_photo(
            bot=message.bot,
            session=session,
            user=db_user,
            input_image_path=input_path,
            damage_type=damage_type,
            chat_id=message.chat.id,
            progress_message_id=progress.message_id,
        )

        if success:
            await safe_delete(progress)
        else:
            await safe_edit_text(
                progress,
                "❌ <b>Не удалось сгенерировать фото</b>\n\n"
                "Попробуйте другое фото или повторите позже.\n"
                "Кредиты не списаны.",
            )

    except Exception as e:
        logger.exception("Ошибка генерации фото: {}", e)
        await safe_edit_text(
            progress,
            "❌ <b>Ошибка генерации</b>\n\n"
            "Кредиты не списаны. Попробуйте позже.",
        )

    finally:
        try:
            input_path.unlink(missing_ok=True)
        except Exception:
            pass
        await state.clear()


@router.message(AIPhotoStates.waiting_photo)
async def ai_photo_invalid(message: Message):
    """Ловит всё, кроме document, в состоянии waiting_photo."""
    await message.answer(
        "⚠️ Отправьте <b>файл как документ</b> (скрепка → Файл), "
        "а не фото из галереи.",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ВИДЕО: ШАГ 1 — ЗАГРУЗКА ФОТО
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_AI_VIDEO_START)
async def ai_video_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Начинает генерацию видео: просит загрузить фото."""
    if not await _check_ai_available(cb, session):
        return

    price = await credits_service.get_price(session, SERVICE_VIDEO)
    ok, _ = await credits_service.can_afford(session, db_user, SERVICE_VIDEO)

    if not ok and price > 0:
        await safe_answer(
            cb,
            f"⚠️ Недостаточно кредитов. Нужно: {price} {_plural_credits(price)}",
            show_alert=True,
        )
        return

    await state.set_state(AIVideoStates.waiting_photo)

    text = (
        "🎬 <b>Генерация видео</b>\n\n"
        "📤 Отправьте <b>одно фото устройства с дефектом</b> как документ.\n\n"
        "• Форматы: JPG, PNG, WEBP\n"
        "• Лимит: <b>20 МБ</b>\n\n"
        "⚠️ Отправляйте файл как <b>документ</b> (скрепка → Файл).\n"
        "📌 Видео будет длиться <b>8 секунд</b>, с аудио."
    )

    await safe_edit_text(cb.message, text)
    await safe_answer(cb)
    logger.info("User {} начал генерацию видео", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ВИДЕО: ШАГ 2 — ПРИЁМ ФОТО → ГЕНЕРАЦИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(AIVideoStates.waiting_photo, F.document)
async def ai_video_receive(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Принимает фото, запускает генерацию видео."""
    doc = message.document

    # ─── Проверка типа ───
    mime = (doc.mime_type or "").lower()
    if not mime.startswith("image/"):
        await message.answer(
            "⚠️ Это не изображение. Отправьте JPG, PNG или WEBP.",
        )
        return

    # ─── Проверка размера ───
    max_bytes = settings.MAX_FILE_SIZE_DOC_MB * 1024 * 1024
    if (doc.file_size or 0) > max_bytes:
        size_mb = round((doc.file_size or 0) / (1024 * 1024), 1)
        await message.answer(
            f"⚠️ Файл слишком большой: <b>{size_mb} МБ</b>.\n"
            f"Максимум: <b>{settings.MAX_FILE_SIZE_DOC_MB} МБ</b>.",
            parse_mode="HTML",
        )
        return

    # ─── Проверка баланса (до генерации) ───
    price = await credits_service.get_price(session, SERVICE_VIDEO)
    ok, _ = await credits_service.can_afford(session, db_user, SERVICE_VIDEO)
    if not ok and price > 0:
        await message.answer(
            f"⚠️ <b>Недостаточно кредитов</b>\n\n"
            f"Генерация видео стоит: <b>{price} {_plural_credits(price)}</b>\n"
            f"💰 Ваш баланс: <b>{db_user.credits_balance} "
            f"{_plural_credits(db_user.credits_balance)}</b>",
            parse_mode="HTML",
            reply_markup=topup_prompt_inline(),
        )
        await state.clear()
        return

    # ─── Скачиваем фото ───
    tmp_dir = Path(settings.TMP_DIR) / str(db_user.id)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(doc.file_name or "image.jpg").suffix.lower() or ".jpg"
    input_path = tmp_dir / f"ai_input_{uuid.uuid4().hex}{ext}"

    try:
        tg_file = await message.bot.get_file(doc.file_id)
        await message.bot.download_file(tg_file.file_path, destination=input_path)
    except Exception as e:
        logger.error("Не удалось скачать фото для видео: {}", e)
        await message.answer("❌ Не удалось скачать файл. Попробуйте ещё раз.")
        return

    # ─── Переводим в generating ───
    await state.set_state(AIVideoStates.generating)

    progress = await message.answer(
        "⏳ <b>Генерация видео идёт…</b>\n\n"
        "Это может занять до <b>3 минут</b>.\n"
        "Пожалуйста, не закрывайте чат и подождите.",
        parse_mode="HTML",
    )

    try:
        success = await ai_service.generate_video(
            bot=message.bot,
            session=session,
            user=db_user,
            input_image_path=input_path,
            chat_id=message.chat.id,
            progress_message_id=progress.message_id,
        )

        if success:
            await safe_delete(progress)
        else:
            await safe_edit_text(
                progress,
                "❌ <b>Не удалось сгенерировать видео</b>\n\n"
                "Попробуйте другое фото или повторите позже.\n"
                "Кредиты не списаны.",
            )

    except Exception as e:
        logger.exception("Ошибка генерации видео: {}", e)
        await safe_edit_text(
            progress,
            "❌ <b>Ошибка генерации</b>\n\n"
            "Кредиты не списаны. Попробуйте позже.",
        )

    finally:
        try:
            input_path.unlink(missing_ok=True)
        except Exception:
            pass
        await state.clear()


@router.message(AIVideoStates.waiting_photo)
async def ai_video_invalid(message: Message):
    """Ловит всё, кроме document, в состоянии waiting_photo."""
    await message.answer(
        "⚠️ Отправьте <b>файл как документ</b> (скрепка → Файл), "
        "а не фото из галереи.",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_AI_CANCEL)
async def ai_cancel(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """Отменяет генерацию."""
    await state.clear()
    await safe_edit_text(cb.message, "❌ Генерация отменена.")
    await safe_answer(cb)


@router.callback_query(F.data == CALLBACK_AI_BACK_MENU)
async def ai_back_menu(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Возврат в главное меню."""
    await state.clear()
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.message.answer("🏠 Главное меню:", reply_markup=main_menu())
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(AIPhotoStates, AIVideoStates))
async def ai_cancel_cmd(message: Message, state: FSMContext):
    """Отмена по команде /cancel."""
    await state.clear()
    await message.answer("❌ Генерация отменена.")

# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ (ОБНОВЛЁННАЯ ВЕРСИЯ)
# ═══════════════════════════════════════════════════════════════

async def _send_ai_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    user: User,
    *,
    edit: bool = False,
) -> None:
    """Показывает меню ИИ-генерации."""
    price_photo = await credits_service.get_price(session, SERVICE_PHOTO)
    price_video = await credits_service.get_price(session, SERVICE_VIDEO)

    ok_photo, _ = await credits_service.can_afford(session, user, SERVICE_PHOTO)
    ok_video, _ = await credits_service.can_afford(session, user, SERVICE_VIDEO)

    def _price_line(price: int, ok: bool) -> str:
        if price <= 0:
            return "бесплатно"
        if not ok:
            return f"{price} {_plural_credits(price)} <i>(недостаточно)</i>"
        return f"{price} {_plural_credits(price)}"

    text = (
        "🤖 <b>ИИ-генерация</b>\n\n"
        "Выберите тип генерации:\n\n"
        f"📷 <b>Фото</b> — {_price_line(price_photo, ok_photo)}\n"
        f"🎬 <b>Видео</b> — {_price_line(price_video, ok_video)}\n\n"
        f"💰 Ваш баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>"
    )

    # ─── Собираем клавиатуру: 2 кнопки генерации + Примеры + Пополнить (если надо) ───
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(
            text="📷 Сгенерировать фото",
            callback_data=CALLBACK_AI_PHOTO_START,
        )],
        [InlineKeyboardButton(
            text="🎬 Сгенерировать видео",
            callback_data=CALLBACK_AI_VIDEO_START,
        )],
        [InlineKeyboardButton(
            text="📸 Примеры работ",
            callback_data=CALLBACK_EXAMPLES_MENU,
        )],
    ]

    # Если не хватает средств — добавляем кнопку «Пополнить»
    if not ok_photo or not ok_video:
        rows.append([InlineKeyboardButton(
            text="💳 Пополнить баланс",
            callback_data=CALLBACK_CREDITS_TOPUP,
        )])

    rows.append([InlineKeyboardButton(
        text="⬅️ Назад в меню",
        callback_data=CALLBACK_AI_BACK_MENU,
    )])

    kb = InlineKeyboardMarkup(inline_keyboard=rows)

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        if edit:
            await safe_edit_text(event.message, text, reply_markup=kb)
        else:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb)
        await safe_answer(event)


# ═══════════════════════════════════════════════════════════════
# ОБРАБОТЧИК: ПЕРЕХОД В ПРИМЕРЫ РАБОТ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_EXAMPLES_MENU)
async def cb_examples_from_ai(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """
    Перенаправление на раздел «Примеры работ».
    Вызывается из ИИ-меню.
    """
    from handlers.examples import cmd_examples

    await state.clear()
    await safe_answer(cb)
    # Отправляем как новое сообщение (чтобы не ломать текущее)
    await cmd_examples(
        message=cb.message,
        state=state,
        session=session,
        db_user=db_user,
    )