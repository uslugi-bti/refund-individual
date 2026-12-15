"""
Клавиатуры админ-панели.

Разделы:
  • Главное меню
  • 💰 Кредиты (курс / прайс / заявки на пополнение)
  • 👥 Пользователи (бан/разбан, начисление/списание кредитов)
  • 📚 Контент (реквизиты, инструкции, правила, политика)
  • 📢 Рассылка
  • 📤 Экспорт
  • 📋 Заявки Legit Полисы
  • 🤖 ИИ-генерации

Системы подписок больше нет.
"""

from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from database.models import User


# ═══════════════════════════════════════════════════════════════
# ТЕКСТЫ КНОПОК
# ═══════════════════════════════════════════════════════════════

BTN_ADMIN_CREDITS = "💰 Кредиты"
BTN_ADMIN_USERS = "👥 Пользователи"
BTN_ADMIN_CONTENT = "📚 Контент (инструкции/правила/политика)"
BTN_ADMIN_REQUISITES = "🏦 Реквизиты"
BTN_ADMIN_EXPORT = "📤 Экспорт в CSV"
BTN_ADMIN_STATS = "📊 Статистика"
BTN_ADMIN_BROADCAST = "📢 Рассылка"
BTN_ADMIN_LEGIT_POLICIES = "📋 Заявки Legit Полисы"
BTN_ADMIN_AI = "🤖 ИИ-генерации"
BTN_ADMIN_BACK = "⬅️ Назад в админку"
BTN_ADMIN_EXAMPLES = "📸 Примеры работ"


# ═══════════════════════════════════════════════════════════════
# ГЛАВНОЕ МЕНЮ АДМИНА
# ═══════════════════════════════════════════════════════════════

def admin_main_menu() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BTN_ADMIN_CREDITS),
                KeyboardButton(text=BTN_ADMIN_USERS),
            ],
            [
                KeyboardButton(text=BTN_ADMIN_REQUISITES),
                KeyboardButton(text=BTN_ADMIN_CONTENT),
            ],
            [
                KeyboardButton(text=BTN_ADMIN_BROADCAST),
                KeyboardButton(text=BTN_ADMIN_LEGIT_POLICIES),
            ],
            [
                KeyboardButton(text=BTN_ADMIN_AI),
                KeyboardButton(text=BTN_ADMIN_EXAMPLES),  # ← НОВОЕ
            ],
            [
                KeyboardButton(text=BTN_ADMIN_STATS),
                KeyboardButton(text=BTN_ADMIN_EXPORT),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Админ-панель",
    )
    return kb


# ═══════════════════════════════════════════════════════════════
# РАЗДЕЛ «💰 КРЕДИТЫ»
# ═══════════════════════════════════════════════════════════════

# Callback-префиксы для кредитов
CALLBACK_CREDITS_EDIT_PRICE = "adm_credits:edit_price"           # курс
CALLBACK_CREDITS_PRICES = "adm_credits:prices"                   # список прайсов
CALLBACK_CREDITS_EDIT_SERVICE_PREFIX = "adm_credits:edit_svc:"   # adm_credits:edit_svc:{resource}
CALLBACK_CREDITS_PENDING = "adm_credits:pending"                 # заявки
CALLBACK_CREDITS_MENU = "adm_credits:menu"


