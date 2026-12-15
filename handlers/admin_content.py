"""
Редактирование текстовых разделов: реквизиты, инструкции, правила, политика.
Единый редактор для всех 4 ключей — они хранятся в таблице `settings`.

ВАЖНО: session_dependency не коммитит автоматически — при сохранении
текста коммитим явно.
"""

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from database import queries as q
from keyboards.admin_kb import (
    content_section_inline,
    content_edit_inline,
)
from states.states import AdminStates
from utils.logger import logger
from utils.telegram_helpers import safe_edit_text, safe_answer


router = Router(name="admin_content")


# ═══════════════════════════════════════════════════════════════
# МЕТА: ключ → состояние и заголовок
# ═══════════════════════════════════════════════════════════════

SECTIONS: dict[str, dict] = {
    "requisites": {
        "title": "🏦 Реквизиты для оплаты",
        "state": AdminStates.edit_requisites,
        "hint": (
            "Отправьте новый текст реквизитов одним сообщением.\n"
            "Он будет показан пользователю на экране оплаты подписки."
        ),
    },
    "instructions": {
        "title": "📖 Инструкции",
        "state": AdminStates.edit_instructions,
        "hint": "Отправьте новый текст инструкций одним сообщением.",
    },
    "rules": {
        "title": "📜 Правила",
        "state": AdminStates.edit_rules,
        "hint": "Отправьте новый текст правил одним сообщением.",
    },
    "policy": {
        "title": "🔒 Политика конфиденциальности",
        "state": AdminStates.edit_policy,
        "hint": "Отправьте новый текст политики одним сообщением.",
    },
}


# ═══════════════════════════════════════════════════════════════
# ЭКРАН СО СПИСКОМ РАЗДЕЛОВ
# ═══════════════════════════════════════════════════════════════

async def _build_content_overview(session: AsyncSession) -> str:
    lines = ["📚 <b>Управление текстами</b>", ""]
    for key, meta in SECTIONS.items():
        value = await q.get_setting(session, key) or ""
        lines.append(f"{meta['title']}\n  <i>{_preview(value)}</i>")
    lines.append("")
    lines.append("Нажмите на раздел, чтобы отредактировать.")
    return "\n".join(lines)


async def send_content_list(message: Message, session: AsyncSession) -> None:
    """Публичная функция — вызывается из admin_panel."""
    await message.answer(
        await _build_content_overview(session),
        parse_mode="HTML",
        reply_markup=content_section_inline(),
    )


