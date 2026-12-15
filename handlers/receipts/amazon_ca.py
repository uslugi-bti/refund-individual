"""
Amazon CA — генерация чека (Invoice / Facture).

FSM-диалог на 15 шагов:
  1.  name             — полное имя
  2.  street           — улица + дом
  3.  city             — город
  4.  province         — провинция клиента (2 буквы)
  5.  zip              — A1A 1A1
  6.  product          — товар
  7.  seller_name      — продавец
  8.  seller_address   — "улица, город, провинция, индекс, страна"
                          (код провинции автоматически парсится отсюда)
  9.  taxes_choice     — inline «С налогами» / «Без налогов»
 10.  seller_vat       — GST/HST (ручной ввод или генерация)
 11.  unit_price       — цена БЕЗ налога
 12.  qty              — количество
 13.  order_date       — дата заказа
 14.  shipping         — доставка
 15.  asin             — ASIN
 16.  preview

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
from states.states import ReceiptAmazonCAStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    CA_PROVINCES,
    calculate_totals_ca,
    extract_ca_province_from_text,
    resolve_ca_province,
    format_currency_cad,
    format_date_ca,
    generate_asin,
    generate_bestellnummer,
    generate_ca_gst_hst,
    generate_rechnungsnummer_ca,
    generate_shipment_number_ca,
    is_valid_asin,
    is_valid_ca_zip,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_amazon_ca")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "amazon_ca" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_taxes() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ С налогами", callback_data="rcpt:amz_ca:taxes:yes"),
            InlineKeyboardButton(text="❌ Без налогов", callback_data="rcpt:amz_ca:taxes:no"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_vat() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_ca:vat:random")],
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_ca:vat:manual")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная", callback_data="rcpt:amz_ca:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:amz_ca:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_ca:asin:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_ca:asin:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:amz_ca:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_back_to_vat() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к VAT", callback_data="rcpt:amz_ca:vat:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


def kb_back_to_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к ASIN", callback_data="rcpt:amz_ca:asin:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ca:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ca:start")
async def start_amazon_ca(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_amazon_ca(cb, state, db_user)


async def begin_amazon_ca(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    await state.clear()
    await state.set_state(ReceiptAmazonCAStates.name)

    text = (
        "🧾 <b>Создание чека Amazon (CA)</b>\n\n"
        "Шаг <b>1 из 15</b>. Введите <b>имя и фамилию</b> получателя "
        "(латиницей).\n\n"
        "Пример: <code>Dylan Hunko</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Amazon CA", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами, латиницей.\n"
            "Пример: <code>Dylan Hunko</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptAmazonCAStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 15</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>948 Coronation Ave</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptAmazonCAStates.city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 15</b>. Введите <b>город</b>.\n\n"
        "Пример: <code>Kelowna</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое название города.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptAmazonCAStates.province)
    await message.answer(
        "✅ Город сохранён.\n\n"
        "Шаг <b>4 из 15</b>. Введите <b>провинцию клиента</b> "
        "(полное название).\n\n"
        "Пример: <code>British Columbia</code>\n\n"
        "Возможные провинции:\n"
        "<code>Alberta</code>\n<code>British Columbia</code>\n<code>Manitoba</code>\n<code>New Brunswick</code>\n<code>Newfoundland and Labrador</code>\n<code>Nova Scotia</code>\n<code>Northwest Territories</code>\n<code>Nunavut</code>\n<code>Ontario</code>\n<code>Prince Edward Island</code>\n<code>Quebec</code>\n<code>Saskatchewan</code>\n<code>Yukon</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


@router.message(ReceiptAmazonCAStates.province)
async def step_province(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    code = resolve_ca_province(raw)

    if code is None:
        await message.answer(
            "⚠️ Не удалось распознать провинцию.\n"
            "Введите полное название (например, <code>British Columbia</code>) "
            "или 2-буквенный код (<code>BC</code>).",
        )
        return

    await state.update_data(province=code)
    await state.set_state(ReceiptAmazonCAStates.zip)
    await message.answer(
        "✅ Провинция сохранена.\n\n"
        "Шаг <b>5 из 15</b>. Введите <b>почтовый индекс</b> "
        "(формат <code>A1A 1A1</code>).\n\n"
        "Пример: <code>V1Y 7A5</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: PLZ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.zip)
async def step_zip(message: Message, state: FSMContext):
    zip_code = (message.text or "").strip().upper()

    if not is_valid_ca_zip(zip_code):
        await message.answer(
            "⚠️ Неверный формат. Канадский индекс: <code>A1A 1A1</code>.\n"
            "Пример: <code>V1Y 7A5</code>",
        )
        return

    if " " not in zip_code:
        zip_code = f"{zip_code[:3]} {zip_code[3:]}"

    await state.update_data(zip=zip_code)
    await state.set_state(ReceiptAmazonCAStates.product)
    await message.answer(
        "✅ PLZ сохранён.\n\n"
        "Шаг <b>6 из 15</b>. Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>BSN Syntha-6 Whey Protein Powder</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptAmazonCAStates.seller_name)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>7 из 15</b>. Введите <b>название продавца</b>.\n\n"
        "Пример: <code>Amazon.com.ca, Inc.</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Seller {product} on amazon.ca</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ПРОДАВЕЦ (имя)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.seller_name)
async def step_seller_name(message: Message, state: FSMContext):
    seller_name = (message.text or "").strip()
    if len(seller_name) < 2:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(seller_name) > 100:
        await message.answer("⚠️ Слишком длинное название (макс. 100).")
        return

    await state.update_data(seller_name=seller_name)
    await state.set_state(ReceiptAmazonCAStates.seller_address)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>8 из 15</b>. Введите <b>адрес продавца</b> в формате:\n"
        "<code>улица, город, провинция, индекс, страна</code>\n\n"
        "Пример: <code>40 King Street West 47th Floor, Toronto, ON M5H 3Y2, Canada</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Address of seller {seller_name} on amazon.ca. "
        "Output in format \"street, city, province, postal code, country\"</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ПРОДАВЕЦ (адрес + автопарсинг провинции)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.seller_address)
async def step_seller_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()

    parsed = _parse_seller_address_ca(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно три запятые:\n"
            "<code>улица, город, провинция, индекс, страна</code>\n\n"
            "Пример: <code>40 King Street West, Toronto, ON M5H 3Y2, Canada</code>",
        )
        return

    street, city_province_zip, country, province_code = parsed

    if province_code is None:
        await message.answer(
            "⚠️ Не удалось определить провинцию продавца из адреса.\n"
            "Убедитесь, что вторая часть содержит 2-буквенный код "
            "(ON, BC, QC, ...).\n\n"
            "Пример: <code>Toronto, ON M5H 3Y2</code>",
        )
        return

    await state.update_data(
        seller_street=street,
        seller_city_province_zip=city_province_zip,
        seller_country=country,
        seller_province=province_code,
    )

    province_name = CA_PROVINCES[province_code]["name"]

    await state.set_state(ReceiptAmazonCAStates.taxes_choice)
    await message.answer(
        "✅ Адрес продавца сохранён.\n\n"
        f"📌 Провинция продавца определена автоматически: "
        f"<b>{province_name} ({province_code})</b>\n\n"
        "Шаг <b>9 из 15</b>. <b>Включить налоги?</b>\n\n"
        f"Если «Да» — будут применены ставки провинции {province_code}:\n"
        f"• Federal: <b>{CA_PROVINCES[province_code]['federal']}%</b>\n"
        f"• Provincial: <b>{CA_PROVINCES[province_code]['provincial']}%</b>\n\n"
        "Если «Нет» — Federal Tax и Provincial Tax будут $0.00.",
        parse_mode="HTML",
        reply_markup=kb_taxes(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: НАЛОГИ — ДА / НЕТ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ca:taxes:yes")
async def taxes_yes(cb: CallbackQuery, state: FSMContext):
    await state.update_data(taxes_enabled=True)
    await _go_to_vat(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ca:taxes:no")
async def taxes_no(cb: CallbackQuery, state: FSMContext):
    await state.update_data(taxes_enabled=False)
    await _go_to_vat(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: GST/HST (VAT продавца)
# ═══════════════════════════════════════════════════════════════

async def _go_to_vat(
    cb: CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Перевод на шаг ввода VAT продавца."""
    data = await state.get_data()
    seller_name = data.get("seller_name", "<название_продавца>")

    await state.set_state(ReceiptAmazonCAStates.seller_vat)

    text = (
        "✅ Налоги сохранены.\n\n"
        "Шаг <b>10 из 15</b>. <b>GST/HST номер продавца</b>.\n\n"
        "Это налоговые номера продавца, которые он указывает в "
        "своём профиле seller на Amazon или на своём сайте.\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>GST/HST of seller {seller_name} on amazon.ca</code>\n\n"
        "Формат ответа:\n"
        "<code>GST/HST # XXXXX XXXX RT0001</code>\n\n"
        "Если не нашли — нажмите <b>«🎲 Сгенерировать случайный»</b>."
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_vat())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_vat())
    await safe_answer(cb)


