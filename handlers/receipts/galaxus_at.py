"""
Galaxus AT — генерация чека (Order confirmation / Invoice).

FSM-диалог на 11 шагов:
  1.  Имя Фамилия клиента
  2.  Улица + дом
  3.  PLZ + город
  4.  Страна (по умолчанию Austria)
  5.  Дата заказа
  6.  Название товара (может содержать перенос)
  7.  Артикул
  8.  Количество
  9.  Цена за единицу (incl. VAT)
 10.  Доставка (inline: платная 3% / бесплатная)
 11.  Payment method (inline)

После — превью и генерация PDF.

Особенности:
  • VAT 20% (фикс).
  • Магазин — фикс (Galaxus Deutschland GmbH).
  • Dispatch = "delivered" (фикс).
  • Delivery address = адрес клиента.
  • Доставка = 3% от стоимости товаров (incl.), если платная.
  • Total = сумма всех amount incl.
  • Payment made = -total; Amount due = 0.
  • Invoice no. — пусто.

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
from states.states import ReceiptGalaxusATStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    GALAXUS_CURRENCY_LABEL,
    GALAXUS_DISPATCH_STATUS,
    GALAXUS_LEGAL_NOTICE,
    GALAXUS_SELLER_NAME,
    GALAXUS_SELLER_STREET,
    GALAXUS_SELLER_VAT_ID,
    GALAXUS_SELLER_WEBSITE,
    GALAXUS_SELLER_ZIP_CITY,
    GALAXUS_SHIPPING_PERCENT,
    GALAXUS_TYPE_OF_DELIVERY,
    GALAXUS_VAT_PERCENT,
    calculate_totals_galaxus,
    format_date_galaxus,
    format_eur_galaxus,
    generate_galaxus_customer_number,
    generate_galaxus_order_number,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_galaxus_at")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "galaxus_at" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# СПОСОБЫ ОПЛАТЫ
# ═══════════════════════════════════════════════════════════════

GALAXUS_PAYMENT_METHODS: dict[str, str] = {
    "paypal": "PayPal",
    "kreditkarte": "Kreditkarte",
    "rechnung": "Rechnung",
    "vorkasse": "Vorkasse",
}
"""Способы оплаты для inline-выбора."""


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:galaxus_at:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="💸 Платная (3%)",
                callback_data="rcpt:galaxus_at:ship:paid",
            ),
            InlineKeyboardButton(
                text="🆓 Бесплатная",
                callback_data="rcpt:galaxus_at:ship:free",
            ),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:galaxus_at:cancel")],
    ])


def kb_payment() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    codes = list(GALAXUS_PAYMENT_METHODS.keys())
    for i in range(0, len(codes), 2):
        pair = codes[i:i + 2]
        rows.append([
            InlineKeyboardButton(
                text=GALAXUS_PAYMENT_METHODS[code],
                callback_data=f"rcpt:galaxus_at:pay:{code}",
            )
            for code in pair
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:galaxus_at:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:galaxus_at:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:galaxus_at:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:galaxus_at:start")
async def start_galaxus_at(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_galaxus_at(cb, state, db_user)


async def begin_galaxus_at(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM Galaxus AT."""
    await state.clear()
    await state.set_state(ReceiptGalaxusATStates.name)

    text = (
        "🧾 <b>Создание чека Galaxus (AT)</b>\n\n"
        "Шаг <b>1 из 11</b>. Введите <b>имя и фамилию</b> клиента.\n\n"
        "Пример: <code>Mykhailo Prokhorenko</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Galaxus AT", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Mykhailo Prokhorenko</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptGalaxusATStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 11</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Sternwartestrasse 31</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptGalaxusATStates.zip_city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 11</b>. Введите <b>PLZ и город</b>.\n\n"
        "Пример: <code>6020 Innsbruck</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: PLZ + ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.zip_city)
async def step_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if len(raw) < 4:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    zip_city = raw.replace(",", "")

    await state.update_data(zip_city=zip_city)
    await state.set_state(ReceiptGalaxusATStates.country)
    await message.answer(
        "✅ PLZ и город сохранены.\n\n"
        "Шаг <b>4 из 11</b>. Введите <b>страну</b>.\n\n"
        "Пример: <code>Austria</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: СТРАНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.country)
async def step_country(message: Message, state: FSMContext):
    country = (message.text or "").strip()
    if len(country) < 2:
        await message.answer("⚠️ Слишком короткое название страны.")
        return

    await state.update_data(country=country)
    await state.set_state(ReceiptGalaxusATStates.order_date)
    await message.answer(
        "✅ Страна сохранена.\n\n"
        "Шаг <b>5 из 11</b>. Введите <b>дату заказа</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>02.11.2025</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>02.11.2025</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptGalaxusATStates.product)
    await message.answer(
        "✅ Дата заказа сохранена.\n\n"
        "Шаг <b>6 из 11</b>. Введите <b>название товара</b>.\n\n"
        "Можно ввести в одну или несколько строк.\n\n"
        "Пример:\n"
        "<code>Samsung Galaxy S24 Ultra 256 GB, Titanium Violet, 6.80, Dual SIM, 5G</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.product)
async def step_product(message: Message, state: FSMContext):
    product_raw = (message.text or "").strip()
    if len(product_raw) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product_raw) > 400:
        await message.answer("⚠️ Слишком длинное название (макс. 400 символов).")
        return

    product_html = _escape_and_break(product_raw)
    await state.update_data(product=product_html)

    # ─── Плоский текст товара для Google-запроса (без переносов) ───
    product_plain = product_raw.replace("\n", " ").strip()

    await state.set_state(ReceiptGalaxusATStates.article_number)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>7 из 11</b>. <b>Артикул</b> (Article number).\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Article number товара {product_plain} на galaxus.at</code>\n\n"
        "Формат: 6–10 цифр. Пример: <code>41969661</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: АРТИКУЛ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.article_number)
async def step_article(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "")
    if not re.fullmatch(r"\d{6,10}", raw):
        await message.answer(
            "⚠️ Артикул — 6–10 цифр.\n"
            "Пример: <code>41969661</code>",
        )
        return

    await state.update_data(article_number=raw)
    await state.set_state(ReceiptGalaxusATStates.qty)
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

@router.message(ReceiptGalaxusATStates.qty)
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
    await state.set_state(ReceiptGalaxusATStates.unit_price_incl)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>9 из 11</b>. Введите <b>цену за единицу</b> "
        "(EUR, <b>С VAT</b> — incl. 20%).\n\n"
        "Пример: <code>864.26</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ЦЕНА → ДОСТАВКА (inline)
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptGalaxusATStates.unit_price_incl)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 100 000).\n"
            "Пример: <code>864.26</code>",
        )
        return

    await state.update_data(unit_price_incl=round(price, 2))
    await state.set_state(ReceiptGalaxusATStates.shipping_incl)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>10 из 11</b>. <b>Доставка:</b>\n\n"
        f"Если платная — прибавим <b>{GALAXUS_SHIPPING_PERCENT:.0f}%</b> "
        "от стоимости товаров.\n"
        "Если бесплатная — 0 €.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: ДОСТАВКА (inline) → ОПЛАТА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:galaxus_at:ship:paid")
