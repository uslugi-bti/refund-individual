"""
Админский роутер для обработки legit-заявок (DE и NL).

Две точки входа:
  1. Раздел «📋 Заявки Legit Полисы» (reply-кнопка в админ-меню) —
     показывает ВСЕ pending-заявки (без введённых номеров).
     Заявки с введённым Legit № исчезают из списка.
  2. Callback «✏️ Ввести Legit №» — прилетает админу в карточке,
     которую отправил germany.py/netherlands.py при создании заявки,
     или в карточке из раздела выше.

Флоу ввода номера:
  • Админ жмёт «✏️ Ввести Legit №» → FSM ждёт номер.
  • Админ вводит номер → рендер PDF → отправка юзеру →
    заявка completed → карточка удаляется у админа.

Фикс бага «юзер заплатил, но PDF не доставлен»:
  • Если доставка PDF юзеру провалилась (delivered=False) —
    возвращаем кредит юзеру через refund_service.
  • Кредит возвращается по цене SERVICE_POLICY (актуальный прайс).
  • Возврат пишется в credit_transactions с kind='refund'.

Роутер защищён IsAdmin (регистрация в main.py).
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    FSInputFile,
)
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import queries as q
from database.models import SERVICE_POLICY
from keyboards.admin_kb import (
    BTN_ADMIN_LEGIT_POLICIES,
    CALLBACK_LEGIT_ENTER_PREFIX,
    CALLBACK_LEGIT_CANCEL,
    legit_request_card_inline,
    legit_number_cancel_inline,
)
from services.refund_service import refund_for_resource
from states.states import AdminStates
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer, safe_delete


router = Router(name="admin_legit_policies")


# ═══════════════════════════════════════════════════════════════
# ПУТИ
# ═══════════════════════════════════════════════════════════════

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "policies"
EXPORT_DIR = Path(settings.EXPORT_DIR) / "policies"


# ═══════════════════════════════════════════════════════════════
# ВХОД: раздел «📋 Заявки Legit Полисы» — список pending
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_LEGIT_POLICIES)
async def open_legit_policies(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Показывает ТОЛЬКО pending-заявки.
    Как только админ введёт Legit № — заявка становится completed,
    и в этом списке больше не появится.
    """
    await state.clear()

    requests = await q.get_pending_legit_policy_requests(session)

    if not requests:
        await message.answer(
            "📋 <b>Заявки Legit Полисы</b>\n\n"
            "<i>Пока активных заявок нет.</i>\n\n"
            "Здесь отображаются заявки, для которых ещё не введён "
            "Legit №.",
            parse_mode="HTML",
        )
        return

    await message.answer(
        "📋 <b>Заявки Legit Полисы</b>\n\n"
        f"Активных заявок: <b>{len(requests)}</b>\n"
        "<i>После ввода Legit № заявка исчезнет из списка.</i>",
        parse_mode="HTML",
    )

    for req in requests:
        await _send_request_card(message, session, req)


