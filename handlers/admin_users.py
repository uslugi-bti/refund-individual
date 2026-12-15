"""
Управление пользователями.

Функционал:
  • Список юзеров с фильтром (все / забаненные) и поиском.
  • Карточка юзера: бан, разбан, начисление/списание кредитов,
    история заявок на пополнение.
  • Бан: длительность + причина.
  • Кредиты: начисление и списание через credits_service.
  • Бесплатный доступ (включая фото и видео).

Роутер защищён IsAdmin.
Обработка заявок (approve/reject) живёт в admin_credits.py.
"""

from datetime import datetime, timedelta

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import User
from keyboards.admin_kb import (
    users_filter_inline,
    user_card_inline,
    user_search_inline,
    ban_duration_inline,
    credits_grant_inline,
    credits_grant_cancel_inline,
    credits_revoke_inline,
    credits_revoke_cancel_inline,
    free_access_menu_inline,
    CALLBACK_FREE_ACCESS_PREFIX,
    CALLBACK_FREE_TOGGLE_PREFIX,
    CALLBACK_FREE_BACK_PREFIX,
)
from services import credits_service
from states.states import AdminStates, BAN_DURATIONS, BAN_DURATION_DAYS
from utils.logger import logger
from utils.formatters import (
    display_name,
    format_datetime,
    format_ban_status,
    payment_status_label,
)
from utils.datetime_utils import utc_now
from utils.telegram_helpers import safe_answer


router = Router(name="admin_users")


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _plural_credits(n: int) -> str:
    """1 кредит / 2 кредита / 5 кредитов."""
    n = abs(int(n))
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        return "кредит"
    if mod10 in (2, 3, 4) and mod100 not in (12, 13, 14):
        return "кредита"
    return "кредитов"


# ═══════════════════════════════════════════════════════════════
# СПИСОК ПОЛЬЗОВАТЕЛЕЙ
# ═══════════════════════════════════════════════════════════════

async def send_users_list(
    message: Message,
    session: AsyncSession,
    filter_mode: str = "all",
) -> None:
    """Публичная функция — вызывается из admin_panel."""
    text, kb = await _build_users_list(session, filter_mode)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("adm_users:"))
async def users_list_cb(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    await state.clear()
    mode = cb.data.split(":", 1)[1]

    if mode == "find":
        await state.set_state(AdminStates.find_user)
        await cb.message.edit_text(
            "🔍 <b>Поиск пользователя</b>\n\n"
            "Отправьте <b>ID</b> (число) или <b>@username</b>.",
            parse_mode="HTML",
            reply_markup=user_search_inline(),
        )
        await safe_answer(cb)
        return

    text, kb = await _build_users_list(session, mode)
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=kb)
    await safe_answer(cb)


