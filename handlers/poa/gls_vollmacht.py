"""
GLS Paketabholung — генерация доверенности (Vollmacht).

FSM-диалог на 7 шагов:
  1.  Paketnummer
  2.  Bevollmächtigter: Vor- und Nachname
  3.  Bevollmächtigter: Straße und Hausnummer
  4.  Bevollmächtigter: PLZ, Wohnort
  5.  Vollmachtgeber: Vor- und Nachname
  6.  Vollmachtgeber: Straße und Hausnummer
  7.  Vollmachtgeber: PLZ, Wohnort

После — превью и генерация PDF.

Особенности:
  • Ort, Datum — формируется автоматически: {город владельца}, {сегодняшняя дата}.
  • Подпись — генерируется через services/signature_generator.py.
  • Имя файла: Vollmacht_für_Paketabholung_{YYYY-MM-DD}.pdf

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
from database.models import User, SERVICE_POA
from states.states import PoaGlsVollmachtStates
from services.pdf_render import render_receipt_pdf
from services.signature_generator import generate_signature_svg
from services.refund_service import refund_for_resource, refund_message
from services import credits_service
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="poa_gls_vollmacht")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "assets" / "poa" / "gls_vollmacht" / "template.html"
)
EXPORT_DIR = Path(settings.EXPORT_DIR) / "poa"


# ═══════════════════════════════════════════════════════════════
# КЛАВИАТУРЫ
# ═══════════════════════════════════════════════════════════════

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="poa:gls:cancel")],
    ])


def kb_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сгенерировать PDF", callback_data="poa:gls:render")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="poa:gls:cancel")],
    ])


# ═══════════════════════════════════════════════════════════════
# ВХОД
# ═══════════════════════════════════════════════════════════════

async def begin_gls_vollmacht(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
) -> None:
    """Публичная функция старта FSM GLS Vollmacht."""
    await state.clear()
    await state.set_state(PoaGlsVollmachtStates.paketnummer)

    text = (
        "📝 <b>Создание доверенности GLS Paketabholung</b>\n\n"
        "Шаг <b>1 из 7</b>. Введите <b>номер посылки</b> "
        "(Paketnummer).\n\n"
        "Пример: <code>ZWLNTNUD</code>"
    )
    await safe_edit_text(cb.message, text, reply_markup=kb_cancel())
    await safe_answer(cb)
    logger.info("User {} начал создание GLS-Vollmacht", db_user.id)


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: PAKETNUMMER
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.paketnummer)
async def step_paketnummer(message: Message, state: FSMContext):
    raw = (message.text or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{6,20}", raw):
        await message.answer(
            "⚠️ Paketnummer — это 6–20 символов (буквы/цифры).\n"
            "Пример: <code>ZWLNTNUD</code>",
        )
        return

    await state.update_data(paketnummer=raw)
    await state.set_state(PoaGlsVollmachtStates.bevolm_name)
    await message.answer(
        "✅ Paketnummer сохранён.\n\n"
        "Шаг <b>2 из 7</b>. <b>Bevollmächtigter</b> "
        "(получатель, кому доверяют): "
        "введите <b>имя и фамилию</b>.\n\n"
        "Пример: <code>Nikita Kisilev</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: BEVOLM_NAME
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.bevolm_name)
async def step_bevolm_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Nikita Kisilev</code> или <code>NIKITA KISILEV</code>",
        )
        return

    await state.update_data(bevolm_name=name)
    await state.set_state(PoaGlsVollmachtStates.bevolm_street)
    await message.answer(
        "✅ Имя получателя сохранено.\n\n"
        "Шаг <b>3 из 7</b>. <b>Straße und Hausnummer</b> получателя "
        "(улица и номер дома).\n\n"
        "Пример: <code>Bachstrasse 30</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 3: BEVOLM_STREET
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.bevolm_street)
async def step_bevolm_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    await state.update_data(bevolm_street=street)
    await state.set_state(PoaGlsVollmachtStates.bevolm_zip_city)
    await message.answer(
        "✅ Улица получателя сохранена.\n\n"
        "Шаг <b>4 из 7</b>. <b>PLZ, Wohnort</b> получателя "
        "(индекс и город, через запятую).\n\n"
        "Пример: <code>99510, Apolda</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 4: BEVOLM_ZIP_CITY
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.bevolm_zip_city)
async def step_bevolm_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _is_valid_zip_city(raw):
        await message.answer(
            "⚠️ Формат: <code>индекс, город</code> (через запятую).\n"
            "Пример: <code>99510, Apolda</code>",
        )
        return

    await state.update_data(bevolm_zip_city=raw)
    await state.set_state(PoaGlsVollmachtStates.vollmacht_name)
    await message.answer(
        "✅ PLZ, Wohnort получателя сохранены.\n\n"
        "Шаг <b>5 из 7</b>. <b>Vollmachtgeber</b> "
        "(владелец, кто доверяет): "
        "введите <b>имя и фамилию</b>.\n\n"
        "Пример: <code>Yevhen Skrynnyk</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 5: VOLLMACHT_NAME
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.vollmacht_name)
async def step_vollmacht_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not _is_valid_name(name):
        await message.answer(
            "⚠️ Введите имя и фамилию двумя словами.\n"
            "Пример: <code>Yevhen Skrynnyk</code> или <code>YEVHEN SKRYNNYK</code>",
        )
        return

    await state.update_data(vollmacht_name=name)
    await state.set_state(PoaGlsVollmachtStates.vollmacht_street)
    await message.answer(
        "✅ Имя владельца сохранено.\n\n"
        "Шаг <b>6 из 7</b>. <b>Straße und Hausnummer</b> владельца.\n\n"
        "Пример: <code>Eduardstraße 12</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 6: VOLLMACHT_STREET
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.vollmacht_street)
async def step_vollmacht_street(message: Message, state: FSMContext):
    street = (message.text or "").strip()
    if len(street) < 3:
        await message.answer("⚠️ Слишком короткое значение.")
        return

    await state.update_data(vollmacht_street=street)
    await state.set_state(PoaGlsVollmachtStates.vollmacht_zip_city)
    await message.answer(
        "✅ Улица владельца сохранена.\n\n"
        "Шаг <b>7 из 7</b>. <b>PLZ, Wohnort</b> владельца "
        "(индекс и город, через запятую).\n\n"
        "Пример: <code>99510, Apolda</code>",
        parse_mode="HTML",
        reply_markup=kb_cancel(),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 7: VOLLMACHT_ZIP_CITY → превью
# ═══════════════════════════════════════════════════════════════

@router.message(PoaGlsVollmachtStates.vollmacht_zip_city)
async def step_vollmacht_zip_city(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _is_valid_zip_city(raw):
        await message.answer(
            "⚠️ Формат: <code>индекс, город</code> (через запятую).\n"
            "Пример: <code>99510, Apolda</code>",
        )
        return

    await state.update_data(vollmacht_zip_city=raw)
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

    city = _extract_city(data["vollmacht_zip_city"])
    today = date.today()
    ort_datum = f"{city}, {today.strftime('%d.%m.%Y')}"

    text = (
        "📋 <b>Проверьте данные доверенности</b>\n\n"
        f"<b>Paketnummer:</b> <code>{data['paketnummer']}</code>\n\n"
        f"<b>Bevollmächtigter (получатель):</b>\n"
        f"• {data['bevolm_name']}\n"
        f"• {data['bevolm_street']}\n"
        f"• {data['bevolm_zip_city']}\n\n"
        f"<b>Vollmachtgeber (владелец):</b>\n"
        f"• {data['vollmacht_name']}\n"
        f"• {data['vollmacht_street']}\n"
        f"• {data['vollmacht_zip_city']}\n\n"
        f"<b>Ort, Datum:</b> {ort_datum}\n"
        f"<b>Подпись:</b> генерируется автоматически\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"Если всё верно — нажмите «Сгенерировать PDF»."
    )

    await state.set_state(PoaGlsVollmachtStates.preview)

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

@router.callback_query(F.data == "poa:gls:render")
async def render_pdf(
    cb: CallbackQuery,
    state: FSMContext,
    db_user: User,
    session: AsyncSession,
):
    data = await state.get_data()

    if not data.get("paketnummer") or not data.get("vollmacht_name"):
        await safe_answer(cb, "Данные потеряны. Начните заново.", show_alert=True)
        await state.clear()
        return

    # ─── 1. Списываем кредит (без commit) ───
    if not await credits_service.consume_or_fail(cb, session, db_user, SERVICE_POA):
        return

    # ─── 2. Рендерим PDF. Если упало — откатываем списание ───
    try:
        # ─── Ort, Datum ───
        city = _extract_city(data["vollmacht_zip_city"])
        today = date.today()
        ort_datum = f"{city}, {today.strftime('%d.%m.%Y')}"

        signature_svg = generate_signature_svg(
            data["vollmacht_name"],
            variant=0,
        )

        substitutions = {
            # ─── Paketnummer ───
            "PAKETNUMMER": data["paketnummer"],

            # ─── Bevollmächtigter (получатель) ───
            "BEVOLM_NAME": data["bevolm_name"],
            "BEVOLM_STREET": data["bevolm_street"],
            "BEVOLM_ZIP_CITY": data["bevolm_zip_city"],

            # ─── Vollmachtgeber (владелец) ───
            "VOLLMACHT_NAME": data["vollmacht_name"],
            "VOLLMACHT_STREET": data["vollmacht_street"],
            "VOLLMACHT_ZIP_CITY": data["vollmacht_zip_city"],

            # ─── Ort, Datum ───
            "ORT_DATUM": ort_datum,

            # ─── Подпись (HTML) ───
            "SIGNATURE_SVG": signature_svg,
        }

        # ─── Имя файла: Vollmacht_für_Paketabholung_2026-10-05.pdf ───
        date_iso = today.strftime("%Y-%m-%d")
        filename = f"Vollmacht_für_Paketabholung_{date_iso}.pdf"
        output_path = EXPORT_DIR / filename

        await render_receipt_pdf(TEMPLATE_PATH, substitutions, output_path)

    except Exception as e:
        # ─── PDF НЕ сгенерирован → откатываем списание ───
        await session.rollback()
        logger.exception("Ошибка генерации PDF GLS-Vollmacht: {}", e)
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
            FSInputFile(str(output_path), filename=filename),
            caption=(
                f"✅ <b>Доверенность готова</b>\n\n"
                f"Paketnummer: <code>{data['paketnummer']}</code>\n"
                f"Bevollmächtigter: <b>{data['bevolm_name']}</b>\n"
                f"Дата: {today.strftime('%d.%m.%Y')}"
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
            resource=SERVICE_POA,
            reason="PDF не доставлен юзеру",
        )
        await session.commit()
        await safe_answer(
            cb,
            refund_message(resource=SERVICE_POA, refunded=refunded),
            show_alert=True,
        )
        await state.clear()
        return

    # ─── 5. Успех: чистим файл, удаляем превью, сбрасываем FSM ───
    logger.info(
        "User {} сгенерировал GLS-Vollmacht: paketnummer={}",
        db_user.id, data["paketnummer"],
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

@router.callback_query(F.data == "poa:gls:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Создание доверенности отменено.")
    await safe_answer(cb)


@router.message(Command("cancel"), StateFilter(PoaGlsVollmachtStates))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Создание доверенности отменено.")


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _is_valid_name(name: str) -> bool:
    """
    Валидация имени: минимум 2 слова, латиница + умляуты + кириллица.
    Регистр любой. 3–64 символа.
    """
    if len(name) < 3 or len(name) > 64:
        return False
    if len(name.split()) < 2:
        return False
    return bool(re.fullmatch(r"[A-Za-zÄÖÜäöüßÀ-ÿА-Яа-яЁёІіЇїЄє.\-' ]+", name))


def _is_valid_zip_city(raw: str) -> bool:
    """
    Проверяет формат 'PLZ, Wohnort'.
    Пример: '99510, Apolda'
    """
    parts = raw.split(",", 1)
    if len(parts) != 2:
        return False
    zip_code, city = parts[0].strip(), parts[1].strip()
    if not re.fullmatch(r"\d{4,5}", zip_code):
        return False
    return len(city) >= 2


def _extract_city(zip_city: str) -> str:
    """
    Из '99510, Apolda' вытаскивает 'Apolda'.
    Фолбэк — возвращает всё как есть.
    """
    parts = zip_city.split(",", 1)
    if len(parts) == 2:
        return parts[1].strip()
    return zip_city.strip()