async def _send_request_card(
    message: Message,
    session: AsyncSession,
    req,
) -> None:
    """Отправляет карточку одной заявки."""
    try:
        payload = json.loads(req.payload_json)
    except Exception as e:
        logger.error("Не удалось распарсить payload заявки №{}: {}", req.id, e)
        await message.answer(
            f"⚠️ Заявка №<code>{req.id}</code> повреждена.",
            parse_mode="HTML",
        )
        return

    user = await q.get_user(session, req.user_id)
    if user:
        username_part = f" (@{user.username})" if user.username else ""
        user_display = f"{user.full_name or '—'}{username_part}"
    else:
        user_display = "—"

    country = payload.get("country", "germany")
    country_label = "🇩🇪 Германия" if country == "germany" else "🇳🇱 Нидерланды"
    police_addr = (
        f"{payload.get('police_street', '—')}, "
        f"{payload.get('police_zip', '—')}, "
        f"{payload.get('police_city', '—')}"
    )

    text = (
        f"📋 <b>Заявка</b> №<code>{req.id}</code>\n\n"
        f"👤 Юзер: {user_display}\n"
        f"🆔 ID: <code>{req.user_id}</code>\n"
        f"🌍 Страна: {country_label}\n"
        f"🕒 Создана: {_fmt_dt(req.created_at)}\n\n"
        "<b>Потерпевший:</b>\n"
        f"  {payload.get('name', '—')}\n"
        f"  Пол: {payload.get('gender', '—')}\n"
        f"  Д/р: {payload.get('birth_date', '—')}\n"
        f"  Адрес: {payload.get('address', '—')}\n\n"
        "<b>Полиция:</b>\n"
        f"  {police_addr}\n\n"
        "<b>Товар:</b>\n"
        f"  {payload.get('product_name', '—')}\n"
        f"  {payload.get('product_value', 0):.2f} €\n\n"
        "<b>Даты:</b>\n"
        f"  Заказ: {payload.get('order_date', '—')}\n"
        f"  Доставка: {payload.get('delivery_date', '—')}\n"
        f"  Полиция: {payload.get('police_report_date', '—')}\n\n"
        "👇 Введите Legit № для этой заявки:"
    )

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=legit_request_card_inline(req.id),
    )