def admin_credits_menu_inline() -> InlineKeyboardMarkup:
    """
    Верхнее меню «💰 Кредиты»:
      • 💵 Курс кредита (в USDT)
      • 📋 Прайс на услуги
      • 🧾 Заявки на пополнение
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="💵 Курс кредита (USDT)",
            callback_data=CALLBACK_CREDITS_EDIT_PRICE,
        )],
        [InlineKeyboardButton(
            text="📋 Прайс на услуги",
            callback_data=CALLBACK_CREDITS_PRICES,
        )],
        [InlineKeyboardButton(
            text="🧾 Заявки на пополнение",
            callback_data=CALLBACK_CREDITS_PENDING,
        )],
        [InlineKeyboardButton(
            text=BTN_ADMIN_BACK,
            callback_data="adm_back",
        )],
    ])


def admin_credits_edit_cancel_inline(back_to: str) -> InlineKeyboardMarkup:
    """
    Кнопка отмены на экранах редактирования курса / прайса.

    back_to:
      • 'menu'     — в меню «💰 Кредиты»
      • 'prices'   — на список прайсов
    """
    if back_to == "prices":
        cb = CALLBACK_CREDITS_PRICES
    else:
        cb = CALLBACK_CREDITS_MENU

    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=cb)],
    ])


def admin_service_prices_inline(prices: list) -> InlineKeyboardMarkup:
    """
    Список услуг с ценами в кредитах.
    prices — список ServicePrice.
    Клик → FSM для ввода новой цены.
    """
    rows: list[list[InlineKeyboardButton]] = []

    # Стабильный порядок: checks, poa, policy, photo, video
    order = {"checks": 0, "poa": 1, "policy": 2, "photo": 3, "video": 4}
    labels = {
        "checks": "🧾 Чек",
        "poa": "📝 Доверенность",
        "policy": "📄 Полис",
        "photo": "📷 Фото (ИИ)",
        "video": "🎬 Видео (ИИ)",
    }
    sorted_prices = sorted(prices, key=lambda p: order.get(p.resource, 99))

    for sp in sorted_prices:
        label = labels.get(sp.resource, sp.resource)
        price_str = (
            f"{sp.price_credits} кр." if sp.price_credits > 0 else "бесплатно"
        )
        rows.append([
            InlineKeyboardButton(
                text=f"{label} — {price_str}",
                callback_data=f"{CALLBACK_CREDITS_EDIT_SERVICE_PREFIX}{sp.resource}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="⬅️ Назад",
            callback_data=CALLBACK_CREDITS_MENU,
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ═══════════════════════════════════════════════════════════════
# ЗАЯВКИ НА ПОПОЛНЕНИЕ
# ═══════════════════════════════════════════════════════════════

def pending_payment_inline(payment_id: int) -> InlineKeyboardMarkup:
    """Кнопки под карточкой заявки: принять / отклонить."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Принять",
                callback_data=f"adm_pay_approve:{payment_id}",
            ),
            InlineKeyboardButton(
                text="❌ Отклонить",
                callback_data=f"adm_pay_reject:{payment_id}",
            ),
        ]
    ])


# ═══════════════════════════════════════════════════════════════
# ПОЛЬЗОВАТЕЛИ — ФИЛЬТРЫ
# ═══════════════════════════════════════════════════════════════

def users_filter_inline() -> InlineKeyboardMarkup:
    """Фильтры списка пользователей."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Все", callback_data="adm_users:all"),
            InlineKeyboardButton(text="Забаненные", callback_data="adm_users:banned"),
        ],
        [
            InlineKeyboardButton(text="🔍 Поиск по ID", callback_data="adm_users:find"),
        ],
        [
            InlineKeyboardButton(text=BTN_ADMIN_BACK, callback_data="adm_back"),
        ],
    ])


# ═══════════════════════════════════════════════════════════════
# ПОЛЬЗОВАТЕЛИ — КАРТОЧКА
# ═══════════════════════════════════════════════════════════════

def user_card_inline(user: User) -> InlineKeyboardMarkup:
    """
    Карточка пользователя: действия.
      • Бан / Разбан
      • 💰 Начислить кредиты
      • 💸 Списать кредиты
      • 🎁 Бесплатный доступ
      • 📥 Заявки юзера
      • ⬅️ К списку
    """
    rows: list[list[InlineKeyboardButton]] = []
    uid = user.id

    # ─── Бан / Разбан ───
    if user.is_banned:
        rows.append([
            InlineKeyboardButton(
                text="✅ Разбанить",
                callback_data=f"adm_user_unban:{uid}",
            )
        ])
    else:
        rows.append([
            InlineKeyboardButton(
                text="🚫 Забанить",
                callback_data=f"adm_user_ban:{uid}",
            )
        ])

    # ─── Кредиты ───
    rows.append([
        InlineKeyboardButton(
            text="💰 Начислить",
            callback_data=f"adm_user_grant_credits:{uid}",
        ),
        InlineKeyboardButton(
            text="💸 Списать",
            callback_data=f"adm_user_revoke_credits:{uid}",
        ),
    ])

    # ─── Бесплатный доступ ───
    free_mark = ""
    if user.has_any_free:
        free_mark = " ✅"
    rows.append([
        InlineKeyboardButton(
            text=f"🎁 Бесплатный доступ{free_mark}",
            callback_data=f"{CALLBACK_FREE_ACCESS_PREFIX}{uid}",
        ),
    ])

    # ─── История ───
    rows.append([
        InlineKeyboardButton(
            text="📥 Заявки юзера",
            callback_data=f"adm_user_payments:{uid}",
        ),
    ])

    rows.append([
        InlineKeyboardButton(
            text="⬅️ К списку",
            callback_data="adm_users:all",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def user_search_inline() -> InlineKeyboardMarkup:
    """Кнопка отмены поиска юзера."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="adm_users:all")]
    ])


