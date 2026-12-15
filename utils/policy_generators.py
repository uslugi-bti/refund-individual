"""
Генераторы для полиса: тело/вес, возраст, номера, телефоны,
выбор полицейских, генерация подписей и гербов.

Все функции — чистые (кроме random). Никаких побочек.
"""

from __future__ import annotations

import random
import re
import string
from datetime import date, datetime

from utils.policy_data import POLICE_OFFICERS
from utils.policy_data import NL_POLICE_OFFICERS


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ФИЗИЧЕСКИХ ПАРАМЕТРОВ
# ═══════════════════════════════════════════════════════════════

EYE_COLORS = ["Braun", "Blau", "Grün", "Grau", "Hasel"]
"""Возможные цвета глаз."""

HAIR_COLORS = ["Schwarz", "Braun", "Blond", "Dunkelbraun", "Rot"]
"""Возможные цвета волос."""


def generate_body_params(gender: str) -> tuple[int, int]:
    """
    Генерирует рост (см) и вес (кг) с адекватным ИМТ (18–27).

    :param gender: 'M' или 'W'
    :return: (рост, вес)
    """
    if gender == "W":
        height = random.randint(155, 175)
    else:
        height = random.randint(170, 190)

    # ИМТ = вес / (рост/100)^2
    h_m = height / 100.0
    min_weight = round(18 * h_m * h_m)
    max_weight = round(27 * h_m * h_m)

    weight = random.randint(min_weight, max_weight)
    return height, weight


def generate_eye_color() -> str:
    return random.choice(EYE_COLORS)


def generate_hair_color() -> str:
    return random.choice(HAIR_COLORS)


def calculate_age(birth_date: date, reference_date: date) -> int:
    """
    Полных лет на reference_date.

    :param birth_date: дата рождения
    :param reference_date: дата, на которую считаем возраст
    :return: количество полных лет
    """
    years = reference_date.year - birth_date.year
    if (reference_date.month, reference_date.day) < (birth_date.month, birth_date.day):
        years -= 1
    return max(years, 0)


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ НОМЕРОВ
# ═══════════════════════════════════════════════════════════════

def generate_police_report_number() -> str:
    """
    Номер полицейского отчёта для fake-версии.

    Формат: #ONL-YYYYMMDD-HHMMSS-XXXXXX
    Пример: #ONL-20260818-063315-905111
    """
    now = datetime.now()
    suffix = random.randint(100_000, 999_999)
    return f"#ONL-{now:%Y%m%d}-{now:%H%M%S}-{suffix}"


def generate_nl_report_number() -> str:
    """
    Номер полицейского отчёта для fake-версии NL.

    Формат: #XXXXXXX (7 цифр)
    Пример: #7289580
    """
    number = random.randint(1_000_000, 9_999_999)
    return f"{number}"


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ ТЕЛЕФОНОВ (немецкие)
# ═══════════════════════════════════════════════════════════════

_NL_MOBILE_PREFIXES = ["6"]

_GERMAN_MOBILE_PREFIXES = [
    "150", "151", "152", "155", "157", "159",
    "160", "162", "163", "170", "171", "172",
    "173", "174", "175", "176", "177", "178", "179",
]

_NL_LANDLINE_AREA_CODES = [
    "10",    # Rotterdam
    "20",    # Amsterdam
    "30",    # Utrecht
    "40",    # Eindhoven
    "50",    # Groningen
    "58",    # Leeuwarden
    "70",    # Den Haag
    "78",    # Dordrecht (регион)
]

_GERMAN_LANDLINE_AREA_CODES = [
    "30",     # Berlin
    "40",     # Hamburg
    "89",     # München
    "221",    # Köln
    "69",     # Frankfurt
    "711",    # Stuttgart
    "211",    # Düsseldorf
    "351",    # Dresden
    "511",    # Hannover
    "341",    # Leipzig
    "2845",   # Rheurdt (пример)
    "201",    # Essen
    "231",    # Dortmund
    "381",    # Rostock
    "421",    # Bremen
]

DUTCH_MONTHS = {
    1: "januari", 2: "februari", 3: "maart", 4: "april",
    5: "mei", 6: "juni", 7: "juli", 8: "augustus",
    9: "september", 10: "oktober", 11: "november", 12: "december",
}

def format_dutch_long_date(d: date) -> str:
    """
    date(2026, 6, 9) → '9 juni 2026'
    """
    return f"{d.day} {DUTCH_MONTHS[d.month]} {d.year}"

