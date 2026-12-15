"""
Amazon SE — генерация чека (Faktura).

FSM-диалог на 13 шагов:
  1.  Полное имя
  2.  Улица + дом
  3.  Город
  4.  Postnummer (5 цифр)
  5.  Название товара
  6.  Название продавца (Såld av)
  7.  Адрес продавца (улица дом, город, индекс, страна)
  8.  Moms # продавца (SE + 12 цифр)
  9.  Цена за единицу (kr, БЕЗ налога — exkl. moms)
 10.  Количество
 11.  Дата покупки (DD.MM.YYYY на вводе, выводим "10 februari 2026")
 12.  Frakt платная? (inline)
 13.  ASIN — ввод вручную или генерация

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
from states.states import ReceiptAmazonSEStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    SE_VAT_PERCENT,
    calculate_totals_se,
    format_date_se,
    format_sek,
    generate_asin,
    generate_bestellnummer,
    generate_fakturanummer_se,
    generate_referens_id_se,
    is_valid_asin,
    is_valid_se_zip,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_amazon_se")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "amazon_se" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_se:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная", callback_data="rcpt:amz_se:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:amz_se:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_se:cancel")],
    ])


def kb_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Ввести вручную", callback_data="rcpt:amz_se:asin:manual")],
        [InlineKeyboardButton(text="🎲 Сгенерировать случайный", callback_data="rcpt:amz_se:asin:random")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_se:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:amz_se:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_se:cancel")],
    ])


def kb_back_to_asin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к ASIN", callback_data="rcpt:amz_se:asin:restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:amz_se:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_se:start")
async def start_amazon_se(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    """Точка входа через callback-фильтр."""
    await begin_amazon_se(cb, state, db_user)


async def begin_amazon_se(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM Amazon SE."""
    await state.clear()
    await state.set_state(ReceiptAmazonSEStates.name)

    text = (
        "🧾 <b>Создание чека Amazon (SE)</b>\n\n"
        "Шаг <b>1 из 13</b>. Введите <b>имя и фамилию</b> получателя "
        "(латиницей).\n\n"
        "Пример: <code>Erik Olsson</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Amazon SE", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами, латиницей.\n"
            "Пример: <code>Erik Olsson</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptAmazonSEStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 13</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Järnlundsvägen 3</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptAmazonSEStates.city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 13</b>. Введите <b>населённый пункт</b>.\n\n"
        "Пример: <code>ÅRSTA</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое название города.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptAmazonSEStates.zip)
    await message.answer(
        "✅ Город сохранён.\n\n"
        "Шаг <b>4 из 13</b>. Введите <b>почтовый индекс</b> "
        "(5 цифр, Швеция).\n\n"
        "Пример: <code>12060</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: POSTNUMMER
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.zip)
async def step_zip(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not is_valid_se_zip(raw):
        await message.answer(
            "⚠️ Postnummer в Швеции — 5 цифр (можно с пробелом: <code>111 57</code>).\n"
            "Пример: <code>12060</code>",
        )
        return

    # Нормализуем: убираем пробелы, оставляем 5 цифр
    zip_code = raw.replace(" ", "")
    await state.update_data(zip=zip_code)
    await state.set_state(ReceiptAmazonSEStates.product)
    await message.answer(
        "✅ Postnummer сохранён.\n\n"
        "Шаг <b>5 из 13</b>. Введите <b>полное название товара</b>.\n\n"
        "Пример: <code>NOPI Universal packtejp - Lösningsmedelsfri packtejp</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptAmazonSEStates.seller_name)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>6 из 13</b>. Введите <b>название продавца</b> "
        "(кто продал товар).\n\n"
        "Пример: <code>Amazon EU S.à r.l., Sverige Filial</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Säljare {product} på amazon.se</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ПРОДАВЕЦ (название)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.seller_name)
async def step_seller_name(message: Message, state: FSMContext):
    seller_name = (message.text or "").strip()
    if len(seller_name) < 2:
        await message.answer("⚠️ Слишком короткое название продавца.")
        return
    if len(seller_name) > 100:
        await message.answer("⚠️ Слишком длинное название (макс. 100 символов).")
        return

    await state.update_data(seller_name=seller_name)
    await state.set_state(ReceiptAmazonSEStates.seller_address)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>7 из 13</b>. Введите <b>адрес продавца</b> в формате:\n"
        "<code>улица дом, населённый пункт, почтовый индекс, страна</code>\n\n"
        "Пример: <code>Malmskillnadsgatan 36, Stockholm, 111 57, Sverige</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f'<code>Адрес продавца "{seller_name}" на amazon.se. '
        "Выдать в формате \"улица дом, населённый пункт, почтовый индекс, страна\"</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ПРОДАВЕЦ (адрес — 4 части)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.seller_address)
async def step_seller_address(message: Message, state: FSMContext):
    raw = (message.text or "").strip()

    parsed = _parse_seller_address_se(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно три запятые:\n"
            "<code>улица дом, населённый пункт, почтовый индекс, страна</code>\n\n"
            "Пример: <code>Malmskillnadsgatan 36, Stockholm, 111 57, Sverige</code>",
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

    await state.set_state(ReceiptAmazonSEStates.seller_vat)
    await message.answer(
        "✅ Адрес продавца сохранён.\n\n"
        "Шаг <b>8 из 13</b>. Введите <b>Moms # продавца</b> "
        "(шведский VAT-ID).\n\n"
        "Формат: <code>SE</code> + 12 цифр.\n"
        "Пример: <code>SE516412220101</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f'<code>Momsnummer продавца "{seller_name}" на amazon.se</code>',
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ПРОДАВЕЦ (Moms #)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.seller_vat)
async def step_seller_vat(message: Message, state: FSMContext):
    vat = (message.text or "").strip().upper().replace(" ", "")
    if not re.fullmatch(r"SE\d{12}", vat):
        await message.answer(
            "⚠️ Неверный формат Moms #.\n"
            "Должно быть: <code>SE</code> + 12 цифр.\n\n"
            "Пример: <code>SE516412220101</code>",
        )
        return

    await state.update_data(seller_vat=vat)
    await state.set_state(ReceiptAmazonSEStates.unit_price)
    await message.answer(
        "✅ Moms # сохранён.\n\n"
        "Шаг <b>9 из 13</b>. Введите <b>цену за единицу</b> "
        "(kr, <b>БЕЗ налога</b> — exkl. moms).\n\n"
        "Пример: <code>18.32</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 100 000).\n"
            "Пример: <code>18.32</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptAmazonSEStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>10 из 13</b>. Введите <b>количество</b> (целое число).\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.qty)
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
    await state.set_state(ReceiptAmazonSEStates.order_date)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>11 из 13</b>. Введите <b>дату покупки</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>10.02.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptAmazonSEStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>10.02.2026</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptAmazonSEStates.shipping)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>12 из 13</b>. <b>Доставка платная?</b>\n\n"
        "Если платная — прибавим 2% от суммы без налога.\n"
        "Если бесплатная — 0 kr.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 12: ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:amz_se:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_se:ship:free")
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
    await state.set_state(ReceiptAmazonSEStates.asin)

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


@router.callback_query(F.data == "rcpt:amz_se:asin:restart")
async def asin_restart(cb: CallbackQuery, state: FSMContext):
    await _go_to_asin(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_se:asin:random")
async def asin_random(cb: CallbackQuery, state: FSMContext):
    asin = generate_asin()
    await state.update_data(asin=asin)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:amz_se:asin:manual")
async def asin_manual(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    product = data.get("product", "<название_товара>")

    text = (
        "✏️ Введите <b>ASIN</b> вручную (формат <code>B0XXXXXXXX</code>).\n\n"
        "Пример: <code>B00331H83A</code>\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>ASIN of the {product} på amazon.se</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_back_to_asin())
    await safe_answer(cb)


@router.message(ReceiptAmazonSEStates.asin)
async def asin_input(message: Message, state: FSMContext):
    asin = (message.text or "").strip().upper()
    if not is_valid_asin(asin):
        await message.answer(
            "⚠️ Неверный формат ASIN. Должно быть 10 символов <code>[A-Z0-9]</code>, "
            "начинается с <code>B0</code>.\n"
            "Пример: <code>B00331H83A</code>",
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

    totals = calculate_totals_se(
        unit_price=data["unit_price"],
        qty=data["qty"],
        shipping_paid=data["shipping_paid"],
    )

    d = date.fromisoformat(data["order_date"])

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Город:</b> {data['city']}\n"
        f"<b>Postnummer:</b> {data['zip']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"<b>Адрес продавца:</b> {data['seller_street']}, "
        f"{data['seller_city']}, {data['seller_zip']}, {data['seller_country']}\n"
        f"<b>Moms #:</b> <code>{data['seller_vat']}</code>\n\n"
        f"<b>Цена за ед. (exkl. moms):</b> {format_sek(data['unit_price'])}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Дата покупки:</b> {format_date_se(d)}\n"
        f"<b>Доставка:</b> "
        f"{'платная (2%)' if data['shipping_paid'] else 'бесплатная'}\n"
        f"<b>ASIN:</b> <code>{data['asin']}</code>\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Сумма без налога: <b>{format_sek(totals['subtotal_netto'])}</b>\n"
        f"🧾 Налог {SE_VAT_PERCENT}%: <b>{format_sek(totals['vat_total'])}</b>\n"
        f"💰 <b>Итого: {format_sek(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptAmazonSEStates.preview)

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

@router.callback_query(F.data == "rcpt:amz_se:render")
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
        totals = calculate_totals_se(
            unit_price=data["unit_price"],
            qty=data["qty"],
            shipping_paid=data["shipping_paid"],
        )

        bestallningsnummer = generate_bestellnummer()
        fakturanummer = generate_fakturanummer_se()
        referens_id = generate_referens_id_se()

        d = date.fromisoformat(data["order_date"])

        substitutions = {
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_CITY_ZIP": f"{data['city']}, {data['zip']}",

            "ORDER_DATE_SE": format_date_se(d),
            "BESTALLNINGSNUMMER": bestallningsnummer,
            "FAKTURANR": fakturanummer,
            "REFERENS_ID": referens_id,

            "PRODUCT_DESC": data["product"],
            "ASIN": data["asin"],
            "QTY": str(data["qty"]),

            "UNIT_PRICE_NETTO": format_sek(totals["unit_netto"]),
            "UNIT_PRICE_BRUTTO": format_sek(totals["unit_brutto"]),
            "LINE_TOTAL_NETTO": format_sek(totals["line_netto"]),
            "LINE_TOTAL_BRUTTO": format_sek(totals["line_brutto"]),

            "VAT_PERCENT": str(SE_VAT_PERCENT),
            "VAT_AMOUNT": format_sek(totals["line_vat"]),
            "VAT_AMOUNT_TOTAL": format_sek(totals["vat_total"]),
            "SUBTOTAL_NETTO": format_sek(totals["subtotal_netto"]),
            "GRAND_TOTAL": format_sek(totals["grand_total"]),

            "SHIPPING_NETTO": format_sek(totals["shipping_netto"]),
            "SHIPPING_BRUTTO": format_sek(totals["shipping_brutto"]),

            "SELLER_NAME": data["seller_name"],
            "SELLER_STREET": data["seller_street"],
            "SELLER_CITY_ZIP": f"{data['seller_city']}, {data['seller_zip']}",
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_VAT": data["seller_vat"],
        }

        output_path = EXPORT_DIR / f"{bestallningsnummer}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Amazon SE: {}", e)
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
            FSInputFile(str(output_path), filename=f"{bestallningsnummer}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Ordernr: <code>{bestallningsnummer}</code>\n"
                f"Fakturanr: <code>{fakturanummer}</code>\n"
                f"Итого: <b>{format_sek(totals['grand_total'])}</b>"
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
        "User {} сгенерировал чек Amazon SE: {}",
        db_user.id, bestallningsnummer,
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

@router.callback_query(F.data == "rcpt:amz_se:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptAmazonSEStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание чека отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """
    Валидация имени: минимум 2 слова, латиница + шведские буквы (ÅÄÖ), 3–64 символа.
    """
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    # Поддерживаем шведские ÅÄÖåäö и общие европейские символы
    return bool(re.fullmatch(r"[A-Za-zÅÄÖåäöÀ-ÿ.\-' ]+", name))


def _parse_seller_address_se(raw: str) -> tuple[str, str, str, str] | None:
    """
    Парсит адрес продавца (SE) формата:
        улица дом, населённый пункт, почтовый индекс, страна

    Возвращает (street, city, zip, country) или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        return None
    street, city, zip_code, country = parts
    if not street or not city or not zip_code or not country:
        return None
    return street, city, zip_code, country