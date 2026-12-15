"""
Данные о почтовых сервисах (чеках).

Хранится статически: список доступных сервисов, тарифы, дефолтные
адреса для быстрого выбора пользователем.

Пока реализован один сервис: DHL DE (Deutsche Post Einlieferungsbeleg).

Коды (code) — латиница/цифры/подчёркивания, используются в callback_data.
Отображаемые названия (label) — то, что видит юзер.
"""

from typing import Iterable


# ═══════════════════════════════════════════════════════════════
# СПИСОК ПОЧТОВЫХ СЕРВИСОВ
# ═══════════════════════════════════════════════════════════════
#
# (code, label)
# code — уникальный, латиница/цифры/подчёркивания, до 32 символов.
# label — отображаемое название (с флагом-эмодзи страны).

POSTAL_SERVICES: list[tuple[str, str]] = [
    ("dhl_de", "DHL Германия 🇩🇪"),
]

_BY_CODE: dict[str, str] = {code: label for code, label in POSTAL_SERVICES}


# ═══════════════════════════════════════════════════════════════
# ТАРИФЫ / УСЛУГИ DHL DE
# ═══════════════════════════════════════════════════════════════
#
# Строка, которая идёт под Sendungsnummer в чеке.
# Пример с фото: "GK - MKB Basis NK Import"

DHL_DE_TARIFFS: list[tuple[str, str]] = [
    ("mkb_basis_nk_import", "GK - MKB Basis NK Import"),
    ("paeckchen_s",         "Päckchen S"),
    ("paeckchen_m",         "Päckchen M"),
    ("dhl_paket_2kg",       "DHL Paket 2 kg"),
    ("dhl_paket_5kg",       "DHL Paket 5 kg"),
    ("dhl_paket_10kg",      "DHL Paket 10 kg"),
    ("warenpost_international", "Warenpost International"),
    ("warenpost_national",  "Warenpost National"),
]

_DHL_TARIFF_BY_CODE: dict[str, str] = {
    code: label for code, label in DHL_DE_TARIFFS
}


# ═══════════════════════════════════════════════════════════════
# ДЕФОЛТНЫЕ ДАННЫЕ POSTSTATION
# ═══════════════════════════════════════════════════════════════
#
# Адрес — это адрес отделения DHL (не отправителя).
# USt.ID — константа Deutsche Post AG, одинаковая для всех отделений.

DHL_UST_ID = "DE 169838187"
"""USt.ID Nr. Deutsche Post AG (константа, как на фото)."""

DEFAULT_POSTSTATIONS: list[dict] = [
    {
        "code": "hamburg_tangstedt",
        "label": "Hamburg (Tangstedter Landstraße 400)",
        "address": "Tangstedter Landstraße 400, 22417 Hamburg",
    },
]


# ═══════════════════════════════════════════════════════════════
# КОНСТАНТЫ ШАБЛОНА (не меняются от юзера к юзеру)
# ═══════════════════════════════════════════════════════════════

POSTAL_TITLE = "Einlieferungsbeleg"
"""Заголовок чека."""

DHL_KUNDENSERVICE_TEXT = (
    "Sie erreichen uns unter der Telefonnummer 0228-4333112 von "
    "DHL Paket: Mo - Fr von 8 bis 20 Uhr, Sa von 8 bis 18 Uhr (außer an "
    "bundeseinheitlichen Feiertagen), Deutsche Post: Mo - Fr von 8 bis 18 "
    "Uhr und Sa von 8 bis 14 Uhr (außer an bundeseinheitlichen Feiertagen)."
)
"""Текст блока Kundenservice (константа)."""

DHL_FOOTER_TEXT = "Vielen Dank & bis bald, Ihre Poststation ;)"
"""Подпись в самом низу чека (константа)."""

DHL_STATUS_HINT_TEXT = (
    "QR-Code bequem mit der Post & DHL App scannen oder "
    "Sendungsnummer online eingeben unter:\n"
    "Briefe: www.deutschepost.de/briefstatus\n"
    "Päckchen & Pakete: www.dhl.de/sendungsverfolgung"
)
"""Инструкция по отслеживанию (константа)."""


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ — СЕРВИСЫ
# ═══════════════════════════════════════════════════════════════

def is_valid_postal_service(code: str) -> bool:
    """True, если код сервиса существует."""
    return code in _BY_CODE


def get_postal_label(code: str) -> str | None:
    """Отображаемое название сервиса по коду."""
    return _BY_CODE.get(code)


def iter_postal_services() -> Iterable[tuple[str, str]]:
    """Итератор по (code, label) в исходном порядке."""
    return iter(POSTAL_SERVICES)


def postal_count() -> int:
    """Общее количество почтовых сервисов."""
    return len(POSTAL_SERVICES)


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ — ТАРИФЫ DHL DE
# ═══════════════════════════════════════════════════════════════

def is_valid_dhl_tariff(code: str) -> bool:
    """True, если код тарифа существует."""
    return code in _DHL_TARIFF_BY_CODE


def get_dhl_tariff_label(code: str) -> str | None:
    """Строка тарифа по коду."""
    return _DHL_TARIFF_BY_CODE.get(code)


def iter_dhl_tariffs() -> Iterable[tuple[str, str]]:
    """Итератор по (code, label) в исходном порядке."""
    return iter(DHL_DE_TARIFFS)


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ — POSTSTATION
# ═══════════════════════════════════════════════════════════════

def get_default_poststation() -> dict:
    """Первая (дефолтная) Poststation."""
    return DEFAULT_POSTSTATIONS[0]


def get_poststation_by_code(code: str) -> dict | None:
    """Найти Poststation по коду."""
    for ps in DEFAULT_POSTSTATIONS:
        if ps["code"] == code:
            return ps
    return None


def iter_poststations() -> Iterable[dict]:
    """Итератор по всем Poststation."""
    return iter(DEFAULT_POSTSTATIONS)


# ═══════════════════════════════════════════════════════════════
# ВАЛИДАЦИЯ
# ═══════════════════════════════════════════════════════════════

def is_valid_sendungsnummer(value: str) -> bool:
    """
    Проверяет формат Sendungsnummer.
    DHL использует 12-значные номера (только цифры).
    Иногда 20 цифр — тоже валидно.
    """
    if not value or not value.isdigit():
        return False
    return len(value) in (12, 20)


def is_valid_date(value: str) -> bool:
    """Проверяет формат даты: ДД.ММ.ГГГГ."""
    import re
    if not value:
        return False
    return bool(re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", value.strip()))


def is_valid_time(value: str) -> bool:
    """Проверяет формат времени: ЧЧ:ММ."""
    import re
    if not value:
        return False
    m = re.fullmatch(r"(\d{2}):(\d{2})", value.strip())
    if not m:
        return False
    h, mi = int(m.group(1)), int(m.group(2))
    return 0 <= h <= 23 and 0 <= mi <= 59