"""
MediaMarkt DE — генерация чека (Rechnung).

FSM-диалог на 13 шагов:
  1.  Имя Фамилия
  2.  Улица + дом
  3.  Населённый пункт
  4.  Почтовый индекс (5 цифр)
  5.  Дата заказа (Bestelldatum, DD.MM.YYYY)
  6.  Точка MediaMarkt (город, улица дом, PLZ, телефон, email)
  7.  Название товара
  8.  Серийный номер (SN) — ввод вручную или генерация
  9.  Артикул (Artikelnummer, 7-8 цифр)
 10.  Количество
 11.  Цена за единицу (EUR, брутто — с MwSt)
 12.  Способ оплаты (Zahlfort / Lieferart, inline)
 13.  Превью + кнопка «Сгенерировать PDF»

Особенности:
  • Versand-/Rechnungsdatum = Bestelldatum (решение B — не спрашиваем отдельно).
  • Телефон клиента — генерируется случайный немецкий.
  • VAT всегда 19% (фикс для MediaMarkt DE).
  • Скидка (Preisnachlass) — не используется в FSM, но расчёт поддерживает.

Фикс бага «кредиты не списываются»:
  • Списание фиксируется (session.commit) ДО отправки файла юзеру.
  • Если рендер PDF упал — rollback (кредиты не тронуты).
  • Если отправка файла упала — кредиты возвращаются (kind='refund').
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
)
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database.models import User, SERVICE_CHECKS
from services import credits_service
from services.refund_service import refund_for_resource, refund_message
from states.states import ReceiptMediaMarktDEStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    MM_PAYMENT_METHODS,
    MM_VAT_PERCENT,
    calculate_totals_mediamarkt,
    format_date_mediamarkt,
    format_eur_mediamarkt,
    generate_german_phone,
    generate_mediamarkt_article_number,
    generate_mediamarkt_invoice_number,
    generate_mediamarkt_order_number,
    generate_mediamarkt_serial_number,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_mediamarkt_de")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "mediamarkt_de" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_de:cancel")],
    ])


def kb_serial() -> InlineKeyboardMarkup:
    """Выбор: ввести SN вручную или сгенерировать."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:mm_de:sn:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:mm_de:sn:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_de:cancel")],
    ])


