"""
FNAC ES — генерация чека (FACTURA).

FSM-диалог на 9 шагов:
  1.  name             — имя клиента
  2.  street           — улица + дом
  3.  zip_city         — город + индекс (формат "BILBAO 48113")
  4.  province         — провинция (VIZCAYA, MADRID, ...)
  5.  invoice_date     — дата фактуры (DD.MM.YYYY)
  6.  product          — описание товара
  7.  article_code     — код товара (с Google-подсказкой)
  8.  unit_price       — цена (2 знака, IVA включён)
  9.  qty              — количество

Особенности:
  • Продавец фиксирован: FNAC.ES.
  • IVA 21% (фикс, включён в цену товара).
  • Vale Socio = 0,00 (фикс).
  • Dto. Promo. = 0,00 (фикс, скидки убраны).
  • Cod. Artículo, NIF/CIF, Factura, Pedido, Envío — генерируются.
  • Fecha Actualización = Fecha + рандомное время.
  • Формат чисел: 2 знака, запятая ('66,11').
  • Формат даты: DD/MM/YYYY и DD/MM/YYYY H:MM:SS.
  • Имя файла PDF: {Factura}.pdf

Фикс бага «кредиты не списываются»:
  • Списание фиксируется (session.commit) ДО отправки файла юзеру.
  • Если рендер PDF упал — rollback (кредиты не тронуты).
  • Если отправка файла упала — кредиты возвращаются (kind='refund').
"""

from __future__ import annotations

import re
import random
from datetime import date, datetime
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
from states.states import ReceiptFnacESStates
from services.pdf_render import render_receipt_pdf
from handlers.receipts.common import (
    FNAC_SELLER_NAME,
    FNAC_VAT_PERCENT,
    FNAC_VALLE_SOCIO,
    FNAC_DTO_PROMO,
    calculate_totals_fnac,
    format_date_fnac,
    format_datetime_fnac,
    format_eur_fnac,
    generate_fnac_invoice_number,
    generate_fnac_order_number,
    generate_fnac_shipment_number,
    generate_fnac_nif,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_fnac_es")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "fnac_es" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:fnac_es:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:fnac_es:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:fnac_es:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:fnac_es:start")
