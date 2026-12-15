"""
Данные для генерации полисов: провинции, полицейские, константы.

Содержит:
  • PROVINCE_ALIASES       — маппинг Google-вариант → slug
  • PROVINCE_NAMES         — slug → отображаемое название
  • FALLBACK_SLUG          — slug по умолчанию (герб Германии)
  • POLICE_OFFICERS        — 20 имён полицейских
  • resolve_province_slug  — нормализация и поиск slug

Все константы, которые не меняются от юзера к юзеру (VORFALLSTYP,
VORFALL CODE, STANDORT-TYP и т.д.), объявлены здесь, чтобы
handlers/receipts/* их импортировали из одного места.
"""

from __future__ import annotations

import re
import unicodedata


# ═══════════════════════════════════════════════════════════════
# ПРОВИНЦИИ ГЕРМАНИИ
# ═══════════════════════════════════════════════════════════════

PROVINCE_ALIASES: dict[str, str] = {
    # Google-вариант (нормализованный: lower, без пробелов/дефисов) → slug
    "berlin":                     "berlin",
    "hamburg":                    "hamburg",
    "bayern":                     "bayern",
    "sachsen":                    "sachsen",
    "mecklenburgvorpommern":      "mvp",
    "mvp":                        "mvp",
    "badenwuerttemberg":          "baden_wuerttemberg",
    "badenwurttemberg":           "baden_wuerttemberg",   # fallback: ü → u
    "brandenburg":                "brandenburg",
    "hessen":                     "hessen",
    "nordrheinwestfalen":         "nrw",
    "nrw":                        "nrw",
    "sachsenanhalt":              "sachsen_anhalt",
    "schleswigholstein":          "schleswig_holstein",
    "niedersachsen":              "niedersachsen",
    "polizeisternniedersachsen":  "niedersachsen",
}

FALLBACK_SLUG = "deutschland"
"""Slug по умолчанию, если провинция не распознана. → герб Германии."""


PROVINCE_NAMES: dict[str, str] = {
    "berlin":              "Berlin",
    "hamburg":             "Hamburg",
    "bayern":              "Bayern",
    "sachsen":             "Sachsen",
    "mvp":                 "Mecklenburg-Vorpommern",
    "baden_wuerttemberg":  "Baden-Württemberg",
    "brandenburg":         "Brandenburg",
    "hessen":              "Hessen",
    "nrw":                 "Nordrhein-Westfalen",
    "sachsen_anhalt":      "Sachsen-Anhalt",
    "schleswig_holstein":  "Schleswig-Holstein",
    "niedersachsen":       "Niedersachsen",
    "deutschland":         "Deutschland",
}


# ═══════════════════════════════════════════════════════════════
# КОНСТАНТЫ ПОЛИСА
# ═══════════════════════════════════════════════════════════════

VORFALL_CODE = "21DE"
"""Код происшествия (фикс)."""

VORFALLSTYP = "Verweigerung der Erstattung"
"""Тип происшествия (фикс)."""

STANDORT_TYP = "Wohnsitz - Einfamilienhaus"
"""Тип местоположения (фикс)."""

DIEBSTAHL_TYP = "Diebstahl"
"""Тип кражи (фикс)."""

WETTERBEDINGUNGEN = "nicht zutreffend"
"""Погодные условия (фикс)."""

RASSE = "Europäische"
"""Раса (фикс)."""

ANZAHL_DER_ZEUGEN = "0"
"""Количество свидетелей (фикс)."""

AUSGANGSVERFAHREN = ""
"""Исходная процедура (пусто)."""

ART_DER_EINREISE = ""
"""Тип въезда (пусто)."""

DATUM_BEENDET = ""
"""Дата окончания (пусто)."""

ZWEITNAME = ""
"""Второе имя (пусто)."""

FUEHRERSCHEINNUMMER = ""
"""Номер водительского удостоверения (пусто)."""

