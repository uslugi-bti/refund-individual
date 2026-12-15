"""
Amazon AE — генерация чека (Tax Invoice).

FSM-диалог на 13 шагов:
  1.  Полное имя
  2.  Улица + дом
  3.  Город
  4.  PLZ (почтовый индекс)
  5.  Название товара
  6.  Название продавца (Sold by)
  7.  Адрес продавца (улица, район, город, PLZ, страна)
  8.  VAT продавца
  9.  Цена за единицу (AED, с VAT)
 10.  Количество
 11.  Дата покупки (DD.MM.YYYY на вводе)
 12.  Доставка платная? (inline)
 13.  ASIN — ввод вручную или генерация

После — превью и генерация PDF (2 страницы).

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

from states.states import ReceiptAmazonAEStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    AE_VAT_PERCENT,
    AE_VAT_RATE,
    format_aed,
    format_date_ae,
    generate_asin,
    generate_bestellnummer,
    generate_tax_invoice_number_ae,
    is_valid_asin,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_amazon_ae")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "amazon_ae" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ae:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная", callback_data="rcpt:amz_ae:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:amz_ae:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ae:cancel")],
    ])


def kb_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_ae:asin:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_ae:asin:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ae:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:amz_ae:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ae:cancel")],
    ])


def kb_back_to_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к ASIN", callback_data="rcpt:amz_ae:asin:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_ae:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ae:start")
async def start_amazon_ae(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    """Точка входа через callback-фильтр."""
    await begin_amazon_ae(cb, state, db_user)


async def begin_amazon_ae(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM Amazon AE."""
    await state.clear()
    await state.set_state(ReceiptAmazonAEStates.name)

    text = (
        "🧾 <b>Создание чека Amazon (AE — UAE)</b>\n\n"
        "Шаг <b>1 из 13</b>. Введите <b>имя и фамилию</b> получателя "
        "(латиницей).\n\n"
        "Пример: <code>Ivan Petrov</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Amazon AE", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами, латиницей.\n"
            "Пример: <code>Ivan Petrov</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptAmazonAEStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 13</b>. Введите <b>улицу и номер дома/квартиры</b>.\n\n"
        "Пример: <code>Corniche Tower, Apt.3503</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptAmazonAEStates.city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 13</b>. Введите <b>район и город</b> "
        "(можно через запятую).\n\n"
        "Пример: <code>Al Rumailah 2, Ajman</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД / РАЙОН
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptAmazonAEStates.zip)
    await message.answer(
        "✅ Район/город сохранён.\n\n"
        "Шаг <b>4 из 13</b>. Введите <b>почтовый индекс</b> "
        "(можно прочерк <code>-</code>, если не знаете).\n\n"
        "Пример: <code>3503</code> или <code>-</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: PLZ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.zip)
async def step_zip(message: Message, state: FSMContext):
    zip_code = (message.text or "").strip()
    if zip_code != "-" and not re.fullmatch(r"[A-Za-z0-9\- ]{2,12}", zip_code):
        await message.answer(
            "⚠️ Неверный формат индекса. Введите номер или <code>-</code>.",
        )
        return

    await state.update_data(zip=zip_code)
    await state.set_state(ReceiptAmazonAEStates.product)
    await message.answer(
        "✅ Индекс сохранён.\n\n"
        "Шаг <b>5 из 13</b>. Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>Pringles Sour Cream & Onion 165gms</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptAmazonAEStates.seller_name)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>6 из 13</b>. Введите <b>название продавца</b> "
        "(кто продал товар на Amazon).\n\n"
        "Пример: <code>Q-Tech General Trading LLC</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Продавец {product} на amazon.ae</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ПРОДАВЕЦ (название)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.seller_name)
async def step_seller_name(message: Message, state: FSMContext):
    seller_name = (message.text or "").strip()
    if len(seller_name) < 2:
        await message.answer("⚠️ Слишком короткое название продавца.")
        return
    if len(seller_name) > 100:
        await message.answer("⚠️ Слишком длинное название (макс. 100 символов).")
        return

    await state.update_data(seller_name=seller_name)
    await state.set_state(ReceiptAmazonAEStates.seller_address)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>7 из 13</b>. Введите <b>адрес продавца</b> "
        "в формате:\n"
        "<code>улица, район, город, PLZ, страна</code>\n\n"
        "Пример: <code>IBN Battuta Gate office 602, The Gardens, Dubai, 54107, United Arab Emirates</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Адрес продавца {seller_name} на amazon.ae. "
        "Выдать в формате \"улица, район, город, PLZ, страна\" через запятую на английском</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ПРОДАВЕЦ (адрес — 5 частей)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.seller_address)
async def step_seller_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()

    parsed = _parse_seller_address_ae(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно четыре запятые:\n"
            "<code>улица, район, город, PLZ, страна</code>\n\n"
            "Пример: <code>IBN Battuta Gate office 602, The Gardens, Dubai, 54107, United Arab Emirates</code>",
        )
        return

    street, district, city, zip_code, country = parsed

    await state.update_data(
        seller_street=street,
        seller_district=district,
        seller_city=city,
        seller_zip=zip_code,
        seller_country=country,
    )

    data = await state.get_data()
    seller_name = data.get("seller_name", "<название_продавца>")

    await state.set_state(ReceiptAmazonAEStates.seller_vat)
    await message.answer(
        "✅ Адрес продавца сохранён.\n\n"
        "Шаг <b>8 из 13</b>. Введите <b>VAT продавца</b> "
        "(TRN — Tax Registration Number, ОАЭ).\n\n"
        "Формат: обычно 15 цифр.\n"
        "Пример: <code>100483307300003</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Выдать VAT продавца {seller_name} на amazon.ae</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ПРОДАВЕЦ (VAT)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.seller_vat)
async def step_seller_vat(message: Message, state: FSMContext):
    vat = (message.text or "").strip().replace(" ", "")
    if not re.fullmatch(r"[A-Z0-9\-]{8,20}", vat):
        await message.answer(
            "⚠️ Неверный формат VAT/TRN.\n"
            "Ожидается 8–20 символов (обычно 15 цифр).\n\n"
            "Пример: <code>100483307300003</code>",
        )
        return

    await state.update_data(seller_vat=vat)
    await state.set_state(ReceiptAmazonAEStates.unit_price)
    await message.answer(
        "✅ VAT продавца сохранён.\n\n"
        "Шаг <b>9 из 13</b>. Введите <b>цену за единицу</b> (AED, с VAT).\n\n"
        "Пример: <code>6.84</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>6.84</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptAmazonAEStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>10 из 13</b>. Введите <b>количество</b> (целое число).\n\n"
        "Пример: <code>2</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.qty)
async def step_qty(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("⚠️ Введите целое число. Пример: <code>2</code>")
        return
    qty = int(raw)
    if qty < 1 or qty > 100:
        await message.answer("⚠️ Количество должно быть от 1 до 100.")
        return

    await state.update_data(qty=qty)
    await state.set_state(ReceiptAmazonAEStates.order_date)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>11 из 13</b>. Введите <b>дату покупки</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>07.03.2023</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonAEStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>07.03.2023</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptAmazonAEStates.shipping)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>12 из 13</b>. <b>Доставка платная?</b>\n\n"
        "Если платная — прибавим 2% от суммы без налога.\n"
        "Если бесплатная — 0 AED.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_ae:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ae:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_asin(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ 13: ASIN
# ═══════════════════════════════════════════════════════════════

async def _go_to_asin(
    cb: CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Перевод на шаг ASIN."""
    await state.set_state(ReceiptAmazonAEStates.asin)

    text = (
        "✅ Доставка сохранена.\n\n"
        "Шаг <b>13 из 13</b>. <b>ASIN товара</b>.\n\n"
        "Если знаете ASIN — введите его (формат <code>B0XXXXXXXX</code> или "
        "<code>B0XXXXXXXX</code>-подобный).\n"
        "Если нет — сгенерируем случайный."
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_asin())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_asin())
    await safe_answer(cb)


@router.callback_query(F.data == "rcpt:amz_ae:asin:restart")
async def asin_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ae:asin:random")
async def asin_random(cb: CallbackQuery, state: FSMContext):
    asin = generate_asin()
    await state.update_data(asin=asin)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_ae:asin:manual")
async def asin_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✏️ Введите <b>ASIN</b> вручную (формат <code>B0XXXXXXXX</code>).\n\n"
        "Пример: <code>B01K21QU0A</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>ASIN {product} на amazon.ae</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_asin())
    await safe_answer(cb)


@router.message(ReceiptAmazonAEStates.asin)
async def asin_input(message: Message, state: FSMContext):
    asin = (message.text or "").strip().upper()
    if not is_valid_asin(asin):
        await message.answer(
            "⚠️ Неверный формат ASIN. Должно быть 10 символов <code>[A-Z0-9]</code>, "
            "начинается с <code>B0</code>.\n"
            "Пример: <code>B01K21QU0A</code>",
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

    totals = _calculate_totals_ae(
        unit_price=data["unit_price"],
        qty=data["qty"],
        shipping_paid=data["shipping_paid"],
    )

    d = date.fromisoformat(data["order_date"])

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Район/город:</b> {data['city']}\n"
        f"<b>Индекс:</b> {data['zip']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"<b>Адрес продавца:</b> {data['seller_street']}, "
        f"{data['seller_district']}, {data['seller_city']}, "
        f"{data['seller_zip']}, {data['seller_country']}\n"
        f"<b>VAT продавца:</b> <code>{data['seller_vat']}</code>\n\n"
        f"<b>Цена за ед.:</b> {format_aed(data['unit_price'])}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Дата покупки:</b> {format_date_ae(d)}\n"
        f"<b>Доставка:</b> "
        f"{'платная (2%)' if data['shipping_paid'] else 'бесплатная'}\n"
        f"<b>ASIN:</b> <code>{data['asin']}</code>\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Сумма без VAT: <b>{format_aed(totals['subtotal_netto'])}</b>\n"
        f"🧾 VAT {AE_VAT_PERCENT}%: <b>{format_aed(totals['vat_total'])}</b>\n"
        f"💰 <b>Итого: {format_aed(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptAmazonAEStates.preview)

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

@router.callback_query(F.data == "rcpt:amz_ae:render")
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
        totals = _calculate_totals_ae(
            unit_price=data["unit_price"],
            qty=data["qty"],
            shipping_paid=data["shipping_paid"],
        )

        order_number = generate_bestellnummer()
        tax_invoice_number = generate_tax_invoice_number_ae()

        d = date.fromisoformat(data["order_date"])
        date_ae = format_date_ae(d)

        substitutions = {
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_DISTRICT": data["city"],
            "CUSTOMER_CITY_ZIP": data["zip"],

            "ORDER_DATE_AE": date_ae,
            "ORDER_NUMBER": order_number,
            "TAX_INVOICE_NUMBER": tax_invoice_number,

            "PRODUCT_DESC": data["product"],
            "ASIN": data["asin"],
            "QTY": str(data["qty"]),

            "UNIT_PRICE_NETTO": format_aed(totals["unit_netto"]),
            "UNIT_PRICE_BRUTTO": format_aed(totals["unit_brutto"]),
            "UNIT_VAT": format_aed(totals["unit_vat"]),
            "LINE_TOTAL_BRUTTO": format_aed(totals["line_brutto"]),

            "VAT_PERCENT": str(AE_VAT_PERCENT),
            "VAT_AMOUNT_TOTAL": format_aed(totals["vat_total"]),
            "SUBTOTAL_NETTO": format_aed(totals["subtotal_netto"]),
            "GRAND_TOTAL": format_aed(totals["grand_total"]),

            "SELLER_NAME": data["seller_name"],
            "SELLER_STREET": data["seller_street"],
            "SELLER_DISTRICT": data["seller_district"],
            "SELLER_CITY_ZIP": f"{data['seller_city']}, {data['seller_zip']}",
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_VAT": data["seller_vat"],
        }

        output_path = EXPORT_DIR / f"{order_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Amazon AE: {}", e)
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
                f"Order Number: <code>{order_number}</code>\n"
                f"Tax Invoice Number: <code>{tax_invoice_number}</code>\n"
                f"Итого: <b>{format_aed(totals['grand_total'])}</b>"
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
        "User {} сгенерировал чек Amazon AE: {}",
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

@router.callback_query(F.data == "rcpt:amz_ae:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptAmazonAEStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание чека отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """Минимум 2 слова, латиница + умляуты/диакритика, 3–64 символа."""
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿ.\-' ]+", name))


def _parse_seller_address_ae(raw: str) -> tuple[str, str, str, str, str] | None:
    """
    Парсит адрес продавца (AE) формата:
        улица, район, город, PLZ, страна

    Возвращает (street, district, city, zip, country) или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 5:
        return None
    street, district, city, zip_code, country = parts
    if not street or not district or not city or not zip_code or not country:
        return None
    return street, district, city, zip_code, country


def _calculate_totals_ae(
    unit_price: float,
    qty: int,
    shipping_paid: bool,
) -> dict:
    """
    Считает итоги для AE-чека с VAT 5%.
    unit_price — brutto (как вводит юзер).
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    unit_brutto = round(unit_price, 2)
    unit_netto = round(unit_brutto / (1 + AE_VAT_RATE), 2)
    unit_vat = round(unit_brutto - unit_netto, 2)

    line_netto = round(unit_netto * qty, 2)
    line_brutto = round(unit_brutto * qty, 2)
    line_vat = round(line_brutto - line_netto, 2)

    if shipping_paid:
        shipping_netto = round(line_netto * 0.02, 2)
        shipping_brutto = round(shipping_netto * (1 + AE_VAT_RATE), 2)
        shipping_vat = round(shipping_brutto - shipping_netto, 2)
    else:
        shipping_netto = 0.0
        shipping_brutto = 0.0
        shipping_vat = 0.0

    subtotal_netto = round(line_netto + shipping_netto, 2)
    vat_total = round(line_vat + shipping_vat, 2)
    grand_total = round(subtotal_netto + vat_total, 2)

    return {
        "unit_netto": unit_netto,
        "unit_brutto": unit_brutto,
        "unit_vat": unit_vat,
        "line_netto": line_netto,
        "line_brutto": line_brutto,
        "line_vat": line_vat,
        "shipping_netto": shipping_netto,
        "shipping_brutto": shipping_brutto,
        "shipping_vat": shipping_vat,
        "subtotal_netto": subtotal_netto,
        "vat_total": vat_total,
        "grand_total": grand_total,
    }