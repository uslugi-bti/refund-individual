"""
Полис Германии — FSM-анкета + генерация PDF (fake) + создание заявки (legit).

Один и тот же FSM для legit и fake, разница только в финале:
  • FAKE  → сразу рендерим PDF и отправляем.
  • LEGIT → создаём заявку в БД, списываем лимит, уведомляем админа.

Вся логика рендера (substitutions, erzählung, payload) вынесена
в handlers/policies/renderer.py.

Фикс бага «кредиты не списываются»:
  • Списание фиксируется (session.commit) ДО отправки файла юзеру.
  • Если рендер PDF упал — rollback (кредиты не тронуты).
  • Если отправка файла упала — кредиты возвращаются (kind='refund').
  • В legit_submit порядок уже правильный (commit до notify) — не менялся.
"""

from __future__ import annotations

import json
import random
import re
from datetime import date
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    FSInputFile,
)
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import queries as q
from database.models import User, SERVICE_POLICY
from keyboards.user_kb import (
    CALLBACK_POLICY_GENDER_PREFIX,
    CALLBACK_POLICY_CONFIRM_RENDER,
    CALLBACK_POLICY_CONFIRM_SUBMIT,
    CALLBACK_POLICY_CANCEL,
    policy_gender_inline,
    policy_preview_fake_inline,
    policy_preview_legit_inline,
)
from services.pdf_render import render_receipt_pdf
from services.refund_service import refund_for_resource, refund_message
from services import credits_service
from states.states import PolicyStates
from utils.logger import logger
from utils.policy_data import (
    resolve_province_slug,
    get_province_display_name,
    parse_police_address,
)
from utils.policy_generators import (
    format_iso_date,
    parse_german_date_safe,
)
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete

from handlers.policies.renderer import (
    build_substitutions,
    build_payload_for_legit,
)


router = Router(name="policies_germany")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

GERMANY_DIR = (
    Path(__file__).resolve().parents[2] / "assets" / "policies" / "germany"
)
TEMPLATE_PATH = GERMANY_DIR / "template.html"
EXPORT_DIR = Path(settings.EXPORT_DIR) / "policies"


# ═══════════════════════════════════════════════════════════════
# ВХОД: начало анкеты Германии
# ═══════════════════════════════════════════════════════════════