@router.callback_query(F.data == "rcpt:amz_ca:vat:restart")
async def vat_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_vat(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ca:vat:random")
async def vat_random(cb: CallbackQuery, state: FSMContext):
    gst = generate_ca_gst_hst()
    await state.update_data(seller_gst=gst, seller_pst="")
    await safe_answer(cb, "✅ Сгенерировано")
    await _after_vat(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ca:vat:manual")
async def vat_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    seller_name = data.get("seller_name", "<название_продавца>")

    text = (
        "✏️ Введите <b>GST/HST</b> одной строкой.\n\n"
        "Пример: <code>GST/HST # 85730 5932 RT0001</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>GST/HST of seller {seller_name} on amazon.ca</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_vat())
    await safe_answer(cb)


@router.message(ReceiptAmazonCAStates.seller_vat)
async def vat_input(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if len(raw) < 3:
        await message.answer("⚠️ Слишком короткая строка.")
        return
    if len(raw) > 200:
        await message.answer("⚠️ Слишком длинная строка (макс. 200 символов).")
        return

    await state.update_data(seller_gst=raw, seller_pst="")
    await _after_vat(message, state, edit=False)


async def _after_vat(
    event: Message | CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Перевод к шагу цены после сохранения VAT."""
    await state.set_state(ReceiptAmazonCAStates.unit_price)

    text = (
        "✅ VAT продавца сохранён.\n\n"
        "Шаг <b>11 из 15</b>. Введите <b>цену за единицу</b> "
        "(CAD, <b>БЕЗ налога</b>).\n\n"
        "Пример: <code>79.95</code>"
    )
    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb_cancel())
    else:
        if edit:
            await safe_edit_text(event.message, text, reply_markup=kb_cancel())
        else:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb_cancel())
        await safe_answer(event)


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ЦЕНА (без налога)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 100 000).\n"
            "Пример: <code>79.95</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptAmazonCAStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>12 из 15</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.qty)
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
    await state.set_state(ReceiptAmazonCAStates.order_date)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>13 из 15</b>. Введите <b>дату заказа</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>24.10.2021</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 13: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonCAStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>24.10.2021</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptAmazonCAStates.shipping)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>14 из 15</b>. <b>Доставка платная?</b>\n\n"
        "Если платная — прибавим 2% от суммы товара (без налога).\n"
        "Если бесплатная — $0.00.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 14: ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ca:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ca:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_asin(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ 15: ASIN
# ═══════════════════════════════════════════════════════════════

async def _go_to_asin(cb: CallbackQuery, state: FSMContext, *, edit: bool) -> None:
    await state.set_state(ReceiptAmazonCAStates.asin)

    text = (
        "✅ Доставка сохранена.\n\n"
        "Шаг <b>15 из 15</b>. <b>ASIN товара</b>.\n\n"
        "Если знаете ASIN — введите его (формат <code>B0XXXXXXXX</code>).\n"
        "Если нет — сгенерируем случайный."
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_asin())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_asin())
    await safe_answer(cb)


@router.callback_query(F.data == "rcpt:amz_ca:asin:restart")
async def asin_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ca:asin:random")
async def asin_random(cb: CallbackQuery, state: FSMContext):
    asin = generate_asin()
    await state.update_data(asin=asin)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ca:asin:manual")
async def asin_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✏️ Введите <b>ASIN</b> вручную (формат <code>B0XXXXXXXX</code>).\n\n"
        "Пример: <code>B07CPFTC3L</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>ASIN of the product {product} on amazon.ca</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_asin())
    await safe_answer(cb)


@router.message(ReceiptAmazonCAStates.asin)
async def asin_input(message: Message, state: FSMContext):
    asin = (message.text or "").strip().upper()
    if not is_valid_asin(asin):
        await message.answer(
            "⚠️ Неверный формат ASIN. Должно быть 10 символов <code>[A-Z0-9]</code>.\n"
            "Пример: <code>B07CPFTC3L</code>",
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

    totals = calculate_totals_ca(
        unit_price=data["unit_price"],
        qty=data["qty"],
        taxes_enabled=data.get("taxes_enabled", False),
        province_code=data.get("seller_province") if data.get("taxes_enabled") else None,
        shipping_paid=data.get("shipping_paid", False),
    )

    d = date.fromisoformat(data["order_date"])
    province_full = CA_PROVINCES[data["province"]]["name"]

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Город:</b> {data['city']}, {province_full}, {data['zip']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"<b>Адрес продавца:</b> {data['seller_street']}, "
        f"{data['seller_city_province_zip']}, {data['seller_country']}\n"
        f"<b>GST/HST:</b> {data['seller_gst'] or '—'}\n"
        f"<b>Цена за ед.:</b> {format_currency_cad(data['unit_price'])}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Дата заказа:</b> {format_date_ca(d)}\n"
        f"<b>Доставка:</b> "
        f"{'платная' if data['shipping_paid'] else 'бесплатная'}\n"
        f"<b>ASIN:</b> <code>{data['asin']}</code>\n\n"
        f"<b>Налоги:</b> "
        f"{'включены (' + str(CA_PROVINCES[data['seller_province']]['name']) + ')' if data.get('taxes_enabled') else 'выключены'}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Invoice Subtotal: <b>{format_currency_cad(totals['invoice_subtotal'])}</b>\n"
        f"📦 Item subtotal: <b>{format_currency_cad(totals['item_subtotal_excl_tax'])}</b>\n"
        f"🧾 Federal Tax: <b>{format_currency_cad(totals['federal_tax_total'])}</b>\n"
        f"🧾 Provincial Tax: <b>{format_currency_cad(totals['provincial_tax_total'])}</b>\n"
        f"💰 <b>Tax subtotal: {format_currency_cad(totals['tax_subtotal'])}</b>"
    )

    await state.set_state(ReceiptAmazonCAStates.preview)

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

@router.callback_query(F.data == "rcpt:amz_ca:render")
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
        # ─── Генерируем номера ───
        bestellnummer = generate_bestellnummer()
        factuurnummer = generate_rechnungsnummer_ca()
        shipment_number = generate_shipment_number_ca()

        # ─── Даты ───
        d = date.fromisoformat(data["order_date"])
        shipment_date = d + timedelta(days=1)

        # ─── Провинция клиента ───
        province_full = CA_PROVINCES[data["province"]]["name"]

        # ─── Пересчёт с учётом доставки ───
        totals = calculate_totals_ca(
            unit_price=data["unit_price"],
            qty=data["qty"],
            taxes_enabled=data.get("taxes_enabled", False),
            province_code=data.get("seller_province") if data.get("taxes_enabled") else None,
            shipping_paid=data["shipping_paid"],
        )

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_CITY": data["city"],
            "CUSTOMER_PROVINCE_FULL": province_full,
            "CUSTOMER_ZIP": data["zip"],

            # ─── Метаданные заказа ───
            "ORDER_DATE_CA": format_date_ca(d),
            "SHIPMENT_DATE_CA": format_date_ca(shipment_date),
            "INVOICE_DATE_CA": format_date_ca(shipment_date),
            "BESTELLNUMMER": bestellnummer,
            "FACTUURNUMMER": factuurnummer,
            "SHIPMENT_NUMBER": shipment_number,

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "ASIN": data["asin"],
            "QTY": str(data["qty"]),
            "UNIT_PRICE": format_currency_cad(totals["unit_price"]),

            # ─── Строка товара ───
            "FEDERAL_TAX": format_currency_cad(totals["federal_tax_per_unit"]),
            "PROVINCIAL_TAX": format_currency_cad(totals["provincial_tax_per_unit"]),
            "LINE_SUBTOTAL": format_currency_cad(totals["item_subtotal_item"]),

            # ─── Строка доставки ───
            "SHIPPING_CHARGE": format_currency_cad(totals["shipping_netto"]),
            "FEDERAL_TAX_SHIPPING": format_currency_cad(totals["federal_tax_shipping"]),
            "PROVINCIAL_TAX_SHIPPING": format_currency_cad(totals["provincial_tax_shipping"]),
            "SHIPPING_LINE_SUBTOTAL": format_currency_cad(totals["item_subtotal_shipping"]),

            # ─── Invoice Subtotal (в шапке) ───
            "GRAND_TOTAL": format_currency_cad(totals["invoice_subtotal"]),

            # ─── Блок внизу ───
            "ITEM_SUBTOTAL_EXCL_TAX": format_currency_cad(totals["item_subtotal_excl_tax"]),
            "FEDERAL_TAX_TOTAL": format_currency_cad(totals["federal_tax_total"]),
            "PROVINCIAL_TAX_TOTAL": format_currency_cad(totals["provincial_tax_total"]),
            "TAX_TOTAL": format_currency_cad(totals["tax_subtotal"]),

            # ─── Продавец ───
            "SELLER_NAME": data["seller_name"],
            "SELLER_STREET": data["seller_street"],
            "SELLER_CITY_PROVINCE_ZIP": data["seller_city_province_zip"],
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_GST": data["seller_gst"],
        }

        output_path = EXPORT_DIR / f"{bestellnummer}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Amazon CA: {}", e)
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
                f"Total: <b>{format_currency_cad(totals['invoice_subtotal'])}</b>"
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
        "User {} сгенерировал чек Amazon CA: {}",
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

@router.callback_query(F.data == "rcpt:amz_ca:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptAmazonCAStates))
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


def _parse_seller_address_ca(
    raw: str,
) -> tuple[str, str, str, str | None] | None:
    """
    Парсит адрес продавца (CA) формата:
        улица, ..., страна

    Минимум 4 части через запятую. Провинция (полное название или код)
    ищется в средней части.

    Пример:
      "40 King Street West 47th Floor, Toronto, Ontario, M5H 3Y2, Canada"
        → street = "40 King Street West 47th Floor"
        → middle = "Toronto, Ontario, M5H 3Y2"
        → country = "Canada"
        → province_code = "ON"

      "40 King Street West, Toronto, ON M5H 3Y2, Canada"
        → street = "40 King Street West"
        → middle = "Toronto, ON M5H 3Y2"
        → country = "Canada"
        → province_code = "ON"

    Возвращает (street, middle, country, province_code) или None.
    province_code может быть None, если провинция не распознана.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) < 4:
        return None

    street = parts[0]
    country = parts[-1]
    middle = ", ".join(parts[1:-1])

    if not street or not middle or not country:
        return None

    province_code = extract_ca_province_from_text(middle)
    return street, middle, country, province_code