def format_dutch_short_date(d: date) -> str:
    """
    date(2026, 7, 13) → '13.07.2026'
    """
    return d.strftime("%d.%m.%Y")


# ─── Нидерландская сумма ───

def format_eur_nl_policy(amount: float) -> str:
    """
    Форматирует сумму в EUR для NL-полиса.
    669.99  → '669,99€'
    """
    return f"{amount:.2f}".replace(".", ",") + "€"

def generate_dutch_mobile() -> str:
    """
    Нидерландский мобильный номер.

    Формат: +31 6 XXXXXXXX
    Пример: +31610809268
    """
    rest = "".join(random.choices(string.digits, k=8))
    return f"+316{rest}"

def generate_dutch_landline() -> str:
    """
    Нидерландский стационарный номер.

    Формат: +31 XX XXXXXXX (код города + 7 цифр)
    Пример: +31102345678
    """
    area = random.choice(_NL_LANDLINE_AREA_CODES)
    rest = "".join(random.choices(string.digits, k=7))
    return f"+31{area}{rest}"

def generate_dutch_phone_pair() -> tuple[str, str]:
    """
    Возвращает пару (мобильный, стационарный) в NL-формате.
    """
    return generate_dutch_mobile(), generate_dutch_landline()

def generate_german_mobile() -> str:
    """
    Немецкий мобильный номер.

    Формат: +49 1XX XXXXXXX
    Пример: +49 175 2539481
    """
    prefix = random.choice(_GERMAN_MOBILE_PREFIXES)
    rest = "".join(random.choices(string.digits, k=7))
    return f"+49 {prefix} {rest}"


def generate_german_landline() -> str:
    """
    Немецкий стационарный номер.

    Формат: +49 XXXX XXXXXXX (код города + 7-8 цифр)
    Пример: +49 2845 6688
    """
    area = random.choice(_GERMAN_LANDLINE_AREA_CODES)
    length = 7 if len(area) <= 3 else 6
    rest = "".join(random.choices(string.digits, k=length))
    return f"+49 {area} {rest}"


def generate_german_phone_pair() -> tuple[str, str]:
    """
    Возвращает пару (мобильный, стационарный).
    """
    return generate_german_mobile(), generate_german_landline()


# ═══════════════════════════════════════════════════════════════
# ВЫБОР ПОЛИЦЕЙСКИХ
# ═══════════════════════════════════════════════════════════════

def choose_officers() -> tuple[str, str]:
    """
    Выбирает двух разных полицейских:
      • meldepflichtiger    — тот, кто составил рапорт
      • anweisungsbefugter  — тот, кто утвердил

    Возвращает (meldepflichtiger, anweisungsbefugter).
    """
    meldepflichtiger = random.choice(POLICE_OFFICERS)
    candidates = [o for o in POLICE_OFFICERS if o != meldepflichtiger]
    anweisungsbefugter = random.choice(candidates)
    return meldepflichtiger, anweisungsbefugter

def choose_nl_officers() -> tuple[str, str]:
    """
    Выбирает двух разных полицейских из NL-пула:
      • ingezonden_door  — тот, кто составил рапорт
      • ordonnateur      — тот, кто утвердил

    Возвращает (ingezonden_door, ordonnateur).
    """
    ingezonden_door = random.choice(NL_POLICE_OFFICERS)
    candidates = [o for o in NL_POLICE_OFFICERS if o != ingezonden_door]
    ordonnateur = random.choice(candidates)
    return ingezonden_door, ordonnateur


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ НОМЕРОВ КАРТЫ
# ═══════════════════════════════════════════════════════════════

def generate_last4_digits() -> str:
    """4 случайные цифры (для 'Bankkarte mit Endziffern XXXX')."""
    return "".join(random.choices(string.digits, k=4))


# ═══════════════════════════════════════════════════════════════
# УТИЛИТЫ
# ═══════════════════════════════════════════════════════════════

def format_iso_date(d: date) -> str:
    """date(2026, 8, 17) → '17.08.2026' (немецкий формат)."""
    return d.strftime("%d.%m.%Y")


def parse_german_date_safe(raw: str) -> date | None:
    """
    Парсит 'DD.MM.YYYY'. Возвращает date или None.
    Проверяет, что дата существует.
    """
    if not raw:
        return None
    m = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", raw.strip())
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None