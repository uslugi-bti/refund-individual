"""
MiElectro ES — генерация чека (FACTURA).

FSM-диалог на 10 шагов:
  1.  name             — имя клиента
  2.  street           — улица + дом
  3.  zip_city         — индекс + город (формат "48274 BILBAO")
  4.  province         — провинция (VIZCAYA, MADRID, ...)
  5.  invoice_date     — дата фактуры (DD.MM.YYYY)
  6.  product          — название товара
  7.  qty              — количество
  8.  unit_price       — цена за единицу (EUR, брутто)
  9.  shipping         — доставка (inline: платная 3% / бесплатная)
 10.  order_date       — дата заказа (DD.MM.YYYY). Может совпадать
                         с датой фактуры.

Особенности:
  • Продавец фиксирован: MIELECTRO WEB S.L.
  • IVA 21% (фикс, включён в цену товара).
  • Forma de Pago = "Pago electrónico" (фикс).
  • DTO = 0 (без скидки).
  • Cod. Cliente, N.I.F. Cliente, Nº Factura, Nº pedido — генерируются.
  • Штрихкод Code 39 (segno) кодирует Nº Factura.
  • Одна позиция товара + одна строка доставки.
  • Имя файла PDF: {Nº pedido}.pdf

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
from states.states import ReceiptMiElectroESStates
from services.pdf_render import render_receipt_pdf
from services.barcode_generator import generate_barcode_img_html
from services.refund_service import refund_for_resource, refund_message
from services import credits_service
from handlers.receipts.common import (
    MIELECTRO_SELLER_NAME,
    MIELECTRO_VAT_PERCENT,
    MIELECTRO_PAYMENT_METHOD,
    calculate_totals_mielectro,
    format_date_mielectro,
    format_eur_mielectro,
    generate_mielectro_client_code,
    generate_mielectro_invoice_number,
    generate_mielectro_nif,
    generate_mielectro_order_number,
    parse_german_date,
)
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="receipt_mielectro_es")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "receipts" / "mielectro_es" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "receipts"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mielectro_es:cancel")],
    ])


def kb_shipping() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="💸 Платная (3%)",
                callback_data="rcpt:mielectro_es:ship:paid",
            ),
            InlineKeyboardButton(
                text="🆓 Бесплатная",
                callback_data="rcpt:mielectro_es:ship:free",
            ),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mielectro_es:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="rcpt:mielectro_es:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="rcpt:mielectro_es:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mielectro_es:start")
async def start_mielectro_es(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
):
    await begin_mielectro_es(cb, state, db_user)


async def begin_mielectro_es(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM MiElectro ES."""
    await state.clear()
    await state.set_state(ReceiptMiElectroESStates.name)

    text = (
        "🧾 <b>Создание чека MiElectro (ES)</b>\n\n"
        "Шаг <b>1 из 10</b>. Введите <b>имя и фамилию</b> клиента.\n\n"
        "Пример: <code>Protivniy Huy</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание чека MiElectro ES", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: ИМЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.name)
