"""
Демо-режим: обработчики inline-кнопок для новых юзеров.

Функционал:
  • demo:receipt:start — открыть список магазинов для демо-чека.
  • demo:poa:start     — открыть список типов ПОА для демо-доверенности.

Как это работает:
  • При первом /start юзер получает демо-лимиты: 2 чека + 1 доверку.
  • Пока демо не исчерпано, в /start показываются inline-кнопки демо.
  • При нажатии — открывается стандартный список (магазины / ПОА),
    устанавливается ТО ЖЕ состояние, что и у обычных хэндлеров
    receipts/entry и poa/entry, чтобы дальнейший роутинг сработал.
  • Списание демо происходит в credits_service.consume_or_fail
    в момент успешной генерации PDF (приоритет: демо → кредиты).

Middleware subscription_check удалён — функционал доступен всем.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User
from keyboards.user_kb import (
    CALLBACK_DEMO_RECEIPT,
    CALLBACK_DEMO_POA,
    receipt_stores_inline,
    poa_types_inline,
)
from states.states import UserStates, PoaChooseTypeStates
from utils.logger import logger
from utils.telegram_helpers import safe_answer, safe_edit_text


router = Router(name="demo")


# ═══════════════════════════════════════════════════════════════
# ТЕКСТЫ
# ═══════════════════════════════════════════════════════════════

RECEIPT_MENU_TEXT = (
    "🧾 <b>Создание чека (демо)</b>\n\n"
    "Выберите магазин из списка ниже 👇\n\n"
    "<i>Если не нашли нужный магазин — напишите сюда: "
    "@manager_yurkov</i>"
)

POA_MENU_TEXT = (
    "📝 <b>Создание доверенности (демо)</b>\n\n"
    "Выберите тип доверенности из списка ниже 👇\n\n"
    "<i>Если не нашли нужный тип — напишите сюда: "
    "@manager_yurkov</i>"
)


# ═══════════════════════════════════════════════════════════════
# ДЕМО-ЧЕК: открыть список магазинов
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_DEMO_RECEIPT)
async def demo_receipt_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """
    Юзер нажал inline-кнопку «🧾 Создать чек (N/M)».
    Проверяем демо-остаток и открываем список магазинов.
    """
    await state.clear()

    # ─── Проверка: демо-остаток ───
    if db_user.demo_checks_remaining <= 0:
        await safe_answer(
            cb,
            "🔒 Демо-чеки исчерпаны. Пополните баланс, чтобы продолжить.",
            show_alert=True,
        )
        return

    # ─── Устанавливаем то же состояние, что и receipts/entry ───
    await state.set_state(UserStates.receipt_choose_store)

    remaining = db_user.demo_checks_remaining
    total = db_user.demo_checks_limit

    text = (
        f"{RECEIPT_MENU_TEXT}\n\n"
        f"<i>Осталось демо-чеков: <b>{remaining} / {total}</b></i>"
    )

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=receipt_stores_inline(),
    )
    await safe_answer(cb)
    logger.info(
        "User {} открыл демо-список магазинов (осталось чеков: {})",
        db_user.id, db_user.demo_checks_remaining,
    )


# ═══════════════════════════════════════════════════════════════
# ДЕМО-ДОВЕРЕННОСТЬ: открыть список типов ПОА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == CALLBACK_DEMO_POA)
async def demo_poa_start(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
):
    """
    Юзер нажал inline-кнопку «📝 Создать доверенность (N/M)».
    Проверяем демо-остаток и открываем список типов ПОА.
    """
    await state.clear()

    # ─── Проверка: демо-остаток ───
    if db_user.demo_poa_remaining <= 0:
        await safe_answer(
            cb,
            "🔒 Демо-доверенности исчерпаны. Пополните баланс, чтобы продолжить.",
            show_alert=True,
        )
        return

    # ─── Устанавливаем то же состояние, что и poa/entry ───
    await state.set_state(PoaChooseTypeStates.choosing)

    remaining = db_user.demo_poa_remaining
    total = db_user.demo_poa_limit

    text = (
        f"{POA_MENU_TEXT}\n\n"
        f"<i>Осталось демо-доверенностей: <b>{remaining} / {total}</b></i>"
    )

    await safe_edit_text(
        cb.message,
        text,
        reply_markup=poa_types_inline(),
    )
    await safe_answer(cb)
    logger.info(
        "User {} открыл демо-список ПОА (осталось доверенностей: {})",
        db_user.id, db_user.demo_poa_remaining,
    )