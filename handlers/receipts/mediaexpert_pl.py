"""
Media Expert PL — генерация чека (Faktura).

FSM-диалог на 8 шагов:
  1.  name             — имя покупателя (Nabywca)
  2.  street           — улица
  3.  zip_city         — индекс и город (формат XX-XXX Miasto)
  4.  invoice_date     — дата выставления (DD.MM.YYYY)
  5.  product          — название товара (Nazwa towaru)
  6.  qty              — количество
  7.  unit_price       — цена за товар (PLN, брутто)
  8.  payment_method   — способ оплаты (inline)

Особенности:
  • Продавец фиксирован: TERG S.A.
  • VAT 23% (фикс).
  • J.m. = "szt" (фикс).
  • PKWiU — пусто.
  • Оператор = Tpay (фикс).
  • ID транзакции — генерируется рандомно.
  • Opis — 11-значный рандом.
  • Дата поставки = дате выставления.
  • Одна позиция товара.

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
from states.states import ReceiptMediaExpertPLStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    MEDIAEXPERT_PAYMENT_METHODS,
    MEDIAEXPERT_SELLER_NAME,
    MEDIAEXPERT_VAT_PERCENT,
    calculate_totals_mediaexpert,
    format_date_mediaexpert,
    format_pln_mediaexpert,
    generate_mediaexpert_invoice_number,
    generate_mediaexpert_opis,
    generate_mediaexpert_transaction_id,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_mediaexpert_pl")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "mediaexpert_pl" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mediaexpert_pl:cancel")],
    ])


def kb_payment() -> InlineKeyboardMarkup:
    """Выбор способа оплаты (Forma płatności)."""
    rows: list[list[InlineKeyboardButton]] = []
    codes = list(MEDIAEXPERT_PAYMENT_METHODS.keys())
    for i in range(0, len(codes), 2):
        pair = codes[i:i + 2]
        rows.append([
            InlineKeyboardButton(
                text=MEDIAEXPERT_PAYMENT_METHODS[code],
                callback_data=f"rcpt:mediaexpert_pl:pay:{code}",
            )
            for code in pair
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mediaexpert_pl:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:mediaexpert_pl:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mediaexpert_pl:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mediaexpert_pl:start")
async def start_mediaexpert_pl(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_mediaexpert_pl(cb, state, db_user)


async def begin_mediaexpert_pl(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM Media Expert PL."""
    await state.clear()
    await state.set_state(ReceiptMediaExpertPLStates.name)

    text = (
        "🧾 <b>Создание чека Media Expert (PL)</b>\n\n"
        "Шаг <b>1 из 8</b>. Введите <b>имя и фамилию</b> покупателя.\n\n"
        "Пример: <code>Leon Popescu</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека Media Expert PL", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Leon Popescu</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptMediaExpertPLStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 8</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>mango 19e 7</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptMediaExpertPLStates.zip_city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 8</b>. Введите <b>индекс и город</b>.\n\n"
        "Формат: <code>XX-XXX Miasto</code>\n"
        "Пример: <code>02-747 Warszawa</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ИНДЕКС И ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.zip_city)
async def step_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _is_valid_pl_zip_city(raw):
        await message.answer(
            "⚠️ Формат: <code>XX-XXX Miasto</code> (индекс из 5 цифр через дефис).\n"
            "Пример: <code>02-747 Warszawa</code>",
        )
        return

    await state.update_data(zip_city=raw)
    await state.set_state(ReceiptMediaExpertPLStates.invoice_date)
    await message.answer(
        "✅ Индекс и город сохранены.\n\n"
        "Шаг <b>4 из 8</b>. Введите <b>дату выставления</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>19.04.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.invoice_date)
async def step_invoice_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>19.04.2026</code>",
        )
        return

    await state.update_data(invoice_date=parsed.isoformat())
    await state.set_state(ReceiptMediaExpertPLStates.product)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>5 из 8</b>. Введите <b>название товара</b>.\n\n"
        "Пример: <code>Kabel USB - Mini USB LANBERG 1.8 m, kod: 513175</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptMediaExpertPLStates.qty)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>6 из 8</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>2</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.qty)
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
    await state.set_state(ReceiptMediaExpertPLStates.unit_price)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>7 из 8</b>. Введите <b>цену за товар</b> (PLN).\n\n"
        "Пример: <code>3,90</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: ЦЕНА → СПОСОБ ОПЛАТЫ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMediaExpertPLStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>3,90</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptMediaExpertPLStates.payment_method)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>8 из 8</b>. Выберите <b>способ оплаты</b> "
        "(Forma płatności):",
        parse_mode="HTML",
        reply_markup=kb_payment(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: СПОСОБ ОПЛАТЫ (inline) → ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("rcpt:mediaexpert_pl:pay:"))
async def step_payment_method(cb: CallbackQuery, state: FSMContext):
    code = cb.data.split(":")[-1]
    if code not in MEDIAEXPERT_PAYMENT_METHODS:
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

    totals = calculate_totals_mediaexpert(
        unit_price=data["unit_price"],
        qty=data["qty"],
    )

    d = date.fromisoformat(data["invoice_date"])
    payment_label = MEDIAEXPERT_PAYMENT_METHODS.get(data["payment_method"], "—")

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Покупатель:</b> {data['name']}\n"
        f"<b>Улица:</b> {data['street']}\n"
        f"<b>Индекс, город:</b> {data['zip_city']}\n\n"
        f"<b>Дата выставления:</b> {format_date_mediaexpert(d)}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Количество:</b> {data['qty']} szt\n"
        f"<b>Цена за товар:</b> {format_pln_mediaexpert(data['unit_price'])} PLN\n"
        f"<b>Способ оплаты:</b> {payment_label}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📦 Wartość brutto: <b>{format_pln_mediaexpert(totals['brutto'])} PLN</b>\n"
        f"🧾 Netto: <b>{format_pln_mediaexpert(totals['netto'])} PLN</b>\n"
        f"🧾 VAT 23%: <b>{format_pln_mediaexpert(totals['vat'])} PLN</b>\n"
        f"💰 <b>Razem do zapłaty: {format_pln_mediaexpert(totals['razem'])} PLN</b>"
    )

    await state.set_state(ReceiptMediaExpertPLStates.preview)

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

