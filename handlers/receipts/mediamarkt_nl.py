"""
MediaMarkt NL — генерация чека (Factuur).

FSM-диалог на 11 шагов:
  1.  Имя Фамилия
  2.  Улица + дом
  3.  Почтовый индекс (4 цифры)
  4.  Город
  5.  Дата заказа (Besteldatum, DD.MM.YYYY)
  6.  Название товара
  7.  Артикул (Artikelnummer, 7 цифр)
  8.  Количество
  9.  Цена за единицу (EUR, брутто — с BTW 21%)
 10.  Betaalwijze (inline)
 11.  Превью + кнопка «Сгенерировать PDF»

Особенности:
  • Три даты (Factuurdatum, Besteldatum, Bezorgdatum) = одна (Besteldatum).
  • Страна клиента — фикс NL.
  • Bezorgwijze = "Bezorging aan huis" (фикс).
  • Реквизиты продавца — фикс (MM Online Nederland, Rotterdam).
  • QR-код генерируется через services/qr_generator.py.
  • BTW = 21% (фикс для NL).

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
from services.refund_service import refund_for_resource, refund_message
from states.states import ReceiptMediaMarktNLStates
from services.pdf_render import render_receipt_pdf
from services.qr_generator import (
    build_mediamarkt_nl_qr_payload,
    generate_qr_svg,
)
from services import credits_service
from handlers.receipts.common import (
    MM_NL_BEZORWIJZE,
    MM_NL_PAYMENT_METHODS,
    MM_NL_SELLER_CITY,
    MM_NL_SELLER_COUNTRY,
    MM_NL_SELLER_KVK,
    MM_NL_SELLER_NAME,
    MM_NL_SELLER_PHONE,
    MM_NL_SELLER_STREET,
    MM_NL_SELLER_VAT,
    MM_NL_SELLER_ZIP,
    MM_NL_VAT_PERCENT,
    calculate_totals_mediamarkt_nl,
    format_date_iso,
    format_date_mediamarkt_nl,
    format_eur_nl,
    generate_mediamarkt_nl_bestelnummer,
    generate_mediamarkt_nl_factuurnummer,
    generate_mediamarkt_nl_liefernummer,
    is_valid_nl_zip,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_mediamarkt_nl")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "mediamarkt_nl" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_nl:cancel")],
    ])


def kb_payment() -> InlineKeyboardMarkup:
    """Выбор способа оплаты (Betaalwijze)."""
    rows: list[list[InlineKeyboardButton]] = []
    codes = list(MM_NL_PAYMENT_METHODS.keys())
    for i in range(0, len(codes), 2):
        pair = codes[i:i + 2]
        rows.append([
            InlineKeyboardButton(
                text=MM_NL_PAYMENT_METHODS[code],
                callback_data=f"rcpt:mm_nl:pay:{code}",
            )
            for code in pair
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_nl:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:mm_nl:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mm_nl:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mm_nl:start")
async def start_mediamarkt_nl(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_mediamarkt_nl(cb, state, db_user)


async def begin_mediamarkt_nl(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM MediaMarkt NL."""
    await state.clear()
    await state.set_state(ReceiptMediaMarktNLStates.name)

    text = (
        "🧾 <b>Создание чека MediaMarkt (NL)</b>\n\n"
        "Шаг <b>1 из 11</b>. Введите <b>имя и фамилию</b> получателя.\n\n"
        "Пример: <code>Eleon Kivnov</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека MediaMarkt NL", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Eleon Kivnov</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptMediaMarktNLStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 11</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Elondor Semen 12</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptMediaMarktNLStates.zip)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 11</b>. Введите <b>почтовый индекс</b> "
        "(4 цифры, Нидерланды).\n\n"
        "Пример: <code>3133</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ZIP
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.zip)
async def step_zip(message: Message, state: FSMContext):
    zip_code = (message.text or "").strip()
    if not is_valid_nl_zip(zip_code):
        await message.answer(
            "⚠️ Голландский почтовый индекс — 4 цифры (можно + 2 буквы).\n"
            "Примеры: <code>3133</code>, <code>1234 AB</code>",
        )
        return

    await state.update_data(zip=zip_code)
    await state.set_state(ReceiptMediaMarktNLStates.city)
    await message.answer(
        "✅ Индекс сохранён.\n\n"
        "Шаг <b>4 из 11</b>. Введите <b>город</b>.\n\n"
        "Пример: <code>Schiedam</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.city)
async def step_city(message: Message, state: FSMContext):
    city = (message.text or "").strip()
    if len(city) < 2:
        await message.answer("⚠️ Слишком короткое название города.")
        return

    await state.update_data(city=city)
    await state.set_state(ReceiptMediaMarktNLStates.order_date)
    await message.answer(
        "✅ Город сохранён.\n\n"
        "Шаг <b>5 из 11</b>. Введите <b>дату заказа</b> "
        "(Besteldatum) в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>06.11.2025</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>06.11.2025</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
    await state.set_state(ReceiptMediaMarktNLStates.product)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>6 из 11</b>. Введите <b>название товара</b>.\n\n"
        "Пример: <code>APPLE IPHONE 17 PRO MAX 256GB SILVER</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 2:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 200:
        await message.answer("⚠️ Слишком длинное название (макс. 200 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptMediaMarktNLStates.article_number)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>7 из 11</b>. <b>Артикул</b> (Artikelnummer).\n\n"
        "🔎 <b>Скопируйте и вставьте в Google:</b>\n"
        f"<code>Artikelnummer товара {product} на mediamarkt.nl</code>\n\n"
        "Формат: 7 цифр. Пример: <code>1890794</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: АРТИКУЛ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.article_number)
async def step_article(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "")
    if not re.fullmatch(r"\d{6,10}", raw):
        await message.answer(
            "⚠️ Artikelnummer — 6–10 цифр.\n"
            "Пример: <code>1890794</code>",
        )
        return

    await state.update_data(article_number=raw)
    await state.set_state(ReceiptMediaMarktNLStates.qty)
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

@router.message(ReceiptMediaMarktNLStates.qty)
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
    await state.set_state(ReceiptMediaMarktNLStates.unit_price)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>9 из 11</b>. Введите <b>цену за единицу</b> "
        "(EUR, <b>с BTW</b> — брутто).\n\n"
        "Пример: <code>1479.00</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaMarktNLStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>1479.00</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptMediaMarktNLStates.payment_method)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>10 из 11</b>. Выберите <b>способ оплаты</b> "
        "(Betaalwijze):",
        parse_mode="HTML",
        reply_markup=kb_payment(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: СПОСОБ ОПЛАТЫ (inline)
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:mm_nl:pay:"))
async def step_payment_method(cb: CallbackQuery, state: FSMContext):
    code = cb.data.split(":")[-1]
    if code not in MM_NL_PAYMENT_METHODS:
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

    totals = calculate_totals_mediamarkt_nl(
        unit_price=data["unit_price"],
        qty=data["qty"],
    )

    d = date.fromisoformat(data["order_date"])
    payment_label = MM_NL_PAYMENT_METHODS.get(data["payment_method"], "—")

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Имя:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Индекс:</b> {data['zip']}\n"
        f"<b>Город:</b> {data['city']}\n\n"
        f"<b>Дата заказа:</b> {format_date_mediamarkt_nl(d)}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Artikelnummer:</b> <code>{data['article_number']}</code>\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Цена за ед. (brutto):</b> {format_eur_nl(data['unit_price'])}\n"
        f"<b>Betaalwijze:</b> {payment_label}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 Сумма без BTW: <b>{format_eur_nl(totals['line_netto'])}</b>\n"
        f"🧾 BTW {MM_NL_VAT_PERCENT}%: <b>{format_eur_nl(totals['line_vat'])}</b>\n"
        f"💰 <b>Totaal: {format_eur_nl(totals['grand_total'])}</b>"
    )

    await state.set_state(ReceiptMediaMarktNLStates.preview)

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

@router.callback_query(F.data == "rcpt:mm_nl:render")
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
        totals = calculate_totals_mediamarkt_nl(
            unit_price=data["unit_price"],
            qty=data["qty"],
        )

        # ─── Генерируем номера ───
        bestelnummer = generate_mediamarkt_nl_bestelnummer()
        factuurnummer = generate_mediamarkt_nl_factuurnummer()
        liefernummer = generate_mediamarkt_nl_liefernummer(bestelnummer)

        d = date.fromisoformat(data["order_date"])
        date_short = format_date_mediamarkt_nl(d)  # 06.11.2025
        date_iso = format_date_iso(d)              # 2025-11-06

        # ─── QR-код ───
        qr_payload = build_mediamarkt_nl_qr_payload(
            bestelnummer=bestelnummer,
            besteldatum_iso=date_iso,
            factuurnummer=factuurnummer,
        )
        qr_svg = generate_qr_svg(qr_payload, size=75, border=0)

        payment_label = MM_NL_PAYMENT_METHODS.get(data["payment_method"], "Online betaling")

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_CITY": data["city"],
            "CUSTOMER_ZIP": data["zip"],
            "CUSTOMER_COUNTRY": "NL",

            # ─── Даты ───
            "DATE_MM_NL": date_short,     # 06.11.2025 — все три даты
            "DATE_MM_NL_ISO": date_iso,   # 2025-11-06 — для QR

            # ─── Номера ───
            "FACTUURNUMMER": factuurnummer,
            "BESTELNUMMER": bestelnummer,
            "LIEFERNUMMER": liefernummer,

            # ─── Продавец ───
            "SELLER_NAME": MM_NL_SELLER_NAME,
            "SELLER_STREET": MM_NL_SELLER_STREET,
            "SELLER_CITY": MM_NL_SELLER_CITY,
            "SELLER_ZIP": MM_NL_SELLER_ZIP,
            "SELLER_COUNTRY": MM_NL_SELLER_COUNTRY,
            "SELLER_PHONE": MM_NL_SELLER_PHONE,
            "SELLER_KVK": MM_NL_SELLER_KVK,
            "SELLER_VAT": MM_NL_SELLER_VAT,

            # ─── Доставка и оплата ───
            "BEZORWIJZE": MM_NL_BEZORWIJZE,
            "BETAALWIJZE": payment_label,

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "ARTICLE_NUMBER": data["article_number"],
            "QTY": str(data["qty"]),

            # ─── Цены ───
            "UNIT_PRICE_BRUTTO": format_eur_nl(totals["unit_brutto"]),
            "LINE_TOTAL_BRUTTO": format_eur_nl(totals["line_brutto"]),
            "SUBTOTAL_NETTO": format_eur_nl(totals["line_netto"]),
            "VAT_AMOUNT_TOTAL": format_eur_nl(totals["line_vat"]),
            "GRAND_TOTAL": format_eur_nl(totals["grand_total"]),
            "VAT_PERCENT": f"{MM_NL_VAT_PERCENT},00",

            # ─── QR-код (HTML) ───
            "QR_CODE": qr_svg,
        }

        output_path = EXPORT_DIR / f"{bestelnummer}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF MediaMarkt NL: {}", e)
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
            FSInputFile(str(output_path), filename=f"{bestelnummer}.pdf"),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Bestelnummer: <code>{bestelnummer}</code>\n"
                f"Factuurnummer: <code>{factuurnummer}</code>\n"
                f"Totaal: <b>{format_eur_nl(totals['grand_total'])}</b>"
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
        "User {} сгенерировал чек MediaMarkt NL: {} (фактура {})",
        db_user.id, bestelnummer, factuurnummer,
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

@router.callback_query(F.data == "rcpt:mm_nl:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptMediaMarktNLStates))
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