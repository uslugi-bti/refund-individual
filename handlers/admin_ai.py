"""
Админский раздел «🤖 ИИ-генерации».

Функционал:
  • Просмотр истории генераций (всех юзеров).
  • Базовая статистика.
  • (Задел на будущее: фильтры, отмена, ручной запуск).

Роутер защищён IsAdmin (регистрация в main.py).
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import AIGeneration
from keyboards.admin_kb import (
    BTN_ADMIN_AI,
    CALLBACK_AI_ADMIN_HISTORY,
    CALLBACK_AI_ADMIN_BACK,
    ai_admin_menu_inline,
    ai_generation_card_inline,
)
from utils.logger import logger
from utils.formatters import format_datetime, display_name
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="admin_ai")


# ═══════════════════════════════════════════════════════════════
# ВХОД: «🤖 ИИ-генерации»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_AI)
async def open_ai_menu(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Открывает меню раздела ИИ-генераций."""
    await state.clear()

    # ─── Базовая статистика ───
    all_gens = await q.get_all_ai_generations(session, limit=1000)
    total = len(all_gens)
    ok_count = sum(1 for g in all_gens if g.status == "ok")
    failed_count = sum(1 for g in all_gens if g.status == "failed")
    pending_count = sum(1 for g in all_gens if g.status == "pending")

    text = (
        "🤖 <b>ИИ-генерации</b>\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Всего: <b>{total}</b>\n"
        f"• ✅ Успешных: <b>{ok_count}</b>\n"
        f"• ❌ Ошибок: <b>{failed_count}</b>\n"
        f"• ⏳ В процессе: <b>{pending_count}</b>\n\n"
        "Выберите действие:"
    )

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=ai_admin_menu_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ИСТОРИЯ ГЕНЕРАЦИЙ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_AI_ADMIN_HISTORY)
async def show_ai_history(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Показывает последние 30 генераций."""
    await state.clear()

    generations = await q.get_all_ai_generations(session, limit=30)

    if not generations:
        await safe_edit_text(
            cb.message,
            "📜 <b>История ИИ-генераций</b>\n\n"
            "<i>Пока генераций не было.</i>",
            reply_markup=ai_admin_menu_inline(),
        )
        await safe_answer(cb)
        return

    lines = [f"📜 <b>История ИИ-генераций</b> (последние {len(generations)})", ""]

    for gen in generations:
        icon = {"ok": "✅", "failed": "❌", "pending": "⏳"}.get(gen.status, "❓")
        kind_icon = "📷" if gen.kind == "photo" else "🎬"
        user = await q.get_user(session, gen.user_id)
        user_name = display_name(user) if user else f"ID {gen.user_id}"

        damage_line = ""
        if gen.damage_type:
            damage_line = f" | дефект: {gen.damage_type}"

        lines.append(
            f"{icon} {kind_icon} <b>#{gen.id}</b> — {user_name}{damage_line}\n"
            f"  💰 {gen.credits_spent} кр. | {format_datetime(gen.created_at)}"
        )

        if gen.error_message:
            error_preview = gen.error_message[:80].replace("\n", " ")
            lines.append(f"  <i>⚠️ {error_preview}…</i>")

        lines.append("")

    lines.append("━━━━━━━━━━━━━━━")

    # Telegram ограничивает длину сообщения — режем при необходимости
    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3900] + "\n\n<i>…список обрезан</i>"

    await safe_edit_text(cb.message, text, reply_markup=ai_admin_menu_inline())
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ВОЗВРАТ В АДМИНКУ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_AI_ADMIN_BACK)
async def back_to_admin(
    cb: CallbackQuery,
    state: FSMContext,
):
    """Возврат в главное админ-меню."""
    from keyboards.admin_kb import admin_main_menu
    await state.clear()
    await safe_edit_text(cb.message, "🛠 <b>Админ-панель</b>", parse_mode="HTML")
    await cb.message.answer(
        "Выберите раздел:",
        reply_markup=admin_main_menu(),
    )
    await safe_answer(cb)