async def step_shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_payment(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:galaxus_at:ship:free")
async def step_shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_payment(cb, state, edit=True)


async def _go_to_payment(
    cb: CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    """Переход на шаг выбора способа оплаты."""
    await state.set_state(ReceiptGalaxusATStates.payment_method)

    text = (
        "✅ Доставка сохранена.\n\n"
        "Шаг <b>11 из 11</b>. Выберите <b>способ оплаты</b> "
        "(Payment method):"
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_payment())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_payment())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 11: СПОСОБ ОПЛАТЫ (inline) → ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:galaxus_at:pay:"))
async def step_payment_method(cb: CallbackQuery, state: FSMContext):
    code = cb.data.split(":")[-1]
    if code not in GALAXUS_PAYMENT_METHODS:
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
    data = await state.get_data()

    totals = calculate_totals_galaxus(
        unit_price_incl=data["unit_price_incl"],
        qty=data["qty"],
        shipping_paid=data.get("shipping_paid", False),
    )

    d = date.fromisoformat(data["order_date"])
    payment_label = GALAXUS_PAYMENT_METHODS.get(data["payment_method"], "—")

    shipping_str = (
        f"платная ({GALAXUS_SHIPPING_PERCENT:.0f}%) — "
        f"{format_eur_galaxus(totals['shipping_incl'])} EUR"
        if data.get("shipping_paid")
        else "бесплатная — 0,00 EUR"
    )

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>PLZ, город:</b> {data['zip_city']}\n"
        f"<b>Страна:</b> {data['country']}\n\n"
        f"<b>Дата заказа:</b> {format_date_galaxus(d)}\n\n"
        f"<b>Товар:</b>\n{data['product']}\n"
        f"<b>Артикул:</b> <code>{data['article_number']}</code>\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Цена за ед. (incl.):</b> {format_eur_galaxus(totals['unit_price_incl'])} EUR\n"
        f"<b>Доставка:</b> {shipping_str}\n"
        f"<b>Способ оплаты:</b> {payment_label}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📦 Товар (incl.): <b>{format_eur_galaxus(totals['line_amount_incl'])} EUR</b>\n"
        f"🧾 VAT {GALAXUS_VAT_PERCENT}%: <b>{format_eur_galaxus(totals['vat_total'])} EUR</b>\n"
        f"💰 <b>Total amount: {format_eur_galaxus(totals['total_amount'])} EUR</b>"
    )

    await state.set_state(ReceiptGalaxusATStates.preview)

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