async def start_fnac_es(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_fnac_es(cb, state, db_user)


async def begin_fnac_es(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM FNAC ES."""
    await state.clear()
    await state.set_state(ReceiptFnacESStates.name)

    text = (
        "🧾 <b>Создание чека FNAC (ES)</b>\n\n"
        "Шаг <b>1 из 9</b>. Введите <b>имя и фамилию</b> клиента.\n\n"
        "Пример: <code>Protivniy Huy</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека FNAC ES", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Protivniy Huy</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptFnacESStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 9</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>Adres zele, 24</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptFnacESStates.zip_city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 9</b>. Введите <b>город и индекс</b>.\n\n"
        "Формат: <code>CITY XXXXX</code> (город, пробел, индекс)\n"
        "Пример: <code>BILBAO 48113</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ГОРОД + ИНДЕКС
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.zip_city)
async def step_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _is_valid_zip_city_fnac(raw):
        await message.answer(
            "⚠️ Формат: <code>CITY XXXXX</code> (город, пробел, индекс из 5 цифр).\n"
            "Пример: <code>BILBAO 48113</code>",
        )
        return

    await state.update_data(zip_city=raw)
    await state.set_state(ReceiptFnacESStates.province)
    await message.answer(
        "✅ Город и индекс сохранены.\n\n"
        "Шаг <b>4 из 9</b>. Введите <b>провинцию</b>.\n\n"
        "Пример: <code>VIZCAYA</code>\n"
        "<i>(без букв «ES» — их добавим автоматически)</i>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ПРОВИНЦИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.province)
async def step_province(message: Message, state: FSMContext):
    province = (message.text or "").strip().upper()
    if len(province) < 2:
        await message.answer("⚠️ Слишком короткое название провинции.")
        return

    # Убираем 'ES' если пользователь случайно ввёл
    province = re.sub(r"\s*ES\s*$", "", province).strip()

    await state.update_data(province=province)
    await state.set_state(ReceiptFnacESStates.invoice_date)
    await message.answer(
        "✅ Провинция сохранена.\n\n"
        "Шаг <b>5 из 9</b>. Введите <b>дату фактуры</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>22.01.2026</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ДАТА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.invoice_date)
async def step_invoice_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>22.01.2026</code>",
        )
        return

    await state.update_data(invoice_date=parsed.isoformat())
    await state.set_state(ReceiptFnacESStates.product)
    await message.answer(
        "✅ Дата сохранена.\n\n"
        "Шаг <b>6 из 9</b>. Введите <b>описание товара</b>.\n\n"
        "Пример: <code>JBL WAVE BEAM AURICULAR TW BLACK</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ОПИСАНИЕ ТОВАРА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 200:
        await message.answer("⚠️ Слишком длинное название (макс. 200 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptFnacESStates.article_code)

    # ─── Google-запрос: пользователь копирует одним нажатием ───
    google_query = f"{product} fnac.es artículo referencia"

    await message.answer(
        "✅ Описание товара сохранено.\n\n"
        "Шаг <b>7 из 9</b>. <b>Код товара</b> (Cod. Artículo).\n\n"
        "🔎 <b>Скопируйте запрос ниже в Google:</b>\n"
        f"<code>{google_query}</code>\n\n"
        "<i>Нажмите на код — он скопируется одним нажатием.</i>\n\n"
        "Пример кода: <code>JBL*WAVEBEAMBLK</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: КОД ТОВАРА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.article_code)
async def step_article_code(message: Message, state: FSMContext):
    code = (message.text or "").strip().upper().replace(" ", "")
    if not re.fullmatch(r"[A-Z0-9*\-_/]{4,32}", code):
        await message.answer(
            "⚠️ Неверный формат кода товара.\n"
            "Допустимо: 4–32 символа <code>[A-Z0-9*-_/]</code>.\n"
            "Пример: <code>JBL*WAVEBEAMBLK</code>",
        )
        return

    await state.update_data(article_code=code)
    await state.set_state(ReceiptFnacESStates.unit_price)
    await message.answer(
        "✅ Код товара сохранён.\n\n"
        "Шаг <b>8 из 9</b>. Введите <b>цену за товар</b> (EUR, с IVA).\n\n"
        "Пример: <code>47,90</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ЦЕНА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>47,90</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptFnacESStates.qty)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>9 из 9</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: КОЛИЧЕСТВО → ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptFnacESStates.qty)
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

    totals = calculate_totals_fnac(
        unit_price=data["unit_price"],
        qty=data["qty"],
    )

    d = date.fromisoformat(data["invoice_date"])

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Клиент:</b> {data['name']}\n"
        f"<b>Адрес:</b> {data['street']}\n"
        f"<b>Город, индекс:</b> {data['zip_city']}\n"
        f"<b>Провинция:</b> {data['province']} ES\n\n"
        f"<b>Fecha:</b> {format_date_fnac(d)}\n\n"
        f"<b>Описание:</b> {data['product']}\n"
        f"<b>Код товара:</b> <code>{data['article_code']}</code>\n"
        f"<b>P.Unitario:</b> {format_eur_fnac(data['unit_price'])} €\n"
        f"<b>Uds:</b> {data['qty']}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📦 Importe: <b>{format_eur_fnac(totals['importe'])} €</b>\n"
        f"🧾 Imp. Base: <b>{format_eur_fnac(totals['imp_base'])} €</b>\n"
        f"🧾 IVA 21%: <b>{format_eur_fnac(totals['imp_iva'])} €</b>\n"
        f"💰 <b>Total Factura: {format_eur_fnac(totals['total_factura'])} €</b>"
    )

    await state.set_state(ReceiptFnacESStates.preview)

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

@router.callback_query(F.data == "rcpt:fnac_es:render")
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
        totals = calculate_totals_fnac(
            unit_price=data["unit_price"],
            qty=data["qty"],
        )

        d = date.fromisoformat(data["invoice_date"])

        # ─── Генерируем ───
        invoice_number = generate_fnac_invoice_number(d)
        order_number = generate_fnac_order_number()
        shipment_number = generate_fnac_shipment_number()
        nif = generate_fnac_nif()

        # ─── Fecha Actualización: дата + рандомное время ───
        rand_time = _random_time()
        update_datetime = datetime.combine(d, rand_time)

        substitutions = {
            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_ZIP_CITY": data["zip_city"],
            "CUSTOMER_PROVINCE_ES": f"{data['province']} ES",
            "CUSTOMER_NIF": nif,

            # ─── Метаданные ───
            "INVOICE_NUMBER": invoice_number,
            "INVOICE_DATE": format_date_fnac(d),
            "ORDER_NUMBER": order_number,
            "SHIPMENT_NUMBER": shipment_number,
            "UPDATE_DATETIME": format_datetime_fnac(update_datetime),

            # ─── Товар ───
            "ARTICLE_CODE": data["article_code"],
            "PRODUCT_DESC": data["product"],
            "UNIT_PRICE": format_eur_fnac(data["unit_price"]),
            "DTO_PROMO": format_eur_fnac(FNAC_DTO_PROMO),
            "VALE_SOCIO": format_eur_fnac(FNAC_VALLE_SOCIO),
            "QTY": str(data["qty"]),
            "IMPORTE": format_eur_fnac(totals["importe"]),

            # ─── Сводка ───
            "IMP_BASE": format_eur_fnac(totals["imp_base"]),
            "VAT_PERCENT": str(FNAC_VAT_PERCENT),
            "IMP_IVA": format_eur_fnac(totals["imp_iva"]),
            "TOTAL_BASE": format_eur_fnac(totals["total_base"]),
            "TOTAL_IVA": format_eur_fnac(totals["total_iva"]),
            "TOTAL_FACTURA": format_eur_fnac(totals["total_factura"]),
        }

        output_path = EXPORT_DIR / f"{invoice_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF FNAC ES: {}", e)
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
                f"Factura: <code>{invoice_number}</code>\n"
                f"Total Factura: <b>{format_eur_fnac(totals['total_factura'])} €</b>"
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
        "User {} сгенерировал чек FNAC ES: {}",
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

@router.callback_query(F.data == "rcpt:fnac_es:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptFnacESStates))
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
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿÄÖÜäöüßÑñ.\-' ]+", name))


def _is_valid_zip_city_fnac(raw: str) -> bool:
    """
    Проверяет формат 'CITY XXXXX' (город, пробел, 5 цифр).
    Пример: 'BILBAO 48113'
    """
    m = re.match(r"^(.+?)\s+(\d{5})$", raw)
    if not m:
        return False
    city = m.group(1).strip()
    return len(city) >= 2


def _random_time():
    """
    Рандомное время для Fecha Actualización.
    Часы: 0–23, минуты: 0–59, секунды: 0–59.
    """
    from datetime import time as dt_time
    return dt_time(
        hour=random.randint(0, 23),
        minute=random.randint(0, 59),
        second=random.randint(0, 59),
    )