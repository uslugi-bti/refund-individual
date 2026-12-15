"""
Amazon GB (UK) — генерация чека (Invoice).

FSM-диалог на 14 шагов:
  1.  Полное имя
  2.  Улица + дом
  3.  Город
  4.  Postcode (SW17 0JH)
  5.  Название товара
  6.  Название продавца (Sold by)
  7.  Адрес продавца (улица, город, индекс, страна)
  8.  VAT # продавца (DE + 9 цифр)
  9.  Ставка VAT (inline: 0% / 5% / 20%)
 10.  Цена за единицу (£, БЕЗ VAT — excl. VAT)
 11.  Количество
 12.  Дата покупки (DD.MM.YYYY на вводе, выводим "22 February 2026")
 13.  Доставка платная? (inline)
 14.  ASIN — ввод вручную или генерация

После — превью и генерация PDF.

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
from states.states import ReceiptAmazonGBStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    GB_VAT_RATES,
    calculate_totals_gb,
    format_date_gb,
    format_gbp,
    generate_asin,
    generate_bestellnummer,
    generate_invoice_number_gb,
    generate_payment_reference_gb,
    is_valid_asin,
    is_valid_gb_postcode,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_amazon_gb")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "amazon_gb" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_gb:cancel")],
    ])


def kb_vat() -> InlineKeyboardMarkup:
    """Выбор ставки VAT: 0% (zero-rated), 5% (reduced), 20% (standard)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="0% (zero-rated)", callback_data="rcpt:amz_gb:vat:0"),
            InlineKeyboardButton(text="5% (reduced)", callback_data="rcpt:amz_gb:vat:5"),
        ],
        [
            InlineKeyboardButton(text="20% (standard)", callback_data="rcpt:amz_gb:vat:20"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_gb:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная", callback_data="rcpt:amz_gb:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:amz_gb:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_gb:cancel")],
    ])


def kb_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_gb:asin:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_gb:asin:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_gb:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:amz_gb:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_gb:cancel")],
    ])