async def begin_germany(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция — старт анкеты Германии."""
    await state.set_state(PolicyStates.name)

    text = (
        "🇩🇪 <b>Полис — Германия</b>\n\n"
        "🧾 Шаг <b>1 из 16</b>\n\n"
        "Введите <b>ФИО потерпевшего</b>.\n\n"
        "Пример: <code>Valeriia Oleksiiovets</code>"
    )
    await safe_edit_text(cb.message, text)
    await safe_answer(cb)
    logger.info("User {} начал анкету полиса (Германия)", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ФИО
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами (или больше).\n"
            "Пример: <code>Valeriia Oleksiiovets</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(PolicyStates.gender)
    await message.answer(
        "✅ ФИО сохранено.\n\n"
        "🧾 Шаг <b>2 из 16</b>\n\n"
        "Выберите <b>пол</b>:",
        parse_mode="HTML",
        reply_markup=policy_gender_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: ПОЛ (inline)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PolicyStates.gender,
    F.data.startswith(CALLBACK_POLICY_GENDER_PREFIX),
)
async def step_gender(cb: CallbackQuery, state: FSMContext):
    raw = cb.data[len(CALLBACK_POLICY_GENDER_PREFIX):]  # 'm' | 'w'
    if raw not in ("m", "w"):
        await safe_answer(cb, "Неверный пол", show_alert=True)
        return

    gender = raw.upper()  # 'M' | 'W'
    await state.update_data(gender=gender)
    await state.set_state(PolicyStates.birth_date)

    await safe_edit_text(
        cb.message,
        "✅ Пол сохранён.\n\n"
        "🧾 Шаг <b>3 из 16</b>\n\n"
        "Введите <b>дату рождения</b> в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>15.08.1995</code>",
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ДАТА РОЖДЕНИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.birth_date)
async def step_birth_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    d = parse_german_date_safe(raw)
    if d is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>15.08.1995</code>",
        )
        return

    today = date.today()
    if d > today:
        await message.answer("⚠️ Дата рождения не может быть в будущем.")
        return
    if today.year - d.year > 100:
        await message.answer("⚠️ Слишком старая дата. Проверьте.")
        return

    await state.update_data(birth_date=d.isoformat())
    await state.set_state(PolicyStates.address)
    await message.answer(
        "✅ Дата рождения сохранена.\n\n"
        "🧾 Шаг <b>4 из 16</b>\n\n"
        "Введите <b>адрес проживания потерпевшего</b> одной строкой.\n\n"
        "Пример: <code>Saelhuysen 13, 47509 Rheurdt</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: АДРЕС ПРОЖИВАНИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.address)
async def step_address(message: Message, state: FSMContext):
    address = (message.text or "").strip()
    if len(address) < 5:
        await message.answer("⚠️ Слишком короткий адрес.")
        return

    await state.update_data(address=address)
    await state.set_state(PolicyStates.police_address)
    await message.answer(
        "✅ Адрес сохранён.\n\n"
        "🧾 Шаг <b>5 из 16</b>\n\n"
        "Введите <b>адрес ближайшего полицейского участка</b>.\n\n"
        "📋 <b>Скопируйте этот запрос в Google:</b>\n"
        f"<code>Информация о ближайшем полицейском участке к адресу {address}. "
        "Выдать в формате \"Улица дом, почтовый индекс, нас пункт, провинция, "
        "номер телефона\" через запятую на немецком языке</code>\n\n"
        "Пример ответа:\n"
        "<code>Hauptstraße 39, 47509, Rheurdt, Nordrhein-Westfalen, +49 2845 6688</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: АДРЕС ПОЛИЦЕЙСКОГО УЧАСТКА
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.police_address)
async def step_police_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_police_address(raw)

    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно <b>5 частей</b> через запятую:\n"
            "<code>улица дом, индекс, город, провинция, телефон</code>\n\n"
            "Пример:\n"
            "<code>Hauptstraße 39, 47509, Rheurdt, Nordrhein-Westfalen, +49 2845 6688</code>",
            parse_mode="HTML",
        )
        return

    street, zip_code, city, province, phone = parsed
    province_slug = resolve_province_slug(province)

    await state.update_data(
        police_street=street,
        police_zip=zip_code,
        police_city=city,
        police_province=province,
        police_province_slug=province_slug,
        police_phone=phone,
    )

    await state.set_state(PolicyStates.tracking_number)
    await message.answer(
        f"✅ Полицейский участок сохранён.\n"
        f"<i>Провинция: {get_province_display_name(province_slug)}</i>\n\n"
        "🧾 Шаг <b>6 из 16</b>\n\n"
        "Введите <b>трек-номер посылки</b>.\n\n"
        "Пример: <code>00340434785830427875</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТРЕК-НОМЕР
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.tracking_number)
async def step_tracking(message: Message, state: FSMContext):
    tracking = (message.text or "").strip().replace(" ", "")
    if len(tracking) < 8 or len(tracking) > 40:
        await message.answer("⚠️ Трек-номер должен быть от 8 до 40 символов.")
        return

    await state.update_data(tracking_number=tracking)
    await state.set_state(PolicyStates.order_number)
    await message.answer(
        "✅ Трек-номер сохранён.\n\n"
        "🧾 Шаг <b>7 из 16</b>\n\n"
        "Введите <b>номер заказа</b> (Bestellnummer).\n\n"
        "📋 <i>Возьмите его из чека, который вы уже сгенерировали — "
        "там он указан как «Order Number» или «Bestellnummer».</i>\n\n"
        "Пример: <code>D152421</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: НОМЕР ЗАКАЗА
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.order_number)
async def step_order_number(message: Message, state: FSMContext):
    order_number = (message.text or "").strip()
    if not _is_valid_order_number(order_number):
        await message.answer(
            "⚠️ Номер заказа — от 4 до 30 символов (буквы, цифры, дефис).\n"
            "Пример: <code>D152421</code>",
        )
        return

    await state.update_data(order_number=order_number)
    await state.set_state(PolicyStates.product_name)
    await message.answer(
        "✅ Номер заказа сохранён.\n\n"
        "🧾 Шаг <b>8 из 16</b>\n\n"
        "Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>Dreame Z30 Pro Aqua-A Stielstaubsauger mit "
        "Nassreinigungsfunktion</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: НАЗВАНИЕ ТОВАРА
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.product_name)
async def step_product_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if len(name) < 3 or len(name) > 300:
        await message.answer("⚠️ Длина названия: от 3 до 300 символов.")
        return

    await state.update_data(product_name=name)
    await state.set_state(PolicyStates.product_category)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "🧾 Шаг <b>9 из 16</b>\n\n"
        "Введите <b>категорию товара</b> (Artikel).\n\n"
        "Пример: <code>Stielstaubsauger</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: КАТЕГОРИЯ (ARTIKEL)
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.product_category)
async def step_category(message: Message, state: FSMContext):
    category = (message.text or "").strip()
    if len(category) < 2 or len(category) > 100:
        await message.answer("⚠️ Длина: 2–100 символов.")
        return

    await state.update_data(product_category=category)
    await state.set_state(PolicyStates.product_brand)
    await message.answer(
        "✅ Категория сохранена.\n\n"
        "🧾 Шаг <b>10 из 16</b>\n\n"
        "Введите <b>бренд</b> (Marke).\n\n"
        "Пример: <code>DREAME</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: БРЕНД (MARKE)
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.product_brand)
async def step_brand(message: Message, state: FSMContext):
    brand = (message.text or "").strip()
    if len(brand) < 2 or len(brand) > 100:
        await message.answer("⚠️ Длина: 2–100 символов.")
        return

    await state.update_data(product_brand=brand)
    await state.set_state(PolicyStates.product_model)
    await message.answer(
        "✅ Бренд сохранён.\n\n"
        "🧾 Шаг <b>11 из 16</b>\n\n"
        "Введите <b>модель</b> товара.\n\n"
        "Пример: <code>Z30 Pro</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: МОДЕЛЬ (MODELL)
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.product_model)
async def step_model(message: Message, state: FSMContext):
    model = (message.text or "").strip()
    if len(model) < 1 or len(model) > 100:
        await message.answer("⚠️ Длина: 1–100 символов.")
        return

    await state.update_data(product_model=model)
    await state.set_state(PolicyStates.product_color)
    await message.answer(
        "✅ Модель сохранена.\n\n"
        "🧾 Шаг <b>12 из 16</b>\n\n"
        "Введите <b>цвет</b> товара.\n\n"
        "Пример: <code>Aqua-A</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: ЦВЕТ (FARBE)
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.product_color)
async def step_color(message: Message, state: FSMContext):
    color = (message.text or "").strip()
    if len(color) < 1 or len(color) > 60:
        await message.answer("⚠️ Длина: 1–60 символов.")
        return

    await state.update_data(product_color=color)
    await state.set_state(PolicyStates.product_value)
    await message.answer(
        "✅ Цвет сохранён.\n\n"
        "🧾 Шаг <b>13 из 16</b>\n\n"
        "Введите <b>стоимость товара</b> в евро.\n\n"
        "Пример: <code>429.00</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 13: СТОИМОСТЬ (WERT)
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.product_value)
async def step_value(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        value = float(raw)
        if value <= 0 or value > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите число больше 0 и до 1 000 000.\n"
            "Пример: <code>429.00</code>",
        )
        return

    await state.update_data(product_value=round(value, 2))
    await state.set_state(PolicyStates.order_date)
    await message.answer(
        "✅ Стоимость сохранена.\n\n"
        "🧾 Шаг <b>14 из 16</b>\n\n"
        "Введите <b>дату заказа</b> в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>12.08.2026</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 14: ДАТА ЗАКАЗА
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    d = parse_german_date_safe(raw)
    if d is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>12.08.2026</code>",
        )
        return

    await state.update_data(order_date=d.isoformat())
    await state.set_state(PolicyStates.delivery_date)
    await message.answer(
        "✅ Дата заказа сохранена.\n\n"
        "🧾 Шаг <b>15 из 16</b>\n\n"
        "Введите <b>дату доставки</b>, которая указана в статусе "
        "(как дата успешной доставки).\n\n"
        "Пример: <code>14.08.2026</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 15: ДАТА ДОСТАВКИ
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.delivery_date)
async def step_delivery_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    d = parse_german_date_safe(raw)
    if d is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>14.08.2026</code>",
        )
        return

    data = await state.get_data()
    order_d = date.fromisoformat(data["order_date"])
    if d < order_d:
        await message.answer(
            "⚠️ Дата доставки не может быть раньше даты заказа "
            f"({format_iso_date(order_d)}).",
        )
        return

    await state.update_data(delivery_date=d.isoformat())
    await state.set_state(PolicyStates.police_report_date)
    await message.answer(
        "✅ Дата доставки сохранена.\n\n"
        "🧾 Шаг <b>16 из 16</b>\n\n"
        "Введите <b>дату обращения в полицию</b>.\n\n"
        "Пример: <code>17.08.2026</code>",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 16: ДАТА ОБРАЩЕНИЯ В ПОЛИЦИЮ → превью
# ═══════════════════════════════════════════════════════════════

@router.message(PolicyStates.police_report_date)
async def step_police_report_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    d = parse_german_date_safe(raw)
    if d is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>17.08.2026</code>",
        )
        return

    data = await state.get_data()
    delivery_d = date.fromisoformat(data["delivery_date"])
    if d < delivery_d:
        await message.answer(
            "⚠️ Дата обращения в полицию не может быть раньше даты "
            f"доставки ({format_iso_date(delivery_d)}).",
        )
        return

    await state.update_data(police_report_date=d.isoformat())
    await _show_preview(message, state, edit=False)


# ═══════════════════════════════════════════════════════════════
# ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

async def _show_preview(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Показ превью со всеми введёнными данными."""
    data = await state.get_data()
    variant = data.get("variant", "fake")

    text = _build_preview_text(data)

    await state.set_state(PolicyStates.preview)

    if variant == "legit":
        text += (
            "\n\n━━━━━━━━━━━━━━━\n"
            "⏳ <b>Обратите внимание</b>\n\n"
            "Документ <b>Legit</b> будет готов в течение <b>12 часов</b>.\n"
            "Это связано с необходимостью получить настоящий номер дела.\n\n"
            "После подтверждения с вашего баланса будет списан <b>1 полис</b>.\n\n"
            "Продолжить?"
        )
        kb = policy_preview_legit_inline()
    else:
        text += "\n\n━━━━━━━━━━━━━━━\nВсё верно?"
        kb = policy_preview_fake_inline()

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        if edit:
            await safe_edit_text(event.message, text, reply_markup=kb)
        else:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb)
        await safe_answer(event)


