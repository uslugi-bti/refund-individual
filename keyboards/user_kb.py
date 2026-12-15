"""
Клавиатуры пользователя (индивидуальная версия).

Убраны: кредиты, демо, ИИ-генерация, примеры.
"""

from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from utils.receipt_data import STORES
from utils.poa_data import POA_TYPES
from utils.media_types import (
    CATEGORY_PHOTO,
    CATEGORY_VIDEO,
    CATEGORY_DOCUMENT,
    category_display_name,
    category_extensions_str,
)
from utils.postal_data import (
    POSTAL_SERVICES,
    DHL_DE_TARIFFS,
    DEFAULT_POSTSTATIONS,
)


# --- ТЕКСТЫ КНОПОК ---

BTN_CHECK = "🧾 Создать чек"
BTN_POLICY_DOC = "📄 Создать полис"
BTN_POWER_OF_ATTORNEY = "📝 Создать доверенность"
BTN_CLEAN_META = "🧹 Удалить метаданные"
BTN_POSTAL_RECEIPTS = "📮 Почтовые чеки"

BTN_INSTRUCTIONS = "📖 Инструкции"
BTN_RULES = "📜 Правила"
BTN_POLICY = "🔒 Политика"
BTN_HELP = "❓ Помощь"

# Заглушки для совместимости (на них ссылаются хендлеры)
BTN_AI_GENERATION = "🤖 ИИ-генерация"
BTN_MY_BALANCE = "💰 Мой баланс"
BTN_TOPUP = "💳 Пополнить баланс"


# --- CALLBACK-КОНСТАНТЫ ---

# Чеки
CALLBACK_RECEIPT_STORE_PREFIX = "receipt_store:"
CALLBACK_RECEIPT_CANCEL = "receipt_cancel"

# Доверенности
CALLBACK_POA_TYPE_PREFIX = "poa_type:"
CALLBACK_POA_CANCEL = "poa_cancel"

# Удаление метаданных
CALLBACK_META_TYPE_PREFIX = "meta_type:"
CALLBACK_META_SEND_MORE = "meta_send_more"
CALLBACK_META_BACK_MENU = "meta_back_menu"
CALLBACK_META_CANCEL = "meta_cancel"

# Полисы
CALLBACK_POLICY_VARIANT_PREFIX = "policy_variant:"
CALLBACK_POLICY_COUNTRY_PREFIX = "policy_country:"
CALLBACK_POLICY_GENDER_PREFIX  = "policy_gender:"

CALLBACK_POLICY_CONFIRM_RENDER = "policy_confirm_render"
CALLBACK_POLICY_CONFIRM_SUBMIT = "policy_confirm_submit"
CALLBACK_POLICY_BACK           = "policy_back"
CALLBACK_POLICY_CANCEL         = "policy_cancel"

# Кредиты (заглушки для совместимости)
CALLBACK_CREDITS_TOPUP = "credits_topup"

# ИИ (заглушки для совместимости)
CALLBACK_AI_MENU = "ai_menu"
CALLBACK_AI_PHOTO_START = "ai_photo_start"
CALLBACK_AI_VIDEO_START = "ai_video_start"
CALLBACK_AI_DAMAGE_PREFIX = "ai_damage:"
CALLBACK_AI_BACK_MENU = "ai_back_menu"
CALLBACK_AI_CANCEL = "ai_cancel"

# Демо (заглушки для совместимости)
CALLBACK_DEMO_PREFIX = "demo:"
CALLBACK_DEMO_RECEIPT = "demo:receipt:start"
CALLBACK_DEMO_POA = "demo:poa:start"

# Примеры (заглушки)
CALLBACK_EXAMPLES_MENU = "examples_menu"
CALLBACK_EXAMPLES_PHOTO = "examples_photo"
CALLBACK_EXAMPLES_VIDEO = "examples_video"
CALLBACK_EXAMPLES_BACK = "examples_back"

