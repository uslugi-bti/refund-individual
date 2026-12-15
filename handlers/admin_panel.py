"""
Главное меню админ-панели + статистика.
Роутер защищён фильтром IsAdmin (регистрируется в main.py).

Админ всегда видит админ-меню. Выхода из админки нет.
Команда /start для админа обрабатывается здесь же.

Разделы:
  • 💰 Кредиты       — курс, прайс, заявки на пополнение.
  • 👥 Пользователи  — список, бан, начисление/списание кредитов.
  • 🏦 Реквизиты     — редактирование.
  • 📚 Контент       — инструкции/правила/политика.
  • 📢 Рассылка      — массовая рассылка.
  • 📋 Заявки Legit  — обработка.
  • 🤖 ИИ-генерации  — история генераций.
  • 📊 Статистика    — сводка.
  • 📤 Экспорт       — CSV.
"""

from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from keyboards.admin_kb import (
    admin_main_menu,
    BTN_ADMIN_CREDITS,
    BTN_ADMIN_USERS,
    BTN_ADMIN_REQUISITES,
    BTN_ADMIN_CONTENT,
    BTN_ADMIN_EXPORT,
    BTN_ADMIN_STATS,
    BTN_ADMIN_BROADCAST,
    BTN_ADMIN_LEGIT_POLICIES,
    BTN_ADMIN_AI,
    BTN_ADMIN_EXAMPLES,
)
from utils.logger import logger
from utils.telegram_helpers import safe_answer, safe_delete


router = Router(name="admin_panel")


# ═══════════════════════════════════════════════════════════════
# ВХОД В АДМИНКУ
# ═══════════════════════════════════════════════════════════════

@router.message(CommandStart())
async def admin_start(message: Message, state: FSMContext):
    """
    Админский /start. Перехватывает только админа — благодаря IsAdmin.
    """
    await state.clear()
    await message.answer(
        "👋 <b>Добро пожаловать, администратор!</b>\n\n"
        "Вы вошли в админ-панель. Выберите раздел:",
        parse_mode="HTML",
        reply_markup=admin_main_menu(),
    )
    logger.info("Админ {} открыл админ-панель через /start", message.from_user.id)


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🛠 <b>Админ-панель</b>\n\nВыберите раздел:",
        parse_mode="HTML",
        reply_markup=admin_main_menu(),
    )


# ═══════════════════════════════════════════════════════════════
# СТАТИСТИКА
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_STATS)
async def show_stats(message: Message, session: AsyncSession):
    total = await q.count_users(session)
    all_users = await q.get_all_users(session)

    banned = 0
    with_credits = 0
    total_credits = 0
    for u in all_users:
        if u.is_banned:
            banned += 1
        if u.credits_balance > 0:
            with_credits += 1
            total_credits += u.credits_balance

    pending = await q.get_pending_payments(session)
    broadcasts_count = await q.count_broadcasts(session)

    # ─── Статистика ИИ ───
    ai_gens = await q.get_all_ai_generations(session, limit=1000)
    ai_total = len(ai_gens)
    ai_ok = sum(1 for g in ai_gens if g.status == "ok")
    ai_failed = sum(1 for g in ai_gens if g.status == "failed")

    text = (
        "📊 <b>Статистика</b>\n\n"
        f"👥 Всего пользователей: <b>{total}</b>\n"
        f"🚫 Забанено: <b>{banned}</b>\n\n"
        f"💰 С балансом кредитов: <b>{with_credits}</b>\n"
        f"💎 Всего кредитов на балансах: <b>{total_credits}</b>\n\n"
        f"📥 Заявок на пополнение в ожидании: <b>{len(pending)}</b>\n"
        f"📢 Рассылок отправлено: <b>{broadcasts_count}</b>\n\n"
        f"🤖 ИИ-генераций: <b>{ai_total}</b>\n"
        f"  ✅ Успешных: <b>{ai_ok}</b>\n"
        f"  ❌ Ошибок: <b>{ai_failed}</b>"
    )
    await message.answer(text, parse_mode="HTML")


# ═══════════════════════════════════════════════════════════════
# РОУТИНГ В РАЗДЕЛЫ
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_CREDITS)
async def go_credits(message: Message, state: FSMContext, session: AsyncSession):
    from handlers.admin_credits import send_credits_menu
    await state.clear()
    await send_credits_menu(message, session)


@router.message(F.text == BTN_ADMIN_USERS)
async def go_users(message: Message, state: FSMContext, session: AsyncSession):
    from handlers.admin_users import send_users_list
    await state.clear()
    await send_users_list(message, session, filter_mode="all")


@router.message(F.text == BTN_ADMIN_REQUISITES)
async def go_requisites(message: Message, state: FSMContext, session: AsyncSession):
    from handlers.admin_content import send_content_list
    await state.clear()
    await send_content_list(message, session)


@router.message(F.text == BTN_ADMIN_CONTENT)
async def go_content(message: Message, state: FSMContext, session: AsyncSession):
    from handlers.admin_content import send_content_list
    await state.clear()
    await send_content_list(message, session)


@router.message(F.text == BTN_ADMIN_EXPORT)
async def go_export(message: Message, state: FSMContext, session: AsyncSession):
    from handlers.admin_export import send_export_menu
    await state.clear()
    await send_export_menu(message, session)


@router.message(F.text == BTN_ADMIN_BROADCAST)
async def go_broadcast(message: Message, state: FSMContext, session: AsyncSession):
    from handlers.admin_broadcast import open_broadcast_menu
    await state.clear()
    await open_broadcast_menu(message, state, session)


@router.message(F.text == BTN_ADMIN_AI)
async def go_ai(message: Message, state: FSMContext, session: AsyncSession):
    """Раздел «🤖 ИИ-генерации»."""
    from handlers.admin_ai import open_ai_menu
    await state.clear()
    await open_ai_menu(message, state, session)


# ═══════════════════════════════════════════════════════════════
# «НАЗАД» — возврат в главное админ-меню
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_back")
async def back_to_admin_main(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer(
        "🛠 <b>Админ-панель</b>\n\nВыберите раздел:",
        parse_mode="HTML",
        reply_markup=admin_main_menu(),
    )
    await safe_delete(cb.message)
    await safe_answer(cb)

# ═══════════════════════════════════════════════════════════════
# РОУТИНГ: «📸 ПРИМЕРЫ РАБОТ»
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_ADMIN_EXAMPLES)
async def go_examples(message: Message, state: FSMContext, session: AsyncSession, db_user):
    """Раздел «📸 Примеры работ»."""
    from handlers.admin_examples import open_examples_menu
    await state.clear()
    await open_examples_menu(message, state, session, db_user)