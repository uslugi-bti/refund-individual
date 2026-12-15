"""
Amazon ES — генерация чека (Factura).

FSM-диалог на 15 шагов:
  1.  Полное имя
  2.  Улица + дом
  3.  Город
  4.  Провинция / регион
  5.  Código postal (5 цифр)
  6.  Название товара
  7.  Название продавца (Vendido por)
  8.  Адрес продавца (улица дом, город, индекс, страна)
  9.  IVA продавца (ESW0184081H)
 10.  Ставка IVA (inline: 4% / 10% / 21%)
 11.  Цена за единицу (€, БЕЗ IVA — IVA excluido)
 12.  Количество
 13.  Дата покупки (DD.MM.YYYY на вводе, выводим "26 mayo 2026")
 14.  Envío платная? (inline)
 15.  ASIN — ввод вручную или генерация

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
from states.states import ReceiptAmazonESStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    ES_VAT_RATES,
    calculate_totals_es,
    format_date_es,
    format_euro,
    generate_asin,
    generate_bestellnummer,
    generate_numero_documento_es,
    generate_referencia_pago_es,
    is_valid_asin,
    is_valid_es_zip,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_amazon_es")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "amazon_es" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_es:cancel")],
    ])


def kb_vat() -> InlineKeyboardMarkup:
    """Выбор ставки IVA: 4% (superreducido), 10% (reducido), 21% (general)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="4% (superreducido)", callback_data="rcpt:amz_es:vat:4"),
            InlineKeyboardButton(text="10% (reducido)", callback_data="rcpt:amz_es:vat:10"),
        ],
        [
            InlineKeyboardButton(text="21% (general)", callback_data="rcpt:amz_es:vat:21"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_es:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная", callback_data="rcpt:amz_es:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:amz_es:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_es:cancel")],
    ])


def kb_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_es:asin:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_es:asin:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_es:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:amz_es:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_es:cancel")],
    ])