# Почтовые чеки
CALLBACK_POSTAL_PREFIX = "postal:"
CALLBACK_POSTAL_SERVICE_PREFIX = "postal:svc:"
CALLBACK_POSTAL_TARIFF_PREFIX = "postal:tariff:"
CALLBACK_POSTAL_POSTSTATION_PREFIX = "postal:ps:"
CALLBACK_POSTAL_CANCEL = "postal:cancel"
CALLBACK_POSTAL_BACK_MENU = "postal:back_menu"
CALLBACK_POSTAL_CONFIRM = "postal:confirm"
CALLBACK_POSTAL_COPY_PROMPT = "postal:copy_prompt"
CALLBACK_POSTAL_GENERATE = "postal:generate"
CALLBACK_POSTAL_REGENERATE = "postal:regenerate"
CALLBACK_POSTAL_NEW = "postal:new"
CALLBACK_POSTAL_EDIT_FIELD_PREFIX = "postal:edit:"

# Кредиты (заглушки)
CALLBACK_CREDITS_BALANCE = "credits_balance"
CALLBACK_CREDITS_TOPUP_CANCEL = "credits_topup_cancel"
CALLBACK_CREDITS_PAID_PREFIX = "credits_paid:"
CALLBACK_CREDITS_CANCEL = "credits_cancel"
CALLBACK_CREDITS_CHECK = "credits_check"


# --- ГЛАВНОЕ МЕНЮ ---

def main_menu() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BTN_CHECK),
                KeyboardButton(text=BTN_POLICY_DOC),
            ],
            [
                KeyboardButton(text=BTN_POWER_OF_ATTORNEY),
                KeyboardButton(text=BTN_CLEAN_META),
            ],
            [KeyboardButton(text=BTN_POSTAL_RECEIPTS)],
            [
                KeyboardButton(text=BTN_INSTRUCTIONS),
                KeyboardButton(text=BTN_RULES),
            ],
            [
                KeyboardButton(text=BTN_POLICY),
                KeyboardButton(text=BTN_HELP),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие…",
    )
    return kb


# --- Заглушки функций для совместимости ---

def demo_menu_inline(user) -> None:
    return None


def topup_prompt_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def credits_balance_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def credits_topup_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def credits_payment_inline(credits_amount: int, pay_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def ai_menu_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def ai_damage_types_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def examples_menu_inline(*, has_photo: bool = True, has_video: bool = True) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


def examples_back_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[])


# --- ЧЕКИ: СПИСОК МАГАЗИНОВ ---

def receipt_stores_inline() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for code, label in STORES:
        rows.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"{CALLBACK_RECEIPT_STORE_PREFIX}{code}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_RECEIPT_CANCEL,
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- ДОВЕРЕННОСТИ: СПИСОК ТИПОВ ---

def poa_types_inline() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for code, label in POA_TYPES:
        rows.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"{CALLBACK_POA_TYPE_PREFIX}{code}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_POA_CANCEL,
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- МЕТАДАННЫЕ ---

def metadata_types_inline() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for category in (CATEGORY_PHOTO, CATEGORY_VIDEO, CATEGORY_DOCUMENT):
        label = category_display_name(category)
        exts = category_extensions_str(category)
        rows.append([
            InlineKeyboardButton(
                text=f"{label} ({exts})",
                callback_data=f"{CALLBACK_META_TYPE_PREFIX}{category}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_META_CANCEL,
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def metadata_result_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="📤 Отправить ещё",
            callback_data=CALLBACK_META_SEND_MORE,
        )],
        [InlineKeyboardButton(
            text="🏠 В меню",
            callback_data=CALLBACK_META_BACK_MENU,
        )],
    ])


# --- ПОЛИСЫ ---

def policy_variant_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="⚡️ Создать полис",
            callback_data=f"{CALLBACK_POLICY_VARIANT_PREFIX}fake",
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_POLICY_CANCEL,
        )],
    ])


def policy_country_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🇩🇪 Германия",
            callback_data=f"{CALLBACK_POLICY_COUNTRY_PREFIX}germany",
        )],
        [InlineKeyboardButton(
            text="🇳🇱 Нидерланды",
            callback_data=f"{CALLBACK_POLICY_COUNTRY_PREFIX}netherlands",
        )],
        [InlineKeyboardButton(
            text="⬅️ Назад",
            callback_data=CALLBACK_POLICY_BACK,
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_POLICY_CANCEL,
        )],
    ])


def policy_gender_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="👨 Мужской (M)",
            callback_data=f"{CALLBACK_POLICY_GENDER_PREFIX}m",
        )],
        [InlineKeyboardButton(
            text="👩 Женский (W)",
            callback_data=f"{CALLBACK_POLICY_GENDER_PREFIX}w",
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_POLICY_CANCEL,
        )],
    ])