def _build_preview_text(data: dict) -> str:
    """Формирует текст превью со всеми данными анкеты."""
    gender_label = "Мужской" if data["gender"] == "M" else "Женский"
    province_display = get_province_display_name(
        data.get("police_province_slug", "deutschland")
    )

    birth_date_str = format_iso_date(date.fromisoformat(data["birth_date"]))
    order_date_str = format_iso_date(date.fromisoformat(data["order_date"]))
    delivery_date_str = format_iso_date(date.fromisoformat(data["delivery_date"]))
    police_date_str = format_iso_date(
        date.fromisoformat(data["police_report_date"])
    )

    return (
        "📋 <b>Проверьте данные полиса</b>\n\n"
        "👤 <b>Потерпевший:</b>\n"
        f"  ФИО: {data['name']}\n"
        f"  Пол: {gender_label}\n"
        f"  Дата рождения: {birth_date_str}\n"
        f"  Адрес: {data['address']}\n\n"
        "🚔 <b>Полицейский участок:</b>\n"
        f"  {data['police_street']}, {data['police_zip']}, {data['police_city']}\n"
        f"  {province_display}\n"
        f"  {data['police_phone']}\n\n"
        "📦 <b>Посылка:</b>\n"
        f"  Трек: <code>{data['tracking_number']}</code>\n"
        f"  Номер заказа: <code>{data['order_number']}</code>\n"
        f"  Заказ: {order_date_str}\n"
        f"  Доставка: {delivery_date_str}\n\n"
        "🛒 <b>Товар:</b>\n"
        f"  Название: {data['product_name']}\n"
        f"  Категория: {data['product_category']}\n"
        f"  Бренд: {data['product_brand']}\n"
        f"  Модель: {data['product_model']}\n"
        f"  Цвет: {data['product_color']}\n"
        f"  Стоимость: {data['product_value']:.2f} €\n\n"
        f"📅 <b>Полиция:</b> {police_date_str}"
    )