# ═══════════════════════════════════════════════════════════════
# КРЕДИТЫ ЮЗЕРА: НАЧИСЛЕНИЕ
# ═══════════════════════════════════════════════════════════════

def credits_grant_inline(user_id: int) -> InlineKeyboardMarkup:
    """
    Экран начисления кредитов:
      • пресеты 10 / 50 / 100 / 500
      • своё число
      • отмена
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="+10", callback_data=f"adm_cr_grant:{user_id}:10"),
            InlineKeyboardButton(text="+50", callback_data=f"adm_cr_grant:{user_id}:50"),
        ],
        [
            InlineKeyboardButton(text="+100", callback_data=f"adm_cr_grant:{user_id}:100"),
            InlineKeyboardButton(text="+500", callback_data=f"adm_cr_grant:{user_id}:500"),
        ],
        [
            InlineKeyboardButton(text="✏️ Своё число", callback_data=f"adm_cr_grant_custom:{user_id}"),
        ],
        [
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"adm_user_open:{user_id}"),
        ],
    ])


def credits_grant_cancel_inline(user_id: int) -> InlineKeyboardMarkup:
    """Кнопка отмены при ручном вводе числа (начисление)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"adm_user_open:{user_id}",
        )],
    ])


# ═══════════════════════════════════════════════════════════════
# КРЕДИТЫ ЮЗЕРА: СПИСАНИЕ
# ═══════════════════════════════════════════════════════════════

def credits_revoke_inline(user_id: int) -> InlineKeyboardMarkup:
    """
    Экран списания кредитов:
      • пресеты 10 / 50 / 100 / всё
      • своё число
      • отмена
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="-10", callback_data=f"adm_cr_revoke:{user_id}:10"),
            InlineKeyboardButton(text="-50", callback_data=f"adm_cr_revoke:{user_id}:50"),
        ],
        [
            InlineKeyboardButton(text="-100", callback_data=f"adm_cr_revoke:{user_id}:100"),
            InlineKeyboardButton(text="Списать всё", callback_data=f"adm_cr_revoke_all:{user_id}"),
        ],
        [
            InlineKeyboardButton(text="✏️ Своё число", callback_data=f"adm_cr_revoke_custom:{user_id}"),
        ],
        [
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"adm_user_open:{user_id}"),
        ],
    ])


def credits_revoke_cancel_inline(user_id: int) -> InlineKeyboardMarkup:
    """Кнопка отмены при ручном вводе числа (списание)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"adm_user_open:{user_id}",
        )],
    ])


# ═══════════════════════════════════════════════════════════════
# БАН
# ═══════════════════════════════════════════════════════════════

def ban_duration_inline(user_id: int) -> InlineKeyboardMarkup:
    """Выбор длительности бана."""
    from states.states import BAN_DURATIONS

    rows: list[list[InlineKeyboardButton]] = []
    for code, label in BAN_DURATIONS.items():
        rows.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"adm_user_ban_dur:{user_id}:{code}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"adm_user_open:{user_id}",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ═══════════════════════════════════════════════════════════════
# КОНТЕНТ (РЕКВИЗИТЫ, ИНСТРУКЦИИ, ПРАВИЛА, ПОЛИТИКА)
# ═══════════════════════════════════════════════════════════════

def content_section_inline() -> InlineKeyboardMarkup:
    """Меню редактирования текстовых разделов."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🏦 Реквизиты",
            callback_data="adm_content:requisites",
        )],
        [InlineKeyboardButton(
            text="📖 Инструкции",
            callback_data="adm_content:instructions",
        )],
        [InlineKeyboardButton(
            text="📜 Правила",
            callback_data="adm_content:rules",
        )],
        [InlineKeyboardButton(
            text="🔒 Политика",
            callback_data="adm_content:policy",
        )],
        [InlineKeyboardButton(
            text=BTN_ADMIN_BACK,
            callback_data="adm_back",
        )],
    ])


def content_edit_inline(key: str) -> InlineKeyboardMarkup:
    """Кнопка отмены на экране редактирования текста."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"adm_content_cancel:{key}",
        )],
    ])