def kb_payment() -> InlineKeyboardMarkup:
    """Выбор способа оплаты (Zahlfort / Lieferart)."""
    rows: list[list[InlineKeyboardButton]] = []
    # Строим пары кнопок
    codes = list(MM_PAYMENT_METHODS.keys())
    for i in range(0, len(codes), 2):
        pair = codes[i:i + 2]
        rows.append([
            InlineKeyboardButton(
                text=MM_PAYMENT_METHODS[code],
                callback_data=f"rcpt:mm_de:pay:{code}",
            )
            for code in pair
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_de:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:mm_de:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_de:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mm_de:start")
async def start_mediamarkt_de(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_mediamarkt_de(cb, state, db_user)


async def begin_mediamarkt_de(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM MediaMarkt DE."""
    await state.clear()
    await state.set_state(ReceiptMediaMarktDEStates.name)

    text = (
        "🧾 <b>Создание чека MediaMarkt (DE)</b>\n\n"
        "Шаг <b>1 из 13</b>. Введите <b>имя и фамилию</b> получателя.\n\n"
        "Пример: <code>Alexander Shulha</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека MediaMarkt DE", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Alexander Shulha</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptMediaMarktDEStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 13</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Jagda-Heinrich-Straße 90</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptMediaMarktDEStates.city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 13</b>. Введите <b>населённый пункт</b>.\n\n"
        "Пример: <code>Aurich</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое название города.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptMediaMarktDEStates.zip)
    await message.answer(
        "✅ Город сохранён.\n\n"
        "Шаг <b>4 из 13</b>. Введите <b>почтовый индекс</b> (5 цифр).\n\n"
        "Пример: <code>63955</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ZIP
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.zip)
async def step_zip(message: Message, state: FSMContext):
    zip_code = (message.text or "").strip()
    if not re.fullmatch(r"\d{5}", zip_code):
        await message.answer(
            "⚠️ Почтовый индекс в Германии — 5 цифр.\n"
            "Пример: <code>63955</code>",
        )
        return

    await state.update_data(zip=zip_code)
    await state.set_state(ReceiptMediaMarktDEStates.order_date)
    await message.answer(
        "✅ PLZ сохранён.\n\n"
        "Шаг <b>5 из 13</b>. Введите <b>дату заказа</b> "
        "(Bestelldatum) в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>08.03.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ДАТА ЗАКАЗА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>08.03.2026</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptMediaMarktDEStates.store)
    await message.answer(
        "✅ Дата заказа сохранена.\n\n"
        "Шаг <b>6 из 13</b>. Введите <b>ближайшую точку MediaMarkt</b> "
        "к адресу клиента.\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Ближайший MediaMarkt в Германии к {_current_address(await state.get_data())}. "
        "Выдать в формате: \"Нас. пункт, улица дом, почтовый индекс, телефон, email\"</code>\n\n"
        "Пример ответа:\n"
        "<code>Emden, Fritz-Reuter-Str. 11, 26721, 04921/5891-0, EMDEN@MEDIAMARKT.DE</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТОЧКА MEDIAMARKT
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.store)
async def step_store(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = _parse_store(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно 4 запятые:\n"
            "<code>Нас. пункт, улица дом, почтовый индекс, телефон, email</code>\n\n"
            "Пример:\n"
            "<code>Emden, Fritz-Reuter-Str. 11, 26721, 04921/5891-0, EMDEN@MEDIAMARKT.DE</code>",
        )
        return

    city, street, zip_code, phone, email = parsed
    await state.update_data(
        store_city=city,
        store_street=street,
        store_zip=zip_code,
        store_phone=phone,
        store_email=email,
    )

    await state.set_state(ReceiptMediaMarktDEStates.product)
    await message.answer(
        "✅ Точка MediaMarkt сохранена.\n\n"
        "Шаг <b>7 из 13</b>. Введите <b>название товара</b>.\n\n"
        "Пример: <code>Eufy S1 Pro</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 2:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 200:
        await message.answer("⚠️ Слишком длинное название (макс. 200 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptMediaMarktDEStates.serial_number)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>8 из 13</b>. <b>Серийный номер</b> (SN) товара.\n\n"
        "Если знаете — введите вручную. Если нет — сгенерируем случайный.\n\n"
        "Формат: <code>ACN02C0F25300732</code>",
        parse_mode="HTML",
        reply_markup=kb_serial(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: СЕРИЙНЫЙ НОМЕР
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mm_de:sn:random")
async def serial_random(cb: CallbackQuery, state: FSMContext):
    sn = generate_mediamarkt_serial_number()
    await state.update_data(serial_number=sn)
    await _go_to_article(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:mm_de:sn:manual")
async def serial_manual(cb: CallbackQuery, state: FSMContext):
    await safe_edit_text(
        cb.message,
        "✏️ Введите <b>серийный номер</b> вручную.\n\n"
        "Пример: <code>ACN02C0F25300732</code>",
        reply_markup=kb_cancel(),
    )
    await safe_answer(cb)


@router.message(ReceiptMediaMarktDEStates.serial_number)
async def serial_input(message: Message, state: FSMContext):
    sn = (message.text or "").strip().upper()
    if len(sn) < 4 or len(sn) > 32:
        await message.answer("⚠️ Серийный номер должен быть от 4 до 32 символов.")
        return

    await state.update_data(serial_number=sn)
    await _go_to_article(message, state, edit=False)


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: АРТИКУЛ
# ═══════════════════════════════════════════════════════════════

async def _go_to_article(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    await state.set_state(ReceiptMediaMarktDEStates.article_number)

    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✅ SN сохранён.\n\n"
        "Шаг <b>9 из 13</b>. <b>Артикул</b> (Artikelnummer) товара.\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Артикул товара {product} на MediaMarkt.de</code>\n\n"
        "Формат: 7–8 цифр. Пример: <code>4826629</code>"
    )

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb_cancel())
    else:
        if edit:
            await safe_edit_text(event.message, text, reply_markup=kb_cancel())
        else:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb_cancel())
        await safe_answer(event)


@router.message(ReceiptMediaMarktDEStates.article_number)
async def step_article(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "")
    if not re.fullmatch(r"\d{6,10}", raw):
        await message.answer(
            "⚠️ Artikelnummer — это 6–10 цифр.\n"
            "Пример: <code>4826629</code>",
        )
        return

    await state.update_data(article_number=raw)
    await state.set_state(ReceiptMediaMarktDEStates.qty)
    await message.answer(
        "✅ Артикул сохранён.\n\n"
        "Шаг <b>10 из 13</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.qty)
async def step_qty(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("⚠️ Введите целое число. Пример: <code>1</code>")
        return
    qty = int(raw)
    if qty < 1 or qty > 100:
        await message.answer("⚠️ Количество должно быть от 1 до 100.")
        return

    await state.update_data(qty=qty)
    await state.set_state(ReceiptMediaMarktDEStates.unit_price)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>11 из 13</b>. Введите <b>цену за единицу</b> "
        "(EUR, <b>с MwSt</b> — брутто).\n\n"
        "Пример: <code>1749.00</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktDEStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>1749.00</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptMediaMarktDEStates.payment_method)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>12 из 13</b>. Выберите <b>способ оплаты</b> "
        "(Zahlfort / Lieferart):",
        parse_mode="HTML",
        reply_markup=kb_payment(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: СПОСОБ ОПЛАТЫ (inline)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:mm_de:pay:"))
async def step_payment_method(cb: CallbackQuery, state: FSMContext):
    code = cb.data.split(":")[-1]
    if code not in MM_PAYMENT_METHODS:
        await safe_answer(cb, "Неизвестный способ оплаты", show_alert=True)
        return

    await state.update_data(payment_method=code)
    await _show_preview(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

async def _show_preview(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Показ превью перед генерацией."""
    data = await state.get_data()

    totals = calculate_totals_mediamarkt(
        unit_price=data["unit_price"],
        qty=data["qty"],
    )

    d = date.fromisoformat(data["order_date"])
    payment_label = MM_PAYMENT_METHODS.get(data["payment_method"], "—")

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Город:</b> {data['city']}\n"
        f"<b>PLZ:</b> {data['zip']}\n\n"
        f"<b>Дата заказа:</b> {format_date_mediamarkt(d)}\n"
        f"<b>Точка MediaMarkt:</b> {data['store_city']}, "
        f"{data['store_street']}, {data['store_zip']}, "
        f"{data['store_phone']}, {data['store_email']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>SN:</b> <code>{data['serial_number']}</code>\n"
        f"<b>Artikelnummer:</b> <code>{data['article_number']}</code>\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Цена за ед. (brutto):</b> {format_eur_mediamarkt(data['unit_price'])}\n"
        f"<b>Оплата:</b> {payment_label}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Сумма без MwSt: <b>{format_eur_mediamarkt(totals['total_netto'])}</b>\n"
        f"🧾 MwSt {MM_VAT_PERCENT}%: <b>{format_eur_mediamarkt(totals['vat_total'])}</b>\n"
        f"💰 <b>Gesamtsumme: {format_eur_mediamarkt(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptMediaMarktDEStates.preview)

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb_preview())
    else:
        if edit:
            await safe_edit_text(event.message, text, reply_markup=kb_preview())
        else:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb_preview())
        await safe_answer(event)


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ PDF (ЭТАЛОННЫЙ ПОРЯДОК)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mm_de:render")
async def render_pdf(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("product") or not data.get("article_number"):
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    # ─── 1. Списываем кредит (без commit) ───
    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_CHECKS):
        return

    # ─── 2. Рендерим PDF. Если упало — откатываем списание ───
    try:
        totals = calculate_totals_mediamarkt(
            unit_price=data["unit_price"],
            qty=data["qty"],
        )

        # ─── Генерируем номера и телефон ───
        order_number = generate_mediamarkt_order_number()
        invoice_number = generate_mediamarkt_invoice_number()
        phone = generate_german_phone()

        d = date.fromisoformat(data["order_date"])
        date_str = format_date_mediamarkt(d)

        payment_label = MM_PAYMENT_METHODS.get(data["payment_method"], "Nachnahme")

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_CITY": data["city"],
            "CUSTOMER_ZIP": data["zip"],
            "CUSTOMER_PHONE": phone,

            # ─── Даты ───
            "ORDER_DATE_MM": date_str,
            "SHIPPING_DATE_MM": date_str,  # решение B: = дате заказа

            # ─── Номера ───
            "ORDER_NUMBER_MM": order_number,
            "INVOICE_NUMBER_MM": invoice_number,

            # ─── Точка MediaMarkt ───
            "STORE_CITY": data["store_city"].upper(),
            "STORE_STREET": data["store_street"].upper(),
            "STORE_ZIP": data["store_zip"],
            "STORE_PHONE": data["store_phone"],
            "STORE_EMAIL": data["store_email"].upper(),

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "SERIAL_NUMBER": data["serial_number"],
            "ARTICLE_NUMBER": data["article_number"],
            "QTY": str(data["qty"]),

            # ─── Цены ───
            "UNIT_PRICE_BRUTTO": format_eur_mediamarkt(totals["unit_brutto"]),
            "GESAMT": format_eur_mediamarkt(totals["line_brutto"]),
            "TOTAL_NETTO": format_eur_mediamarkt(totals["total_netto"]),
            "VAT_AMOUNT": format_eur_mediamarkt(totals["vat_total"]),
            "GRAND_TOTAL": format_eur_mediamarkt(totals["grand_total"]),
            "VAT_PERCENT": str(MM_VAT_PERCENT),

            # ─── Оплата ───
            "PAYMENT_METHOD": payment_label,
        }

        output_path = EXPORT_DIR / f"{order_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF MediaMarkt DE: {}", e)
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
            FSInputFile(str(output_path), filename=f"{order_number}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Bestell-Nr.: <code>{order_number}</code>\n"
                f"Rechnungs-Nr.: <code>{invoice_number}</code>\n"
                f"Gesamtsumme: <b>{format_eur_mediamarkt(totals['grand_total'])}</b>"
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
            resource=SERVICE_CHECKS,
            reason="PDF не доставлен юзеру",
        )
        await session.commit()
        await safe_answer(
            cb,
            refund_message(resource=SERVICE_CHECKS, refunded=refunded),
            show_alert=True,
        )
        await state.clear()
        return

    # ─── 5. Успех: чистим файл, удаляем превью, сбрасываем FSM ───
    logger.info(
        "User {} сгенерировал чек MediaMarkt DE: {}",
        db_user.id, order_number,
    )

    try:
        output_path.unlink(missing_ok=True)
    except Exception as e:
        logger.warning("Не удалось удалить PDF {}: {}", output_path, e)

    await safe_delete(cb.message)
    await state.clear()


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mm_de:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptMediaMarktDEStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание чека отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """Минимум 2 слова, 3–64 символа."""
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿÄÖÜäöüß.\-' ]+", name))


def _parse_store(raw: str) -> tuple[str, str, str, str, str] | None:
    """
    Парсит строку точки MediaMarkt:
        Нас.пункт, улица дом, почтовый индекс, телефон, email

    Возвращает (city, street, zip, phone, email) или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 5:
        return None
    city, street, zip_code, phone, email = parts
    if not city or not street or not zip_code or not phone or not email:
        return None
    # Мягкая проверка email
    if "@" not in email:
        return None
    return city, street, zip_code, phone, email


def _current_address(data: dict) -> str:
    """
    Формирует читаемый адрес клиента для Google-запроса.
    Пример: 'Jagda-Heinrich-Straße 90, Aurich, 63955'
    """
    street = data.get("street", "")
    city = data.get("city", "")
    zip_code = data.get("zip", "")
    return f"{street}, {city}, {zip_code}"