# ═══════════════════════════════════════════════════════════════
# FAKE: РЕНДЕР PDF (ЭТАЛОННЫЙ ПОРЯДОК)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PolicyStates.preview,
    F.data == CALLBACK_POLICY_CONFIRM_RENDER,
)
async def fake_render(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("name") or data.get("variant") != "fake":
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    # ─── 1. Списываем кредит (без commit) ───
    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_POLICY):
        return

    # ─── 2. Рендерим PDF. Если упало — откатываем списание ───
    try:
        substitutions = build_substitutions(data, legit_number=None)
        report_number = substitutions["POLIZEIBERICHT"].lstrip("#").strip()
        filename = f"{report_number}.pdf"
        output_path = EXPORT_DIR / filename

        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации FAKE-полиса: {}", e)
        await safe_answer(
            cb,
            "❌ Ошибка генерации. Кредиты не списаны. Попробуйте позже.",
            show_alert=True,
        )
        await state.clear()
        return

    # ─── 3. КРИТИЧНО: фиксируем списание ДО отправки файла ───
    await session.commit()

    # ─── 4. Отправляем PDF. Если упало — возвращаем кредит ───
    try:
        await cb.message.answer_document(
            FSInputFile(str(output_path), filename=filename),
            caption=(
                "✅ <b>Полис готов</b>\n\n"
                f"Тип: <b>Fake</b>\n"
                f"Потерпевший: {data['name']}\n"
                f"Bericht: <code>{substitutions['POLIZEIBERICHT']}</code>"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.exception(
            "PDF сгенерирован, но не доставлен юзеру {}: {}",
            db_user.id, e,
        )
        refunded = await refund_for_resource(
            session,
            user_id=db_user.id,
            resource=SERVICE_POLICY,
            reason="PDF не доставлен юзеру",
        )
        await session.commit()
        await safe_answer(
            cb,
            refund_message(resource=SERVICE_POLICY, refunded=refunded),
            show_alert=True,
        )
        await state.clear()
        return

    # ─── 5. Успех: чистим файл, удаляем превью, сбрасываем FSM ───
    logger.info(
        "User {} сгенерировал FAKE-полис: {}", db_user.id, filename,
    )

    try:
        output_path.unlink(missing_ok=True)
    except Exception as e:
        logger.warning("Не удалось удалить PDF {}: {}", output_path, e)

    await safe_delete(cb.message)
    await state.clear()


# ═══════════════════════════════════════════════════════════════
# LEGIT: СОЗДАНИЕ ЗАЯВКИ (порядок уже правильный — не меняем)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(
    PolicyStates.preview,
    F.data == CALLBACK_POLICY_CONFIRM_SUBMIT,
)
async def legit_submit(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("name") or data.get("variant") != "legit":
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_POLICY):
        return

    try:
        payload = build_payload_for_legit(data)

        req = await q.create_legit_policy_request(
            session,
            user_id=db_user.id,
            country="germany",
            payload_json=json.dumps(payload, ensure_ascii=False),
        )
        await session.commit()

        logger.info(
            "User {} создал LEGIT-заявку №{} (country=germany)",
            db_user.id, req.id,
        )

        await safe_edit_text(
            cb.message,
            "✅ <b>Заявка принята</b>\n\n"
            f"📦 Заявка №<code>{req.id}</code>\n\n"
            "Ваш legit-полис будет готов в течение <b>12 часов</b>.\n"
            "Мы уведомим вас, как только документ будет сформирован.",
        )
        await safe_answer(cb, "Заявка отправлена")
        await state.clear()

        await _notify_admin_legit(cb, req, db_user, payload)

    except Exception as e:
        await session.rollback()
        logger.exception("Ошибка создания LEGIT-заявки: {}", e)
        await safe_answer(cb, "❌ Ошибка. Попробуйте позже.", show_alert=True)
        await state.clear()


# ═══════════════════════════════════════════════════════════════
# УВЕДОМЛЕНИЕ АДМИНУ
# ═══════════════════════════════════════════════════════════════

async def _notify_admin_legit(
    cb: CallbackQuery,
    request,
    user: User,
    payload: dict,
):
    """Уведомляет админа о новой legit-заявке."""
    from keyboards.admin_kb import legit_request_card_inline

    bot = cb.bot

    police_addr = (
        f"{payload['police_street']}, {payload['police_zip']}, "
        f"{payload['police_city']}"
    )

    username_part = f" (@{user.username})" if user.username else ""
    name_part = user.full_name or "—"

    text = (
        "📋 <b>Новая заявка Legit Полис</b>\n\n"
        f"👤 Юзер: {name_part}{username_part}\n"
        f"🆔 ID: <code>{user.id}</code>\n"
        f"🌍 Страна: 🇩🇪 Германия\n"
        f"📦 Заявка №<code>{request.id}</code>\n\n"
        "<b>Потерпевший:</b>\n"
        f"  {payload['name']}\n"
        f"  Пол: {payload['gender']}\n"
        f"  Д/р: {payload['birth_date']}\n"
        f"  Адрес: {payload['address']}\n\n"
        "<b>Полиция:</b>\n"
        f"  {police_addr}\n\n"
        "<b>Товар:</b>\n"
        f"  {payload['product_name']}\n"
        f"  {payload['product_value']:.2f} €\n\n"
        f"🕒 Создана: {request.created_at:%d.%m.%Y %H:%M}"
    )

    try:
        await bot.send_message(
            chat_id=settings.ADMIN_ID,
            text=text,
            parse_mode="HTML",
            reply_markup=legit_request_card_inline(request.id),
        )
    except Exception as e:
        logger.error(
            "Не удалось уведомить админа о legit-заявке {}: {}",
            request.id, e,
        )


# ═══════════════════════════════════════════════════════════════
# УТИЛИТЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """Минимум 2 слова, 3–64 символа."""
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return True


def _is_valid_order_number(value: str) -> bool:
    """
    Номер заказа (Bestellnummer).
    Разрешаем латиницу, цифры, дефис, подчёркивание.
    Длина 4–30 символов.
    """
    if len(value) < 4 or len(value) > 30:
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9_\-]+", value))


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_POLICY_CANCEL)
async def cancel_policy(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание полиса отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(PolicyStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание полиса отменено.")