async def _build_users_list(
    session: AsyncSession,
    mode: str,
) -> tuple[str, InlineKeyboardMarkup]:
    if mode == "banned":
        users = await q.get_all_users(session, only_banned=True)
        header = "🚫 <b>Забаненные</b>"
    else:
        users = await q.get_all_users(session)
        header = "👥 <b>Все пользователи</b>"

    lines = [header, ""]
    if not users:
        lines.append("<i>Список пуст.</i>")
    else:
        for u in users[:30]:
            name = display_name(u)
            marker = " 🚫" if u.is_banned else ""
            credits_str = (
                f"{u.credits_balance} кр."
                if u.credits_balance > 0
                else "0 кр."
            )
            lines.append(f"• <code>{u.id}</code> — {name} — {credits_str}{marker}")

        if len(users) > 30:
            lines.append("")
            lines.append(f"<i>…и ещё {len(users) - 30}. Используйте поиск по ID.</i>")

    lines.append("")
    lines.append("Нажмите на фильтр ниже или введите ID через поиск.")

    rows = []
    for u in users[:10]:
        rows.append([
            InlineKeyboardButton(
                text=f"👤 {display_name(u)}",
                callback_data=f"adm_user_open:{u.id}",
            )
        ])
    rows.append([
        InlineKeyboardButton(text="Все", callback_data="adm_users:all"),
        InlineKeyboardButton(text="Забаненные", callback_data="adm_users:banned"),
    ])
    rows.append([
        InlineKeyboardButton(text="🔍 Поиск по ID", callback_data="adm_users:find"),
    ])
    rows.append([
        InlineKeyboardButton(text="⬅️ В админку", callback_data="adm_back"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


# ═══════════════════════════════════════════════════════════════
# ПОИСК
# ═══════════════════════════════════════════════════════════════

@router.message(AdminStates.find_user)
async def search_user(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    raw = (message.text or "").strip()
    user: User | None = None

    if raw.lstrip("@").isdigit():
        user = await q.get_user(session, int(raw.lstrip("@")))
    elif raw.startswith("@"):
        all_users = await q.get_all_users(session)
        uname = raw[1:].lower()
        for u in all_users:
            if (u.username or "").lower() == uname:
                user = u
                break

    if user is None:
        await message.answer(
            "❌ Пользователь не найден. Попробуйте ещё раз или отправьте /admin.",
        )
        return

    await state.clear()
    await _send_user_card(message, session, user.id, edit=False)


# ═══════════════════════════════════════════════════════════════
# КАРТОЧКА ПОЛЬЗОВАТЕЛЯ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_user_open:"))
async def open_user_card(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    await state.clear()
    user_id = int(cb.data.split(":", 1)[1])
    await _send_user_card(cb, session, user_id, edit=True)
    await safe_answer(cb)


async def _send_user_card(
    event: Message | CallbackQuery,
    session: AsyncSession,
    user_id: int,
    edit: bool,
) -> None:
    user = await q.get_user(session, user_id)
    if user is None:
        text = "❌ Пользователь не найден."
        if isinstance(event, Message):
            await event.answer(text)
        else:
            await event.message.answer(text)
        return

    text = _user_card_text(user)
    kb = user_card_inline(user)

    if isinstance(event, Message):
        await event.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        try:
            if edit:
                await event.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
            else:
                await event.message.answer(text, parse_mode="HTML", reply_markup=kb)
        except Exception:
            await event.message.answer(text, parse_mode="HTML", reply_markup=kb)


def _user_card_text(user: User) -> str:
    demo_block = ""
    if user.has_demo_available:
        demo_lines = ["\n🎁 <b>Демо-доступ:</b>"]
        if user.demo_checks_remaining > 0:
            demo_lines.append(
                f"• 🧾 Чек: <b>{user.demo_checks_remaining} "
                f"из {user.demo_checks_limit}</b>"
            )
        if user.demo_poa_remaining > 0:
            demo_lines.append(
                f"• 📝 Доверенность: <b>{user.demo_poa_remaining} "
                f"из {user.demo_poa_limit}</b>"
            )
        demo_block = "\n".join(demo_lines) + "\n"

    # ─── Бесплатный доступ (включая photo/video) ───
    free_block = ""
    free_resources = user.get_free_resources()
    if free_resources:
        labels = {
            "checks": "🧾 Чеки",
            "poa": "📝 Доверенности",
            "policy": "📄 Полисы",
            "photo": "📷 Фото (ИИ)",
            "video": "🎬 Видео (ИИ)",
        }
        free_lines = ["\n🎁 <b>Бесплатный доступ:</b>"]
        for r in free_resources:
            free_lines.append(f"• {labels.get(r, r)}")
        free_block = "\n".join(free_lines) + "\n"

    return (
        f"👤 <b>Карточка пользователя</b>\n\n"
        f"Имя: {user.full_name or '—'}\n"
        f"Username: @{user.username or '—'}\n"
        f"ID: <code>{user.id}</code>\n"
        f"Регистрация: {format_datetime(user.registered_at)}\n\n"
        f"💰 <b>Баланс:</b> <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>\n"
        f"{demo_block}"
        f"{free_block}"
        f"\n🚫 <b>Бан:</b>\n{format_ban_status(user)}"
    )


# ═══════════════════════════════════════════════════════════════
# ИСТОРИЯ ЗАЯВОК ЮЗЕРА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_user_payments:"))
async def user_payments_history(cb: CallbackQuery, session: AsyncSession):
    user_id = int(cb.data.split(":", 1)[1])
    payments = await q.get_user_payments(session, user_id, limit=15)

    lines = [
        f"📥 <b>Заявки пользователя</b> <code>{user_id}</code>",
        "",
        "<i>⚡️ — Crypto Pay (авто), 💳 — ручная (обработал админ)</i>",
        "",
    ]
    if not payments:
        lines.append("<i>Заявок нет.</i>")
    else:
        for p in payments:
            lines.append(_format_payment_line(p))
    await cb.message.answer("\n".join(lines), parse_mode="HTML")
    await safe_answer(cb)


def _format_payment_line(p) -> str:
    """
    Строка заявки для истории юзера.
    """
    status = payment_status_label(p.status)
    date_str = format_datetime(p.created_at, with_time=False)

    if p.provider == "cryptopay":
        provider_mark = "⚡️"
    else:
        provider_mark = "💳"

    return (
        f"#{p.id} {provider_mark} — 🧮 {p.credits_amount} кр. — "
        f"💰 {p.amount} USDT — {status} — {date_str}"
    )


# ═══════════════════════════════════════════════════════════════
# БАН
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_user_ban:"))
async def ban_start(cb: CallbackQuery, state: FSMContext):
    user_id = int(cb.data.split(":", 1)[1])
    await state.set_state(AdminStates.ban_user_duration)
    await state.update_data(target_user=user_id)
    await cb.message.edit_text(
        f"🚫 <b>Бан пользователя</b> <code>{user_id}</code>\n\n"
        "Выберите срок:",
        parse_mode="HTML",
        reply_markup=ban_duration_inline(user_id),
    )
    await safe_answer(cb)


@router.callback_query(F.data.startswith("adm_user_ban_dur:"))
async def ban_choose_duration(cb: CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    user_id = int(parts[1])
    code = parts[2]

    if code not in BAN_DURATIONS:
        await safe_answer(cb, "Неизвестный срок", show_alert=True)
        return

    await state.set_state(AdminStates.ban_user_reason)
    await state.update_data(target_user=user_id, ban_code=code)

    duration_label = BAN_DURATIONS[code]
    await cb.message.edit_text(
        f"🚫 <b>Бан на срок: {duration_label}</b>\n\n"
        f"Пользователь: <code>{user_id}</code>\n\n"
        "Отправьте <b>причину бана</b> текстом.\n"
        "Отмена — /admin.",
        parse_mode="HTML",
    )
    await safe_answer(cb)


@router.message(AdminStates.ban_user_reason)
async def ban_apply(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    data = await state.get_data()
    user_id = data.get("target_user")
    code = data.get("ban_code")
    reason = (message.text or "").strip()

    if not user_id or not code or not reason:
        await message.answer("⚠️ Данные потеряны. Начните заново через /admin.")
        await state.clear()
        return

    until: datetime | None = None
    if code != "forever":
        days = BAN_DURATION_DAYS.get(code, 0)
        if days > 0:
            until = utc_now() + timedelta(days=days)

    user = await q.ban_user(session, user_id, reason=reason, until=until)
    await session.commit()
    await state.clear()

    if user is None:
        await message.answer("❌ Пользователь не найден.")
        return

    logger.info(
        "Админ {} забанил user_id={} до={} причина={!r}",
        message.from_user.id, user_id, until, reason,
    )

    await message.answer(
        f"✅ Пользователь <code>{user_id}</code> забанен.\n"
        f"Срок: {BAN_DURATIONS[code]}\n"
        f"Причина: {reason}",
        parse_mode="HTML",
    )

    try:
        await message.bot.send_message(
            chat_id=user_id,
            text=(
                "🚫 <b>Вы забанены</b>\n\n"
                f"{format_ban_status(user)}\n\n"
                "Если считаете это ошибкой — свяжитесь с администратором."
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить забаненного {}: {}", user_id, e)

    await _send_user_card(message, session, user_id, edit=False)


@router.callback_query(F.data.startswith("adm_user_unban:"))
async def unban(cb: CallbackQuery, session: AsyncSession):
    user_id = int(cb.data.split(":", 1)[1])
    user = await q.unban_user(session, user_id)
    await session.commit()

    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    logger.info("Админ {} разбанил user_id={}", cb.from_user.id, user_id)
    await safe_answer(cb, "✅ Разбанен")

    try:
        await cb.bot.send_message(
            chat_id=user_id,
            text="✅ <b>Бан снят.</b> Добро пожаловать обратно!",
            parse_mode="HTML",
        )
    except Exception:
        pass

    await _send_user_card(cb, session, user_id, edit=True)


# ═══════════════════════════════════════════════════════════════
# НАЧИСЛЕНИЕ КРЕДИТОВ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_user_grant_credits:"))
async def grant_credits_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Экран выбора суммы начисления."""
    user_id = int(cb.data.split(":", 1)[1])
    await state.clear()

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await cb.message.edit_text(
        f"💰 <b>Начисление кредитов</b>\n\n"
        f"Пользователь: <code>{user_id}</code>\n"
        f"Текущий баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>\n\n"
        f"Выберите сумму или введите своё число:",
        parse_mode="HTML",
        reply_markup=credits_grant_inline(user_id),
    )
    await safe_answer(cb)


@router.callback_query(F.data.startswith("adm_cr_grant:"))
async def grant_credits_preset(
    cb: CallbackQuery,
    session: AsyncSession,
):
    """Начисляет кредиты по пресету (например, +50)."""
    parts = cb.data.split(":")
    try:
        user_id = int(parts[1])
        amount = int(parts[2])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    if amount <= 0:
        await safe_answer(cb, "Сумма должна быть > 0", show_alert=True)
        return

    admin_id = cb.from_user.id

    try:
        user = await credits_service.grant_credits(
            session,
            user_id=user_id,
            amount=amount,
            kind="grant",
            comment=f"Начислено админом",
            admin_id=admin_id,
        )
    except ValueError as e:
        await safe_answer(cb, f"Ошибка: {e}", show_alert=True)
        return

    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await session.commit()

    logger.info(
        "Админ {} начислил {} кредитов user_id={}, новый баланс={}",
        admin_id, amount, user_id, user.credits_balance,
    )

    await safe_answer(
        cb,
        f"✅ Начислено +{amount} {_plural_credits(amount)}",
    )

    await _send_user_card(cb, session, user_id, edit=True)

    try:
        await cb.bot.send_message(
            chat_id=user_id,
            text=(
                "🎁 <b>Вам начислены кредиты!</b>\n\n"
                f"🧮 Зачислено: <b>+{amount} {_plural_credits(amount)}</b>\n"
                f"💰 Текущий баланс: <b>{user.credits_balance} "
                f"{_plural_credits(user.credits_balance)}</b>"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить {}: {}", user_id, e)


@router.callback_query(F.data.startswith("adm_cr_grant_custom:"))
async def grant_credits_custom(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Открывает FSM для ввода своего числа (начисление)."""
    user_id = int(cb.data.split(":", 1)[1])

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await state.set_state(AdminStates.grant_credits_custom)
    await state.update_data(target_user=user_id)

    await cb.message.edit_text(
        f"✏️ <b>Своё число кредитов</b>\n\n"
        f"Пользователь: <code>{user_id}</code>\n\n"
        f"Введите целое число > 0.",
        parse_mode="HTML",
        reply_markup=credits_grant_cancel_inline(user_id),
    )
    await safe_answer(cb)


@router.message(AdminStates.grant_credits_custom)
async def apply_grant_credits_custom(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Применяет ввод своего числа (начисление)."""
    data = await state.get_data()
    user_id = data.get("target_user")

    if not user_id:
        await state.clear()
        await message.answer("⚠️ Данные потеряны. Начните заново через /admin.")
        return

    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "⚠️ Введите целое число > 0.\n"
            "Например: <code>25</code>",
            parse_mode="HTML",
            reply_markup=credits_grant_cancel_inline(user_id),
        )
        return

    amount = int(raw)
    if amount <= 0:
        await message.answer("⚠️ Число должно быть > 0.")
        return
    if amount > 100_000:
        await message.answer("⚠️ Слишком большое. Максимум 100 000.")
        return

    admin_id = message.from_user.id

    try:
        user = await credits_service.grant_credits(
            session,
            user_id=user_id,
            amount=amount,
            kind="grant",
            comment="Начислено админом (ручной ввод)",
            admin_id=admin_id,
        )
    except ValueError as e:
        await message.answer(f"⚠️ Ошибка: {e}")
        await state.clear()
        return

    if user is None:
        await message.answer("❌ Пользователь не найден.")
        await state.clear()
        return

    await session.commit()
    await state.clear()

    logger.info(
        "Админ {} начислил {} кредитов user_id={}, новый баланс={}",
        admin_id, amount, user_id, user.credits_balance,
    )

    await message.answer(
        f"✅ Начислено: <b>+{amount} {_plural_credits(amount)}</b>",
        parse_mode="HTML",
    )

    await _send_user_card(message, session, user_id, edit=False)

    try:
        await message.bot.send_message(
            chat_id=user_id,
            text=(
                "🎁 <b>Вам начислены кредиты!</b>\n\n"
                f"🧮 Зачислено: <b>+{amount} {_plural_credits(amount)}</b>\n"
                f"💰 Текущий баланс: <b>{user.credits_balance} "
                f"{_plural_credits(user.credits_balance)}</b>"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить {}: {}", user_id, e)


# ═══════════════════════════════════════════════════════════════
# СПИСАНИЕ КРЕДИТОВ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_user_revoke_credits:"))
async def revoke_credits_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Экран выбора суммы списания."""
    user_id = int(cb.data.split(":", 1)[1])
    await state.clear()

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await cb.message.edit_text(
        f"💸 <b>Списание кредитов</b>\n\n"
        f"Пользователь: <code>{user_id}</code>\n"
        f"Текущий баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>\n\n"
        f"Выберите сумму или введите своё число:",
        parse_mode="HTML",
        reply_markup=credits_revoke_inline(user_id),
    )
    await safe_answer(cb)


@router.callback_query(F.data.startswith("adm_cr_revoke:"))
async def revoke_credits_preset(
    cb: CallbackQuery,
    session: AsyncSession,
):
    """Списывает кредиты по пресету."""
    parts = cb.data.split(":")
    try:
        user_id = int(parts[1])
        amount = int(parts[2])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    admin_id = cb.from_user.id

    try:
        user = await credits_service.revoke_credits(
            session,
            user_id=user_id,
            amount=amount,
            admin_id=admin_id,
            comment="Списано админом (пресет)",
        )
    except ValueError as e:
        await safe_answer(cb, f"Ошибка: {e}", show_alert=True)
        return

    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await session.commit()

    logger.info(
        "Админ {} списал {} кредитов (запрошено) user_id={}, новый баланс={}",
        admin_id, amount, user_id, user.credits_balance,
    )

    await safe_answer(
        cb,
        f"✅ Списано: {amount} {_plural_credits(amount)}",
    )

    await _send_user_card(cb, session, user_id, edit=True)

    try:
        await cb.bot.send_message(
            chat_id=user_id,
            text=(
                "💸 <b>Списаны кредиты</b>\n\n"
                f"🧮 Списано: <b>-{amount} {_plural_credits(amount)}</b>\n"
                f"💰 Текущий баланс: <b>{user.credits_balance} "
                f"{_plural_credits(user.credits_balance)}</b>"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить {}: {}", user_id, e)


@router.callback_query(F.data.startswith("adm_cr_revoke_all:"))
async def revoke_credits_all(
    cb: CallbackQuery,
    session: AsyncSession,
):
    """Списывает все кредиты у юзера."""
    user_id = int(cb.data.split(":", 1)[1])
    admin_id = cb.from_user.id

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    balance = user.credits_balance
    if balance <= 0:
        await safe_answer(cb, "Баланс уже 0", show_alert=True)
        return

    try:
        user = await credits_service.revoke_credits(
            session,
            user_id=user_id,
            amount=balance,
            admin_id=admin_id,
            comment="Списано админом (всё)",
        )
    except ValueError as e:
        await safe_answer(cb, f"Ошибка: {e}", show_alert=True)
        return

    await session.commit()

    logger.info(
        "Админ {} списал ВСЁ ({} кр.) user_id={}",
        admin_id, balance, user_id,
    )

    await safe_answer(cb, f"✅ Списано: {balance} кр.")
    await _send_user_card(cb, session, user_id, edit=True)

    try:
        await cb.bot.send_message(
            chat_id=user_id,
            text=(
                "💸 <b>Списаны кредиты</b>\n\n"
                f"🧮 Списано: <b>-{balance} {_plural_credits(balance)}</b>\n"
                f"💰 Текущий баланс: <b>0 кредитов</b>"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить {}: {}", user_id, e)


@router.callback_query(F.data.startswith("adm_cr_revoke_custom:"))
async def revoke_credits_custom(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Открывает FSM для ввода своего числа (списание)."""
    user_id = int(cb.data.split(":", 1)[1])

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await state.set_state(AdminStates.revoke_credits_custom)
    await state.update_data(target_user=user_id)

    await cb.message.edit_text(
        f"✏️ <b>Своё число кредитов для списания</b>\n\n"
        f"Пользователь: <code>{user_id}</code>\n"
        f"Текущий баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>\n\n"
        f"Введите целое число > 0.\n"
        f"<i>Если введёте больше, чем есть — спишется всё.</i>",
        parse_mode="HTML",
        reply_markup=credits_revoke_cancel_inline(user_id),
    )
    await safe_answer(cb)


@router.message(AdminStates.revoke_credits_custom)
async def apply_revoke_credits_custom(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    """Применяет ввод своего числа (списание)."""
    data = await state.get_data()
    user_id = data.get("target_user")

    if not user_id:
        await state.clear()
        await message.answer("⚠️ Данные потеряны. Начните заново через /admin.")
        return

    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "⚠️ Введите целое число > 0.\n"
            "Например: <code>25</code>",
            parse_mode="HTML",
            reply_markup=credits_revoke_cancel_inline(user_id),
        )
        return

    amount = int(raw)
    if amount <= 0:
        await message.answer("⚠️ Число должно быть > 0.")
        return

    admin_id = message.from_user.id

    try:
        user = await credits_service.revoke_credits(
            session,
            user_id=user_id,
            amount=amount,
            admin_id=admin_id,
            comment="Списано админом (ручной ввод)",
        )
    except ValueError as e:
        await message.answer(f"⚠️ Ошибка: {e}")
        await state.clear()
        return

    if user is None:
        await message.answer("❌ Пользователь не найден.")
        await state.clear()
        return

    await session.commit()
    await state.clear()

    logger.info(
        "Админ {} списал {} кредитов (запрошено) user_id={}, новый баланс={}",
        admin_id, amount, user_id, user.credits_balance,
    )

    await message.answer(
        f"✅ Списано: <b>-{amount} {_plural_credits(amount)}</b>\n"
        f"Текущий баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>",
        parse_mode="HTML",
    )

    await _send_user_card(message, session, user_id, edit=False)

    try:
        await message.bot.send_message(
            chat_id=user_id,
            text=(
                "💸 <b>Списаны кредиты</b>\n\n"
                f"🧮 Списано: <b>-{amount} {_plural_credits(amount)}</b>\n"
                f"💰 Текущий баланс: <b>{user.credits_balance} "
                f"{_plural_credits(user.credits_balance)}</b>"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Не удалось уведомить {}: {}", user_id, e)


# ═══════════════════════════════════════════════════════════════
# БЕСПЛАТНЫЙ ДОСТУП
# ═══════════════════════════════════════════════════════════════

# Отображение ресурсов (для уведомления)
_FREE_RESOURCE_NAMES: dict[str, str] = {
    "checks": "чекам",
    "poa": "доверенностям",
    "policy": "полисам",
    "photo": "фото (ИИ)",
    "video": "видео (ИИ)",
}


def _free_access_text(user: User) -> str:
    """Текст экрана «🎁 Бесплатный доступ»."""
    active = user.get_free_resources()

    if active:
        active_labels = {
            "checks": "🧾 Чеки",
            "poa": "📝 Доверенности",
            "policy": "📄 Полисы",
            "photo": "📷 Фото (ИИ)",
            "video": "🎬 Видео (ИИ)",
        }
        active_str = "\n".join(
            f"  ✅ {active_labels.get(r, r)}" for r in active
        )
        status_block = (
            f"\n<b>Активные доступы:</b>\n{active_str}\n"
        )
    else:
        status_block = "\n<i>Активных доступов нет.</i>\n"

    return (
        f"🎁 <b>Бесплатный доступ</b>\n\n"
        f"👤 {display_name(user)}\n"
        f"🆔 <code>{user.id}</code>\n"
        f"💰 Баланс: <b>{user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}</b>\n"
        f"{status_block}\n"
        "Нажмите на ресурс, чтобы включить / выключить.\n\n"
        "<i>Бесплатный доступ работает как fallback: если у юзера "
        "хватает кредитов, они списываются. Если нет — услуга "
        "создаётся бесплатно.</i>"
    )


@router.callback_query(F.data.startswith(CALLBACK_FREE_ACCESS_PREFIX))
async def free_access_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Открывает экран «🎁 Бесплатный доступ» для юзера."""
    await state.clear()

    try:
        user_id = int(cb.data[len(CALLBACK_FREE_ACCESS_PREFIX):])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await cb.message.edit_text(
        _free_access_text(user),
        parse_mode="HTML",
        reply_markup=free_access_menu_inline(user),
    )
    await safe_answer(cb)


@router.callback_query(F.data.startswith(CALLBACK_FREE_TOGGLE_PREFIX))
async def free_access_toggle(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """
    Переключает флаг free_<resource> у юзера.
    При включении — уведомляет юзера.
    При выключении — без уведомления.
    """
    payload = cb.data[len(CALLBACK_FREE_TOGGLE_PREFIX):]
    parts = payload.split(":", 1)
    if len(parts) != 2:
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    try:
        user_id = int(parts[0])
    except ValueError:
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    resource = parts[1]

    user = await q.get_user(session, user_id)
    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    current = user.has_free(resource)

    try:
        if current:
            changed, user = await q.revoke_free_access(session, user_id, resource)
        else:
            changed, user = await q.grant_free_access(session, user_id, resource)
    except ValueError as e:
        await safe_answer(cb, f"Ошибка: {e}", show_alert=True)
        return

    if user is None:
        await safe_answer(cb, "Пользователь не найден", show_alert=True)
        return

    await session.commit()

    logger.info(
        "Админ {} {} бесплатный доступ к '{}' для user_id={}",
        cb.from_user.id,
        "ВКЛЮЧИЛ" if not current else "ВЫКЛЮЧИЛ",
        resource, user_id,
    )

    await safe_answer(
        cb,
        f"{'✅ Включено' if not current else '❌ Выключено'}",
    )

    # ─── Обновляем экран ───
    try:
        await cb.message.edit_text(
            _free_access_text(user),
            parse_mode="HTML",
            reply_markup=free_access_menu_inline(user),
        )
    except Exception:
        pass

    # ─── Уведомляем юзера только при включении ───
    if not current and changed:
        resource_name = _FREE_RESOURCE_NAMES.get(resource, resource)
        try:
            await cb.bot.send_message(
                chat_id=user_id,
                text=(
                    "🎁 <b>Вам открыт бесплатный доступ</b>\n\n"
                    f"Теперь вы можете бесплатно создавать: "
                    f"<b>{resource_name}</b>.\n\n"
                    "Когда кредитов не хватает — услуга создаётся "
                    "бесплатно по этому доступу."
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(
                "Не удалось уведомить {} о free access: {}", user_id, e,
            )


@router.callback_query(F.data.startswith(CALLBACK_FREE_BACK_PREFIX))
async def free_access_back(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    """Возвращает в карточку юзера."""
    await state.clear()

    try:
        user_id = int(cb.data[len(CALLBACK_FREE_BACK_PREFIX):])
    except (ValueError, IndexError):
        await safe_answer(cb, "Неверные данные", show_alert=True)
        return

    await _send_user_card(cb, session, user_id, edit=True)
    await safe_answer(cb)