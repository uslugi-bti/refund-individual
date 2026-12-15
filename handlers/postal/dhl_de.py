"""
DHL DE — генерация почтового чека (Einlieferungsbeleg).

FSM-диалог:
  1.  Выбор Poststation (шаблон / ручной ввод).
  2.  Ввод даты (ДД.ММ.ГГГГ).
  3.  Ввод времени (ЧЧ:ММ).
  4.  Ввод Sendungsnummer (или автогенерация).
  5.  Выбор тарифа (список / ручной ввод).
  6.  Подтверждение → копирование промпта / генерация.

USt.ID — константа (DHL_UST_ID), в FSM не участвует.

Списание кредитов:
  • Списываем ПОСЛЕ успешной генерации.
  • Если генерация упала — кредиты НЕ списываются.
  • Если пользователю не понравилось — это его проблема, кредиты не возвращаем.
"""

from __future__ import annotations

from datetime import datetime

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User, SERVICE_POSTAL
from keyboards.user_kb import (
    CALLBACK_POSTAL_POSTSTATION_PREFIX,
    CALLBACK_POSTAL_TARIFF_PREFIX,
    CALLBACK_POSTAL_COPY_PROMPT,
    CALLBACK_POSTAL_GENERATE,
    CALLBACK_POSTAL_REGENERATE,
    CALLBACK_POSTAL_NEW,
    CALLBACK_POSTAL_BACK_MENU,
    CALLBACK_POSTAL_EDIT_FIELD_PREFIX,
    postal_poststation_inline,
    postal_tariffs_inline,
    postal_confirm_inline,
    postal_result_inline,
    main_menu,
    build_postal_prompt,
)
from services import credits_service, postal_service
from states.states import PostalStates
from utils.logger import logger
from utils.postal_data import (
    get_poststation_by_code,
    get_dhl_tariff_label,
    is_valid_dhl_tariff,
    is_valid_sendungsnummer,
    is_valid_date,
    is_valid_time,
)
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="postal_dhl_de")


# ═══════════════════════════════════════════════════════════════
# СТАРТ FSM
# ═══════════════════════════════════════════════════════════════

