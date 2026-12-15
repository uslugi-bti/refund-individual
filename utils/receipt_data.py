"""
Данные о магазинах для блока «Создать чек».

Хранится статически: список магазинов, поддерживаемых сервисом.
Код магазина (code) — латиница/цифры/подчёркивания, используется
в callback_data. Отображаемое название (label) — то, что видит юзер
(с флагом-эмодзи страны).

Порядок магазинов — сгруппирован по бренду.
"""

from typing import Iterable


# ═══════════════════════════════════════════════════════════════
# СПИСОК МАГАЗИНОВ
# ═══════════════════════════════════════════════════════════════
#
# (code, label)
# code — уникальный, латиница/цифры/подчёркивания, до 32 символов.
# label — отображаемое название (с флагом-эмодзи страны).

STORES: list[tuple[str, str]] = [
    # ─── Amazon ───
    ("amazon_de",       "Amazon Германия 🇩🇪"),
    ("amazon_gb",       "Amazon Британия 🇬🇧"),
    ("amazon_ae",       "Amazon ОАЭ 🇦🇪"),
    ("amazon_be",       "Amazon Бельгия 🇧🇪"),
    ("amazon_ca",       "Amazon Канада 🇨🇦"),
    ("amazon_ie",       "Amazon Ирландия 🇮🇪"),
    ("amazon_se",       "Amazon Швеция 🇸🇪"),
    ("amazon_es",       "Amazon Испания 🇪🇸"),

    # ─── MediaMarkt ───
    ("mediamarkt_de",   "MediaMarkt Германия 🇩🇪"),
    ("mediamarkt_nl",   "MediaMarkt Нидерланды 🇳🇱"),

    # ─── Saturn ───
    ("saturn_de",       "Saturn 🇩🇪"),

    # ─── Otto ───
    ("otto_de",         "Otto 🇩🇪"),

    # ─── Galaxus ───
    ("galaxus_at",      "Galaxus 🇦🇹"),

    # ─── Media Expert ───
    ("mediaexpert_pl",  "Media Expert 🇵🇱"),

    # ─── Mielectro ───
    ("mielectro_es",    "Mielectro 🇪🇸"),

    # ─── FNAC ───
    ("fnac_es",         "FNAC 🇪🇸"),
]


# ═══════════════════════════════════════════════════════════════
# ИНДЕКСЫ ДЛЯ БЫСТРОГО ДОСТУПА
# ═══════════════════════════════════════════════════════════════

_BY_CODE: dict[str, str] = {code: label for code, label in STORES}


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def is_valid_store(code: str) -> bool:
    """True, если код магазина существует в списке."""
    return code in _BY_CODE


def get_store_label(code: str) -> str | None:
    """Возвращает отображаемое название по коду. None, если код неизвестен."""
    return _BY_CODE.get(code)


def iter_stores() -> Iterable[tuple[str, str]]:
    """Итератор по (code, label) в исходном порядке."""
    return iter(STORES)


def stores_count() -> int:
    """Общее количество магазинов в списке."""
    return len(STORES)