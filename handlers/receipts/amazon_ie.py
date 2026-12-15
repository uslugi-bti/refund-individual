"""
Amazon IE — генерация чека (Invoice).

FSM-диалог на 13 шагов:
  1.  name               — полное имя клиента
  2.  street             — улица + дом
  3.  city_district      — город + район ("Smithfield, Dublin")
  4.  eircode            — D07 KFH5
  5.  product            — название товара
  6.  seller_name        — продавец (Sold by)
  7.  seller_address     — "улица, город, индекс, страна" (4 части через запятую)
  8.  seller_vat         — VAT # (Import-OSS / IE...)
  9.  unit_price         — цена БЕЗ налога (excl. VAT)
 10.  qty                — количество
 11.  order_date         — дата заказа (DD.MM.YYYY)
 12.  shipping           — платная / бесплатная
 13.  asin               — ASIN
 14.  preview

Фикс бага «кредиты не списываются»:
  • Списание фиксируется (session.commit) ДО отправки файла юзеру.
  • Если рендер PDF упал — rollback (кредиты не тронуты).
  • Если отправка файла упала — кредиты возвращаются (kind='refund').
"""

from __future__ import annotations

import re
from datetime import date, timedelta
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
from states.states import ReceiptAmazonIEStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    IE_VAT_PERCENT,
    calculate_totals_ie,
    format_euro,
    generate_asin,
    generate_bestellnummer,
    generate_rechnungsnummer_ie,
    generate_referentie_id,
    format_date_ie,
    is_valid_asin,
    is_valid_eircode,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_amazon_ie")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "amazon_ie" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ie:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная", callback_data="rcpt:amz_ie:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:amz_ie:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ie:cancel")],
    ])


def kb_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_ie:asin:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_ie:asin:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ie:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:amz_ie:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ie:cancel")],
    ])


