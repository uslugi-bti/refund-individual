"""
Команда /start + публичные разделы (инструкции, правила, политика, помощь).

При первом /start юзеру выдаются демо-лимиты:
  • 2 чека
  • 1 доверенность

Карточка /start — единая для всех:
  • приветствие,
  • баланс кредитов,
  • блок демо (если есть остаток),
  • прайс на услуги (виден всегда),
  • reply-меню main_menu().

Демо-кнопки — inline, показываются отдельным сообщением, пока
демо не исчерпано.

Хэндлеры здесь — read-only, кроме выдачи демо (там явный commit).
"""

from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import (
    User,
    SERVICE_CHECKS,
    SERVICE_POA,
    SERVICE_POLICY,
    SERVICE_PHOTO,
    SERVICE_VIDEO,
)
from keyboards.user_kb import (
    main_menu,
    demo_menu_inline,
    BTN_INSTRUCTIONS,
    BTN_RULES,
    BTN_POLICY,
    BTN_HELP,
)
from utils.logger import logger
from utils.formatters import format_ban_status, display_name


router = Router(name="start")


# ═══════════════════════════════════════════════════════════════
# /start
# ═══════════════════════════════════════════════════════════════

@router.message(CommandStart())
async def cmd_start(message: Message, db_user: User, session: AsyncSession):
    """
    Точка входа для юзера.
    Админский /start перехватывается раньше в admin_panel.router (IsAdmin).
    """
    # ─── Забаненный ───
    if db_user.is_banned:
        await message.answer(
            "🚫 <b>Вы забанены</b>\n\n"
            f"{format_ban_status(db_user)}\n\n"
            "Если считаете это ошибкой — свяжитесь с администратором.",
            parse_mode="HTML",
        )
        return

    # ─── Выдача демо-лимитов (идемпотентно) ───
    granted = await q.grant_demo_limits(session, db_user.id)
    if granted:
        await session.commit()
        # Перечитываем из сессии, чтобы в памяти были свежие demo_*
        db_user = await q.get_user(session, db_user.id)
        logger.info(
            "Юзеру {} выданы демо-лимиты: {} чеков, {} доверенность",
            db_user.id,
            db_user.demo_checks_limit,
            db_user.demo_poa_limit,
        )

    await _send_user_menu(message, db_user, session)


# ═══════════════════════════════════════════════════════════════
# Публичные текстовые разделы
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == BTN_INSTRUCTIONS)
async def show_instructions(message: Message, session: AsyncSession):
    text = await q.get_setting(session, "instructions") or "Инструкции пока не заполнены."
    await message.answer(f"📖 <b>Инструкции</b>\n\n{text}", parse_mode="HTML")


@router.message(F.text == BTN_RULES)
async def show_rules(message: Message, session: AsyncSession):
    text = await q.get_setting(session, "rules") or "Правила пока не заполнены."
    await message.answer(f"📜 <b>Правила</b>\n\n{text}", parse_mode="HTML")


@router.message(F.text == BTN_POLICY)
async def show_policy(message: Message, session: AsyncSession):
    text = await q.get_setting(session, "policy") or "Политика пока не заполнена."
    await message.answer(f"🔒 <b>Политика конфиденциальности</b>\n\n{text}", parse_mode="HTML")


@router.message(F.text == BTN_HELP)
@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "❓ <b>Помощь</b>\n\n"
        "<b>Как это работает:</b>\n"
        "1️⃣ Пополните баланс кредитами.\n"
        "2️⃣ Тратьте кредиты на услуги.\n"
        "3️⃣ Удаление метаданных — <b>бесплатно и безлимитно</b>.\n\n"
        "<b>Услуги и цены</b> смотрите в разделе «💰 Мой баланс».\n\n"
        "💳 <b>Пополнить баланс</b> — купить кредиты\n"
        "💰 <b>Мой баланс</b> — баланс и прайс\n"
        "🧾 <b>Создать чек</b> — сформировать PDF-чек\n"
        "📄 <b>Создать полис</b> — сформировать PDF-полис\n"
        "📝 <b>Создать доверенность</b> — сформировать PDF-доверенность\n"
        "🤖 <b>ИИ-генерация</b> — сгенерировать фото/видео с дефектом\n"
        "🧹 <b>Удалить метаданные</b> — очистить фото/видео от EXIF\n\n"
        "📖 <b>Инструкции</b> — как пользоваться\n"
        "📜 <b>Правила</b> — правила сервиса\n"
        "🔒 <b>Политика</b> — политика конфиденциальности"
    )
    await message.answer(text, parse_mode="HTML")