async def step_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Protivniy Huy</code>",
        )
        return

    await state.update_data(name=name)
    await state.set_state(ReceiptMiElectroESStates.street)
    await message.answer(
        "✅ Имя сохранено.\n\n"
        "Шаг <b>2 из 10</b>. Введите <b>улицу и номер дома</b>.\n\n"
        "Пример: <code>DONBAS ZEHARKALEA 25- 2c</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: УЛИЦА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.street)
async def step_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение. Введите улицу и номер дома.")
        return

    await state.update_data(street=street)
    await state.set_state(ReceiptMiElectroESStates.zip_city)
    await message.answer(
        "✅ Улица сохранена.\n\n"
        "Шаг <b>3 из 10</b>. Введите <b>индекс и город</b>.\n\n"
        "Формат: <code>XXXXX CITY</code>\n"
        "Пример: <code>48274 BILBAO</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: ИНДЕКС И ГОРОД
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.zip_city)
async def step_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _is_valid_zip_city(raw):
        await message.answer(
            "⚠️ Формат: <code>XXXXX CITY</code> (индекс из 5 цифр, затем город).\n"
            "Пример: <code>48274 BILBAO</code>",
        )
        return

    await state.update_data(zip_city=raw)
    await state.set_state(ReceiptMiElectroESStates.province)
    await message.answer(
        "✅ Индекс и город сохранены.\n\n"
        "Шаг <b>4 из 10</b>. Введите <b>провинцию</b>.\n\n"
        "Пример: <code>VIZCAYA</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: ПРОВИНЦИЯ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.province)
async def step_province(message: Message, state: FSMContext):
    province = (message.text or "").strip()
    if len(province) < 2:
        await message.answer("⚠️ Слишком короткое название провинции.")
        return

    await state.update_data(province=province)
    await state.set_state(ReceiptMiElectroESStates.invoice_date)
    await message.answer(
        "✅ Провинция сохранена.\n\n"
        "Шаг <b>5 из 10</b>. Введите <b>дату фактуры</b> "
        "в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>21.10.2024</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: ДАТА ФАКТУРЫ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.invoice_date)
async def step_invoice_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>21.10.2024</code>",
        )
        return

    await state.update_data(invoice_date=parsed.isoformat())
    await state.set_state(ReceiptMiElectroESStates.product)
    await message.answer(
        "✅ Дата фактуры сохранена.\n\n"
        "Шаг <b>6 из 10</b>. Введите <b>название товара</b>.\n\n"
        "Пример: <code>AURICULARES MARSHALL MAJOR V BT BLACK</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: ТОВАР
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.product)
async def step_product(message: Message, state: FSMContext):
    product = (message.text or "").strip()
    if len(product) < 3:
        await message.answer("⚠️ Слишком короткое название.")
        return
    if len(product) > 300:
        await message.answer("⚠️ Слишком длинное название (макс. 300 символов).")
        return

    await state.update_data(product=product)
    await state.set_state(ReceiptMiElectroESStates.qty)
    await message.answer(
        "✅ Название сохранено.\n\n"
        "Шаг <b>7 из 10</b>. Введите <b>количество</b>.\n\n"
        "Пример: <code>1</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: КОЛИЧЕСТВО
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.qty)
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
    await state.set_state(ReceiptMiElectroESStates.unit_price)
    await message.answer(
        "✅ Количество сохранено.\n\n"
        "Шаг <b>8 из 10</b>. Введите <b>цену за товар</b> (EUR, с IVA).\n\n"
        "Пример: <code>109,00</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 8: ЦЕНА → ДОСТАВКА
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.unit_price)
async def step_unit_price(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".").replace(" ", "")
    try:
        price = float(raw)
        if price <= 0 or price > 1_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer(
            "⚠️ Введите цену числом (положительное, до 1 000 000).\n"
            "Пример: <code>109,00</code>",
        )
        return

    await state.update_data(unit_price=round(price, 2))
    await state.set_state(ReceiptMiElectroESStates.shipping)
    await message.answer(
        "✅ Цена сохранена.\n\n"
        "Шаг <b>9 из 10</b>. <b>Доставка:</b>\n\n"
        "Если платная — прибавим <b>3%</b> от стоимости товара.\n"
        "Если бесплатная — 0,00 €.",
        parse_mode="HTML",
        reply_markup=kb_shipping(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 9: ДОСТАВКА (inline) → ДАТА ЗАКАЗА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "rcpt:mielectro_es:ship:paid")
async def shipping_paid(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=True)
    await _go_to_order_date(cb, state, edit=True)


@router.callback_query(F.data == "rcpt:mielectro_es:ship:free")
async def shipping_free(cb: CallbackQuery, state: FSMContext):
    await state.update_data(shipping_paid=False)
    await _go_to_order_date(cb, state, edit=True)


async def _go_to_order_date(
    cb: CallbackQuery,
    state: FSMContext,
    *,
    edit: bool,
) -> None:
    await state.set_state(ReceiptMiElectroESStates.order_date)

    data = await state.get_data()
    invoice_date_iso = data.get("invoice_date")
    hint = ""
    if invoice_date_iso:
        d = date.fromisoformat(invoice_date_iso)
        hint = (
            f"\n\n💡 Если дата заказа совпадает с датой фактуры, "
            f"введите её же: <code>{d.strftime('%d.%m.%Y')}</code>"
        )

    text = (
        "✅ Доставка сохранена.\n\n"
        "Шаг <b>10 из 10</b>. Введите <b>дату заказа</b> "
        "(Fecha pedido) в формате <code>ДД.ММ.ГГГГ</code>.\n\n"
        "Пример: <code>20.10.2024</code>"
        + hint
    )
    if edit:
        await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    else:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_cancel())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 10: ДАТА ЗАКАЗА → ПРЕВЬЮ
# ═══════════════════════════════════════════════════════════════

@router.message(ReceiptMiElectroESStates.order_date)
async def step_order_date(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    parsed = parse_german_date(raw)
    if parsed is None:
        await message.answer(
            "⚠️ Неверный формат или несуществующая дата.\n"
            "Пример: <code>20.10.2024</code>",
        )
        return

    await state.update_data(order_date=parsed.isoformat())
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

    totals = calculate_totals_mielectro(
        unit_price=data["unit_price"],
        qty=data["qty"],
        shipping_paid=data.get("shipping_paid", False),
    )

    d_inv = date.fromisoformat(data["invoice_date"])
    d_ord = date.fromisoformat(data["order_date"])

    shipping_str = (
        f"платная (3%) — {format_eur_mielectro(totals['shipping'])} €"
        if data.get("shipping_paid")
        else "бесплатная — 0,00 €"
    )

    text = (
        "📋 <b>Проверьте данные чека</b>\n\n"
        f"<b>Клиент:</b> {data['name']}\n"
        f"<b>Адрес:</b> {data['street']}\n"
        f"<b>Индекс, город:</b> {data['zip_city']}\n"
        f"<b>Провинция:</b> {data['province']}\n\n"
        f"<b>Fecha Factura:</b> {format_date_mielectro(d_inv)}\n"
        f"<b>Fecha pedido:</b> {format_date_mielectro(d_ord)}\n\n"
        f"<b>Товар:</b> {data['product']}\n"
        f"<b>Количество:</b> {data['qty']}\n"
        f"<b>Цена за товар:</b> {format_eur_mielectro(data['unit_price'])} €\n"
        f"<b>Доставка:</b> {shipping_str}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📦 Subtotal Líneas: <b>{format_eur_mielectro(totals['subtotal_lineas'])} €</b>\n"
        f"🧾 Base Imponible: <b>{format_eur_mielectro(totals['base_imponible'])} €</b>\n"
        f"🧾 IVA 21%: <b>{format_eur_mielectro(totals['imp_iva'])} €</b>\n"
        f"💰 <b>TOTAL: {format_eur_mielectro(totals['total'])} €</b>"
    )

    await state.set_state(ReceiptMiElectroESStates.preview)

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

@router.callback_query(F.data == "rcpt:mielectro_es:render")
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
        totals = calculate_totals_mielectro(
            unit_price=data["unit_price"],
            qty=data["qty"],
            shipping_paid=data.get("shipping_paid", False),
        )

        d_inv = date.fromisoformat(data["invoice_date"])
        d_ord = date.fromisoformat(data["order_date"])

        # ─── Генерируем ───
        invoice_number = generate_mielectro_invoice_number()
        order_number = generate_mielectro_order_number()
        client_code = generate_mielectro_client_code()
        nif = generate_mielectro_nif()

        barcode_html = generate_barcode_img_html(
            data=invoice_number,
            width_px=220,
            height_px=50,
        )

        substitutions = {
            # ─── Штрихкод ───
            "BARCODE": barcode_html,

            # ─── Клиент ───
            "CUSTOMER_FULL_NAME": data["name"],
            "CUSTOMER_STREET": data["street"],
            "CUSTOMER_ZIP_CITY": data["zip_city"],
            "CUSTOMER_PROVINCE": data["province"],
            "CUSTOMER_NIF": nif,
            "CUSTOMER_CLIENT_CODE": client_code,

            # ─── Счёт ───
            "INVOICE_NUMBER": invoice_number,
            "INVOICE_DATE": format_date_mielectro(d_inv),
            "ORDER_NUMBER": order_number,
            "ORDER_DATE": format_date_mielectro(d_ord),

            # ─── Товар ───
            "PRODUCT_DESC": data["product"],
            "QTY": str(data["qty"]),
            "UNIT_PRICE": format_eur_mielectro(data["unit_price"]),
            "LINE_TOTAL": format_eur_mielectro(totals["line_total"]),
            "SHIPPING_AMOUNT": format_eur_mielectro(totals["shipping"]),

            # ─── Сводка ───
            "SUBTOTAL_LINEAS": format_eur_mielectro(totals["subtotal_lineas"]),
            "BASE_IMPONIBLE": format_eur_mielectro(totals["base_imponible"]),
            "IMP_IVA": format_eur_mielectro(totals["imp_iva"]),
            "TOTAL": format_eur_mielectro(totals["total"]),

            # ─── Фикс ───
            "VAT_PERCENT": str(MIELECTRO_VAT_PERCENT),
            "PAYMENT_METHOD": MIELECTRO_PAYMENT_METHOD,
        }

        output_path = EXPORT_DIR / f"{order_number}.pdf"
        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF MiElectro ES: {}", e)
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
                f"Nº Factura: <code>{invoice_number}</code>\n"
                f"Nº pedido: <code>{order_number}</code>\n"
                f"TOTAL: <b>{format_eur_mielectro(totals['total'])} €</b>"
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
        "User {} сгенерировал чек MiElectro ES: factura={}, pedido={}",
        db_user.id, invoice_number, order_number,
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

@router.callback_query(F.data == "rcpt:mielectro_es:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание чека отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(ReceiptMiElectroESStates))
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


def _is_valid_zip_city(raw: str) -> bool:
    """
    Проверяет формат 'XXXXX CITY' (5 цифр, пробел, город).
    Пример: '48274 BILBAO'
    """
    m = re.match(r"^(\d{5})\s+(.+)$", raw)
    if not m:
        return False
    city = m.group(2).strip()
    return len(city) >= 2