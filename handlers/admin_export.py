"""
Экспорт пользователей в CSV.

Роутер защищён IsAdmin.

В CSV: профиль, баланс кредитов, демо-остатки, бан.
"""

import csv
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Router, F
from aiogram.types import (
    Message,
    FSInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import queries as q
from utils.logger import logger
from utils.telegram_helpers import safe_answer


router = Router(name="admin_export")


# ═══════════════════════════════════════════════════════════════
# МЕНЮ ЭКСПОРТА
# ═══════════════════════════════════════════════════════════════

async def send_export_menu(message: Message, session: AsyncSession) -> None:
    """Публичная функция — вызывается из admin_panel."""
    total = await q.count_users(session)
    await message.answer(
        "📤 <b>Экспорт пользователей</b>\n\n"
        f"Всего в базе: <b>{total}</b>\n\n"
        "Нажмите кнопку ниже, чтобы получить CSV-файл.\n\n"
        "<i>В файле: профиль, баланс кредитов, демо-остатки и бан.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📄 Скачать CSV", callback_data="adm_export_csv")],
            [InlineKeyboardButton(text="⬅️ В админку", callback_data="adm_back")],
        ]),
    )


# ═══════════════════════════════════════════════════════════════
# ЭКСПОРТ
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm_export_csv")
async def export_csv(cb: CallbackQuery, session: AsyncSession):
    await safe_answer(cb, "⏳ Готовлю файл…")

    users = await q.get_all_users(session)

    # ─── Куда сохраняем ───
    export_dir = Path(settings.EXPORT_DIR)
    export_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    file_path = export_dir / f"users_{ts}.csv"

    # ─── Пишем CSV ───
    # utf-8-sig — чтобы Excel нормально открывал кириллицу
    with open(file_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([
            # ─── Профиль ───
            "telegram_id",
            "username",
            "full_name",
            "registered_at",

            # ─── Баланс ───
            "credits_balance",

            # ─── Демо-лимиты: Чеки ───
            "demo_checks_limit",
            "demo_checks_used",
            "demo_checks_remaining",

            # ─── Демо-лимиты: Доверенности ───
            "demo_poa_limit",
            "demo_poa_used",
            "demo_poa_remaining",

            # ─── Бан ───
            "is_banned",
            "ban_until",
            "ban_reason",
        ])

        for u in users:
            writer.writerow([
                # ─── Профиль ───
                u.id,
                f"@{u.username}" if u.username else "",
                u.full_name or "",
                _fmt(u.registered_at),

                # ─── Баланс ───
                u.credits_balance,

                # ─── Демо: Чеки ───
                u.demo_checks_limit,
                u.demo_checks_used,
                u.demo_checks_remaining,

                # ─── Демо: Доверенности ───
                u.demo_poa_limit,
                u.demo_poa_used,
                u.demo_poa_remaining,

                # ─── Бан ───
                "да" if u.is_banned else "нет",
                _fmt(u.ban_until) if u.is_banned else "",
                u.ban_reason or "",
            ])

    # ─── Отправляем ───
    try:
        await cb.message.answer_document(
            FSInputFile(str(file_path), filename=f"users_{ts}.csv"),
            caption=(
                f"📄 <b>Экспорт пользователей</b>\n\n"
                f"Всего записей: <b>{len(users)}</b>\n"
                f"Файл сформирован: "
                f"{datetime.now(timezone.utc).strftime('%d.%m.%Y %H:%M')} UTC"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error("Ошибка отправки CSV: {}", e)
        await cb.message.answer("❌ Не удалось отправить файл.")
        return

    logger.info(
        "Админ {} экспортировал {} юзеров в {}",
        cb.from_user.id, len(users), file_path.name,
    )

    # ─── Уборка старых файлов (хранить последние 10) ───
    _cleanup_old_files(export_dir, keep=10)


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _fmt(dt) -> str:
    """Дата в ISO без таймзоны, для Excel."""
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M")


def _cleanup_old_files(directory: Path, keep: int = 10) -> None:
    """Оставляет только N самых свежих users_*.csv."""
    try:
        files = sorted(
            directory.glob("users_*.csv"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in files[keep:]:
            try:
                old.unlink()
            except Exception:
                pass
    except Exception as e:
        logger.warning("Не удалось почистить старые CSV: {}", e)