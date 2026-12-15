"""
OTTO DE — генерация чека (Rechnung) для OTTO-Marktplatz.

FSM-диалог на 11 шагов:
  1.  Имя Фамилия клиента
  2.  Улица + дом
  3.  PLZ, город (одной строкой через запятую)
  4.  Дата заказа (Auftragsdatum, DD.MM.YYYY)
  5.  Название товара
  6.  Продавец (7 частей через запятую)
  7.  Артикул (гибкий формат)
  8.  Количество
  9.  Цена за единицу (EUR, брутто)
 10.  Zahlungsart (inline)
 11.  Доставка (inline: платная/бесплатная)

После — превью и генерация PDF.

Особенности:
  • Налог отдельно НЕ считается — цена уже с налогом.
  • Доставка платная = 19% от (unit_price × qty).
  • Einkaufswert = товары + доставка.
  • Kundennummer, Auftragsnummer, Rechnungsnummer — генерируются.
  • Адрес доставки = адрес клиента.
  • Приветствие "Hallo {имя}" — первое слово из имени.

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
from states.states import ReceiptOttoDEStates
from services.pdf_render import render_receipt_pdf
from services.refund_service import refund_for_resource, refund_message
from services import credits_service
from handlers.receipts.common import (
    OTTO_CONTACT_EMAIL,
    OTTO_CONTACT_PHONE,
    OTTO_PAYMENT_METHODS,
    OTTO_RATEPAY_ADDRESS,
    OTTO_RATEPAY_AMTSGERICHT_HRB_UST,
    OTTO_RATEPAY_GESCHÄFTSFÜHRER,
    OTTO_RATEPAY_NAME,
    calculate_totals_otto,
    format_date_otto,
    format_eur_otto,
    format_eur_otto_no_symbol,
    generate_otto_auftragsnummer,
    generate_otto_kundennummer,
    generate_otto_rechnungsnummer,
    parse_german_date,
    parse_otto_seller,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_otto_de")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "otto_de" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:otto_de:cancel")],
    ])


def kb_payment() -> InlineKeyboardMarkup:
    """Выбор способа оплаты (Zahlungsart)."""
    rows: list[list[InlineKeyboardButton]] = []
    codes = list(OTTO_PAYMENT_METHODS.keys())
    for i in range(0, len(codes), 2):
        pair = codes[i:i + 2]
        rows.append([
            InlineKeyboardButton(
                text=OTTO_PAYMENT_METHODS[code],
                callback_data=f"rcpt:otto_de:pay:{code}",
            )
            for code in pair
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:otto_de:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💸 Платная (3%)", callback_data="rcpt:otto_de:ship:paid"),
            InlineKeyboardButton(text="🆓 Бесплатная", callback_data="rcpt:otto_de:ship:free"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:otto_de:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:otto_de:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:otto_de:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:otto_de:start")
async def start_otto_de(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_otto_de(cb, state, db_user)


async def begin_otto_de(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM OTTO DE."""
    await state.clear()
    await state.set_state(ReceiptOttoDEStates.name)

    text = (
        "🧾 <b>Создание чека OTTO (DE)</b>\n\n"
        "Шаг <b>1 из 11</b>. Введите <b>имя и фамилию</b> клиента.\n\n"
        "Пример: <code>Mykyta Tereshonok</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека OTTO DE", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Mykyta Tereshonok</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptOttoDEStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 11</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Max-Planck-Straße 16A</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptOttoDEStates.zip_city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 11</b>. Введите <b>PLZ, город</b> "
        "(через запятую).\n\n"
        "Пример: <code>64572, Büttelborn</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: PLZ, ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.zip_city)
async def step_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _is_valid_zip_city(raw):
        await message.answer(
            "⚠️ Формат: <code>PLZ, город</code> (через запятую).\n"
            "Пример: <code>64572, Büttelborn</code>",
        )
        return

    await state.update_data(zip_city=raw)
    await state.set_state(ReceiptOttoDEStates.order_date)
    await message.answer(
        "✅ PLZ и город сохранены.\n\n"
        "Шаг <b>4 из 11</b>. Введите <b>дату заказа</b> "
        "(Auftragsdatum) в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>12.01.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ДАТА → товар
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>12.01.2026</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptOttoDEStates.product)
    await message.answer(
        "✅ Дата заказа сохранена.\n\n"
        "Шаг <b>5 из 11</b>. Введите <b>название товара</b>.\n\n"
        "Пример: <code>Jackery Explorer 2000 v2 Tragbare Powerstation</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТОВАР → продавец
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 2:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 200:
        await message.answer("⚠️ Слишком длинное название (макс. 200 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptOttoDEStates.seller)

    await message.answer(
        "✅ Название товара сохранено.\n\n"
        "Шаг <b>6 из 11</b>. Введите <b>информацию о продавце</b>.\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Найди продавца на OTTO-маркетплейсе для товара \"{product}\". "
        f"Выдай всю инфу через запятую в формате: "
        f"название, улица дом, PLZ город, страна, Amtsgericht, HRB, USt-ID</code>\n\n"
        "Пример ответа (7 частей через запятую):\n"
        "<code>CoD Handel UG, An der Herkertmühle 1, 63820 Elsenfeld, "
        "Deutschland, Amtsgericht Aschaffenburg, HRB16499, DE349299847</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ПРОДАВЕЦ → артикул
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.seller)
async def step_seller(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_otto_seller(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат. Нужно ровно <b>7 частей</b> через запятую:\n"
            "<code>название, улица дом, PLZ город, страна, Amtsgericht, HRB, USt-ID</code>\n\n"
            "Пример:\n"
            "<code>CoD Handel UG, An der Herkertmühle 1, 63820 Elsenfeld, "
            "Deutschland, Amtsgericht Aschaffenburg, HRB16499, DE349299847</code>",
            parse_mode="HTML",
        )
        return

    await state.update_data(
        seller_name=parsed["name"],
        seller_address=parsed["address"],
        seller_zip_city=parsed["zip_city"],
        seller_country=parsed["country"],
        seller_amtsgericht=parsed["amtsgericht"],
        seller_hrb=parsed["hrb"],
        seller_ust_id=parsed["ust_id"],
    )

    # ─── Достаём product для Google-запроса артикула ───
    data = await state.get_data()
    product = data.get("product", "")

    await state.set_state(ReceiptOttoDEStates.article_number)
    await message.answer(
        "✅ Продавец сохранён.\n\n"
        "Шаг <b>7 из 11</b>. <b>Артикул</b> (Art.Nr.).\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Артикул товара {product} на otto.de</code>\n\n"
        "Формат: 6–10 символов (буквы/цифры). "
        "Пример: <code>S0VEZ0YR</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: АРТИКУЛ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.article_number)
async def step_article(message: Message, state: FSMContext):
    raw = (message.text or "").strip().upper().replace(" ", "")
    if not re.fullmatch(r"[A-Z0-9]{6,10}", raw):
        await message.answer(
            "⚠️ Артикул — 6–10 символов (буквы/цифры).\n"
            "Пример: <code>S0VEZ0YR</code>",
        )
        return

    await state.update_data(article_number=raw)
    await state.set_state(ReceiptOttoDEStates.qty)
    await message.answer(
        "✅ Артикул сохранён.\n\n"
        "Шаг <b>8 из 11</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.qty)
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
    await state.set_state(ReceiptOttoDEStates.unit_price)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>9 из 11</b>. Введите <b>цену за единицу</b> "
        "(EUR, <b>с налогом</b> — брутто).\n\n"
        "Пример: <code>798.31</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptOttoDEStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>798.31</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptOttoDEStates.payment_method)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>10 из 11</b>. Выберите <b>способ оплаты</b> "
        "(Zahlungsart):",
        parse_mode="HTML",
        reply_markup=kb_payment(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: СПОСОБ ОПЛАТЫ (inline)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:otto_de:pay:"))
async def step_payment_method(cb: CallbackQuery, state: FSMContext):
    code = cb.data.split(":")[-1]
    if code not in OTTO_PAYMENT_METHODS:
        await safe_answer(cb, "Неизвестный способ оплаты", show_alert=True)
        return

    await state.update_data(payment_method=code)
    await state.set_state(ReceiptOttoDEStates.shipping)

    await safe_edit_text(
        cb.message,
        "✅ Способ оплаты сохранён.\n\n"
        "Шаг <b>11 из 11</b>. <b>Доставка:</b>\n\n"
        "Если платная — прибавим <b>3%</b> от стоимости товаров.\n"
        "Если бесплатная — 0 €.",
        reply_markup=kb_shipping(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: ДОСТАВКА (inline) → превью
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:otto_de:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _show_preview(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:otto_de:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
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

    totals = calculate_totals_otto(
        unit_price=data["unit_price"],
        qty=data["qty"],
        shipping_paid=data["shipping_paid"],
    )

    d = date.fromisoformat(data["order_date"])
    payment_label = OTTO_PAYMENT_METHODS.get(data["payment_method"], "—")

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Клиент:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>PLZ, город:</b> {data['zip_city']}\n\n"
        f"<b>Дата заказа:</b> {format_date_otto(d)}\n"
        f"<b>Продавец:</b> {data['seller_name']}\n"
        f"  {data['seller_address']}, {data['seller_zip_city']}, {data['seller_country']}\n"
        f"  {data['seller_amtsgericht']}, {data['seller_hrb']}, {data['seller_ust_id']}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Артикул:</b> <code>{data['article_number']}</code>\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Цена за ед. (brutto):</b> {format_eur_otto(data['unit_price'])}\n"
        f"<b>Zahlungsart:</b> {payment_label}\n"
        f"<b>Доставка:</b> "
        f"{'платная (3%)' if data['shipping_paid'] else 'бесплатная'}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📦 Товары: <b>{format_eur_otto(totals['line_total'])}</b>\n"
        f"🚚 Доставка: <b>{format_eur_otto(totals['shipping_brutto'])}</b>\n"
        f"💰 <b>Einkaufswert: {format_eur_otto(totals['einkaufswert'])}</b>"
    )

    await state.set_state(ReceiptOttoDEStates.preview)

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

@router.callback_query(F.data == "rcpt:otto_de:render")
async def render_pdf(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("product") or not data.get("seller_name"):
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    # ─── 1. Списываем кредит (без commit) ───
    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_CHECKS):
        return

    # ─── 2. Рендерим PDF. Если упало — откатываем списание ───
    try:
        totals = calculate_totals_otto(
            unit_price=data["unit_price"],
            qty=data["qty"],
            shipping_paid=data["shipping_paid"],
        )

        d = date.fromisoformat(data["order_date"])
        date_str = format_date_otto(d)

        # ─── Генерируем номера ───
        kundennummer = generate_otto_kundennummer()
        auftragsnummer = generate_otto_auftragsnummer()
        rechnungsnummer = generate_otto_rechnungsnummer(
            data["seller_ust_id"],
            year=d.year,
        )

        # ─── Приветствие: первое слово из имени ───
        first_name = data["name"].split()[0]

        # ─── Zahlungsart ───
        payment_label = OTTO_PAYMENT_METHODS.get(
            data["payment_method"], "Ratepay Rate Lastschrift",
        )

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_FIRST_NAME": first_name,
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_ZIP_CITY": data["zip_city"],
            "CUSTOMER_COUNTRY": "Deutschland",

            # ─── Реквизиты заказа ───
            "ORDER_DATE_OTTO": date_str,
            "INVOICE_DATE_OTTO": date_str,
            "DELIVERY_DATE_OTTO": date_str,
            "KUNDENNUMMER": kundennummer,
            "AUFTRAGSNUMMER": auftragsnummer,
            "RECHNUNGSNUMMER": rechnungsnummer,
            "ZAHLUNGSART": payment_label,

            # ─── Продавец ───
            "SELLER_NAME": data["seller_name"],
            "SELLER_ADDRESS": data["seller_address"],
            "SELLER_ZIP_CITY": data["seller_zip_city"],
            "SELLER_COUNTRY": data["seller_country"],
            "SELLER_AMTSGERICHT": data["seller_amtsgericht"],
            "SELLER_HRB": data["seller_hrb"],
            "SELLER_UST_ID": data["seller_ust_id"],

            # ─── OTTO-маркетплейс (фикс) ───
            "OTTO_CONTACT_EMAIL": OTTO_CONTACT_EMAIL,
            "OTTO_CONTACT_PHONE": OTTO_CONTACT_PHONE,

            # ─── Ratepay (фикс) ───
            "RATEPAY_NAME": OTTO_RATEPAY_NAME,
            "RATEPAY_ADDRESS": OTTO_RATEPAY_ADDRESS,
            "RATEPAY_GESCHÄFTSFÜHRER": OTTO_RATEPAY_GESCHÄFTSFÜHRER,
            "RATEPAY_AMTSGERICHT_HRB_UST": OTTO_RATEPAY_AMTSGERICHT_HRB_UST,

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "ARTICLE_NUMBER": data["article_number"],
            "QTY": str(data["qty"]),

            # ─── Цены ───
            "EINZELPREIS": format_eur_otto_no_symbol(totals["unit_price"]),
            "EINZELPREIS_EUR": format_eur_otto(totals["unit_price"]),
            "SHIPPING_BRUTTO": format_eur_otto(totals["shipping_brutto"]),
            "EINKAUFSWERT": format_eur_otto(totals["einkaufswert"]),
        }

        output_path = EXPORT_DIR / f"{auftragsnummer}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF OTTO DE: {}", e)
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
            FSInputFile(str(output_path), filename=f"{auftragsnummer}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Auftragsnummer: <code>{auftragsnummer}</code>\n"
                f"Rechnungsnummer: <code>{rechnungsnummer}</code>\n"
                f"Einkaufswert: <b>{format_eur_otto(totals['einkaufswert'])}</b>"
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
        "User {} сгенерировал чек OTTO DE: {}",
        db_user.id, auftragsnummer,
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

@router.callback_query(F.data == "rcpt:otto_de:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptOttoDEStates))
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


def _is_valid_zip_city(raw: str) -> bool:
    """
    Проверяет формат 'PLZ, город'.
    Пример: '64572, Büttelborn'
    """
    parts = raw.split(",", 1)
    if len(parts) != 2:
        return False
    zip_code = parts[0].strip()
    city = parts[1].strip()
    return bool(re.fullmatch(r"\d{4,5}", zip_code)) and len(city) >= 2