@router.callback_query(F.data == "rcpt:mediaexpert_pl:render")
async def render_pdf(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("product") or not data.get("unit_price"):
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    # ─── 1. Списываем кредит (без commit) ───
    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_CHECKS):
        return

    # ─── 2. Рендерим PDF. Если упало — откатываем списание ───
    try:
        totals = calculate_totals_mediaexpert(
            unit_price=data["unit_price"],
            qty=data["qty"],
        )

        d = date.fromisoformat(data["invoice_date"])

        # ─── Генерируем номера ───
        invoice_number = generate_mediaexpert_invoice_number(d)
        opis = generate_mediaexpert_opis()
        transaction_id = generate_mediaexpert_transaction_id()

        payment_label = MEDIAEXPERT_PAYMENT_METHODS.get(
            data["payment_method"], "Przelew",
        )

        date_str = format_date_mediaexpert(d)

        substitutions = {
            # ─── Покупатель ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_ZIP_CITY": data["zip_city"],

            # ─── Номер и даты ───
            "INVOICE_NUMBER": invoice_number,
            "INVOICE_DATE": date_str,
            "OPIS": opis,

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "QTY": str(data["qty"]),
            "UNIT_PRICE": format_pln_mediaexpert(data["unit_price"]),
            "LINE_TOTAL": format_pln_mediaexpert(totals["brutto"]),
            "VAT_PERCENT": str(MEDIAEXPERT_VAT_PERCENT),

            # ─── Сводка по НДС ───
            "TOTAL_NETTO": format_pln_mediaexpert(totals["netto"]),
            "TOTAL_VAT": format_pln_mediaexpert(totals["vat"]),
            "TOTAL_BRUTTO": format_pln_mediaexpert(totals["brutto"]),

            # ─── Razem do zapłaty ───
            "GRAND_TOTAL": format_pln_mediaexpert(totals["razem"]),
            "GRAND_TOTAL_WORDS": _amount_in_words(totals["razem"]),

            # ─── Оплата ───
            "PAYMENT_METHOD": payment_label,
            "PAYMENT_DATE": date_str,
            "PAYMENT_AMOUNT": format_pln_mediaexpert(totals["razem"]),
            "TRANSACTION_ID": transaction_id,

            # ─── Продавец (фикс) ───
            "SELLER_NAME": MEDIAEXPERT_SELLER_NAME,
        }

        short_number = invoice_number.split("-")[1].split("/")[0]
        output_path = EXPORT_DIR / f"FS-{short_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF Media Expert PL: {}", e)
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
            FSInputFile(str(output_path), filename=output_path.name),
            caption=(
                f"✅ <b>Чек готов</b>\n\n"
                f"Faktura nr: <code>{invoice_number}</code>\n"
                f"Razem do zapłaty: <b>{format_pln_mediaexpert(totals['razem'])} PLN</b>"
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
        "User {} сгенерировал чек Media Expert PL: {}",
        db_user.id, invoice_number,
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

@router.callback_query(F.data == "rcpt:mediaexpert_pl:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptMediaExpertPLStates))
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
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿÄÖÜäöüßŁłŚśŻżŹźĆćŃńÓó.\-' ]+", name))


def _is_valid_pl_zip_city(raw: str) -> bool:
    """
    Проверяет формат 'XX-XXX Miasto'.
    Пример: '02-747 Warszawa'
    """
    m = re.match(r"^(\d{2}-\d{3})\s+(.+)$", raw)
    if not m:
        return False
    city = m.group(2).strip()
    return len(city) >= 2


def _amount_in_words(amount: float) -> str:
    """
    Простейшее преобразование суммы в слова на польском.
    Формат: "siedem zł 80/100 gr"
    Пока поддерживает только целые части 0..9999.
    """
    zl = int(amount)
    gr = int(round((amount - zl) * 100))

    words = {
        0: "zero", 1: "jeden", 2: "dwa", 3: "trzy", 4: "cztery",
        5: "pięć", 6: "sześć", 7: "siedem", 8: "osiem", 9: "dziewięć",
        10: "dziesięć", 11: "jedenaście", 12: "dwanaście",
        13: "trzynaście", 14: "czternaście", 15: "piętnaście",
        16: "szesnaście", 17: "siedemnaście", 18: "osiemnaście",
        19: "dziewiętnaście", 20: "dwadzieścia",
        30: "trzydzieści", 40: "czterdzieści", 50: "pięćdziesiąt",
        60: "sześćdziesiąt", 70: "siedemdziesiąt",
        80: "osiemdziesiąt", 90: "dziewięćdziesiąt",
        100: "sto", 200: "dwieście", 300: "trzysta", 400: "czterysta",
        500: "pięćset", 600: "sześćset", 700: "siedemset",
        800: "osiemset", 900: "dziewięćset",
    }

    def _to_words(n: int) -> str:
        if n == 0:
            return "zero"
        parts = []
        if n >= 1000:
            tys = n // 1000
            if tys == 1:
                parts.append("tysiąc")
            elif 2 <= tys <= 4:
                parts.append(f"{words.get(tys, str(tys))} tysiące")
            else:
                parts.append(f"{words.get(tys, str(tys))} tysięcy")
            n %= 1000
        if n >= 100:
            parts.append(words.get((n // 100) * 100, str(n // 100 * 100)))
            n %= 100
        if n > 0:
            if n in words:
                parts.append(words[n])
            else:
                tens = (n // 10) * 10
                units = n % 10
                parts.append(f"{words[tens]} {words[units]}")
        return " ".join(parts)

    zl_words = _to_words(zl)

    # Склонение "złoty"
    if zl == 1:
        zl_form = "złoty"
    elif 2 <= zl % 10 <= 4 and not (12 <= zl % 100 <= 14):
        zl_form = "złote"
    else:
        zl_form = "złotych"

    return f"{zl_words} {zl_form} {gr:02d}/100 gr"