async def _send_user_menu(
    message: Message,
    user: User,
    session: AsyncSession,
) -> None:
    """
    Единая карточка юзера.

    Показывает:
      • приветствие,
      • баланс кредитов,
      • блок «🎁 Бесплатный доступ» (если есть хоть один флаг),
      • блок демо (если остался),
      • прайс на услуги (всегда),
      • reply-меню main_menu(),
      • inline-кнопки демо (отдельным сообщением, если есть остаток).
    """
    # ─── Прайс на услуги ───
    prices_text = await _build_prices_block(session)

    # ─── Блок демо ───
    demo_kb = demo_menu_inline(user)
    demo_block = _build_demo_block(user) if demo_kb is not None else ""

    # ─── Блок «Бесплатный доступ» ───
    free_block = _build_free_access_block(user)

    # ─── Основной текст ───
    text = (
        f"👋 <b>Здравствуйте, {display_name(user)}!</b>\n\n"
        f"💰 <b>Баланс:</b> {user.credits_balance} "
        f"{_plural_credits(user.credits_balance)}\n"
        f"{free_block}"
        f"{demo_block}"
        f"\n<b>Услуги:</b>\n"
        f"{prices_text}\n\n"
        "Выберите действие в меню ниже 👇"
    )

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=main_menu(),
    )

    # ─── Отдельным сообщением — inline-кнопки демо ───
    if demo_kb is not None:
        await message.answer(
            "🎁 <b>Попробуйте бесплатно:</b>",
            parse_mode="HTML",
            reply_markup=demo_kb,
        )


async def _build_prices_block(session: AsyncSession) -> str:
    """
    Строит блок с ценами на услуги.
    Если цена = 0 — услуга отображается как «бесплатно».
    """
    prices = await q.get_all_service_prices(session)
    by_resource = {sp.resource: sp.price_credits for sp in prices}

    def _fmt(resource: str, label: str) -> str:
        price = by_resource.get(resource, 0)
        if price <= 0:
            price_str = "бесплатно"
        else:
            price_str = f"{price} {_plural_credits(price)}"
        return f"• {label} — {price_str}"

    return "\n".join([
        _fmt(SERVICE_CHECKS, "🧾 Чек"),
        _fmt(SERVICE_POA, "📝 Доверенность"),
        _fmt(SERVICE_POLICY, "📄 Полис"),
        _fmt(SERVICE_PHOTO, "📷 Фото (ИИ)"),
        _fmt(SERVICE_VIDEO, "🎬 Видео (ИИ)"),
    ])


def _build_demo_block(user: User) -> str:
    """
    Блок «🎁 Демо-доступ».
    Показывает только те ресурсы, где остаток > 0.
    """
    lines = ["\n🎁 <b>Демо-доступ:</b>"]
    if user.demo_checks_remaining > 0:
        lines.append(
            f"• 🧾 Чек: <b>{user.demo_checks_remaining} "
            f"из {user.demo_checks_limit}</b>"
        )
    if user.demo_poa_remaining > 0:
        lines.append(
            f"• 📝 Доверенность: <b>{user.demo_poa_remaining} "
            f"из {user.demo_poa_limit}</b>"
        )
    return "\n".join(lines)

def _build_free_access_block(user: User) -> str:
    """
    Блок «🎁 Бесплатный доступ» — если у юзера есть хоть один флаг.
    Показывает список активных ресурсов.
    """
    resources = user.get_free_resources()
    if not resources:
        return ""

    labels = {
        "checks": "🧾 Чеки",
        "poa": "📝 Доверенности",
        "policy": "📄 Полисы",
        "photo": "📷 Фото (ИИ)",
        "video": "🎬 Видео (ИИ)",
    }

    lines = ["\n🎁 <b>Бесплатный доступ:</b>"]
    for r in resources:
        lines.append(f"• {labels.get(r, r)}")

    return "\n".join(lines) + "\n"

def _plural_credits(n: int) -> str:
    """1 кредит / 2 кредита / 5 кредитов. Без числа — только слово."""
    n = abs(int(n))
    mod10 = n % 10
    mod100 = n % 100
    if mod10 == 1 and mod100 != 11:
        return "кредит"
    if mod10 in (2, 3, 4) and mod100 not in (12, 13, 14):
        return "кредита"
    return "кредитов"