def kb_back_to_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к ASIN", callback_data="rcpt:amz_ie:asin:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ie:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ie:start")
async def start_amazon_ie(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_amazon_ie(cb, state, db_user)


async def begin_amazon_ie(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    await state.clear()
    await state.set_state(ReceiptAmazonIEStates.name)

    text = (
        "🧾 <b>Создание чека Amazon (IE)</b>\n\n"
        "Шаг <b>1 из 13</b>. Введите <b>имя и фамилию</b> клиента "
        "(латиницей).\n\n"
        "Пример: <code>Alex Marchek</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Amazon IE", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами, латиницей.\n"
            "Пример: <code>Alex Marchek</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptAmazonIEStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 13</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>88 King St N</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptAmazonIEStates.city_district)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 13</b>. Введите <b>город и район</b> "
        "(через запятую).\n\n"
        "Пример: <code>Smithfield, Dublin</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД + РАЙОН
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.city_district)
async def step_city_district(message: Message, state: FSMContext):
    cd = (message.text or "").strip()
    if len(cd) < 2:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    await state.update_data(city_district=cd)
    await state.set_state(ReceiptAmazonIEStates.eircode)
    await message.answer(
        "✅ Город и район сохранены.\n\n"
        "Шаг <b>4 из 13</b>. Введите <b>Eircode</b> "
        "(ирландский почтовый индекс).\n\n"
        "Формат: <code>A11 AA11</code> (например, <code>D07 KFH5</code>)",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: EIRCODE
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.eircode)
async def step_eircode(message: Message, state: FSMContext):
    eircode = (message.text or "").strip().upper()

    if not is_valid_eircode(eircode):
        await message.answer(
            "⚠️ Неверный формат Eircode.\n"
            "Ожидается: <code>A11 AA11</code> (буква + 2 цифры + пробел "
            "+ 4 символа).\n"
            "Пример: <code>D07 KFH5</code>",
        )
        return

    # Нормализуем с пробелом
    if " " not in eircode:
        eircode = f"{eircode[:3]} {eircode[3:]}"

    await state.update_data(eircode=eircode)
    await state.set_state(ReceiptAmazonIEStates.product)
    await message.answer(
        "✅ Eircode сохранён.\n\n"
        "Шаг <b>5 из 13</b>. Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>OtterBox Clear Case Series with MagSafe</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptAmazonIEStates.seller_name)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>6 из 13</b>. Введите <b>название продавца</b>.\n\n"
        "Пример: <code>Amazon EU S.à r.l., UK Branch</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Seller of the {product} on amazon.ie</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ПРОДАВЕЦ (имя)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.seller_name)
async def step_seller_name(message: Message, state: FSMContext):
    seller_name = (message.text or "").strip()
    if len(seller_name) < 2:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(seller_name) > 100:
        await message.answer("⚠️ Слишком длинное название (макс. 100).")
        return

    await state.update_data(seller_name=seller_name)
    await state.set_state(ReceiptAmazonIEStates.seller_address)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>7 из 13</b>. Введите <b>адрес продавца</b> в формате:\n"
        "<code>улица, город, индекс, страна</code>\n\n"
        "Пример: <code>1 Principal Place, London, EC2A 2FA, United Kingdom</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Address of seller {seller_name} on amazon.ie. "
        "Output in format \"street, city, postal code, country\"</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ПРОДАВЕЦ (адрес — 4 части)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.seller_address)
async def step_seller_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = _parse_seller_address_ie(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно три запятые:\n"
            "<code>улица, город, индекс, страна</code>\n\n"
            "Пример: <code>1 Principal Place, London, EC2A 2FA, United Kingdom</code>",
        )
        return

    street, city_zip, country = parsed

    await state.update_data(
        seller_street=street,
        seller_city_zip=city_zip,
        seller_country=country,
    )

    await state.set_state(ReceiptAmazonIEStates.seller_vat)
    await message.answer(
        "✅ Адрес продавца сохранён.\n\n"
        "Шаг <b>8 из 13</b>. Введите <b>VAT # продавца</b>.\n\n"
        "Для Amazon — <code>Import-OSS</code>. "
        "Для стороннего продавца — <code>IE1234567X</code> или другой.\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>VAT number of seller {await _get_seller_name(state)} on amazon.ie</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ПРОДАВЕЦ (VAT)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.seller_vat)
async def step_seller_vat(message: Message, state: FSMContext):
    vat = (message.text or "").strip()
    if len(vat) < 3:
        await message.answer("⚠️ Слишком короткая строка.")
        return
    if len(vat) > 50:
        await message.answer("⚠️ Слишком длинная строка (макс. 50).")
        return

    await state.update_data(seller_vat=vat)
    await state.set_state(ReceiptAmazonIEStates.unit_price)
    await message.answer(
        "✅ VAT сохранён.\n\n"
        "Шаг <b>9 из 13</b>. Введите <b>цену за единицу</b> "
        "(€, <b>БЕЗ налога — excl. VAT</b>).\n\n"
        "Пример: <code>12.51</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 100 000).\n"
            "Пример: <code>12.51</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptAmazonIEStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>10 из 13</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.qty)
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
    await state.set_state(ReceiptAmazonIEStates.order_date)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>11 из 13</b>. Введите <b>дату заказа</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>19.02.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonIEStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>19.02.2026</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptAmazonIEStates.shipping)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>12 из 13</b>. <b>Доставка платная?</b>\n\n"
        "Если платная — прибавим 2% от суммы без налога.\n"
        "Если бесплатная — €0.00.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ie:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ie:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_asin(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ 13: ASIN
# ═══════════════════════════════════════════════════════════════

async def _go_to_asin(cb: CallbackQuery, state: FSMContext, *, edit: bool) -> None:
    await state.set_state(ReceiptAmazonIEStates.asin)

    text = (
        "✅ Доставка сохранена.\n\n"
        "Шаг <b>13 из 13</b>. <b>ASIN товара</b>.\n\n"
        "Если знаете ASIN — введите его (формат <code>B0XXXXXXXX</code>).\n"
        "Если нет — сгенерируем случайный."
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_asin())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_asin())
    await safe_answer(cb)


@router.callback_query(F.data == "rcpt:amz_ie:asin:restart")
async def asin_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ie:asin:random")
async def asin_random(cb: CallbackQuery, state: FSMContext):
    asin = generate_asin()
    await state.update_data(asin=asin)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ie:asin:manual")
async def asin_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✏️ Введите <b>ASIN</b> вручную (формат <code>B0XXXXXXXX</code>).\n\n"
        "Пример: <code>B0FCPB2R41</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>ASIN {product} on amazon.ie</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_asin())
    await safe_answer(cb)


@router.message(ReceiptAmazonIEStates.asin)
async def asin_input(message: Message, state: FSMContext):
    asin = (message.text or "").strip().upper()
    if not is_valid_asin(asin):
        await message.answer(
            "⚠️ Неверный формат ASIN. Должно быть 10 символов <code>[A-Z0-9]</code>.\n"
            "Пример: <code>B0FCPB2R41</code>",
        )
        return

    await state.update_data(asin=asin)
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
    data = await state.get_data()

    totals = calculate_totals_ie(
        unit_price=data["unit_price"],
        qty=data["qty"],
        shipping_paid=data["shipping_paid"],
    )

    d = date.fromisoformat(data["order_date"])

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Город, район:</b> {data['city_district']}\n"
        f"<b>Eircode:</b> {data['eircode']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"<b>Адрес продавца:</b> {data['seller_street']}, "
        f"{data['seller_city_zip']}, {data['seller_country']}\n"
        f"<b>VAT продавца:</b> <code>{data['seller_vat']}</code>\n\n"
        f"<b>Цена за ед.:</b> {format_euro(data['unit_price'])}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Дата заказа:</b> {format_date_ie(d)}\n"
        f"<b>Доставка:</b> "
        f"{'платная (2%)' if data['shipping_paid'] else 'бесплатная'}\n"
        f"<b>ASIN:</b> <code>{data['asin']}</code>\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Item subtotal (excl. VAT): <b>{format_euro(totals['subtotal_netto'])}</b>\n"
        f"🧾 VAT {IE_VAT_PERCENT}%: <b>{format_euro(totals['vat_total'])}</b>\n"
        f"💰 <b>Invoice total: {format_euro(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptAmazonIEStates.preview)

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

@router.callback_query(F.data == "rcpt:amz_ie:render")
async def render_pdf(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("asin") or not data.get("product"):
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    # ─── 1. Списываем кредит (без commit) ───
    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_CHECKS):
        return

    # ─── 2. Рендерим PDF. Если упало — откатываем списание ───
    try:
        totals = calculate_totals_ie(
            unit_price=data["unit_price"],
            qty=data["qty"],
            shipping_paid=data["shipping_paid"],
        )

        bestellnummer = generate_bestellnummer()
        factuurnummer = generate_rechnungsnummer_ie()
        referentie_id = generate_referentie_id()

        d = date.fromisoformat(data["order_date"])
        invoice_date = d + timedelta(days=2)

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_FULL_NAME_UPPER": data["name"].upper(),
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_STREET_UPPER": data["street"].upper(),
            "CUSTOMER_CITY_DISTRICT": data["city_district"],
            "CUSTOMER_CITY_DISTRICT_UPPER": data["city_district"].upper(),
            "CUSTOMER_EIRCODE": data["eircode"],

            # ─── Даты и номера ───
            "ORDER_DATE_IE": format_date_ie(d),
            "INVOICE_DATE_IE": format_date_ie(invoice_date),
            "BESTELLNUMMER": bestellnummer,
            "FACTUURNUMMER": factuurnummer,
            "REFERENTIE_ID": referentie_id,

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "ASIN": data["asin"],
            "QTY": str(data["qty"]),
            "UNIT_PRICE_NETTO": format_euro(totals["unit_netto"]),
            "UNIT_PRICE_BRUTTO": format_euro(totals["unit_brutto"]),
            "LINE_TOTAL_BRUTTO": format_euro(totals["line_brutto"]),

            # ─── Налоги ───
            "VAT_PERCENT": str(IE_VAT_PERCENT),
            "VAT_AMOUNT_TOTAL": format_euro(totals["vat_total"]),
            "SUBTOTAL_NETTO": format_euro(totals["subtotal_netto"]),
            "GRAND_TOTAL": format_euro(totals["grand_total"]),

            # ─── Доставка ───
            "SHIPPING_NETTO": format_euro(totals["shipping_netto"]),
            "SHIPPING_BRUTTO": format_euro(totals["shipping_brutto"]),

            # ─── Продавец ───
            "SELLER_NAME": data["seller_name"],
            "SELLER_STREET": data["seller_street"],
            "SELLER_CITY_ZIP": data["seller_city_zip"],
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_VAT": data["seller_vat"],
        }

        output_path = EXPORT_DIR / f"{bestellnummer}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Amazon IE: {}", e)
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
            FSInputFile(str(output_path), filename=f"{bestellnummer}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Order #: <code>{bestellnummer}</code>\n"
                f"Invoice #: <code>{factuurnummer}</code>\n"
                f"Total: <b>{format_euro(totals['grand_total'])}</b>"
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
        "User {} сгенерировал чек Amazon IE: {}",
        db_user.id, bestellnummer,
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

@router.callback_query(F.data == "rcpt:amz_ie:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptAmazonIEStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание чека отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """Минимум 2 слова, латиница, 3–64 символа."""
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿ.\-' ]+", name))


async def _get_seller_name(state: FSMContext) -> str:
    """Достать seller_name из FSM."""
    data = await state.get_data()
    return data.get("seller_name", "<название_продавца>")


def _parse_seller_address_ie(raw: str) -> tuple[str, str, str] | None:
    """
    Парсит адрес продавца (IE) формата:
        улица, город, индекс, страна

    Пример: 1 Principal Place, London, EC2A 2FA, United Kingdom
      → street = "1 Principal Place"
      → city_zip = "London, EC2A 2FA"
      → country = "United Kingdom"

    Возвращает (street, city_zip, country) или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) < 4:
        return None
    street = parts[0]
    country = parts[-1]
    middle = ", ".join(parts[1:-1])
    if not street or not middle or not country:
        return None
    return street, middle, country