# ═══════════════════════════════════════════════════════════════
# РАССЫЛКА
# ═══════════════════════════════════════════════════════════════

# Callback-префиксы для рассылки
CALLBACK_BROADCAST_MENU = "adm_broadcast:menu"
CALLBACK_BROADCAST_NEW = "adm_broadcast:new"           # текстовая
CALLBACK_BROADCAST_VOICE = "adm_broadcast:voice"       # голосовая
CALLBACK_BROADCAST_SEND = "adm_broadcast:send"         # подтвердить отправку
CALLBACK_BROADCAST_CANCEL = "adm_broadcast:cancel"     # отмена
CALLBACK_BROADCAST_HISTORY = "adm_broadcast:history"   # история


def broadcast_menu_inline() -> InlineKeyboardMarkup:
    """
    Меню рассылки:
      • ✍️ Новая рассылка (текст)
      • 🎤 Голосовая рассылка
      • 📜 История рассылок
      • ⬅️ В админку
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✍️ Новая рассылка",
            callback_data="adm_broadcast:new",
        )],
        [InlineKeyboardButton(
            text="🎤 Голосовая рассылка",
            callback_data="adm_broadcast:voice",
        )],
        [InlineKeyboardButton(
            text="📜 История рассылок",
            callback_data="adm_broadcast:history",
        )],
        [InlineKeyboardButton(
            text=BTN_ADMIN_BACK,
            callback_data="adm_back",
        )],
    ])


def broadcast_confirm_inline() -> InlineKeyboardMarkup:
    """Подтверждение отправки рассылки (используется и для текста, и для ГС)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✅ Отправить",
            callback_data="adm_broadcast:send",
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data="adm_broadcast:cancel",
        )],
    ])


def broadcast_cancel_inline() -> InlineKeyboardMarkup:
    """Отмена ввода текста / отмена пересылки ГС."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data="adm_broadcast:cancel",
        )],
    ])


def broadcast_history_back_inline() -> InlineKeyboardMarkup:
    """Кнопка возврата из истории рассылок."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="⬅️ Назад",
            callback_data="adm_broadcast:menu",
        )],
    ])


# ═══════════════════════════════════════════════════════════════
# LEGIT-ПОЛИСЫ (заявки)
# ═══════════════════════════════════════════════════════════════

CALLBACK_LEGIT_ENTER_PREFIX = "adm_legit:enter:"        # adm_legit:enter:{request_id}
CALLBACK_LEGIT_CANCEL = "adm_legit:cancel"


def legit_request_card_inline(request_id: int) -> InlineKeyboardMarkup:
    """Карточка заявки Legit-полиса."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✏️ Ввести Legit №",
            callback_data=f"{CALLBACK_LEGIT_ENTER_PREFIX}{request_id}",
        )],
    ])


def legit_number_cancel_inline() -> InlineKeyboardMarkup:
    """Кнопка отмены на этапе ввода Legit №."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_LEGIT_CANCEL,
        )],
    ])


# ═══════════════════════════════════════════════════════════════
# БЕСПЛАТНЫЙ ДОСТУП (админ)
# ═══════════════════════════════════════════════════════════════

# Callback-префиксы для бесплатного доступа
CALLBACK_FREE_ACCESS_PREFIX = "adm_free:"                   # adm_free:{user_id}
CALLBACK_FREE_TOGGLE_PREFIX = "adm_free_toggle:"            # adm_free_toggle:{user_id}:{resource}
CALLBACK_FREE_BACK_PREFIX = "adm_free_back:"                # adm_free_back:{user_id}

# Ресурсы и их отображение
_FREE_RESOURCE_LABELS: dict[str, str] = {
    "checks": "🧾 Чеки",
    "poa": "📝 Доверенности",
    "policy": "📄 Полисы",
    "photo": "📷 Фото",
    "video": "🎬 Видео",
}