# ═══════════════════════════════════════════════════════════════
# ШАГ 1: «✏️ Ввести Legit №» → FSM
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith(CALLBACK_LEGIT_ENTER_PREFIX))
async def start_enter_number(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    request_id = int(cb.data[len(CALLBACK_LEGIT_ENTER_PREFIX):])

    req = await q.get_legit_policy_request(session, request_id)
    if req is None:
        await safe_answer(cb, "Заявка не найдена", show_alert=True)
        return
    if req.status != "pending":
        await safe_answer(cb, "Заявка уже обработана", show_alert=True)
        return

    await state.set_state(AdminStates.enter_legit_number)
    await state.update_data(request_id=request_id)

    await safe_edit_text(
        cb.message,
        "✏️ <b>Ввод Legit №</b>\n\n"
        f"Заявка №<code>{request_id}</code>\n\n"
        "Отправьте <b>номер дела</b> одним сообщением.\n\n"
        "Пример DE: <code>#ONL-20260818-063315-905111</code>\n"
        "Пример NL: <code>#7289580</code>",
        reply_markup=legit_number_cancel_inline(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ШАГ 2: ввод номера → рендер PDF → отправка юзеру
# ═══════════════════════════════════════════════════════════════

@router.message(AdminStates.enter_legit_number)
async def apply_legit_number(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    data = await state.get_data()
    request_id = data.get("request_id")

    if not request_id:
        await message.answer("⚠️ Данные потеряны. Начните заново.")
        await state.clear()
        return

    legit_number = (message.text or "").strip()
    if not legit_number or len(legit_number) > 64:
        await message.answer(
            "⚠️ Номер должен быть непустым и до 64 символов.",
        )
        return

    req = await q.get_legit_policy_request(session, request_id)
    if req is None:
        await message.answer("⚠️ Заявка не найдена.")
        await state.clear()
        return
    if req.status != "pending":
        await message.answer("⚠️ Заявка уже обработана.")
        await state.clear()
        return

    admin_id = message.from_user.id

    try:
        payload = json.loads(req.payload_json)
        country = payload.get("country", "germany")

        # ─── Выбираем рендерер по стране ───
        if country == "netherlands":
            from handlers.policies.renderer_netherlands import (
                build_substitutions_nl as build_substitutions,
                filename_from_report_number_nl as filename_from_report_number,
            )
            report_key = "POLITIERAPPORT"
        else:
            from handlers.policies.renderer import (
                build_substitutions,
                filename_from_report_number,
            )
            report_key = "POLIZEIBERICHT"

        substitutions = build_substitutions(payload, legit_number=legit_number)
        filename = filename_from_report_number(substitutions[report_key])
        output_path = EXPORT_DIR / filename

        template_path = ASSETS_DIR / country / "template.html"

        from services.pdf_render import render_receipt_pdf
        await render_receipt_pdf(template_path, substitutions, output_path)

        # ─── Отправляем юзеру ───
        delivered = True
        try:
            await message.bot.send_document(
                chat_id=req.user_id,
                document=FSInputFile(str(output_path), filename=filename),
                caption=(
                    "✅ <b>Ваш полис готов</b>\n\n"
                    f"Заявка №<code>{request_id}</code>\n"
                    f"Номер дела: <code>{legit_number}</code>\n\n"
                    "Спасибо за обращение!"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            delivered = False
            logger.warning(
                "Не удалось доставить PDF юзеру {}: {}", req.user_id, e,
            )

        # ─── Статус заявки + возможный возврат кредита ───
        if delivered:
            await q.complete_legit_policy_request(
                session,
                request_id=request_id,
                legit_number=legit_number,
                processed_by=admin_id,
                pdf_path=str(output_path),
            )
            refunded = 0
        else:
            await q.fail_legit_policy_request(
                session,
                request_id=request_id,
                processed_by=admin_id,
            )
            # ─── Возвращаем кредит юзеру ───
            # (он заплатил за полис, но PDF не доставлен)
            refunded = await refund_for_resource(
                session,
                user_id=req.user_id,
                resource=SERVICE_POLICY,
                reason=f"PDF не доставлен (legit-заявка №{request_id})",
                admin_id=admin_id,
            )
        await session.commit()

        logger.info(
            "Админ {} обработал legit-заявку №{} (country={}, delivered={}, refunded={})",
            admin_id, request_id, country, delivered, refunded,
        )

        # ─── Убираем карточку у админа ───
        try:
            await safe_delete(message)
        except Exception:
            pass

        # ─── Сообщаем админу результат ───
        if delivered:
            await message.answer(
                f"✅ <b>Заявка №{request_id} обработана</b>\n\n"
                f"Legit №: <code>{legit_number}</code>\n"
                f"Документ отправлен юзеру <code>{req.user_id}</code>.\n\n"
                "Заявка удалена из списка активных.",
                parse_mode="HTML",
            )
        else:
            refund_line = (
                f"\n💰 Возвращено юзеру: <b>{refunded} кр.</b>"
                if refunded > 0
                else ""
            )
            await message.answer(
                f"⚠️ <b>Заявка №{request_id}</b>\n\n"
                f"Legit №: <code>{legit_number}</code>\n"
                f"Не удалось доставить PDF юзеру <code>{req.user_id}</code>. "
                f"Заявка помечена как <b>failed</b>."
                f"{refund_line}",
                parse_mode="HTML",
            )

        try:
            output_path.unlink(missing_ok=True)
        except Exception as e:
            logger.warning("Не удалось удалить {}: {}", output_path, e)

    except Exception as e:
        await session.rollback()
        logger.exception("Ошибка обработки legit-заявки №{}: {}", request_id, e)
        await message.answer(
            "❌ Ошибка при генерации документа. Попробуйте ещё раз.",
        )

    await state.clear()


# ═══════════════════════════════════════════════════════════════
# ОТМЕНА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_LEGIT_CANCEL)
async def cancel_enter(
    cb: CallbackQuery,
    state: FSMContext,
):
    await state.clear()
    await safe_edit_text(cb.message, "❌ Ввод Legit № отменён.")
    await safe_answer(cb)


@router.message(Command("cancel"))
async def cancel_cmd_fallback(
    message: Message,
    state: FSMContext,
):
    current = await state.get_state()
    if current == AdminStates.enter_legit_number.state:
        await state.clear()
        await message.answer("❌ Ввод Legit № отменён.")


# ═══════════════════════════════════════════════════════════════
# УТИЛИТЫ
# ═══════════════════════════════════════════════════════════════

def _fmt_dt(dt) -> str:
    """Формат даты-времени: 15.03.2026 14:30."""
    if dt is None:
        return "—"
    return dt.strftime("%d.%m.%Y %H:%M")