@router.callback_query(F.data == "rcpt:galaxus_at:render")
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
        totals = calculate_totals_galaxus(
            unit_price_incl=data["unit_price_incl"],
            qty=data["qty"],
            shipping_paid=data.get("shipping_paid", False),
        )

        order_number = generate_galaxus_order_number()
        customer_number = generate_galaxus_customer_number()

        d = date.fromisoformat(data["order_date"])
        date_str = format_date_galaxus(d)

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_ZIP_CITY": data["zip_city"],
            "CUSTOMER_COUNTRY": data["country"],

            # ─── Заказ ───
            "ORDER_NUMBER_GALAXUS": order_number,
            "ORDER_DATE_GALAXUS": date_str,
            "CUSTOMER_NUMBER_GALAXUS": customer_number,

            # ─── Товар ───
            "PRODUCT_DESC_HTML": data["product"],
            "ARTICLE_NUMBER": data["article_number"],
            "QTY": str(data["qty"]),
            "VAT_PERCENT_GALAXUS": f"{GALAXUS_VAT_PERCENT},00",

            # ─── Цены товара ───
            "UNIT_PRICE_EXCL": format_eur_galaxus(totals["unit_price_excl"]),
            "UNIT_PRICE_INCL": format_eur_galaxus(totals["unit_price_incl"]),
            "LINE_AMOUNT_EXCL": format_eur_galaxus(totals["line_amount_excl"]),
            "LINE_AMOUNT_INCL": format_eur_galaxus(totals["line_amount_incl"]),

            # ─── Доставка ───
            "SHIPPING_EXCL": format_eur_galaxus(totals["shipping_excl"]),
            "SHIPPING_INCL": format_eur_galaxus(totals["shipping_incl"]),

            # ─── Итоги ───
            "TOTAL_AMOUNT": format_eur_galaxus(totals["total_amount"]),
            "VAT_TOTAL": format_eur_galaxus(totals["vat_total"]),
            "PAYMENT_MADE": format_eur_galaxus(totals["payment_made"]),
            "AMOUNT_DUE": format_eur_galaxus(totals["amount_due"]),

            # ─── Payment method ───
            "PAYMENT_METHOD_GALAXUS": GALAXUS_PAYMENT_METHODS.get(
                data["payment_method"], "PayPal",
            ),

            # ─── Фикс-реквизиты Galaxus ───
            "SELLER_NAME": GALAXUS_SELLER_NAME,
            "SELLER_STREET": GALAXUS_SELLER_STREET,
            "SELLER_ZIP_CITY": GALAXUS_SELLER_ZIP_CITY,
            "SELLER_WEBSITE": GALAXUS_SELLER_WEBSITE,
            "SELLER_VAT_ID": GALAXUS_SELLER_VAT_ID,
            "LEGAL_NOTICE": GALAXUS_LEGAL_NOTICE,
            "TYPE_OF_DELIVERY": GALAXUS_TYPE_OF_DELIVERY,
            "DISPATCH_STATUS": GALAXUS_DISPATCH_STATUS,
            "CURRENCY_LABEL": GALAXUS_CURRENCY_LABEL,
        }

        output_path = EXPORT_DIR / f"GALAXUS_{order_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Galaxus AT: {}", e)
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
            FSInputFile(str(output_path), filename=f"GALAXUS_{order_number}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Order #: <code>{order_number}</code>\n"
                f"Total: <b>{format_eur_galaxus(totals['total_amount'])} EUR</b>"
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
        "User {} сгенерировал чек Galaxus AT: {}",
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

@router.callback_query(F.data == "rcpt:galaxus_at:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptGalaxusATStates))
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


def _escape_and_break(text: str) -> str:
    """
    Экранирует HTML и заменяет переносы строк на <br>.
    Используется для многострочного описания товара.
    """
    from xml.sax.saxutils import escape

    text = text.strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    escaped = [escape(line) for line in lines]
    return "<br>".join(escaped)