def free_access_menu_inline(user: User) -> InlineKeyboardMarkup:
    """
    Экран «🎁 Бесплатный доступ» для юзера.

    5 чек-боксов по ресурсам + «⬅️ Назад».

    Клик по строке переключает флаг free_<resource>.
    """
    uid = user.id
    rows: list[list[InlineKeyboardButton]] = []

    for resource, label in _FREE_RESOURCE_LABELS.items():
        is_on = bool(getattr(user, f"free_{resource}", False))
        mark = "☑" if is_on else "☐"
        rows.append([
            InlineKeyboardButton(
                text=f"{mark} {label}",
                callback_data=f"{CALLBACK_FREE_TOGGLE_PREFIX}{uid}:{resource}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="⬅️ Назад",
            callback_data=f"{CALLBACK_FREE_BACK_PREFIX}{uid}",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ═══════════════════════════════════════════════════════════════
# ИИ-ГЕНЕРАЦИИ (АДМИН)
# ═══════════════════════════════════════════════════════════════

CALLBACK_AI_ADMIN_HISTORY = "adm_ai:history"
CALLBACK_AI_ADMIN_BACK = "adm_ai:back"


def ai_admin_menu_inline() -> InlineKeyboardMarkup:
    """Меню раздела «🤖 ИИ-генерации»."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="📜 История генераций",
            callback_data=CALLBACK_AI_ADMIN_HISTORY,
        )],
        [InlineKeyboardButton(
            text=BTN_ADMIN_BACK,
            callback_data="adm_back",
        )],
    ])


def ai_generation_card_inline(generation_id: int) -> InlineKeyboardMarkup:
    """
    Карточка генерации в админке (пока без действий, просто для навигации).
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="⬅️ Назад к истории",
            callback_data=CALLBACK_AI_ADMIN_HISTORY,
        )],
    ])

# ═══════════════════════════════════════════════════════════════
# ПРИМЕРЫ РАБОТ (АДМИН)
# ═══════════════════════════════════════════════════════════════

BTN_ADMIN_EXAMPLES = "📸 Примеры работ"

# Callback-константы
CALLBACK_EXAMPLES_ADMIN_MENU = "adm_examples:menu"
CALLBACK_EXAMPLES_ADD = "adm_examples:add"
CALLBACK_EXAMPLES_LIST = "adm_examples:list"
CALLBACK_EXAMPLES_DELETE_ALL = "adm_examples:delete_all"
CALLBACK_EXAMPLES_DELETE_ALL_CONFIRM = "adm_examples:delete_all_confirm"
CALLBACK_EXAMPLES_DELETE_PREFIX = "adm_examples:delete:"  # + id


def examples_admin_menu_inline() -> InlineKeyboardMarkup:
    """Меню управления примерами работ."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="➕ Добавить пример",
            callback_data=CALLBACK_EXAMPLES_ADD,
        )],
        [InlineKeyboardButton(
            text="📋 Список всех",
            callback_data=CALLBACK_EXAMPLES_LIST,
        )],
        [InlineKeyboardButton(
            text="🗑 Удалить все",
            callback_data=CALLBACK_EXAMPLES_DELETE_ALL,
        )],
        [InlineKeyboardButton(
            text=BTN_ADMIN_BACK,
            callback_data="adm_back",
        )],
    ])


def examples_add_cancel_inline() -> InlineKeyboardMarkup:
    """Кнопка отмены на этапе добавления."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data="example_add:cancel",
        )],
    ])


def examples_caption_choice_inline() -> InlineKeyboardMarkup:
    """Выбор: добавить подпись или нет."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Да, добавить",
                callback_data="example_caption:yes",
            ),
            InlineKeyboardButton(
                text="⏭ Пропустить",
                callback_data="example_caption:no",
            ),
        ],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data="example_add:cancel",
        )],
    ])


def examples_delete_all_confirm_inline() -> InlineKeyboardMarkup:
    """Подтверждение удаления всех."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="⚠️ Да, удалить всё",
            callback_data=CALLBACK_EXAMPLES_DELETE_ALL_CONFIRM,
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_EXAMPLES_ADMIN_MENU,
        )],
    ])


def examples_list_inline(examples: list) -> InlineKeyboardMarkup:
    """
    Inline-клавиатура для списка примеров.
    Показывает по одной кнопке «🗑» на каждый пример.
    """
    rows: list[list[InlineKeyboardButton]] = []

    for e in examples[:20]:  # максимум 20 кнопок
        icon = "🖼" if e.kind == "photo" else "🎬"
        caption = (e.caption or "без подписи")[:30]
        rows.append([
            InlineKeyboardButton(
                text=f"🗑 {icon} #{e.id} — {caption}",
                callback_data=f"{CALLBACK_EXAMPLES_DELETE_PREFIX}{e.id}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="⬅️ Назад",
            callback_data=CALLBACK_EXAMPLES_ADMIN_MENU,
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)