def kb_back_to_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к ASIN", callback_data="rcpt:amz_gb:asin:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_gb:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_gb:start")
async def start_amazon_gb(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_amazon_gb(cb, state, db_user)


async def begin_amazon_gb(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM Amazon GB."""
    await state.clear()
    await state.set_state(ReceiptAmazonGBStates.name)

    text = (
        "🧾 <b>Создание чека Amazon (GB)</b>\n\n"
        "Шаг <b>1 из 14</b>. Введите <b>имя и фамилию</b> получателя "
        "(латиницей).\n\n"
        "Пример: <code>Laurence Whitcombe</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Amazon GB", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами, латиницей.\n"
            "Пример: <code>Laurence Whitcombe</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptAmazonGBStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 14</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Unnits 7, St. Martin's Way</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptAmazonGBStates.city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 14</b>. Введите <b>населённый пункт</b> (город).\n\n"
        "Пример: <code>Tooting London</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое название города.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptAmazonGBStates.zip)
    await message.answer(
        "✅ Город сохранён.\n\n"
        "Шаг <b>4 из 14</b>. Введите <b>postcode</b> "
        "(британский почтовый индекс).\n\n"
        "Примеры: <code>SW17 0JH</code>, <code>EC2A 2FA</code>, "
        "<code>M1 1AE</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: POSTCODE
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.zip)
async def step_zip(message: Message, state: FSMContext):
    postcode = (message.text or "").strip().upper()
    if not is_valid_gb_postcode(postcode):
        await message.answer(
            "⚠️ Неверный формат UK postcode.\n"
            "Формат: 2 буквы + 1–2 цифры + буква? + пробел + 1 цифра + 2 буквы.\n\n"
            "Примеры: <code>SW17 0JH</code>, <code>EC2A 2FA</code>",
        )
        return

    await state.update_data(zip=postcode)
    await state.set_state(ReceiptAmazonGBStates.product)
    await message.answer(
        "✅ Postcode сохранён.\n\n"
        "Шаг <b>5 из 14</b>. Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>Ray-Ban Meta (Gen 2), Wayfarer Large</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptAmazonGBStates.seller_name)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>6 из 14</b>. Введите <b>название продавца</b> "
        "(кто продал товар на Amazon).\n\n"
        "Пример: <code>Amazon EU S.à r.l., UK Branch</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Seller of the {product} on amazon.co.uk</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ПРОДАВЕЦ (название)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.seller_name)
async def step_seller_name(message: Message, state: FSMContext):
    seller_name = (message.text or "").strip()
    if len(seller_name) < 2:
        await message.answer("⚠️ Слишком короткое название продавца.")
        return
    if len(seller_name) > 100:
        await message.answer("⚠️ Слишком длинное название (макс. 100 символов).")
        return

    await state.update_data(seller_name=seller_name)
    await state.set_state(ReceiptAmazonGBStates.seller_address)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>7 из 14</b>. Введите <b>адрес продавца</b> в формате:\n"
        "<code>улица дом, город, индекс, страна</code>\n\n"
        "Пример: <code>1 Principal Place, London, EC2A 2FA, United Kingdom</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f'<code>Address of "{seller_name}" on amazon.co.uk. '
        "Return in format \"street, city, postcode, country\"</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ПРОДАВЕЦ (адрес — 4 части)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.seller_address)
async def step_seller_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()

    parsed = _parse_seller_address_gb(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно три запятые:\n"
            "<code>улица дом, город, индекс, страна</code>\n\n"
            "Пример: <code>1 Principal Place, London, EC2A 2FA, United Kingdom</code>",
        )
        return

    street, city, zip_code, country = parsed

    await state.update_data(
        seller_street=street,
        seller_city=city,
        seller_zip=zip_code,
        seller_country=country,
    )

    data = await state.get_data()
    seller_name = data.get("seller_name", "<название_продавца>")

    await state.set_state(ReceiptAmazonGBStates.seller_vat)
    await message.answer(
        "✅ Адрес продавца сохранён.\n\n"
        "Шаг <b>8 из 14</b>. Введите <b>VAT # продавца</b>.\n\n"
        "Примеры: <code>DE727275821</code> (Amazon EU Branch), "
        "<code>GB727255821</code> (Amazon UK)\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f'<code>VAT number of "{seller_name}" on amazon.co.uk</code>',
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ПРОДАВЕЦ (VAT)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.seller_vat)
async def step_seller_vat(message: Message, state: FSMContext):
    # Без валидации: Amazon UK использует разные VAT-форматы в зависимости
    # от того, кто продавец (DE... для EU Branch, GB... для UK). Пусть юзер
    # вводит как есть — на реальных чеках встречаются оба варианта.
    vat = (message.text or "").strip().upper().replace(" ", "")
    if not vat:
        await message.answer("⚠️ Введите VAT # продавца.")
        return

    await state.update_data(seller_vat=vat)
    await state.set_state(ReceiptAmazonGBStates.vat_percent)
    await message.answer(
        "✅ VAT # сохранён.\n\n"
        "Шаг <b>9 из 14</b>. Выберите <b>ставку VAT</b> для товара:\n\n"
        "• <b>0%</b> — zero-rated (книги, детская одежда, продукты)\n"
        "• <b>5%</b> — reduced (энергия, детские автокресла)\n"
        "• <b>20%</b> — standard (большинство товаров)",
        parse_mode="HTML",
        reply_markup=kb_vat(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: СТАВКА VAT (inline)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:amz_gb:vat:"))
async def step_vat_percent(cb: CallbackQuery, state: FSMContext):
    vat_code = cb.data.split(":")[-1]
    if vat_code not in GB_VAT_RATES:
        await safe_answer(cb, "Неизвестная ставка VAT", show_alert=True)
        return

    vat_percent = GB_VAT_RATES[vat_code]
    await state.update_data(vat_percent=vat_percent)

    await state.set_state(ReceiptAmazonGBStates.unit_price)
    await safe_edit_text(
        cb.message,
        f"✅ Ставка VAT: <b>{vat_code}%</b>\n\n"
        f"Шаг <b>10 из 14</b>. Введите <b>цену за единицу</b> "
        f"(£, <b>БЕЗ VAT</b> — excl. VAT).\n\n"
        f"Пример: <code>303.20</code>",
        reply_markup=kb_cancel(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 100 000).\n"
            "Пример: <code>303.20</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptAmazonGBStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>11 из 14</b>. Введите <b>количество</b> (целое число).\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.qty)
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
    await state.set_state(ReceiptAmazonGBStates.order_date)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>12 из 14</b>. Введите <b>дату покупки</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>22.02.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonGBStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>22.02.2026</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptAmazonGBStates.shipping)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>13 из 14</b>. <b>Доставка платная?</b>\n\n"
        "Если платная — прибавим 2% от суммы без налога.\n"
        "Если бесплатная — 0 £.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 13: ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_gb:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_gb:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_asin(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ 14: ASIN
# ═══════════════════════════════════════════════════════════════

async def _go_to_asin(
    cb: CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Перевод на шаг ASIN."""
    await state.set_state(ReceiptAmazonGBStates.asin)

    text = (
        "✅ Доставка сохранена.\n\n"
        "Шаг <b>14 из 14</b>. <b>ASIN товара</b>.\n\n"
        "Если знаете ASIN — введите его (формат <code>B0XXXXXXXX</code>).\n"
        "Если нет — сгенерируем случайный."
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_asin())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_asin())
    await safe_answer(cb)


@router.callback_query(F.data == "rcpt:amz_gb:asin:restart")
async def asin_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_gb:asin:random")
async def asin_random(cb: CallbackQuery, state: FSMContext):
    asin = generate_asin()
    await state.update_data(asin=asin)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_gb:asin:manual")
async def asin_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✏️ Введите <b>ASIN</b> вручную (формат <code>B0XXXXXXXX</code>).\n\n"
        "Пример: <code>B07HNQJ26W</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>ASIN of the {product} on amazon.co.uk</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_asin())
    await safe_answer(cb)


@router.message(ReceiptAmazonGBStates.asin)
async def asin_input(message: Message, state: FSMContext):
    asin = (message.text or "").strip().upper()
    if not is_valid_asin(asin):
        await message.answer(
            "⚠️ Неверный формат ASIN. Должно быть 10 символов <code>[A-Z0-9]</code>, "
            "начинается с <code>B0</code>.\n"
            "Пример: <code>B07HNQJ26W</code>",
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
    """Показ превью перед генерацией."""
    data = await state.get_data()

    totals = calculate_totals_gb(
        unit_price=data["unit_price"],
        qty=data["qty"],
        vat_percent=data["vat_percent"],
        shipping_paid=data["shipping_paid"],
    )

    d = date.fromisoformat(data["order_date"])
    vat_pct = int(data["vat_percent"])

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Город:</b> {data['city']}\n"
        f"<b>Postcode:</b> {data['zip']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"<b>Адрес продавца:</b> {data['seller_street']}, "
        f"{data['seller_city']}, {data['seller_zip']}, {data['seller_country']}\n"
        f"<b>VAT #:</b> <code>{data['seller_vat']}</code>\n\n"
        f"<b>Ставка VAT:</b> {vat_pct}%\n"
        f"<b>Цена за ед. (excl. VAT):</b> {format_gbp(data['unit_price'])}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Дата покупки:</b> {format_date_gb(d)}\n"
        f"<b>Доставка:</b> "
        f"{'платная (2%)' if data['shipping_paid'] else 'бесплатная'}\n"
        f"<b>ASIN:</b> <code>{data['asin']}</code>\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Сумма без VAT: <b>{format_gbp(totals['subtotal_netto'])}</b>\n"
        f"🧾 VAT {vat_pct}%: <b>{format_gbp(totals['vat_total'])}</b>\n"
        f"💰 <b>Итого: {format_gbp(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptAmazonGBStates.preview)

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

@router.callback_query(F.data == "rcpt:amz_gb:render")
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
        totals = calculate_totals_gb(
            unit_price=data["unit_price"],
            qty=data["qty"],
            vat_percent=data["vat_percent"],
            shipping_paid=data["shipping_paid"],
        )

        order_number = generate_bestellnummer()
        invoice_number = generate_invoice_number_gb()
        payment_reference = generate_payment_reference_gb()

        d = date.fromisoformat(data["order_date"])
        vat_pct = int(data["vat_percent"])

        substitutions = {
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_CITY_ZIP": f"{data['city']} {data['zip']}",

            "ORDER_DATE_GB": format_date_gb(d),
            "ORDER_NUMBER": order_number,
            "INVOICE_NUMBER": invoice_number,
            "PAYMENT_REFERENCE": payment_reference,

            "PRODUCT_DESC": data["product"],
            "ASIN": data["asin"],
            "QTY": str(data["qty"]),

            "UNIT_PRICE_NETTO": format_gbp(totals["unit_netto"]),
            "UNIT_PRICE_BRUTTO": format_gbp(totals["unit_brutto"]),
            "LINE_TOTAL_NETTO": format_gbp(totals["line_netto"]),
            "LINE_TOTAL_BRUTTO": format_gbp(totals["line_brutto"]),

            "VAT_PERCENT": str(vat_pct),
            "VAT_AMOUNT": format_gbp(totals["line_vat"]),
            "VAT_AMOUNT_TOTAL": format_gbp(totals["vat_total"]),
            "SUBTOTAL_NETTO": format_gbp(totals["subtotal_netto"]),
            "GRAND_TOTAL": format_gbp(totals["grand_total"]),

            "SHIPPING_NETTO": format_gbp(totals["shipping_netto"]),
            "SHIPPING_BRUTTO": format_gbp(totals["shipping_brutto"]),

            "SELLER_NAME": data["seller_name"],
            "SELLER_STREET": data["seller_street"],
            "SELLER_CITY": data["seller_city"],
            "SELLER_ZIP": data["seller_zip"],
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_VAT": data["seller_vat"],
        }

        output_path = EXPORT_DIR / f"{order_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Amazon GB: {}", e)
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
                f"Order #: <code>{order_number}</code>\n"
                f"Invoice #: <code>{invoice_number}</code>\n"
                f"Total: <b>{format_gbp(totals['grand_total'])}</b>"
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
        "User {} сгенерировал чек Amazon GB: {}",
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

@router.callback_query(F.data == "rcpt:amz_gb:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptAmazonGBStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание чека отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """
    Валидация имени: минимум 2 слова, латиница, 3–64 символа.
    """
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿ.\-' ]+", name))


def _parse_seller_address_gb(raw: str) -> tuple[str, str, str, str] | None:
    """
    Парсит адрес продавца (GB) формата:
        улица дом, город, postcode, страна

    Возвращает (street, city, zip, country) или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        return None
    street, city, zip_code, country = parts
    if not street or not city or not zip_code or not country:
        return None
    return street, city, zip_code, country