def kb_back_to_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к ASIN", callback_data="rcpt:amz_es:asin:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_es:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_es:start")
async def start_amazon_es(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_amazon_es(cb, state, db_user)


async def begin_amazon_es(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM Amazon ES."""
    await state.clear()
    await state.set_state(ReceiptAmazonESStates.name)

    text = (
        "🧾 <b>Создание чека Amazon (ES)</b>\n\n"
        "Шаг <b>1 из 15</b>. Введите <b>имя и фамилию</b> получателя "
        "(латиницей).\n\n"
        "Пример: <code>Artem Still</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Amazon ES", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами, латиницей.\n"
            "Пример: <code>Artem Still</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptAmazonESStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 15</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Arbolantxa Rafaella, Deyso, 57</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptAmazonESStates.city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 15</b>. Введите <b>населённый пункт</b> (город).\n\n"
        "Пример: <code>Bilbao</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое название города.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptAmazonESStates.province)
    await message.answer(
        "✅ Город сохранён.\n\n"
        "Шаг <b>4 из 15</b>. Введите <b>провинцию / регион</b>.\n\n"
        "Примеры: <code>Bizkaia</code>, <code>Madrid</code>, "
        "<code>Barcelona</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ПРОВИНЦИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.province)
async def step_province(message: Message, state: FSMContext):
    province = (message.text or "").strip()
    if len(province) < 2:
        await message.answer("⚠️ Слишком короткое название провинции.")
        return

    await state.update_data(province=province)
    await state.set_state(ReceiptAmazonESStates.zip)
    await message.answer(
        "✅ Провинция сохранена.\n\n"
        "Шаг <b>5 из 15</b>. Введите <b>почтовый индекс</b> "
        "(5 цифр, Испания).\n\n"
        "Пример: <code>48014</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ZIP
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.zip)
async def step_zip(message: Message, state: FSMContext):
    zip_code = (message.text or "").strip()
    if not is_valid_es_zip(zip_code):
        await message.answer(
            "⚠️ Código postal в Испании — 5 цифр.\n"
            "Пример: <code>48014</code>",
        )
        return

    await state.update_data(zip=zip_code)
    await state.set_state(ReceiptAmazonESStates.product)
    await message.answer(
        "✅ Código postal сохранён.\n\n"
        "Шаг <b>6 из 15</b>. Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>Pringles Hot Chili Lime | Aperitivo salado</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptAmazonESStates.seller_name)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>7 из 15</b>. Введите <b>название продавца</b> "
        "(кто продал товар).\n\n"
        "Пример: <code>Amazon EU S.à r.l., Sucursal en España</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Vendedor {product} en amazon.es</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ПРОДАВЕЦ (название)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.seller_name)
async def step_seller_name(message: Message, state: FSMContext):
    seller_name = (message.text or "").strip()
    if len(seller_name) < 2:
        await message.answer("⚠️ Слишком короткое название продавца.")
        return
    if len(seller_name) > 100:
        await message.answer("⚠️ Слишком длинное название (макс. 100 символов).")
        return

    await state.update_data(seller_name=seller_name)
    await state.set_state(ReceiptAmazonESStates.seller_address)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>8 из 15</b>. Введите <b>адрес продавца</b> в формате:\n"
        "<code>улица дом, город, индекс, страна</code>\n\n"
        "Пример: <code>Calle de Ramírez de Prado 5, Madrid, 28045, España</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f'<code>Адрес продавца "{seller_name}" на amazon.es. '
        "Выдать в формате \"улица дом, город, индекс, страна\"</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ПРОДАВЕЦ (адрес — 4 части)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.seller_address)
async def step_seller_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()

    parsed = _parse_seller_address_es(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно три запятые:\n"
            "<code>улица дом, город, индекс, страна</code>\n\n"
            "Пример: <code>Calle de Ramírez de Prado 5, Madrid, 28045, España</code>",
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

    await state.set_state(ReceiptAmazonESStates.seller_vat)
    await message.answer(
        "✅ Адрес продавца сохранён.\n\n"
        "Шаг <b>9 из 15</b>. Введите <b>IVA продавца</b> "
        "(испанский NIF).\n\n"
        "Формат: <code>ES</code> + буква + 7 цифр + буква/цифра.\n"
        "Пример: <code>ESW0184081H</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f'<code>NIF продавца "{seller_name}" на amazon.es</code>',
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ПРОДАВЕЦ (IVA)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.seller_vat)
async def step_seller_vat(message: Message, state: FSMContext):
    vat = (message.text or "").strip().upper().replace(" ", "")
    if not re.fullmatch(r"ES[A-Z]\d{7}[A-Z0-9]", vat):
        await message.answer(
            "⚠️ Неверный формат IVA.\n"
            "Должно быть: <code>ES</code> + буква + 7 цифр + буква/цифра.\n\n"
            "Пример: <code>ESW0184081H</code>",
        )
        return

    await state.update_data(seller_vat=vat)
    await state.set_state(ReceiptAmazonESStates.vat_percent)
    await message.answer(
        "✅ IVA продавца сохранён.\n\n"
        "Шаг <b>10 из 15</b>. Выберите <b>ставку IVA</b> для товара:\n\n"
        "• <b>4%</b> — superreducido (продукты, книги, лекарства)\n"
        "• <b>10%</b> — reducido (большинство продуктов питания)\n"
        "• <b>21%</b> — general (стандартная ставка)",
        parse_mode="HTML",
        reply_markup=kb_vat(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: СТАВКА IVA (inline)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:amz_es:vat:"))
async def step_vat_percent(cb: CallbackQuery, state: FSMContext):
    vat_code = cb.data.split(":")[-1]
    if vat_code not in ES_VAT_RATES:
        await safe_answer(cb, "Неизвестная ставка IVA", show_alert=True)
        return

    vat_percent = ES_VAT_RATES[vat_code]
    await state.update_data(vat_percent=vat_percent)

    await state.set_state(ReceiptAmazonESStates.unit_price)
    await safe_edit_text(
        cb.message,
        f"✅ Ставка IVA: <b>{vat_code}%</b>\n\n"
        f"Шаг <b>11 из 15</b>. Введите <b>цену за единицу</b> "
        f"(€, <b>БЕЗ IVA</b> — IVA excluido).\n\n"
        f"Пример: <code>1.54</code>",
        reply_markup=kb_cancel(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 100 000).\n"
            "Пример: <code>1.54</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptAmazonESStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>12 из 15</b>. Введите <b>количество</b> (целое число).\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.qty)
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
    await state.set_state(ReceiptAmazonESStates.order_date)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>13 из 15</b>. Введите <b>дату покупки</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>26.05.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 13: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonESStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>26.05.2026</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptAmazonESStates.shipping)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>14 из 15</b>. <b>Доставка платная?</b>\n\n"
        "Если платная — прибавим 2% от суммы без налога.\n"
        "Если бесплатная — 0 €.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 14: ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_es:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_es:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_asin(cb, state, edit=True)


# ═══════════════════════════════════════════════════════════════
# ШАГ 15: ASIN
# ═══════════════════════════════════════════════════════════════

async def _go_to_asin(
    cb: CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Перевод на шаг ASIN."""
    await state.set_state(ReceiptAmazonESStates.asin)

    text = (
        "✅ Envío сохранён.\n\n"
        "Шаг <b>15 из 15</b>. <b>ASIN товара</b>.\n\n"
        "Если знаете ASIN — введите его (формат <code>B0XXXXXXXX</code>).\n"
        "Если нет — сгенерируем случайный."
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_asin())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_asin())
    await safe_answer(cb)


@router.callback_query(F.data == "rcpt:amz_es:asin:restart")
async def asin_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_es:asin:random")
async def asin_random(cb: CallbackQuery, state: FSMContext):
    asin = generate_asin()
    await state.update_data(asin=asin)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_es:asin:manual")
async def asin_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✏️ Введите <b>ASIN</b> вручную (формат <code>B0XXXXXXXX</code>).\n\n"
        "Пример: <code>B0CWPH6ZWJ</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>ASIN of the {product} en amazon.es</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_asin())
    await safe_answer(cb)


@router.message(ReceiptAmazonESStates.asin)
async def asin_input(message: Message, state: FSMContext):
    asin = (message.text or "").strip().upper()
    if not is_valid_asin(asin):
        await message.answer(
            "⚠️ Неверный формат ASIN. Должно быть 10 символов <code>[A-Z0-9]</code>, "
            "начинается с <code>B0</code>.\n"
            "Пример: <code>B0CWPH6ZWJ</code>",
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

    totals = calculate_totals_es(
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
        f"<b>Провинция:</b> {data['province']}\n"
        f"<b>Código postal:</b> {data['zip']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"<b>Адрес продавца:</b> {data['seller_street']}, "
        f"{data['seller_city']}, {data['seller_zip']}, {data['seller_country']}\n"
        f"<b>IVA продавца:</b> <code>{data['seller_vat']}</code>\n\n"
        f"<b>Ставка IVA:</b> {vat_pct}%\n"
        f"<b>Цена за ед. (IVA excluido):</b> {format_euro(data['unit_price'])}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Дата покупки:</b> {format_date_es(d)}\n"
        f"<b>Доставка:</b> "
        f"{'платное (2%)' if data['shipping_paid'] else 'бесплатное'}\n"
        f"<b>ASIN:</b> <code>{data['asin']}</code>\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Сумма без IVA: <b>{format_euro(totals['subtotal_netto'])}</b>\n"
        f"🧾 IVA {vat_pct}%: <b>{format_euro(totals['vat_total'])}</b>\n"
        f"💰 <b>Итого: {format_euro(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptAmazonESStates.preview)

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

@router.callback_query(F.data == "rcpt:amz_es:render")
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
        totals = calculate_totals_es(
            unit_price=data["unit_price"],
            qty=data["qty"],
            vat_percent=data["vat_percent"],
            shipping_paid=data["shipping_paid"],
        )

        numero_pedido = generate_bestellnummer()
        numero_documento = generate_numero_documento_es()
        referencia_pago = generate_referencia_pago_es()

        d = date.fromisoformat(data["order_date"])
        vat_pct = int(data["vat_percent"])

        substitutions = {
            "CUSTOMER_FULL_NAME": data["name"].upper(),
            "CUSTOMER_STREET": data["street"].upper(),
            "CUSTOMER_CITY_PROVINCE_ZIP": (
                f"{data['city'].upper()}, {data['province'].upper()}, {data['zip']}"
            ),

            "ORDER_DATE_ES": format_date_es(d),
            "NUMERO_PEDIDO": numero_pedido,
            "NUMERO_DOCUMENTO": numero_documento,
            "REFERENCIA_PAGO": referencia_pago,

            "PRODUCT_DESC": data["product"],
            "ASIN": data["asin"],
            "QTY": str(data["qty"]),

            "UNIT_PRICE_NETTO": format_euro(totals["unit_netto"]),
            "UNIT_PRICE_BRUTTO": format_euro(totals["unit_brutto"]),
            "LINE_TOTAL_NETTO": format_euro(totals["line_netto"]),
            "LINE_TOTAL_BRUTTO": format_euro(totals["line_brutto"]),

            "VAT_PERCENT": str(vat_pct),
            "VAT_AMOUNT": format_euro(totals["line_vat"]),
            "VAT_AMOUNT_TOTAL": format_euro(totals["vat_total"]),
            "SUBTOTAL_NETTO": format_euro(totals["subtotal_netto"]),
            "GRAND_TOTAL": format_euro(totals["grand_total"]),

            "SHIPPING_NETTO": format_euro(totals["shipping_netto"]),
            "SHIPPING_BRUTTO": format_euro(totals["shipping_brutto"]),

            "SELLER_NAME": data["seller_name"],
            "SELLER_STREET": data["seller_street"],
            "SELLER_CITY": data["seller_city"],
            "SELLER_ZIP": data["seller_zip"],
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_VAT": data["seller_vat"],
        }

        output_path = EXPORT_DIR / f"{numero_pedido}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Amazon ES: {}", e)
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
            FSInputFile(str(output_path), filename=f"{numero_pedido}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Número del pedido: <code>{numero_pedido}</code>\n"
                f"Número del documento: <code>{numero_documento}</code>\n"
                f"Итого: <b>{format_euro(totals['grand_total'])}</b>"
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
        "User {} сгенерировал чек Amazon ES: {}",
        db_user.id, numero_pedido,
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

@router.callback_query(F.data == "rcpt:amz_es:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptAmazonESStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание чека отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """
    Валидация имени: минимум 2 слова, латиница + испанские символы (ñ, á, é, í, ó, ú, ü).
    """
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿÑñ.\-' ]+", name))


def _parse_seller_address_es(raw: str) -> tuple[str, str, str, str] | None:
    """
    Парсит адрес продавца (ES) формата:
        улица дом, город, индекс, страна

    Возвращает (street, city, zip, country) или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        return None
    street, city, zip_code, country = parts
    if not street or not city or not zip_code or not country:
        return None
    return street, city, zip_code, country