async def begin_dhl_de(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная точка входа из entry.py."""
    await state.clear()
    await state.set_state(PostalStates.choosing_poststation)

    text = (
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 1 из 5:</b> Выберите отделение DHL (Poststation).\n\n"
        "<i>Poststation — это место, где был сдан чек. "
        "Адрес печатается на чеке. USt.ID — константа Deutsche Post AG.</i>"
    )

    await cb.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=postal_poststation_inline(),
    )
    await safe_answer(cb)
    logger.info("User {} начал генерацию DHL DE", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: POSTSTATION
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PostalStates.choosing_poststation,
    F.data.startswith(CALLBACK_POSTAL_POSTSTATION_PREFIX),
)
async def choose_poststation(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    """Юзер выбрал Poststation из шаблона или решил ввести вручную."""
    code = cb.data[len(CALLBACK_POSTAL_POSTSTATION_PREFIX):]

    # ─── Ручной ввод ───
    if code == "manual":
        await state.update_data(poststation_address=None)
        await state.set_state(PostalStates.entering_address)

        await safe_edit_text(
            cb.message,
            "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
            "<b>Введите адрес отделения DHL</b>\n\n"
            "Формат: <b>одна строка, через запятую</b>.\n\n"
            "Пример:\n"
            "<code>Tangstedter Landstraße 400, 22417 Hamburg</code>",
        )
        await safe_answer(cb)
        return

    # ─── Из шаблона ───
    ps = get_poststation_by_code(code)
    if ps is None:
        await safe_answer(cb, "Poststation не найдена", show_alert=True)
        return

    await state.update_data(poststation_address=ps["address"])

    await _ask_date(cb, state, db_user)
    await safe_answer(cb)


@router.message(PostalStates.entering_address)
async def enter_address(
    message: Message,
    state: FSMContext,
    db_user: User,
):
    """Принимает адрес отделения (одна строка, через запятую)."""
    raw = (message.text or "").strip()

    if len(raw) < 10 or "," not in raw:
        await message.answer(
            "⚠️ Адрес должен быть в формате:\n"
            "<code>Улица дом, индекс город</code>\n\n"
            "Пример: <code>Tangstedter Landstraße 400, 22417 Hamburg</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(poststation_address=raw)

    await _ask_date_msg(message, state, db_user)


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: ДАТА
# ═══════════════════════════════════════════════════════════════

async def _ask_date(cb: CallbackQuery, state: FSMContext, db_user: User):
    await state.set_state(PostalStates.entering_date)
    today = datetime.now().strftime("%d.%m.%Y")
    await safe_edit_text(
        cb.message,
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 2 из 5:</b> Введите дату.\n\n"
        f"Формат: <b>ДД.ММ.ГГГГ</b>.\n"
        f"Например: <code>{today}</code>",
    )


async def _ask_date_msg(message: Message, state: FSMContext, db_user: User):
    await state.set_state(PostalStates.entering_date)
    today = datetime.now().strftime("%d.%m.%Y")
    await message.answer(
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 2 из 5:</b> Введите дату.\n\n"
        f"Формат: <b>ДД.ММ.ГГГГ</b>.\n"
        f"Например: <code>{today}</code>",
        parse_mode="HTML",
    )


@router.message(PostalStates.entering_date)
async def enter_date(
    message: Message,
    state: FSMContext,
):
    raw = (message.text or "").strip()

    if not is_valid_date(raw):
        await message.answer(
            "⚠️ Неверный формат даты.\n\n"
            "Формат: <b>ДД.ММ.ГГГГ</b>.\n"
            "Например: <code>25.10.2025</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(date_str=raw)

    # Теперь время
    await state.set_state(PostalStates.entering_time)
    now = datetime.now().strftime("%H:%M")
    await message.answer(
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 3 из 5:</b> Введите время.\n\n"
        "Формат: <b>ЧЧ:ММ</b>.\n"
        f"Например: <code>{now}</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ВРЕМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(PostalStates.entering_time)
async def enter_time(
    message: Message,
    state: FSMContext,
):
    raw = (message.text or "").strip()

    if not is_valid_time(raw):
        await message.answer(
            "⚠️ Неверный формат времени.\n\n"
            "Формат: <b>ЧЧ:ММ</b>.\n"
            "Например: <code>14:53</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(time_str=raw)

    # Теперь Sendungsnummer
    await state.set_state(PostalStates.entering_sendungsnummer)
    await message.answer(
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 4 из 5:</b> Sendungsnummer.\n\n"
        "Введите 12-значный номер <b>или</b> нажмите кнопку ниже "
        "для автогенерации.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎲 Сгенерировать автоматически",
                    callback_data="postal:gen_sendungsnummer",
                ),
            ],
        ]),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: SENDUNGSNUMMER
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "postal:gen_sendungsnummer")
async def cb_gen_sendungsnummer(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Автогенерация Sendungsnummer."""
    num = postal_service.generate_sendungsnummer()
    await state.update_data(sendungsnummer=num)

    await safe_answer(cb, f"Сгенерировано: {num}")

    # Переходим к тарифу
    await _ask_tariff(cb, state)
    await safe_answer(cb)


@router.message(PostalStates.entering_sendungsnummer)
async def enter_sendungsnummer(
    message: Message,
    state: FSMContext,
):
    raw = (message.text or "").strip().replace(" ", "")

    if not is_valid_sendungsnummer(raw):
        await message.answer(
            "⚠️ Неверный формат Sendungsnummer.\n\n"
            "Нужно <b>12 цифр</b> (или 20).\n"
            "Например: <code>829683342083</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(sendungsnummer=raw)

    # Переходим к тарифу
    await state.set_state(PostalStates.choosing_tariff)
    await message.answer(
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 5 из 5:</b> Выберите тариф.\n\n"
        "<i>Тариф — это услуга, которую выбрал отправитель "
        "(строка под Sendungsnummer).</i>",
        parse_mode="HTML",
        reply_markup=postal_tariffs_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТАРИФ
# ═══════════════════════════════════════════════════════════════

async def _ask_tariff(cb: CallbackQuery, state: FSMContext):
    await state.set_state(PostalStates.choosing_tariff)
    await safe_edit_text(
        cb.message,
        "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
        "<b>Шаг 5 из 5:</b> Выберите тариф.\n\n"
        "<i>Тариф — это услуга, которую выбрал отправитель "
        "(строка под Sendungsnummer).</i>",
        reply_markup=postal_tariffs_inline(),
    )


@router.callback_query(
    PostalStates.choosing_tariff,
    F.data.startswith(CALLBACK_POSTAL_TARIFF_PREFIX),
)
async def choose_tariff(
    cb: CallbackQuery,
    state: FSMContext,
):
    code = cb.data[len(CALLBACK_POSTAL_TARIFF_PREFIX):]

    # ─── Ручной ввод ───
    if code == "manual":
        await state.set_state(PostalStates.entering_tariff_manual)
        await safe_edit_text(
            cb.message,
            "📮 <b>DHL Германия — Einlieferungsbeleg</b>\n\n"
            "<b>Введите тариф вручную</b>\n\n"
            "Пример: <code>GK - MKB Basis NK Import</code>",
        )
        await safe_answer(cb)
        return

    # ─── Из списка ───
    if not is_valid_dhl_tariff(code):
        await safe_answer(cb, "Неизвестный тариф", show_alert=True)
        return

    label = get_dhl_tariff_label(code)
    await state.update_data(tariff=label)

    await _show_confirm(cb, state)
    await safe_answer(cb)


@router.message(PostalStates.entering_tariff_manual)
async def enter_tariff_manual(
    message: Message,
    state: FSMContext,
):
    raw = (message.text or "").strip()

    if not raw or len(raw) > 100:
        await message.answer(
            "⚠️ Тариф должен быть непустым и не длиннее 100 символов."
        )
        return

    await state.update_data(tariff=raw)

    # Показываем подтверждение
    data = await state.get_data()
    await state.set_state(PostalStates.confirming)
    await message.answer(
        _build_confirm_text(data),
        parse_mode="HTML",
        reply_markup=postal_confirm_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ПОДТВЕРЖДЕНИЕ
# ═══════════════════════════════════════════════════════════════

def _build_confirm_text(data: dict) -> str:
    """Текст экрана подтверждения."""
    address = data.get("poststation_address", "—")
    tariff = data.get("tariff", "—")
    return (
        "📮 <b>Проверьте данные</b>\n\n"
        f"🏢 <b>Poststation:</b>\n  {address}\n\n"
        f"📅 <b>Дата:</b> {data.get('date_str', '—')}\n"
        f"🕒 <b>Время:</b> {data.get('time_str', '—')} Uhr\n"
        f"📦 <b>Sendungsnummer:</b> <code>{data.get('sendungsnummer', '—')}</code>\n"
        f"🚚 <b>Тариф:</b> {tariff}\n\n"
        "Всё верно?"
    )


async def _show_confirm(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(PostalStates.confirming)
    await safe_edit_text(
        cb.message,
        _build_confirm_text(data),
        reply_markup=postal_confirm_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# РЕДАКТИРОВАНИЕ ОТДЕЛЬНЫХ ПОЛЕЙ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PostalStates.confirming,
    F.data.startswith(CALLBACK_POSTAL_EDIT_FIELD_PREFIX),
)
async def edit_field(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Позволяет изменить одно конкретное поле."""
    field = cb.data[len(CALLBACK_POSTAL_EDIT_FIELD_PREFIX):]

    if field == "date":
        await state.set_state(PostalStates.entering_date)
        await safe_edit_text(
            cb.message,
            "📅 <b>Введите новую дату</b>\n\n"
            "Формат: <b>ДД.ММ.ГГГГ</b>.",
        )
    elif field == "time":
        await state.set_state(PostalStates.entering_time)
        await safe_edit_text(
            cb.message,
            "🕒 <b>Введите новое время</b>\n\n"
            "Формат: <b>ЧЧ:ММ</b>.",
        )
    elif field == "sendungsnummer":
        await state.set_state(PostalStates.entering_sendungsnummer)
        await safe_edit_text(
            cb.message,
            "📦 <b>Введите новый Sendungsnummer</b>\n\n"
            "12 цифр или автогенерация.",
        )
    elif field == "tariff":
        await state.set_state(PostalStates.choosing_tariff)
        await safe_edit_text(
            cb.message,
            "🚚 <b>Выберите тариф</b>",
            reply_markup=postal_tariffs_inline(),
        )
    elif field == "poststation":
        await state.set_state(PostalStates.choosing_poststation)
        await safe_edit_text(
            cb.message,
            "🏢 <b>Выберите Poststation</b>",
            reply_markup=postal_poststation_inline(),
        )
    else:
        await safe_answer(cb, "Неизвестное поле", show_alert=True)
        return

    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# КОПИРОВАНИЕ ПРОМПТА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POSTAL_COPY_PROMPT)
async def copy_prompt(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Показывает текст промпта для копирования."""
    data = await state.get_data()
    prompt = build_postal_prompt(
        date_str=data.get("date_str", ""),
        time_str=data.get("time_str", ""),
        receipt_id=postal_service.generate_receipt_id(),
        sendungsnummer=data.get("sendungsnummer", ""),
        tariff=data.get("tariff", ""),
        poststation_address=data.get("poststation_address", ""),
    )

    await cb.message.answer(
        "📋 <b>Промпт для копирования</b>\n\n"
        "Скопируйте текст ниже и вставьте в Google/fal.ai "
        "(если хотите сгенерировать вручную):\n\n"
        f"<pre>{prompt}</pre>",
        parse_mode="HTML",
    )
    await safe_answer(cb, "Промпт отправлен")


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POSTAL_GENERATE)
async def generate(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    """
    Генерирует чек через fal.ai.

    Кредиты списываются ТОЛЬКО после успешной генерации.
    """
    data = await state.get_data()

    # ─── Проверяем, что все данные на месте ───
    required = ("date_str", "time_str", "sendungsnummer", "tariff",
                "poststation_address")
    for field in required:
        if not data.get(field):
            await safe_answer(cb, f"Не хватает поля: {field}", show_alert=True)
            return

    # ─── Проверяем, хватает ли кредитов (без списания) ───
    ok, source = await credits_service.can_afford(session, db_user, SERVICE_POSTAL)
    if not ok:
        await credits_service.consume_or_fail(cb, session, db_user, SERVICE_POSTAL)
        return

    # ─── Меняем сообщение на «генерация…» ───
    await state.set_state(PostalStates.generating)
    await safe_edit_text(
        cb.message,
        "⏳ <b>Генерация чека…</b>\n\n"
        "Это может занять <b>от 30 секунд до 2 минут</b>.\n"
        "Пожалуйста, подождите.",
    )
    await safe_answer(cb, "🎨 Генерация запущена")

    # ─── Генерация ───
    try:
        result_path = await postal_service.generate_postal_receipt(
            session=session,
            user=db_user,
            date_str=data["date_str"],
            time_str=data["time_str"],
            receipt_id=postal_service.generate_receipt_id(),
            sendungsnummer=data["sendungsnummer"],
            tariff=data["tariff"],
            poststation_address=data["poststation_address"],
        )
    except Exception as e:
        logger.exception("Ошибка генерации почтового чека: {}", e)
        result_path = None

    # ─── Ошибка — кредиты НЕ списываем, показываем ошибку ───
    if result_path is None or not result_path.is_file():
        await state.set_state(PostalStates.confirming)
        await safe_edit_text(
            cb.message,
            "❌ <b>Не удалось сгенерировать чек</b>\n\n"
            "Кредиты <b>не списаны</b>. Попробуйте ещё раз.",
            reply_markup=postal_confirm_inline(),
        )
        return

    # ─── Успех — ТЕПЕРЬ списываем кредиты ───
    credits_ok, source_used = await credits_service.check_and_consume(
        session, db_user, SERVICE_POSTAL
    )
    if not credits_ok:
        # Это возможно только если баланс изменился во время генерации.
        logger.warning(
            "Генерация успешна, но не удалось списать кредиты user_id={}",
            db_user.id,
        )
    await session.commit()

    # ─── Отправляем файл ───
    try:
        await cb.message.answer_document(
            document=FSInputFile(str(result_path), filename="dhl_receipt.png"),
            caption=(
                "📮 <b>Чек готов</b>\n\n"
                f"📦 Sendungsnummer: <code>{data['sendungsnummer']}</code>"
            ),
            parse_mode="HTML",
            reply_markup=postal_result_inline(),
        )
    except Exception as e:
        logger.exception("Не удалось отправить чек: {}", e)
        await cb.message.answer(
            "⚠️ Чек сгенерирован, но не удалось его отправить. Попробуйте ещё раз.",
        )
    finally:
        try:
            result_path.unlink(missing_ok=True)
        except Exception:
            pass

    await state.set_state(PostalStates.confirming)
    logger.info(
        "User {} успешно сгенерировал DHL DE чек (sendungsnummer={})",
        db_user.id, data["sendungsnummer"],
    )


# ═══════════════════════════════════════════════════════════════
# ПОВТОР / НОВЫЙ ЧЕК / В МЕНЮ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POSTAL_REGENERATE)
async def regenerate(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Генерирует заново с теми же данными."""
    await safe_answer(cb, "🔄 Открываю подтверждение")
    data = await state.get_data()
    await state.set_state(PostalStates.confirming)
    await cb.message.answer(
        _build_confirm_text(data),
        parse_mode="HTML",
        reply_markup=postal_confirm_inline(),
    )


@router.callback_query(F.data == CALLBACK_POSTAL_NEW)
async def new_receipt(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    """Начинает новый чек с нуля."""
    await safe_answer(cb)
    await begin_dhl_de(cb, state, db_user)


@router.callback_query(F.data == CALLBACK_POSTAL_BACK_MENU)
async def back_to_menu(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Возврат в главное меню."""
    await state.clear()
    await safe_answer(cb)
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.message.answer(
        "🏠 Главное меню:",
        reply_markup=main_menu(),
    )


# ═══════════════════════════════════════════════════════════════
# ЗАЩИТА: во время генерации
# ═══════════════════════════════════════════════════════════════

@router.message(PostalStates.generating)
async def during_generation(
    message: Message,
):
    """Пока идёт генерация — просим подождать."""
    await message.answer(
        "⏳ <b>Генерация уже идёт…</b>\n\n"
        "Пожалуйста, дождитесь результата.",
        parse_mode="HTML",
    )