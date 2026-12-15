"""
Команда /start + публичные разделы (инструкции, правила, политика, помощь).
Индивидуальная версия — без кредитов, демо, бана.
"""

from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from database.models import User
from keyboards.user_kb import (
    main_menu,
    BTN_INSTRUCTIONS,
    BTN_RULES,
    BTN_POLICY,
    BTN_HELP,
)
from utils.logger import logger
from utils.formatters import display_name


router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(message: Message, db_user: User, session: AsyncSession):
    name = display_name(db_user)
    text = (
        f"👋 <b>Здравствуйте, {name}!</b>\n\n"
        "Выберите действие в меню ниже 👇"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu())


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
        "🧾 <b>Создать чек</b> — сформировать PDF-чек\n"
        "📄 <b>Создать полис</b> — сформировать PDF-полис\n"
        "📝 <b>Создать доверенность</b> — сформировать PDF-доверенность\n"
        "📮 <b>Почтовые чеки</b> — DHL-этикетки\n"
        "🧹 <b>Удалить метаданные</b> — очистить фото/видео от EXIF\n\n"
        "📖 <b>Инструкции</b> — как пользоваться\n"
        "📜 <b>Правила</b> — правила сервиса\n"
        "🔒 <b>Политика</b> — политика конфиденциальности"
    )
    await message.answer(text, parse_mode="HTML")