@router.callback_query(F.data == "adm_content_menu")
async def back_to_content_menu(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    await state.clear()
    await safe_edit_text(
        cb.message,
        await _build_content_overview(session),
        reply_markup=content_section_inline(),
    )
    await safe_answer(cb)


# ═══════════════════════════════════════════════════════════════
# ВХОД В РЕДАКТОР РАЗДЕЛА
# ═══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_content:"))
async def start_edit_section(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    key = cb.data.split(":", 1)[1]
    meta = SECTIONS.get(key)
    if meta is None:
        await safe_answer(cb, "Неизвестный раздел", show_alert=True)
        return

    current = await q.get_setting(session, key) or ""

    await state.set_state(meta["state"])
    await state.update_data(key=key)

    body = current if current.strip() else "<i>(пусто)</i>"
    text = (
        f"{meta['title']}\n\n"
        f"<b>Текущий текст:</b>\n{body}\n\n"
        f"{meta['hint']}"
    )
    await safe_edit_text(
        cb.message,
        text[:4000],
        reply_markup=content_edit_inline(key),
    )
    await safe_answer(cb)


@router.callback_query(F.data.startswith("adm_content_cancel:"))
async def cancel_edit_section(
    cb: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
):
    await state.clear()
    await safe_edit_text(
        cb.message,
        await _build_content_overview(session),
        reply_markup=content_section_inline(),
    )
    await safe_answer(cb, "Отменено")


# ═══════════════════════════════════════════════════════════════
# СОХРАНЕНИЕ ТЕКСТА (единый обработчик для 4 состояний)
# ═══════════════════════════════════════════════════════════════

@router.message(AdminStates.edit_requisites)
@router.message(AdminStates.edit_instructions)
@router.message(AdminStates.edit_rules)
@router.message(AdminStates.edit_policy)
async def apply_content(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
):
    data = await state.get_data()
    key = data.get("key")

    if not key or key not in SECTIONS:
        await state.clear()
        await message.answer(
            "⚠️ Не удалось определить раздел. Начните заново.",
        )
        return

    text = (message.text or "").strip()
    if not text:
        await message.answer(
            "⚠️ Пустой текст не сохраняем. Отправьте текст сообщением "
            "или нажмите «❌ Отмена».",
        )
        return

    if len(text) > 3800:
        await message.answer(
            f"⚠️ Текст слишком длинный ({len(text)} симв.). "
            f"Лимит — 3800 символов.",
        )
        return

    # ─── Валидация HTML ───
    is_valid, error_msg = validate_html(text)
    if not is_valid:
        await message.answer(
            "⚠️ <b>Текст содержит некорректный HTML</b>\n\n"
            f"{error_msg}\n\n"
            "Проверьте, что все теги закрыты правильно.\n"
            "Пример: <code>&lt;b&gt;текст&lt;/b&gt;</code>\n\n"
            "Отправьте текст заново или нажмите «❌ Отмена».",
            parse_mode="HTML",
        )
        return

    await q.set_setting(session, key, text)
    await session.commit()
    await state.clear()

    meta = SECTIONS[key]
    logger.info(
        "Админ {} обновил раздел '{}' ({} симв.)",
        message.from_user.id, key, len(text),
    )

    await message.answer(
        f"✅ {meta['title']} обновлён.\n\n"
        + await _build_content_overview(session),
        parse_mode="HTML",
        reply_markup=content_section_inline(),
    )


# ═══════════════════════════════════════════════════════════════
# ВАЛИДАЦИЯ HTML
# ═══════════════════════════════════════════════════════════════

# Разрешённые Telegram теги (parse_mode=HTML)
_ALLOWED_TAGS: set[str] = {
    "b", "strong",
    "i", "em",
    "u", "ins",
    "s", "strike", "del",
    "code", "pre",
    "a",
    "tg-spoiler",
    "blockquote",
}


def validate_html(text: str) -> tuple[bool, str]:
    """
    Проверяет, что HTML-разметка валидна и содержит только
    разрешённые Telegram теги.

    Возвращает (is_valid, error_message).
    При is_valid=True error_message пустой.

    Что проверяем:
      • Баланс открывающих/закрывающих тегов.
      • Правильная вложенность (например, <b><i>...</i></b>, а не <b><i>...</b></i>).
      • Только разрешённые теги (без <script>, <div>, ...).

    Примеры валидного HTML:
      <b>жирный</b>
      <b><i>жирный курсив</i></b>
      <code>адрес кошелька</code>

    Примеры невалидного:
      <b>незакрытый
      <b><i>неправильно</b></i>
      <script>alert(1)</script>
    """
    from html.parser import HTMLParser

    errors: list[str] = []
    open_stack: list[str] = []

    class _Validator(HTMLParser):
        def handle_starttag(self, tag: str, attrs):
            tag = tag.lower()

            if tag not in _ALLOWED_TAGS:
                errors.append(
                    f"Тег <code>&lt;{tag}&gt;</code> не разрешён в Telegram."
                )
                return

            # <a> требует href
            if tag == "a":
                href = dict(attrs).get("href")
                if not href:
                    errors.append(
                        "Тег <code>&lt;a&gt;</code> требует атрибут "
                        "<code>href</code>."
                    )

            open_stack.append(tag)

        def handle_endtag(self, tag: str):
            tag = tag.lower()
            if tag not in _ALLOWED_TAGS:
                return  # уже отловили при открытии

            if not open_stack:
                errors.append(
                    f"Лишний закрывающий тег <code>&lt;/{tag}&gt;</code>."
                )
                return

            last_open = open_stack.pop()
            if last_open != tag:
                errors.append(
                    f"Неправильная вложенность: ожидался "
                    f"<code>&lt;/{last_open}&gt;</code>, "
                    f"а найден <code>&lt;/{tag}&gt;</code>."
                )

    parser = _Validator()
    try:
        parser.feed(text)
        parser.close()
    except Exception as e:
        return False, f"Ошибка разбора HTML: <code>{e}</code>"

    # ─── После закрытия всех тегов стек должен быть пуст ───
    if open_stack:
        unclosed = ", ".join(
            f"<code>&lt;{t}&gt;</code>" for t in open_stack
        )
        errors.append(f"Не закрыты теги: {unclosed}.")

    if errors:
        # Показываем первые 3 ошибки, чтобы не спамить
        return False, "\n".join(f"• {e}" for e in errors[:3])

    return True, ""


# ═══════════════════════════════════════════════════════════════
# ВНУТРЕННИЕ ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _preview(text: str, limit: int = 60) -> str:
    """
    Короткий превью текста для списка разделов.
    Убирает HTML-теги, оставляет только текст.
    """
    if not text:
        return "(пусто)"

    import re
    # Убираем HTML-теги
    clean = re.sub(r"<[^>]+>", "", text)
    # Схлопываем пробелы/переводы строк
    one_line = " ".join(clean.split())

    if len(one_line) <= limit:
        return one_line
    return one_line[: limit - 1] + "…"