ARBEITGEBERNAME = ""
"""Работодатель (пусто)."""

GESCHAEFTSADRESSE = ""
"""Рабочий адрес (пусто)."""

ARBEITSNUMMER = ""
"""Рабочий телефон (пусто)."""

SERIENNUMMER = ""
"""Серийный номер товара (пусто)."""

VOM_BESITZER_ANGEGEBENE_NUM = ""
"""Указанный владельцем номер (пусто)."""


# ═══════════════════════════════════════════════════════════════
# ПОЛИЦЕЙСКИЕ
# ═══════════════════════════════════════════════════════════════

POLICE_OFFICERS: list[str] = [
    "Lukas Schneider",
    "Leon Fischer",
    "Jonas Weber",
    "Felix Wagner",
    "Maximilian Becker",
    "Paul Hoffmann",
    "Tim Schäfer",
    "Daniel Krüger",
    "Niklas Bauer",
    "Sebastian Wolf",
    "Tobias Neumann",
    "Florian Schwarz",
    "Alexander Richter",
    "Julian Zimmermann",
    "David Braun",
    "Moritz Hartmann",
    "Benjamin Schulz",
    "Erik Vogel",
    "Matthias Keller",
    "Simon Frank",
]
"""20 полицейских. Файл подписи каждого = f'{имя}.png'."""


# ═══════════════════════════════════════════════════════════════
# НОРМАЛИЗАЦИЯ ПРОВИНЦИЙ
# ═══════════════════════════════════════════════════════════════

def normalize_province(raw: str) -> str:
    """
    Нормализует название провинции для поиска в PROVINCE_ALIASES.

    Шаги:
      1. Замена умляутов: ä→ae, ö→oe, ü→ue, ß→ss.
      2. Удаление диакритики через NFKD (é → e).
      3. Lowercase.
      4. Удаление пробелов, дефисов, подчёркиваний.

    Примеры:
      'Nordrhein-Westfalen'        → 'nordrheinwestfalen'
      'Baden-Württemberg'          → 'badenwuerttemberg'
      'Mecklenburg-Vorpommern'     → 'mecklenburgvorpommern'
      'Polizeistern Niedersachsen' → 'polizeisternniedersachsen'
    """
    if not raw:
        return ""

    # Умляуты
    repl = {
        "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
        "Ä": "ae", "Ö": "oe", "Ü": "ue",
    }
    for k, v in repl.items():
        raw = raw.replace(k, v)

    # Диакритика
    raw = unicodedata.normalize("NFKD", raw)
    raw = "".join(c for c in raw if not unicodedata.combining(c))

    # Lowercase + удаление разделителей
    raw = raw.lower()
    raw = re.sub(r"[\s\-_]+", "", raw)

    return raw


def resolve_province_slug(raw: str) -> str:
    """
    Возвращает slug провинции по сырому названию.
    Если не распознано — FALLBACK_SLUG ('deutschland').
    """
    key = normalize_province(raw)
    return PROVINCE_ALIASES.get(key, FALLBACK_SLUG)


def get_province_display_name(slug: str) -> str:
    """
    Отображаемое название провинции по slug.
    Если slug неизвестен — возвращает сам slug.
    """
    return PROVINCE_NAMES.get(slug, slug)


# ═══════════════════════════════════════════════════════════════
# ВАЛИДАЦИЯ ФОРМАТА АДРЕСА ПОЛИЦЕЙСКОГО УЧАСТКА
# ═══════════════════════════════════════════════════════════════

def parse_police_address(raw: str) -> tuple[str, str, str, str, str] | None:
    """
    Парсит адрес полицейского участка.

    Формат (5 частей через запятую):
        улица дом, индекс, город, провинция, телефон

    Пример:
        'Hauptstraße 39, 47509, Rheurdt, Nordrhein-Westfalen, +49 2845 6688'

    Возвращает (street, zip, city, province, phone) или None.
    """
    if not raw:
        return None

    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 5:
        return None

    street, zip_code, city, province, phone = parts

    if not street or len(street) < 3:
        return None
    if not zip_code or not re.fullmatch(r"\d{4,5}", zip_code):
        return None
    if not city or len(city) < 2:
        return None
    if not province or len(province) < 2:
        return None
    if not phone or len(phone) < 5:
        return None

    return street, zip_code, city, province, phone