def policy_preview_fake_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✅ Сгенерировать PDF",
            callback_data=CALLBACK_POLICY_CONFIRM_RENDER,
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_POLICY_CANCEL,
        )],
    ])


def policy_preview_legit_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✅ Подтвердить и отправить",
            callback_data=CALLBACK_POLICY_CONFIRM_SUBMIT,
        )],
        [InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=CALLBACK_POLICY_CANCEL,
        )],
    ])


# --- ПОЧТОВЫЕ ЧЕКИ ---

def postal_services_inline() -> InlineKeyboardMarkup:
    buttons = []
    for code, label in POSTAL_SERVICES:
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"{CALLBACK_POSTAL_SERVICE_PREFIX}{code}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="❌ Отмена", callback_data=CALLBACK_POSTAL_CANCEL),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def postal_poststation_inline() -> InlineKeyboardMarkup:
    buttons = []
    for ps in DEFAULT_POSTSTATIONS:
        buttons.append([
            InlineKeyboardButton(
                text=f"🏢 {ps['label']}",
                callback_data=f"{CALLBACK_POSTAL_POSTSTATION_PREFIX}{ps['code']}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(
            text="✏️ Ввести адрес вручную",
            callback_data=f"{CALLBACK_POSTAL_POSTSTATION_PREFIX}manual",
        )
    ])
    buttons.append([
        InlineKeyboardButton(text="❌ Отмена", callback_data=CALLBACK_POSTAL_CANCEL),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def postal_tariffs_inline() -> InlineKeyboardMarkup:
    buttons = []
    for code, label in DHL_DE_TARIFFS:
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"{CALLBACK_POSTAL_TARIFF_PREFIX}{code}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(
            text="✏️ Ввести тариф вручную",
            callback_data=f"{CALLBACK_POSTAL_TARIFF_PREFIX}manual",
        )
    ])
    buttons.append([
        InlineKeyboardButton(text="❌ Отмена", callback_data=CALLBACK_POSTAL_CANCEL),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def postal_confirm_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="📋 Скопировать промпт",
            callback_data=CALLBACK_POSTAL_COPY_PROMPT,
        )],
        [InlineKeyboardButton(
            text="🎨 Сгенерировать чек",
            callback_data=CALLBACK_POSTAL_GENERATE,
        )],
        [InlineKeyboardButton(
            text="✏️ Изменить дату",
            callback_data=f"{CALLBACK_POSTAL_EDIT_FIELD_PREFIX}date",
        )],
        [InlineKeyboardButton(
            text="✏️ Изменить время",
            callback_data=f"{CALLBACK_POSTAL_EDIT_FIELD_PREFIX}time",
        )],
        [InlineKeyboardButton(
            text="✏️ Изменить Sendungsnummer",
            callback_data=f"{CALLBACK_POSTAL_EDIT_FIELD_PREFIX}sendungsnummer",
        )],
        [InlineKeyboardButton(
            text="✏️ Изменить тариф",
            callback_data=f"{CALLBACK_POSTAL_EDIT_FIELD_PREFIX}tariff",
        )],
        [InlineKeyboardButton(
            text="✏️ Изменить Poststation",
            callback_data=f"{CALLBACK_POSTAL_EDIT_FIELD_PREFIX}poststation",
        )],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=CALLBACK_POSTAL_CANCEL)],
    ])


def postal_result_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🔄 Сгенерировать заново",
            callback_data=CALLBACK_POSTAL_REGENERATE,
        )],
        [InlineKeyboardButton(
            text="📮 Новый чек",
            callback_data=CALLBACK_POSTAL_NEW,
        )],
        [InlineKeyboardButton(
            text="🏠 В меню",
            callback_data=CALLBACK_POSTAL_BACK_MENU,
        )],
    ])


# --- ХЕЛПЕР ДЛЯ ПРОМПТА ---

def build_postal_prompt(
    *,
    date_str: str,
    time_str: str,
    receipt_id: str,
    sendungsnummer: str,
    tariff: str,
    poststation_address: str,
) -> str:
    from services.postal_service import build_prompt
    return build_prompt(
        date_str=date_str,
        time_str=time_str,
        receipt_id=receipt_id,
        sendungsnummer=sendungsnummer,
        tariff=tariff,
        poststation_address=poststation_address,
    )