# ═══════════════════════════════════════════════════════════════
# НИДЕРЛАНДЫ
# ═══════════════════════════════════════════════════════════════

NL_POLICE_OFFICERS: list[str] = [
    "Daan de Vries",
    "Sem Jansen",
    "Lucas van den Berg",
    "Milan Bakker",
    "Thijs Visser",
    "Bram Smit",
    "Finn Meijer",
    "Levi de Boer",
    "Jesse Mulder",
    "Thomas Bos",
    "Ruben Vos",
    "Stijn Peters",
    "Lars Hendriks",
    "Niels Dekker",
    "Max van Dijk",
    "Tim Willems",
    "Sven Kuipers",
    "Julian Verhoeven",
    "Noah van Leeuwen",
    "Mats de Groot",
]
"""20 полицейских NL. Файл подписи каждого = f'{имя}.png'."""


# ─── Константы NL-полиса ───

NL_VOORKEURSCODE = "17NL"
"""Код происшествия (фикс)."""

NL_TYPE_WONING = "Illegale verrijking"
"""Тип жилья (фикс). В шаблоне опечатка 'lllegale' — здесь исправлено."""

NL_TANK_TYPE = "Diefstal van goederen"
"""Тип кражи (фикс). В шаблоне опечатка 'Dlefstal' — здесь исправлено."""

NL_ENTREE_MODE = "niet toepasbaar"
"""Режим входа (фикс)."""

NL_AANTAL_GETUIGEN = "0"
"""Количество свидетелей (фикс)."""

NL_TYPE_LOCATIE = "Woonhuis • Vrijstaand huis"
"""Тип локации (фикс)."""

NL_RASSE = "Europese"
"""Раса (фикс)."""

NL_ETHNICITEIT = "DEVENTER"
"""Этническая принадлежность (фикс). Уточнение: Deventer — это город, но так в шаблоне."""

NL_RESIDENT = "OWD"
"""Резидент (фикс)."""

NL_UITGANGSPROCEDURE = ""
"""Исходная процедура (пусто)."""

NL_DATUM_VOLTOOING = ""
"""Дата завершения (пусто)."""

NL_TWEEDE_NAAM = ""
"""Второе имя (пусто)."""

NL_RIJBEWIJSNUMMER = ""
"""Номер водительского удостоверения (пусто)."""

NL_TAKNUMMER = ""
"""Номер задачи (пусто)."""

NL_NAAM_WERKGEVER = ""
"""Работодатель (пусто)."""

NL_BEDRIJFSADRES = ""
"""Рабочий адрес (пусто)."""

NL_SERIELNUMMER = ""
"""Серийный номер товара (пусто)."""

NL_NUMMER_EIGENAAR = ""
"""Номер, указанный владельцем (пусто)."""


# ─── Парсер NL-адреса полицейского участка ───

def parse_police_address_nl(raw: str) -> tuple[str, str, str, str] | None:
    """
    Парсит адрес полицейского участка в Нидерландах.

    Формат (4 части через запятую):
        улица дом, индекс, город, телефон

    Пример:
        'Overkampweg 109, 3318 AP, Dordrecht, +31 900 8844'

    Возвращает (street, zip, city, phone) или None.
    """
    if not raw:
        return None

    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        return None

    street, zip_code, city, phone = parts

    if not street or len(street) < 3:
        return None
    if not zip_code or len(zip_code) < 4:
        return None
    if not city or len(city) < 2:
        return None
    if not phone or len(phone) < 5:
        return None

    return street, zip_code, city, phone