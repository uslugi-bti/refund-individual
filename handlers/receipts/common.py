"""
Общие утилиты для генерации чеков (Amazon DE и других магазинов).

Содержит:
  - Генераторы номеров: Bestellnummer, Rechnungsnummer,
    Zahlungsreferenznummer, ASIN.
  - Расчёт налогов: netto ↔ brutto.
  - Форматтеры: даты DE, цены €.
  - Парсер даты из пользовательского ввода (12.07.2026).
"""

from __future__ import annotations

import random
import re
import secrets
import string
from datetime import date, datetime


# ─── Константы ────────────────────────────────────────────────
VAT_RATE = 0.19                     # 19% — Германия
SHIPPING_RATE = 0.02                # 2% от нетто (если платная)
CURRENCY = "€"

GERMAN_MONTHS = {
    1: "Januar", 2: "Februar", 3: "März", 4: "April",
    5: "Mai", 6: "Juni", 7: "Juli", 8: "August",
    9: "September", 10: "Oktober", 11: "November", 12: "Dezember",
}

# ─── UAE (Amazon AE) ───
AE_VAT_PERCENT = 5
AE_VAT_RATE = AE_VAT_PERCENT / 100
AE_CURRENCY = "AED"

ENGLISH_MONTHS = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАТОРЫ НОМЕРОВ
# ═══════════════════════════════════════════════════════════════

def generate_bestellnummer() -> str:
    """
    Формат Amazon: XXX-XXXXXXX-XXXXXXX
    Пример: 304-5726347-0584307
    """
    return "{:03d}-{:07d}-{:07d}".format(
        random.randint(100, 999),
        random.randint(1_000_000, 9_999_999),
        random.randint(1_000_000, 9_999_999),
    )


def generate_rechnungsnummer() -> str:
    """
    Формат: DE + 2 цифры + ONEAE + 4 буквы.
    Пример: DE21ONEAEUI
    """
    digits = random.randint(10, 99)
    suffix = "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=4))
    return f"DE{digits:02d}ONEAE{suffix}"


def generate_zahlungsreferenz() -> str:
    """
    32-символьная hex-строка (как в оригинале).
    """
    return secrets.token_hex(16)

# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАТОРЫ НОМЕРОВ — AMAZON BE
# ═══════════════════════════════════════════════════════════════

def generate_referentie_id() -> str:
    """
    Referentie-ID betaling для Amazon BE.
    Формат: 20 символов base62 [A-Za-z0-9].
    Пример: 2YjVCp7wmue1FX2iJ3wo
    """
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choices(alphabet, k=20))


def generate_rechnungsnummer_be() -> str:
    """
    Factuurnummer для Amazon BE.
    Формат: LU + 5 base62-символов + VLAEUI.
    Пример: LU6U65VLAEUI
    """
    alphabet = string.ascii_uppercase + string.digits
    middle = "".join(random.choices(alphabet, k=5))
    return f"LU{middle}VLAEUI"

def generate_tax_invoice_number_ae(year: int | None = None) -> str:
    """
    Tax Invoice Number для Amazon AE.
    Формат: QTG-INV-AE-<год>-<7 цифр>.
    Пример: QTG-INV-AE-2023-4042911
    """
    if year is None:
        year = date.today().year
    number = random.randint(1_000_000, 9_999_999)
    return f"QTG-INV-AE-{year}-{number}"

# ─── Константы Amazon EU (Luxembourg) ───
BE_SELLER_VAT_AMAZON = "LU20260743"
"""Btw-nummer Amazon EU S.à r.l., Belgisch bijkantoor — фикс."""

BE_SELLER_NAME_AMAZON = "Amazon EU S.à r.l., Belgisch bijkantoor"
"""Название Amazon Belgium (если продавец = Amazon)."""

CA_PROVINCES: dict[str, dict[str, float]] = {
    "AB": {"name": "Alberta",                   "federal": 5.0,   "provincial": 0.0},
    "BC": {"name": "British Columbia",          "federal": 5.0,   "provincial": 7.0},
    "MB": {"name": "Manitoba",                  "federal": 5.0,   "provincial": 7.0},
    "NB": {"name": "New Brunswick",             "federal": 15.0,  "provincial": 0.0},
    "NL": {"name": "Newfoundland and Labrador", "federal": 15.0,  "provincial": 0.0},
    "NS": {"name": "Nova Scotia",               "federal": 15.0,  "provincial": 0.0},
    "NT": {"name": "Northwest Territories",     "federal": 5.0,   "provincial": 0.0},
    "NU": {"name": "Nunavut",                   "federal": 5.0,   "provincial": 0.0},
    "ON": {"name": "Ontario",                   "federal": 13.0,  "provincial": 0.0},
    "PE": {"name": "Prince Edward Island",      "federal": 15.0,  "provincial": 0.0},
    "QC": {"name": "Quebec",                    "federal": 5.0,   "provincial": 9.975},
    "SK": {"name": "Saskatchewan",              "federal": 5.0,   "provincial": 6.0},
    "YT": {"name": "Yukon",                     "federal": 5.0,   "provincial": 0.0},
}
"""Провинции Канады с налоговыми ставками (federal / provincial, %)."""

CAD_CURRENCY = "$"
"""Символ канадского доллара."""

def generate_shipment_number_ca() -> str:
    """
    Shipment # для Amazon CA.
    Формат: 14 цифр.
    Пример: 82751244883301
    """
    return "".join(random.choices(string.digits, k=14))


def generate_rechnungsnummer_ca() -> str:
    """
    Invoice # для Amazon CA.
    Формат: CA + 5 base62-символов + TACII.
    Пример: CA11P7HHTACII
    """
    alphabet = string.ascii_uppercase + string.digits
    middle = "".join(random.choices(alphabet, k=5))
    return f"CA{middle}TACII"

def generate_asin() -> str:
    """
    ASIN Amazon: B0 + 8 символов из [A-Z0-9].
    Пример: B09GYD9DMZ
    """
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "B0" + "".join(random.choices(alphabet, k=8))


def is_valid_asin(value: str) -> bool:
    """
    Проверяет формат ASIN: B0XXXXXXXX (всего 10 символов, начинается с B0).
    Допускаем и старые ISBN-10 (10 символов A-Z0-9) — для совместимости.
    """
    value = value.strip().upper()
    if len(value) == 10 and re.fullmatch(r"[A-Z0-9]{10}", value):
        return True
    return False


# ═══════════════════════════════════════════════════════════════
# НАЛОГИ И ИТОГИ
# ═══════════════════════════════════════════════════════════════

def netto_to_brutto(netto: float) -> float:
    """Netto → Brutto (с налогом)."""
    return round(netto * (1 + VAT_RATE), 2)


def brutto_to_netto(brutto: float) -> float:
    """Brutto → Netto (без налога)."""
    return round(brutto / (1 + VAT_RATE), 2)


def vat_amount(netto: float) -> float:
    """Сумма налога с netto."""
    return round(netto * VAT_RATE, 2)


def calculate_totals(
    unit_price: float,
    qty: int,
    *,
    price_is_brutto: bool = True,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги по чеку.

    :param unit_price: цена за единицу (по умолчанию с налогом)
    :param qty: количество
    :param price_is_brutto: если True — unit_price уже с налогом;
                            если False — без налога.
    :param shipping_paid: если True — считаем доставку 2% от нетто.
    :return: словарь с полями:
        unit_netto, unit_brutto,
        line_netto, line_brutto, line_vat,
        shipping_netto, shipping_brutto, shipping_vat,
        subtotal_netto, vat_total, grand_total
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    # ─── Приводим цену к netto/brutto ───
    if price_is_brutto:
        unit_brutto = round(unit_price, 2)
        unit_netto = brutto_to_netto(unit_brutto)
    else:
        unit_netto = round(unit_price, 2)
        unit_brutto = netto_to_brutto(unit_netto)

    line_netto = round(unit_netto * qty, 2)
    line_brutto = round(unit_brutto * qty, 2)
    line_vat = round(line_brutto - line_netto, 2)

    # ─── Доставка ───
    if shipping_paid:
        shipping_netto = round(line_netto * SHIPPING_RATE, 2)
        shipping_brutto = netto_to_brutto(shipping_netto)
        shipping_vat = round(shipping_brutto - shipping_netto, 2)
    else:
        shipping_netto = 0.0
        shipping_brutto = 0.0
        shipping_vat = 0.0

    subtotal_netto = round(line_netto + shipping_netto, 2)
    vat_total = round(line_vat + shipping_vat, 2)
    grand_total = round(subtotal_netto + vat_total, 2)

    return {
        "unit_netto": unit_netto,
        "unit_brutto": unit_brutto,
        "line_netto": line_netto,
        "line_brutto": line_brutto,
        "line_vat": line_vat,
        "shipping_netto": shipping_netto,
        "shipping_brutto": shipping_brutto,
        "shipping_vat": shipping_vat,
        "subtotal_netto": subtotal_netto,
        "vat_total": vat_total,
        "grand_total": grand_total,
    }

def calculate_totals_ca(
    unit_price: float,
    qty: int,
    *,
    taxes_enabled: bool,
    province_code: str | None = None,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека Amazon CA.

    Формулы (по ТЗ):
      ─ Товар:
          federal_tax_per_unit    = unit_price × federal_rate/100
          provincial_tax_per_unit = unit_price × provincial_rate/100
          item_subtotal_item      = (unit_price + federal + provincial) × qty

      ─ Доставка:
          shipping_netto          = unit_price × qty × 0.02  (если платная)
          federal_tax_shipping    = shipping_netto × federal_rate/100
          provincial_tax_shipping = shipping_netto × provincial_rate/100
          item_subtotal_shipping  = shipping_netto + federal + provincial

      ─ Invoice Subtotal = item_subtotal_item + item_subtotal_shipping

      ─ Блок внизу:
          item_subtotal_excl_tax  = invoice_subtotal − налоги_товара_qty − налоги_доставки
          federal_tax_total       = federal_товар × qty + federal_доставка
          provincial_tax_total    = provincial_товар × qty + provincial_доставка
          tax_subtotal            = federal_tax_total + provincial_tax_total

    :param unit_price: цена за единицу БЕЗ налога
    :param qty: количество
    :param taxes_enabled: включены ли налоги
    :param province_code: код провинции продавца (если налоги включены)
    :param shipping_paid: платная доставка (2%) или бесплатная
    :return: словарь с полями:
        unit_price, qty,
        federal_tax_per_unit, provincial_tax_per_unit,
        item_subtotal_item,
        shipping_netto,
        federal_tax_shipping, provincial_tax_shipping,
        item_subtotal_shipping,
        invoice_subtotal,
        item_subtotal_excl_tax,
        federal_tax_total, provincial_tax_total, tax_subtotal,
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    unit_price_r = round(unit_price, 2)

    # ─── Ставки ───
    if taxes_enabled:
        if province_code not in CA_PROVINCES:
            raise ValueError(f"Неизвестная провинция: {province_code}")
        federal_rate = CA_PROVINCES[province_code]["federal"]
        provincial_rate = CA_PROVINCES[province_code]["provincial"]
    else:
        federal_rate = 0.0
        provincial_rate = 0.0

    # ─── ТОВАР ───
    federal_tax_per_unit = round(unit_price_r * federal_rate / 100, 2)
    provincial_tax_per_unit = round(unit_price_r * provincial_rate / 100, 2)

    item_subtotal_item = round(
        (unit_price_r + federal_tax_per_unit + provincial_tax_per_unit) * qty,
        2,
    )

    # ─── ДОСТАВКА ───
    if shipping_paid:
        shipping_netto = round(unit_price_r * qty * 0.02, 2)
    else:
        shipping_netto = 0.0

    federal_tax_shipping = round(shipping_netto * federal_rate / 100, 2)
    provincial_tax_shipping = round(shipping_netto * provincial_rate / 100, 2)

    item_subtotal_shipping = round(
        shipping_netto + federal_tax_shipping + provincial_tax_shipping,
        2,
    )

    # ─── ИТОГИ ───
    invoice_subtotal = round(item_subtotal_item + item_subtotal_shipping, 2)

    # ─── Блок внизу ───
    item_subtotal_excl_tax = round(
        invoice_subtotal
        - federal_tax_per_unit * qty
        - federal_tax_shipping
        - provincial_tax_per_unit * qty
        - provincial_tax_shipping,
        2,
    )

    federal_tax_total = round(federal_tax_per_unit * qty + federal_tax_shipping, 2)
    provincial_tax_total = round(provincial_tax_per_unit * qty + provincial_tax_shipping, 2)
    tax_subtotal = round(federal_tax_total + provincial_tax_total, 2)

    return {
        "unit_price": unit_price_r,
        "qty": qty,

        # Товар
        "federal_tax_per_unit": federal_tax_per_unit,
        "provincial_tax_per_unit": provincial_tax_per_unit,
        "item_subtotal_item": item_subtotal_item,

        # Доставка
        "shipping_netto": shipping_netto,
        "federal_tax_shipping": federal_tax_shipping,
        "provincial_tax_shipping": provincial_tax_shipping,
        "item_subtotal_shipping": item_subtotal_shipping,

        # Итоги
        "invoice_subtotal": invoice_subtotal,
        "item_subtotal_excl_tax": item_subtotal_excl_tax,
        "federal_tax_total": federal_tax_total,
        "provincial_tax_total": provincial_tax_total,
        "tax_subtotal": tax_subtotal,
    }

def format_euro(amount: float) -> str:
    """
    276.47 → '276,47 €'
    1234.5 → '1.234,50 €'
    """
    s = f"{amount:,.2f}"                    # '1,234.50'
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} {CURRENCY}"


def format_date_long(d: date) -> str:
    """
    date(2026, 7, 12) → '12 Juli 2026'
    """
    return f"{d.day} {GERMAN_MONTHS[d.month]} {d.year}"


def format_date_short(d: date) -> str:
    """
    date(2026, 7, 12) → '12.07.2026'
    """
    return d.strftime("%d.%m.%Y")

def format_date_be(d: date) -> str:
    """
    date(2026, 2, 11) → '11-02-2026' (BE-формат, DD-MM-YYYY).
    """
    return d.strftime("%d-%m-%Y")

def format_date_ca(d: date) -> str:
    """
    date(2021, 10, 24) → '24 October 2021' (CA-формат).
    """
    return f"{d.day} {ENGLISH_MONTHS[d.month]} {d.year}"


def format_currency_cad(amount: float) -> str:
    """
    89.4 → '$89.40'
    """
    return f"${amount:.2f}"

def format_date_ae(d: date) -> str:
    """
    date(2023, 3, 7) → '07 March 2023' (AE-формат, DD Month YYYY).
    """
    return f"{d.day:02d} {ENGLISH_MONTHS[d.month]} {d.year}"


def format_aed(amount: float) -> str:
    """
    13.68 → 'AED 13.68'
    """
    return f"{AE_CURRENCY} {amount:.2f}"

# ═══════════════════════════════════════════════════════════════
# ПАРСЕР ДАТЫ
# ═══════════════════════════════════════════════════════════════

_DATE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")


def parse_german_date(value: str) -> date | None:
    """
    Парсит строку 'DD.MM.YYYY'.
    Возвращает date или None, если формат неверный / дата не существует.
    """
    value = value.strip()
    m = _DATE_RE.match(value)
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None

_CA_ZIP_RE = re.compile(r"^[A-Z]\d[A-Z]\s?\d[A-Z]\d$")


def is_valid_ca_zip(value: str) -> bool:
    """
    Проверяет формат канадского почтового индекса.
    Формат: A1A 1A1 (пробел необязателен).
    """
    return bool(_CA_ZIP_RE.match(value.strip().upper()))

def generate_ca_gst_hst() -> str:
    """
    Генерирует GST/HST номер.
    Формат: GST/HST # {5 цифр} {4 цифры} RT0001
    Пример: GST/HST # 85730 5932 RT0001
    """
    part1 = "".join(random.choices(string.digits, k=5))
    part2 = "".join(random.choices(string.digits, k=4))
    return f"{part1} {part2} RT0001"


def generate_ca_pst(province_code: str) -> str:
    """
    Генерирует Provincial Tax номер (PST/RST/QST) для провинции.
    Возвращает пустую строку, если в провинции нет provincial-налога.

    Форматы по провинциям:
      BC → PST # PST-XXXX-XXXX
      MB → RST # XXXXXXXX
      QC → QST # XXXXXXXXXX TQ0001
      SK → PST # XXXXXXX
      остальные (AB, NT, NU, YT, NB, NL, NS, ON, PE) → ""
    """
    # PST/RST/QST есть только в провинциях с provincial > 0
    if province_code not in CA_PROVINCES:
        return ""
    if CA_PROVINCES[province_code]["provincial"] == 0:
        return ""

    if province_code == "BC":
        p1 = "".join(random.choices(string.digits, k=4))
        p2 = "".join(random.choices(string.digits, k=4))
        return f"PST-{p1}-{p2}"
    if province_code == "MB":
        digits = "".join(random.choices(string.digits, k=8))
        return f"{digits}"
    if province_code == "QC":
        digits = "".join(random.choices(string.digits, k=10))
        return f"{digits} TQ0001"
    if province_code == "SK":
        digits = "".join(random.choices(string.digits, k=7))
        return f"{digits}"

    return ""

_CA_PROVINCE_BY_NAME: dict[str, str] = {
    v["name"].lower(): k for k, v in CA_PROVINCES.items()
}


def resolve_ca_province(raw: str) -> str | None:
    """
    Принимает либо 2-буквенный код ('ON', 'bc'),
    либо полное название ('Ontario', 'British Columbia').

    Возвращает код провинции ('ON') или None.
    """
    if not raw:
        return None
    s = raw.strip()

    # Код?
    code = s.upper()
    if code in CA_PROVINCES:
        return code

    # Полное название?
    name_key = s.lower()
    if name_key in _CA_PROVINCE_BY_NAME:
        return _CA_PROVINCE_BY_NAME[name_key]

    # Мягкий поиск: если название частично совпадает (e.g. 'british columbia, canada')
    for name_lower, c in _CA_PROVINCE_BY_NAME.items():
        if name_lower in name_key:
            return c

    return None


def extract_ca_province_from_text(text: str) -> str | None:
    """
    Ищет в произвольном тексте упоминание провинции Канады:
    либо 2-буквенный код, либо полное название.

    Возвращает код провинции ('ON') или None.
    """
    if not text:
        return None

    upper = text.upper()

    # Сначала ищем 2-буквенные коды как отдельные токены
    for token in re.findall(r"\b([A-Z]{2})\b", upper):
        if token in CA_PROVINCES:
            return token

    # Потом — полные названия (case-insensitive)
    lower = text.lower()
    for name_lower, c in _CA_PROVINCE_BY_NAME.items():
        if name_lower in lower:
            return c

    return None

IE_VAT_PERCENT = 23
IE_VAT_RATE = IE_VAT_PERCENT / 100


def generate_rechnungsnummer_ie() -> str:
    """
    Invoice # для Amazon IE.
    Формат: IE + 5 base62-символов + AEUD.
    Пример: IE62WI7JAEUD
    """
    alphabet = string.ascii_uppercase + string.digits
    middle = "".join(random.choices(alphabet, k=5))
    return f"IE{middle}AEUD"


def format_date_ie(d: date) -> str:
    """
    date(2026, 2, 19) → '19.02.2026' (IE-формат).
    """
    return d.strftime("%d.%m.%Y")


# ─── Ирландский Eircode ───
_IE_EIRCODE_RE = re.compile(r"^[A-Z]\d{2}\s?[A-Z0-9]{4}$")


def is_valid_eircode(value: str) -> bool:
    """
    Проверяет формат ирландского Eircode.
    Формат: D07 KFH5 (пробел необязателен).
    """
    return bool(_IE_EIRCODE_RE.match(value.strip().upper()))


def calculate_totals_ie(
    unit_price: float,
    qty: int,
    *,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека Amazon IE с VAT 23%.

    :param unit_price: цена за единицу БЕЗ налога (excl. VAT)
    :param qty: количество
    :param shipping_paid: если True — считаем доставку 2% от нетто
    :return: словарь с полями:
        unit_netto, unit_brutto,
        line_netto, line_brutto, line_vat,
        shipping_netto, shipping_brutto, shipping_vat,
        subtotal_netto, vat_total, grand_total
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    unit_netto = round(unit_price, 2)
    unit_brutto = round(unit_netto * (1 + IE_VAT_RATE), 2)

    line_netto = round(unit_netto * qty, 2)
    line_brutto = round(unit_brutto * qty, 2)
    line_vat = round(line_brutto - line_netto, 2)

    if shipping_paid:
        shipping_netto = round(line_netto * 0.02, 2)
        shipping_brutto = round(shipping_netto * (1 + IE_VAT_RATE), 2)
        shipping_vat = round(shipping_brutto - shipping_netto, 2)
    else:
        shipping_netto = 0.0
        shipping_brutto = 0.0
        shipping_vat = 0.0

    subtotal_netto = round(line_netto + shipping_netto, 2)
    vat_total = round(line_vat + shipping_vat, 2)
    grand_total = round(subtotal_netto + vat_total, 2)

    return {
        "unit_netto": unit_netto,
        "unit_brutto": unit_brutto,
        "line_netto": line_netto,
        "line_brutto": line_brutto,
        "line_vat": line_vat,
        "shipping_netto": shipping_netto,
        "shipping_brutto": shipping_brutto,
        "shipping_vat": shipping_vat,
        "subtotal_netto": subtotal_netto,
        "vat_total": vat_total,
        "grand_total": grand_total,
    }

SE_VAT_PERCENT = 25
SE_VAT_RATE = SE_VAT_PERCENT / 100
SE_CURRENCY = "kr"

SWEDISH_MONTHS = {
    1: "januari", 2: "februari", 3: "mars", 4: "april",
    5: "maj", 6: "juni", 7: "juli", 8: "augusti",
    9: "september", 10: "oktober", 11: "november", 12: "december",
}

# ─── Фикс-константы Amazon Sweden ───
SE_SELLER_NAME_AMAZON = "Amazon EU S.à r.l., Sverige Filial"
SE_SELLER_VAT_AMAZON = "SE516412220101"
SE_SELLER_STREET_AMAZON = "Malmskillnadsgatan 36"
SE_SELLER_CITY_AMAZON = "111 57 Stockholm"
SE_SELLER_COUNTRY_AMAZON = "Sverige"


def generate_referens_id_se() -> str:
    """
    Referens-ID för betalning для Amazon SE.
    Формат: 20 символов base62 [A-Za-z0-9].
    Пример: AfJOaqSaUN5TblssQlme
    """
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choices(alphabet, k=20))


def generate_fakturanummer_se() -> str:
    """
    Fakturanr для Amazon SE.
    Формат: SE + 5 base62-символов + AEUI.
    Пример: SE67WEJAEUI
    """
    alphabet = string.ascii_uppercase + string.digits
    middle = "".join(random.choices(alphabet, k=5))
    return f"SE{middle}AEUI"


def format_sek(amount: float) -> str:
    """
    Форматирует сумму в шведских кронах.
    22.9    → '22,90 kr'
    1234.5  → '1 234,50 kr'
    18.32   → '18,32 kr'
    """
    s = f"{amount:,.2f}"                        # '1,234.50'
    s = s.replace(",", " ").replace(".", ",")   # '1 234,50'
    return f"{s} {SE_CURRENCY}"


def format_date_se(d: date) -> str:
    """
    date(2026, 2, 10) → '10 februari 2026'
    """
    return f"{d.day} {SWEDISH_MONTHS[d.month]} {d.year}"


def is_valid_se_zip(value: str) -> bool:
    """
    Проверяет формат шведского почтового индекса (postnummer).
    Формат: 5 цифр (опционально пробел после 3-й).
    Примеры: 12060, 111 57
    """
    cleaned = value.strip().replace(" ", "")
    return bool(re.fullmatch(r"\d{5}", cleaned))


def is_valid_se_vat(value: str) -> bool:
    """
    Проверяет формат шведского momsnummer (VAT-ID).
    Формат: SE + 12 цифр.
    Пример: SE516412220101
    """
    return bool(re.fullmatch(r"SE\d{12}", value.strip().upper().replace(" ", "")))


def calculate_totals_se(
    unit_price: float,
    qty: int,
    *,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека Amazon SE с VAT 25%.

    :param unit_price: цена за единицу БЕЗ налога (exkl. moms)
    :param qty: количество
    :param shipping_paid: если True — считаем доставку 2% от нетто
    :return: словарь с полями как в calculate_totals:
        unit_netto, unit_brutto,
        line_netto, line_brutto, line_vat,
        shipping_netto, shipping_brutto, shipping_vat,
        subtotal_netto, vat_total, grand_total
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    # В Швеции юзер вводит цену БЕЗ налога (exkl. moms)
    unit_netto = round(unit_price, 2)
    unit_brutto = round(unit_netto * (1 + SE_VAT_RATE), 2)

    line_netto = round(unit_netto * qty, 2)
    line_brutto = round(unit_brutto * qty, 2)
    line_vat = round(line_brutto - line_netto, 2)

    if shipping_paid:
        shipping_netto = round(line_netto * 0.02, 2)
        shipping_brutto = round(shipping_netto * (1 + SE_VAT_RATE), 2)
        shipping_vat = round(shipping_brutto - shipping_netto, 2)
    else:
        shipping_netto = 0.0
        shipping_brutto = 0.0
        shipping_vat = 0.0

    subtotal_netto = round(line_netto + shipping_netto, 2)
    vat_total = round(line_vat + shipping_vat, 2)
    grand_total = round(subtotal_netto + vat_total, 2)

    return {
        "unit_netto": unit_netto,
        "unit_brutto": unit_brutto,
        "line_netto": line_netto,
        "line_brutto": line_brutto,
        "line_vat": line_vat,
        "shipping_netto": shipping_netto,
        "shipping_brutto": shipping_brutto,
        "shipping_vat": shipping_vat,
        "subtotal_netto": subtotal_netto,
        "vat_total": vat_total,
        "grand_total": grand_total,
    }

ES_VAT_RATES: dict[str, float] = {
    "4": 4.0,
    "10": 10.0,
    "21": 21.0,
}
"""Доступные ставки IVA в Испании: 4% (superreducido), 10% (reducido), 21% (general)."""

ES_CURRENCY = "€"

SPANISH_MONTHS = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
    5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
    9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}

# ─── Фикс-константы Amazon Spain ───
ES_SELLER_NAME_AMAZON = "Amazon EU S.à r.l., Sucursal en España"
ES_SELLER_VAT_AMAZON = "ESW0184081H"
ES_SELLER_STREET_AMAZON = "Calle de Ramírez de Prado 5"
ES_SELLER_CITY_AMAZON = "28045 Madrid"
ES_SELLER_COUNTRY_AMAZON = "España"


def generate_referencia_pago_es() -> str:
    """
    Nº de referencia de pago для Amazon ES.
    Формат: 20 символов base62 [A-Za-z0-9].
    Пример: 7SMrZBiQQdBIuTERbGJq
    """
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choices(alphabet, k=20))


def generate_numero_documento_es() -> str:
    """
    Número del documento для Amazon ES.
    Формат: ES + 5 base62-символов + AEUS.
    Пример: ES8XC178AEUS
    """
    alphabet = string.ascii_uppercase + string.digits
    middle = "".join(random.choices(alphabet, k=5))
    return f"ES{middle}AEUS"


def format_euro_es(amount: float) -> str:
    """
    Форматирует сумму в евро (испанский формат).
    1.69    → '1,69 €'
    1234.5  → '1.234,50 €'
    10      → '10,00 €'
    """
    s = f"{amount:,.2f}"                        # '1,234.50'
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")  # '1.234,50'
    return f"{s} {ES_CURRENCY}"


def format_date_es(d: date) -> str:
    """
    date(2026, 5, 26) → '26 mayo 2026'
    """
    return f"{d.day} {SPANISH_MONTHS[d.month]} {d.year}"


def is_valid_es_zip(value: str) -> bool:
    """
    Проверяет формат испанского почтового индекса (código postal).
    Формат: 5 цифр.
    Пример: 48014
    """
    return bool(re.fullmatch(r"\d{5}", value.strip()))


def is_valid_es_vat(value: str) -> bool:
    """
    Проверяет формат испанского NIF/IVA.
    Формат: ES + буква + 8 символов (буквы/цифры).
    Пример: ESW0184081H
    """
    cleaned = value.strip().upper().replace(" ", "")
    return bool(re.fullmatch(r"ES[A-Z]\d{7}[A-Z0-9]", cleaned))


def calculate_totals_es(
    unit_price: float,
    qty: int,
    *,
    vat_percent: float,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека Amazon ES.

    ВАЖНО: в Испании юзер вводит цену БЕЗ IVA (колонка "P. Unitario IVA excluido").

    :param unit_price: цена за единицу БЕЗ налога (IVA excluido)
    :param qty: количество
    :param vat_percent: ставка IVA в процентах (4 / 10 / 21)
    :param shipping_paid: если True — считаем доставку 2% от нетто
    :return: словарь как в calculate_totals
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")
    if vat_percent <= 0 or vat_percent > 100:
        raise ValueError(f"Некорректная ставка IVA: {vat_percent}")

    vat_rate = vat_percent / 100.0

    unit_netto = round(unit_price, 2)
    unit_brutto = round(unit_netto * (1 + vat_rate), 2)

    line_netto = round(unit_netto * qty, 2)
    line_brutto = round(unit_brutto * qty, 2)
    line_vat = round(line_brutto - line_netto, 2)

    if shipping_paid:
        shipping_netto = round(line_netto * 0.02, 2)
        shipping_brutto = round(shipping_netto * (1 + vat_rate), 2)
        shipping_vat = round(shipping_brutto - shipping_netto, 2)
    else:
        shipping_netto = 0.0
        shipping_brutto = 0.0
        shipping_vat = 0.0

    subtotal_netto = round(line_netto + shipping_netto, 2)
    vat_total = round(line_vat + shipping_vat, 2)
    grand_total = round(subtotal_netto + vat_total, 2)

    return {
        "unit_netto": unit_netto,
        "unit_brutto": unit_brutto,
        "line_netto": line_netto,
        "line_brutto": line_brutto,
        "line_vat": line_vat,
        "shipping_netto": shipping_netto,
        "shipping_brutto": shipping_brutto,
        "shipping_vat": shipping_vat,
        "subtotal_netto": subtotal_netto,
        "vat_total": vat_total,
        "grand_total": grand_total,
    }

GB_VAT_RATES: dict[str, float] = {
    "0": 0.0,
    "5": 5.0,
    "20": 20.0,
}
"""Доступные ставки VAT в Великобритании:
   • 0%  — zero-rated (книги, детская одежда, большинство продуктов)
   • 5%  — reduced (энергия для дома, детские автокресла)
   • 20% — standard (большинство товаров)
"""

GB_CURRENCY = "£"
"""Символ фунта стерлингов. В UK ставится ПЕРЕД суммой, без пробела: £303.20"""

ENGLISH_MONTHS_GB = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}
"""Месяцы на английском. (Дублирует ENGLISH_MONTHS, но оставлен для
консистентности именования — чтобы при рефакторинге было очевидно,
что это GB-специфичная константа.)"""

# ─── Фикс-константы Amazon UK ───
GB_SELLER_NAME_AMAZON = "Amazon EU S.à r.l., UK Branch"
GB_SELLER_VAT_AMAZON = "DE727275821"
GB_SELLER_STREET_AMAZON = "1 Principal Place, Worship Street"
GB_SELLER_CITY_AMAZON = "London"
GB_SELLER_ZIP_AMAZON = "EC2A 2FA"
GB_SELLER_COUNTRY_AMAZON = "United Kingdom"


def generate_payment_reference_gb() -> str:
    """
    Payment reference ID для Amazon UK.
    Формат: 12 символов base62 [A-Z0-9] (заглавные + цифры).
    Пример: 35YIWFHLKWT3
    """
    alphabet = string.ascii_uppercase + string.digits
    return "".join(random.choices(alphabet, k=12))


def generate_invoice_number_gb() -> str:
    """
    Invoice # для Amazon UK.
    Формат: DE + 5 base62-символов + 2AU.
    Пример: DE22RH7AB32AU
    """
    alphabet = string.ascii_uppercase + string.digits
    middle = "".join(random.choices(alphabet, k=5))
    return f"DE{middle}2AU"


def format_gbp(amount: float) -> str:
    """
    Форматирует сумму в GBP (британский формат).
    303.20   → '£303.20'
    1234.5   → '£1,234.50'
    3.99     → '£3.99'
    382.99   → '£382.99'
    """
    s = f"{amount:,.2f}"  # '1,234.50'
    return f"{GB_CURRENCY}{s}"


def format_date_gb(d: date) -> str:
    """
    date(2026, 2, 22) → '22 February 2026'
    (Идентично формату CA — но оставлено отдельной функцией
     для читаемости и возможности правок без влияния на CA.)
    """
    return f"{d.day} {ENGLISH_MONTHS_GB[d.month]} {d.year}"


def is_valid_gb_postcode(value: str) -> bool:
    """
    Проверяет формат британского почтового индекса (postcode).
    Формат: 2 буквы + 1-2 цифры + опциональная буква + пробел + 1 цифра + 2 буквы.
    Примеры: SW17 0JH, EC2A 2FA, M1 1AE, B33 8TH, CR2 6XH, DN55 1PT
    """
    cleaned = value.strip().upper()
    # Основной паттерн UK postcode (упрощённый, но покрывает 99% случаев)
    pattern = r"^[A-Z]{1,2}\d{1,2}[A-Z]?\s?\d[A-Z]{2}$"
    return bool(re.fullmatch(pattern, cleaned))


def is_valid_gb_vat(value: str) -> bool:
    """
    Проверяет формат VAT # у Amazon UK.
    Amazon UK использует немецкий VAT: DE + 9 цифр.
    Пример: DE727275821
    """
    cleaned = value.strip().upper().replace(" ", "")
    return bool(re.fullmatch(r"DE\d{9}", cleaned))


def calculate_totals_gb(
    unit_price: float,
    qty: int,
    *,
    vat_percent: float = 20.0,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека Amazon UK.

    :param unit_price: цена за единицу БЕЗ VAT (excl. VAT)
    :param qty: количество
    :param vat_percent: ставка VAT (0 / 5 / 20)
    :param shipping_paid: если True — считаем доставку 2% от нетто
    :return: словарь как в calculate_totals
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")
    if vat_percent < 0 or vat_percent > 100:
        raise ValueError(f"Некорректная ставка VAT: {vat_percent}")

    vat_rate = vat_percent / 100.0

    unit_netto = round(unit_price, 2)
    unit_brutto = round(unit_netto * (1 + vat_rate), 2)

    line_netto = round(unit_netto * qty, 2)
    line_brutto = round(unit_brutto * qty, 2)
    line_vat = round(line_brutto - line_netto, 2)

    if shipping_paid:
        shipping_netto = round(line_netto * 0.02, 2)
        shipping_brutto = round(shipping_netto * (1 + vat_rate), 2)
        shipping_vat = round(shipping_brutto - shipping_netto, 2)
    else:
        shipping_netto = 0.0
        shipping_brutto = 0.0
        shipping_vat = 0.0

    subtotal_netto = round(line_netto + shipping_netto, 2)
    vat_total = round(line_vat + shipping_vat, 2)
    grand_total = round(subtotal_netto + vat_total, 2)

    return {
        "unit_netto": unit_netto,
        "unit_brutto": unit_brutto,
        "line_netto": line_netto,
        "line_brutto": line_brutto,
        "line_vat": line_vat,
        "shipping_netto": shipping_netto,
        "shipping_brutto": shipping_brutto,
        "shipping_vat": shipping_vat,
        "subtotal_netto": subtotal_netto,
        "vat_total": vat_total,
        "grand_total": grand_total,
    }

MM_VAT_PERCENT = 19
MM_VAT_RATE = MM_VAT_PERCENT / 100
MM_CURRENCY = "EUR"

# ─── Способы оплаты (Zahlfort / Lieferart) ───
MM_PAYMENT_METHODS: dict[str, str] = {
    "nachnahme": "Nachnahme",
    "rechnung": "Rechnung",
    "vorkasse": "Vorkasse",
    "kreditkarte": "Kreditkarte",
    "paypal": "PayPal",
    "barzahlung": "Barzahlung",
}
"""Словарь: код → человекочитаемое название способа оплаты."""


def generate_mediamarkt_order_number() -> str:
    """
    Bestell-Nr для MediaMarkt DE.
    Формат: 8 цифр.
    Пример: 55467329
    """
    return "".join(random.choices(string.digits, k=8))


def generate_mediamarkt_invoice_number() -> str:
    """
    Rechnungs-Nr для MediaMarkt DE.
    Формат: 10 цифр.
    Пример: 6020545753
    """
    return "".join(random.choices(string.digits, k=10))


def generate_mediamarkt_article_number() -> str:
    """
    Artikelnummer для MediaMarkt DE (запасной вариант, если юзер не знает).
    Формат: 7 цифр.
    Пример: 4826629
    """
    return "".join(random.choices(string.digits, k=7))


def generate_mediamarkt_serial_number() -> str:
    """
    Серийный номер (SN) товара — запасной генератор.
    Формат: ACN + 2 hex + 1 буква + 8 цифр.
    Пример: ACN02C0F25300732
    """
    prefix = "ACN"
    hex_part = "".join(random.choices("0123456789ABCDEF", k=2))
    letter = random.choice(string.ascii_uppercase)
    digits = "".join(random.choices(string.digits, k=8))
    return f"{prefix}{hex_part}{letter}{digits}"


def generate_german_phone() -> str:
    """
    Генерирует случайный немецкий мобильный номер.
    Формат: +49 1XX XXXXXXX (11 цифр после +49).
    Пример: +49 151 48884457
    """
    # Немецкие мобильные префиксы: 150, 151, 152, 155, 157, 159, 160, 162, 163,
    # 170, 171, 172, 173, 174, 175, 176, 177, 178, 179
    prefixes = [
        "150", "151", "152", "155", "157", "159",
        "160", "162", "163", "170", "171", "172",
        "173", "174", "175", "176", "177", "178", "179",
    ]
    prefix = random.choice(prefixes)
    rest = "".join(random.choices(string.digits, k=7))
    return f"+49 {prefix} {rest}"


def format_date_mediamarkt(d: date) -> str:
    """
    date(2026, 3, 8) → '08.03.2026' (немецкий формат ДД.ММ.ГГГГ).
    """
    return d.strftime("%d.%m.%Y")


def format_eur_mediamarkt(amount: float) -> str:
    """
    Форматирует сумму в EUR (немецкий формат).
    1749.0   → '1749,00 EUR'
    1234.5   → '1.234,50 EUR'
    1749.00  → '1749,00 EUR'
    """
    s = f"{amount:,.2f}"                        # '1,749.00'
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")  # '1.749,00'
    return f"{s} {MM_CURRENCY}"


def calculate_totals_mediamarkt(
    unit_price: float,
    qty: int,
    *,
    discount_percent: float = 0.0,
) -> dict[str, float]:
    """
    Считает итоги для чека MediaMarkt DE.

    :param unit_price: цена за единицу (БРУТТО, с MwSt 19%)
    :param qty: количество
    :param discount_percent: скидка в процентах (поле "Preisnachlass aus Aktion")
    :return: словарь с полями:
        unit_brutto, unit_netto, line_brutto, line_netto,
        line_vat, discount_amount, total_brutto, total_netto,
        vat_total, grand_total
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")
    if discount_percent < 0 or discount_percent >= 100:
        raise ValueError("discount_percent должен быть в [0, 100)")

    unit_brutto = round(unit_price, 2)
    line_brutto = round(unit_brutto * qty, 2)

    # ─── Скидка (Preisnachlass) ───
    if discount_percent > 0:
        discount_amount = round(line_brutto * discount_percent / 100, 2)
    else:
        discount_amount = 0.0

    total_brutto = round(line_brutto - discount_amount, 2)

    # ─── Netto / VAT (из брутто) ───
    unit_netto = round(unit_brutto / (1 + MM_VAT_RATE), 2)
    total_netto = round(total_brutto / (1 + MM_VAT_RATE), 2)
    vat_total = round(total_brutto - total_netto, 2)

    return {
        "unit_brutto": unit_brutto,
        "unit_netto": unit_netto,
        "line_brutto": line_brutto,
        "line_netto": round(line_brutto / (1 + MM_VAT_RATE), 2),
        "line_vat": round(line_brutto - line_brutto / (1 + MM_VAT_RATE), 2),
        "discount_amount": discount_amount,
        "total_brutto": total_brutto,
        "total_netto": total_netto,
        "vat_total": vat_total,
        "grand_total": total_brutto,
    }

MM_NL_VAT_PERCENT = 21
MM_NL_VAT_RATE = MM_NL_VAT_PERCENT / 100
MM_NL_CURRENCY = "EUR"

# ─── Способы оплаты (Betaalwijze) ───
MM_NL_PAYMENT_METHODS: dict[str, str] = {
    "online": "Online betaling",
    "ideal": "iDEAL",
    "creditcard": "Creditcard",
    "paypal": "PayPal",
    "achteraf": "Achteraf betalen",
    "rekening": "Rekening",
}
"""Словарь: код → человекочитаемое название способа оплаты (NL)."""

# ─── Фикс-константы MM Online Nederland ───
MM_NL_SELLER_NAME = "MM Online Nederland"
MM_NL_SELLER_STREET = "Wilhelminakade 161"
MM_NL_SELLER_CITY = "Rotterdam"
MM_NL_SELLER_ZIP = "3072 AP"
MM_NL_SELLER_COUNTRY = "NL"
MM_NL_SELLER_PHONE = "010 808 2207"
MM_NL_SELLER_KVK = "24471203"
MM_NL_SELLER_VAT = "NL821222296B01"
MM_NL_BEZORWIJZE = "Bezorging aan huis"
"""Способ доставки (фикс — Bezorging aan huis, доставка на дом)."""


def generate_mediamarkt_nl_factuurnummer() -> str:
    """
    Factuurnummer для MediaMarkt NL.
    Формат: 10 цифр.
    Пример: 8104161481
    """
    return "".join(random.choices(string.digits, k=10))


def generate_mediamarkt_nl_bestelnummer() -> str:
    """
    Bestelnummer для MediaMarkt NL.
    Формат: 9 цифр.
    Пример: 282054343
    """
    return "".join(random.choices(string.digits, k=9))


def generate_mediamarkt_nl_liefernummer(bestelnummer: str) -> str:
    """
    Liefernummer = Bestelnummer + "_1".
    Пример: 282054343_1
    """
    return f"{bestelnummer}_1"


def format_date_mediamarkt_nl(d: date) -> str:
    """
    date(2025, 11, 6) → '06.11.2025' (голландский формат ДД.ММ.ГГГГ).
    """
    return d.strftime("%d.%m.%Y")


def format_date_iso(d: date) -> str:
    """
    date(2025, 11, 6) → '2025-11-06' (ISO-формат, для QR-кода).
    """
    return d.strftime("%Y-%m-%d")


def format_eur_nl(amount: float) -> str:
    """
    Форматирует сумму в EUR (голландский формат — как немецкий).
    1479.0   → '1.479,00 EUR'
    1234.5   → '1.234,50 EUR'
    1222.31  → '1.222,31 EUR'
    """
    s = f"{amount:,.2f}"                        # '1,479.00'
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")  # '1.479,00'
    return f"{s} {MM_NL_CURRENCY}"


def is_valid_nl_zip(value: str) -> bool:
    """
    Проверяет формат голландского почтового индекса.
    В шаблоне используется просто 4 цифры: 3133.
    Формат: 4 цифры (опционально + 2 буквы).
    Примеры: 3133, 1234 AB
    """
    cleaned = value.strip().upper().replace(" ", "")
    return bool(re.fullmatch(r"\d{4}[A-Z]{0,2}", cleaned))


def calculate_totals_mediamarkt_nl(
    unit_price: float,
    qty: int,
) -> dict[str, float]:
    """
    Считает итоги для чека MediaMarkt NL.

    В шаблоне:
      • Stuksprijs = цена за единицу БРУТТО (с BTW 21%)
      • Totaal = qty × Stuksprijs (брутто)
      • BTW-grondslag = сумма без BTW (netto)
      • BTW-bedrag = сумма BTW

    :param unit_price: цена за единицу БРУТТО (с BTW 21%)
    :param qty: количество
    :return: словарь с полями:
        unit_brutto, unit_netto,
        line_brutto, line_netto, line_vat,
        grand_total
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    unit_brutto = round(unit_price, 2)
    line_brutto = round(unit_brutto * qty, 2)

    # Netto и VAT из брутто
    line_netto = round(line_brutto / (1 + MM_NL_VAT_RATE), 2)
    line_vat = round(line_brutto - line_netto, 2)

    unit_netto = round(unit_brutto / (1 + MM_NL_VAT_RATE), 2)

    return {
        "unit_brutto": unit_brutto,
        "unit_netto": unit_netto,
        "line_brutto": line_brutto,
        "line_netto": line_netto,
        "line_vat": line_vat,
        "grand_total": line_brutto,
    }


# ═══════════════════════════════════════════════════════════════
# SATURN DE
# ═══════════════════════════════════════════════════════════════

SATURN_VAT_PERCENT = 19
SATURN_VAT_RATE = SATURN_VAT_PERCENT / 100
SATURN_CURRENCY = "EUR"


def generate_saturn_order_number() -> str:
    """
    Bestell-Nr для Saturn DE.
    Формат: 8 цифр.
    Пример: 60337794
    """
    return "".join(random.choices(string.digits, k=8))


def generate_saturn_invoice_number() -> str:
    """
    Rechnungs-Nr для Saturn DE.
    Формат: 10 цифр.
    Пример: 4208375733
    """
    return "".join(random.choices(string.digits, k=10))


def format_eur_saturn(amount: float) -> str:
    """
    Форматирует сумму в EUR (немецкий формат).
    1488.0   → '1488,00 EUR'
    1234.5   → '1.234,50 EUR'
    """
    s = f"{amount:,.2f}"                        # '1,488.00'
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")  # '1.488,00'
    return f"{s} {SATURN_CURRENCY}"


def format_date_saturn(d: date) -> str:
    """
    date(3000, 10, 10) → '10.10.3000'
    """
    return d.strftime("%d.%m.%Y")


def calculate_totals_saturn(
    unit_price: float,
    qty: int,
    *,
    discount_percent: float = 0.0,
) -> dict[str, float]:
    """
    Считает итоги для чека Saturn DE.

    :param unit_price: цена за единицу БРУТТО (с MwSt 19%)
    :param qty: количество
    :param discount_percent: скидка в процентах (поле "Preisnachlass aus Aktion")
    :return: словарь с полями:
        unit_brutto, unit_netto, line_brutto, line_netto,
        line_vat, discount_amount, total_brutto, total_netto,
        vat_total, grand_total
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")
    if discount_percent < 0 or discount_percent >= 100:
        raise ValueError("discount_percent должен быть в [0, 100)")

    unit_brutto = round(unit_price, 2)
    line_brutto = round(unit_brutto * qty, 2)

    # ─── Скидка ───
    if discount_percent > 0:
        discount_amount = round(line_brutto * discount_percent / 100, 2)
    else:
        discount_amount = 0.0

    total_brutto = round(line_brutto - discount_amount, 2)

    # ─── Netto / VAT (из брутто) ───
    unit_netto = round(unit_brutto / (1 + SATURN_VAT_RATE), 2)
    total_netto = round(total_brutto / (1 + SATURN_VAT_RATE), 2)
    vat_total = round(total_brutto - total_netto, 2)

    return {
        "unit_brutto": unit_brutto,
        "unit_netto": unit_netto,
        "line_brutto": line_brutto,
        "line_netto": round(line_brutto / (1 + SATURN_VAT_RATE), 2),
        "line_vat": round(line_brutto - line_brutto / (1 + SATURN_VAT_RATE), 2),
        "discount_amount": discount_amount,
        "total_brutto": total_brutto,
        "total_netto": total_netto,
        "vat_total": vat_total,
        "grand_total": total_brutto,
    }


# ═══════════════════════════════════════════════════════════════
# OTTO DE
# ═══════════════════════════════════════════════════════════════

OTTO_VAT_PERCENT = 19
OTTO_VAT_RATE = OTTO_VAT_PERCENT / 100
OTTO_CURRENCY = "EUR"

OTTO_SHIPPING_PERCENT = 3.0
"""Процент от стоимости товаров для расчёта платной доставки."""

# ─── Способы оплаты (Zahlungsart) ───
OTTO_PAYMENT_METHODS: dict[str, str] = {
    "ratepay_lastschrift": "Ratepay Rate Lastschrift",
    "ratepay_rechnung": "Ratepay Rechnung",
    "ratepay_kreditkarte": "Ratepay Rate Kreditkarte",
    "ratepay_ratenkauf": "Ratepay Ratenkauf",
    "vorkasse": "Vorkasse",
    "paypal": "PayPal",
}
"""Варианты способа оплаты для inline-выбора."""

# ─── Фикс-константы OTTO-Marktplatz ───
OTTO_MARKETPLACE_NAME = "OTTO-Marktplatz"
OTTO_CONTACT_EMAIL = "marktplatz@otto.de"
OTTO_CONTACT_PHONE = "040 - 3603 3603"
OTTO_RATEPAY_NAME = "Ratepay GmbH"
OTTO_RATEPAY_ADDRESS = "Franklinstraße 28-29, 10587 Berlin, Deutschland"
OTTO_RATEPAY_GESCHÄFTSFÜHRER = "Miriam Wohlfarth, Luise Linden"
OTTO_RATEPAY_AMTSGERICHT_HRB_UST = (
    "Amtsgericht: Berlin Charlottenburg, Handelsregisternummer: HRB 124156, "
    "USt-IdNr.: DE270098222"
)
"""Юридическая инфа о Ratepay GmbH — фикс."""


def generate_otto_kundennummer() -> str:
    """
    Kundennummer для OTTO.
    Формат: 8 цифр.
    Пример: 72461735
    """
    return "".join(random.choices(string.digits, k=8))


def generate_otto_auftragsnummer() -> str:
    """
    Auftragsnummer для OTTO.
    Формат: 10 символов [a-z0-9].
    Пример: cbn4bxnzm6
    """
    alphabet = string.ascii_lowercase + string.digits
    return "".join(random.choices(alphabet, k=10))


def generate_otto_rechnungsnummer(ust_id: str, year: int | None = None) -> str:
    """
    Rechnungsnummer для OTTO.
    Формат: R-DE-{USt-без-DE}-{год}-{4 цифры}.

    :param ust_id: USt-ID продавца (например, DE349299847)
    :param year: год. None = текущий.
    :return: строка вида R-DE-349299847-2026-1234
    """
    if not ust_id:
        raise ValueError("ust_id не может быть пустым")

    # Убираем префикс "DE" и всё, что не цифры
    cleaned = ust_id.upper().removeprefix("DE")
    cleaned = "".join(c for c in cleaned if c.isdigit()) or "000000000"

    if year is None:
        year = date.today().year

    suffix = "".join(random.choices(string.digits, k=4))
    return f"R-DE-{cleaned}-{year}-{suffix}"


def format_eur_otto(amount: float) -> str:
    """
    Форматирует сумму в EUR (немецкий формат).
    798.31  → '798,31 €'
    151.68  → '151,68 €'
    1234.5  → '1.234,50 €'
    """
    s = f"{amount:,.2f}"
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} €"


def format_eur_otto_no_symbol(amount: float) -> str:
    """
    Форматирует сумму в EUR без символа.
    798.31  → '798,31'
    """
    s = f"{amount:,.2f}"
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def format_date_otto(d: date) -> str:
    """
    date(2026, 1, 12) → '12.01.2026'
    """
    return d.strftime("%d.%m.%Y")


def calculate_totals_otto(
    unit_price: float,
    qty: int,
    *,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека OTTO DE.

    Особенности:
      • Цена за единицу — БРУТТО (с налогом).
      • Налог отдельно НЕ вычисляется.
      • Доставка = 19% от (unit_price × qty) — если платная.
      • Einkaufswert = товары + доставка.

    :param unit_price: цена за единицу БРУТТО
    :param qty: количество
    :param shipping_paid: платная доставка (19%) или бесплатная
    :return: словарь с полями:
        unit_price, line_total, shipping_brutto, einkaufswert
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    unit_price_r = round(unit_price, 2)
    line_total = round(unit_price_r * qty, 2)

    if shipping_paid:
        shipping_brutto = round(
            line_total * (OTTO_SHIPPING_PERCENT / 100),
            2,
        )
    else:
        shipping_brutto = 0.0

    einkaufswert = round(line_total + shipping_brutto, 2)

    return {
        "unit_price": unit_price_r,
        "line_total": line_total,
        "shipping_brutto": shipping_brutto,
        "einkaufswert": einkaufswert,
    }


def parse_otto_seller(raw: str) -> dict | None:
    """
    Парсит строку продавца (7 частей через запятую):

        название, улица дом, PLZ город, страна, Amtsgericht, HRB, USt-ID

    Пример:
        CoD Handel UG, An der Herkertmühle 1, 63820 Elsenfeld, Deutschland, \
Amtsgericht Aschaffenburg, HRB16499, DE349299847

    Возвращает dict с полями или None.
    """
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 7:
        return None

    name, address, zip_city, country, amtsgericht, hrb, ust_id = parts

    if not all([name, address, zip_city, country, amtsgericht, hrb, ust_id]):
        return None

    return {
        "name": name,
        "address": address,
        "zip_city": zip_city,
        "country": country,
        "amtsgericht": amtsgericht,
        "hrb": hrb,
        "ust_id": ust_id,
    }


# ═══════════════════════════════════════════════════════════════
# GALAXUS AT (Австрия)
# ═══════════════════════════════════════════════════════════════

GALAXUS_SHIPPING_PERCENT = 3.0
GALAXUS_VAT_PERCENT = 20
GALAXUS_VAT_RATE = GALAXUS_VAT_PERCENT / 100
GALAXUS_CURRENCY = "EUR"

# ─── Фикс-реквизиты Galaxus Deutschland GmbH ───
GALAXUS_SELLER_NAME = "Galaxus Deutschland GmbH"
GALAXUS_SELLER_STREET = "Hoheluftchaussee 18"
GALAXUS_SELLER_ZIP_CITY = "20253 Hamburg"
GALAXUS_SELLER_WEBSITE = "www.galaxus.at"
GALAXUS_SELLER_VAT_ID = "ATU77168912"
GALAXUS_LEGAL_NOTICE = (
    "Galaxus Deutschland GmbH, legal domicile: Hamburg; "
    "HRB 156008 AG Hamburg, managing directors: Michael Stolle, Florian Teuteberg"
)
GALAXUS_TYPE_OF_DELIVERY = "Shipping"
GALAXUS_CURRENCY_LABEL = "EUR"
GALAXUS_DISPATCH_STATUS = "delivered"


def generate_galaxus_order_number() -> str:
    """
    Order number для Galaxus.
    Формат: 9 цифр.
    Пример: 164465693
    """
    return "".join(random.choices(string.digits, k=9))


def generate_galaxus_customer_number() -> str:
    """
    Customer number для Galaxus.
    Формат: 8 цифр.
    Пример: 13651850
    """
    return "".join(random.choices(string.digits, k=8))


def format_eur_galaxus(amount: float) -> str:
    """
    Форматирует сумму в EUR (немецкий/австрийский формат).
    864.26  → '864,26'
    """
    s = f"{amount:,.2f}"
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def format_date_galaxus(d: date) -> str:
    """
    date(2025, 11, 2) → '02.11.2025'
    """
    return d.strftime("%d.%m.%Y")

def calculate_totals_galaxus(
    unit_price_incl: float,
    qty: int,
    *,
    shipping_paid: bool = False,
) -> dict[str, float]:
    """
    Считает итоги для чека Galaxus AT.

    Логика:
      • Цена за единицу указывается С VAT (incl.).
      • Цена без VAT (excl.) = incl. / 1.20.
      • Amount excl. = price excl. × qty
      • Amount incl. = price incl. × qty
      • Доставка платная = 3% от amount incl. (товар)
      • Total = amount incl. (товар) + shipping incl.
      • VAT total = (amount incl. - amount excl.) для товара + для доставки

    :param unit_price_incl: цена за единицу С VAT (incl.)
    :param qty: количество
    :param shipping_paid: платная доставка (3%) или бесплатная
    :return: словарь:
        unit_price_incl, unit_price_excl,
        line_amount_incl, line_amount_excl,
        shipping_incl, shipping_excl,
        total_amount, vat_total, payment_made, amount_due
    """
    if qty < 1:
        raise ValueError("qty должен быть >= 1")

    unit_price_incl_r = round(unit_price_incl, 2)
    unit_price_excl = round(unit_price_incl_r / (1 + GALAXUS_VAT_RATE), 2)

    line_amount_incl = round(unit_price_incl_r * qty, 2)
    line_amount_excl = round(unit_price_excl * qty, 2)

    # ─── Доставка ───
    if shipping_paid:
        shipping_incl = round(
            line_amount_incl * (GALAXUS_SHIPPING_PERCENT / 100),
            2,
        )
    else:
        shipping_incl = 0.0

    shipping_excl = round(shipping_incl / (1 + GALAXUS_VAT_RATE), 2)

    total_amount = round(line_amount_incl + shipping_incl, 2)
    vat_total = round(
        (line_amount_incl - line_amount_excl)
        + (shipping_incl - shipping_excl),
        2,
    )

    return {
        "unit_price_incl": unit_price_incl_r,
        "unit_price_excl": unit_price_excl,
        "line_amount_incl": line_amount_incl,
        "line_amount_excl": line_amount_excl,
        "shipping_incl": shipping_incl,
        "shipping_excl": shipping_excl,
        "total_amount": total_amount,
        "vat_total": vat_total,
        "payment_made": round(-total_amount, 2),
        "amount_due": 0.00,
    }

# ═══════════════════════════════════════════════════════════════
# MEDIA EXPERT PL — КОНСТАНТЫ И ФУНКЦИИ
# ═══════════════════════════════════════════════════════════════

# ─── Продавец (фикс) ───────────────────────────────────────────
MEDIAEXPERT_SELLER_NAME = "TERG S.A."
MEDIAEXPERT_SELLER_ADDRESS = "77-400 Złotów, Za Dworcem 1D"
MEDIAEXPERT_SELLER_PHONE = "22 122 31 00"
MEDIAEXPERT_SELLER_NIP = "7671004218"
MEDIAEXPERT_SELLER_BDO = "000135672"

# ─── Параметры чека ────────────────────────────────────────────
MEDIAEXPERT_VAT_PERCENT = 23
"""Ставка VAT для Media Expert PL (фикс)."""

MEDIAEXPERT_UNIT = "szt"
"""Единица измерения (фикс)."""

MEDIAEXPERT_PAYMENT_METHODS: dict[str, str] = {
    "przelew": "Przelew",
    "karta": "Karta płatnicza",
    "blik": "BLIK",
    "pobranie": "Za pobraniem",
}
"""Способы оплаты (Forma płatności)."""

MEDIAEXPERT_OPERATOR = "Tpay"
"""Платёжный оператор (фикс)."""


# ═══════════════════════════════════════════════════════════════
# РАСЧЁТ ИТОГОВ
# ═══════════════════════════════════════════════════════════════

def calculate_totals_mediaexpert(
    unit_price: float,
    qty: int,
) -> dict[str, float]:
    """
    Считает итоги для Media Expert PL.

    Все суммы — в PLN, округление до 2 знаков.

    :param unit_price: цена за единицу (брутто, с VAT)
    :param qty: количество
    :return: словарь:
        {
            "unit_price": float,   # цена за единицу
            "brutto": float,       # итог по позиции (Ilość × Cena brutto)
            "netto": float,        # сумма без VAT
            "vat": float,          # сумма VAT
            "razem": float,        # итог к оплате (= brutto)
        }
    """
    brutto = round(unit_price * qty, 2)
    vat_divisor = 1 + MEDIAEXPERT_VAT_PERCENT / 100.0
    netto = round(brutto / vat_divisor, 2)
    vat = round(brutto - netto, 2)

    return {
        "unit_price": round(unit_price, 2),
        "brutto": brutto,
        "netto": netto,
        "vat": vat,
        "razem": brutto,
    }


# ═══════════════════════════════════════════════════════════════
# ФОРМАТИРОВАНИЕ
# ═══════════════════════════════════════════════════════════════

def format_pln_mediaexpert(amount: float) -> str:
    """
    Формат польской суммы: '7,80' (запятая как десятичный разделитель,
    пробел как разделитель тысяч). Без символа валюты.

    Пример: 1234.5 → '1 234,50'
    """
    integer_part = int(amount)
    fractional_part = int(round((amount - integer_part) * 100))
    if fractional_part == 100:
        integer_part += 1
        fractional_part = 0

    # Разделитель тысяч — пробел
    int_str = f"{integer_part:,}".replace(",", " ")
    return f"{int_str},{fractional_part:02d}"


def format_date_mediaexpert(d: date) -> str:
    """
    Формат даты для Media Expert: 'DD-MM-YYYY'.
    Пример: date(2026, 4, 19) → '19-04-2026'
    """
    return d.strftime("%d-%m-%Y")

# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ НОМЕРОВ
# ═══════════════════════════════════════════════════════════════

def generate_mediaexpert_invoice_number(invoice_date: date) -> str:
    """
    Генерирует номер фактуры Media Expert в формате:
        FS-{6 цифр}/{YY}/{MEPL1}/{MM}

    Где:
      • 6 цифр — рандом
      • YY — последние 2 цифры года даты выставления
      • MEPL1 — фикс (Media Expert Poland, точка 1)
      • MM — месяц с ведущим нулём

    Пример: 'FS-703503/26/MEPL1/04'
    """
    import random

    random_part = random.randint(100000, 999999)
    yy = invoice_date.strftime("%y")
    mm = invoice_date.strftime("%m")
    return f"FS-{random_part}/{yy}/MEPL1/{mm}"


def generate_mediaexpert_opis() -> str:
    """
    Генерирует Opis — 11-значный номер заказа.
    Пример: '02418696640'
    """
    import random

    # Первая цифра — 0, потом 10 случайных
    return "0" + "".join(str(random.randint(0, 9)) for _ in range(10))


def generate_mediaexpert_transaction_id() -> str:
    """
    Генерирует ID транзакции в формате Tpay:
        TPAY_TR-{4 символа}-{7 символов}

    Символы: A–Z и 0–9 (верхний регистр).

    Пример: 'TPAY_TR-U4J-T69CN4X'
    """
    import random
    import string

    alphabet = string.ascii_uppercase + string.digits

    part1 = "".join(random.choices(alphabet, k=4))
    part2 = "".join(random.choices(alphabet, k=7))
    return f"TPAY_TR-{part1}-{part2}"

# ═══════════════════════════════════════════════════════════════
# MIELECTRO ES — КОНСТАНТЫ И ФУНКЦИИ
# ═══════════════════════════════════════════════════════════════

# ─── Продавец (фикс) ───────────────────────────────────────────
MIELECTRO_SELLER_NAME = "MIELECTRO WEB S.L."
MIELECTRO_SELLER_STREET = "CL ALGEPSER 68-84"
MIELECTRO_SELLER_ZIP_CITY = "46980 PATERNA"
MIELECTRO_SELLER_PROVINCE = "VALENCIA"
MIELECTRO_SELLER_NIF = "B96002282"

# ─── Параметры чека ────────────────────────────────────────────
MIELECTRO_VAT_PERCENT = 21
"""Ставка IVA для MiElectro ES (фикс)."""

MIELECTRO_SHIPPING_PERCENT = 3.0
"""Процент доставки от стоимости товара (если платная)."""

MIELECTRO_PAYMENT_METHOD = "Pago electrónico"
"""Способ оплаты (фикс)."""


# ═══════════════════════════════════════════════════════════════
# РАСЧЁТ ИТОГОВ
# ═══════════════════════════════════════════════════════════════

def calculate_totals_mielectro(
    unit_price: float,
    qty: int,
    shipping_paid: bool,
) -> dict[str, float]:
    """
    Считает итоги для MiElectro ES.

    Все суммы — в EUR, округление до 2 знаков.

    IVA 21% уже включён в цену товара.
    Если доставка платная — 3% от стоимости товара.

    :param unit_price: цена за единицу (брутто, с IVA)
    :param qty: количество
    :param shipping_paid: платная ли доставка
    :return: словарь:
        {
            "unit_price": float,       # цена за единицу
            "line_total": float,       # итог по товару (без доставки)
            "shipping": float,         # стоимость доставки
            "subtotal_lineas": float,  # итог по строкам (товар + доставка)
            "base_imponible": float,   # база IVA (netto)
            "imp_iva": float,          # сумма IVA
            "total": float,            # TOTAL (= subtotal_lineas)
        }
    """
    line_total = round(unit_price * qty, 2)

    if shipping_paid:
        shipping = round(line_total * MIELECTRO_SHIPPING_PERCENT / 100.0, 2)
    else:
        shipping = 0.0

    subtotal_lineas = round(line_total + shipping, 2)

    vat_divisor = 1 + MIELECTRO_VAT_PERCENT / 100.0
    base_imponible = round(subtotal_lineas / vat_divisor, 2)
    imp_iva = round(subtotal_lineas - base_imponible, 2)

    return {
        "unit_price": round(unit_price, 2),
        "line_total": line_total,
        "shipping": shipping,
        "subtotal_lineas": subtotal_lineas,
        "base_imponible": base_imponible,
        "imp_iva": imp_iva,
        "total": subtotal_lineas,
    }


# ═══════════════════════════════════════════════════════════════
# ФОРМАТИРОВАНИЕ
# ═══════════════════════════════════════════════════════════════

def format_eur_mielectro(amount: float) -> str:
    """
    Формат испанской суммы: '107,99' (запятая как десятичный разделитель,
    точка как разделитель тысяч). Без символа валюты.

    Пример: 1234.5 → '1.234,50'
    """
    integer_part = int(amount)
    fractional_part = int(round((amount - integer_part) * 100))
    if fractional_part == 100:
        integer_part += 1
        fractional_part = 0

    # Разделитель тысяч — точка
    int_str = f"{integer_part:,}".replace(",", ".")
    return f"{int_str},{fractional_part:02d}"


def format_date_mielectro(d: date) -> str:
    """
    Формат даты для MiElectro: 'DD/MM/YY'.
    Пример: date(2024, 10, 21) → '21/10/24'
    """
    return d.strftime("%d/%m/%y")

# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ НОМЕРОВ
# ═══════════════════════════════════════════════════════════════

def generate_mielectro_invoice_number() -> str:
    """
    Генерирует Nº Factura MiElectro в формате:
        {3 цифры}R{6 цифр}

    Пример: '524R037319'
    """
    import random

    prefix = random.randint(100, 999)
    suffix = f"{random.randint(0, 999999):06d}"
    return f"{prefix}R{suffix}"


def generate_mielectro_order_number() -> str:
    """
    Генерирует Nº pedido MiElectro — 10 цифр.
    Пример: '2410205386'
    """
    import random

    return f"{random.randint(1_000_000_000, 9_999_999_999)}"


def generate_mielectro_client_code() -> str:
    """
    Генерирует Cod. Cliente MiElectro в формате:
        5CL{4 цифры}

    Пример: '5CL0094'
    """
    import random

    return f"5CL{random.randint(0, 9999):04d}"


def generate_mielectro_nif() -> str:
    """
    Генерирует испанский NIF для физлица:
        {буква}{7 цифр}{буква}

    Буквы — только из разрешённого набора (без I, Ñ, O, U).
    Пример: 'Y9675623T'
    """
    import random

    # Допустимые буквы для испанского NIF
    letters = "ABCDEFGHJKLMNPQRSTVWXYZ"
    first = random.choice(letters)
    digits = f"{random.randint(0, 9_999_999):07d}"
    last = random.choice(letters)
    return f"{first}{digits}{last}"

# ═══════════════════════════════════════════════════════════════
# FNAC ES — КОНСТАНТЫ И ФУНКЦИИ
# ═══════════════════════════════════════════════════════════════

# ─── Продавец (фикс) ───────────────────────────────────────────
FNAC_SELLER_NAME = "FNAC.ES"
FNAC_SELLER_ZIP_CITY = "28521 RIVAS-VACIAMADRID"
FNAC_SELLER_PHONE = "918001278"
FNAC_SELLER_FAX = "Fax: 91.779.46.42"

# ─── Параметры чека ────────────────────────────────────────────
FNAC_VAT_PERCENT = 21
"""Ставка IVA для FNAC ES (фикс)."""

FNAC_VALLE_SOCIO = 0.0
"""Vale Socio — всегда 0,00 (фикс)."""

FNAC_DTO_PROMO = 0.0
"""Dto. Promo. — всегда 0,00 (фикс, скидки убраны)."""


# ═══════════════════════════════════════════════════════════════
# РАСЧЁТ ИТОГОВ
# ═══════════════════════════════════════════════════════════════

def calculate_totals_fnac(
    unit_price: float,
    qty: int,
) -> dict[str, float]:
    """
    Считает итоги для FNAC ES.

    IVA 21% УЖЕ ВКЛЮЧЁН в цену товара.
    Все суммы — в EUR, округление до 2 знаков.

    :param unit_price: цена за единицу (брутто, с IVA)
    :param qty: количество
    :return: словарь:
        {
            "unit_price": float,    # цена за единицу
            "importe": float,       # итог по строке (unit_price × qty)
            "imp_base": float,      # база IVA (netto = importe / 1.21)
            "imp_iva": float,       # сумма IVA (importe - imp_base)
            "total_base": float,    # = imp_base
            "total_iva": float,     # = imp_iva
            "total_factura": float, # = importe
        }
    """
    importe = round(unit_price * qty, 2)

    vat_divisor = 1 + FNAC_VAT_PERCENT / 100.0
    imp_base = round(importe / vat_divisor, 2)
    imp_iva = round(importe - imp_base, 2)

    return {
        "unit_price": round(unit_price, 2),
        "importe": importe,
        "imp_base": imp_base,
        "imp_iva": imp_iva,
        "total_base": imp_base,
        "total_iva": imp_iva,
        "total_factura": importe,
    }


# ═══════════════════════════════════════════════════════════════
# ФОРМАТИРОВАНИЕ
# ═══════════════════════════════════════════════════════════════

def format_eur_fnac(amount: float) -> str:
    """
    Формат испанской суммы: '47,90' (запятая как десятичный
    разделитель, точка как разделитель тысяч). Без символа валюты.

    Пример: 1234.5 → '1.234,50'
    """
    integer_part = int(amount)
    fractional_part = int(round((amount - integer_part) * 100))
    if fractional_part == 100:
        integer_part += 1
        fractional_part = 0

    int_str = f"{integer_part:,}".replace(",", ".")
    return f"{int_str},{fractional_part:02d}"


def format_date_fnac(d: date) -> str:
    """
    Формат даты для FNAC: 'DD/MM/YYYY'.
    Пример: date(2026, 1, 22) → '22/01/2026'
    """
    return d.strftime("%d/%m/%Y")


def format_datetime_fnac(dt: datetime) -> str:
    """
    Формат даты-времени для Fecha Actualización:
        'DD/MM/YYYY H:MM:SS'

    Часы — БЕЗ ведущего нуля ('3', '12', '0').
    Минуты и секунды — С ведущим нулём ('02', '08', '31').

    Пример: datetime(2026, 1, 22, 12, 31, 2) → '22/01/2026 12:31:02'
    """
    return (
        f"{dt.day:02d}/{dt.month:02d}/{dt.year} "
        f"{dt.hour}:{dt.minute:02d}:{dt.second:02d}"
    )


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ НОМЕРОВ
# ═══════════════════════════════════════════════════════════════

def generate_fnac_invoice_number(invoice_date: date) -> str:
    """
    Генерирует Factura FNAC в формате:
        T-{2 цифры}-{YY}-{7 цифр}

    Где:
      • 2 цифры — рандом (например, 13)
      • YY — последние 2 цифры года даты фактуры
      • 7 цифр — рандом с ведущими нулями

    Пример: 'T-13-26-0050249'
    """
    import random

    prefix = random.randint(10, 99)
    yy = invoice_date.strftime("%y")
    suffix = f"{random.randint(0, 9_999_999):07d}"
    return f"T-{prefix}-{yy}-{suffix}"


def generate_fnac_order_number() -> str:
    """
    Генерирует Pedido FNAC: '0' + 12 символов A–Z, 0–9.
    Пример: '0UE2J65VGSJXC'
    """
    import random
    import string

    alphabet = string.ascii_uppercase + string.digits
    body = "".join(random.choices(alphabet, k=12))
    return f"0{body}"


def generate_fnac_shipment_number() -> str:
    """
    Генерирует Envío FNAC: 8 цифр.
    Пример: '11512175'
    """
    import random

    return f"{random.randint(10_000_000, 99_999_999)}"


def generate_fnac_nif() -> str:
    """
    Генерирует испанский NIF для физлица:
        {буква}{7 цифр}{буква}

    Буквы — из допустимого набора (без I, Ñ, O, U).
    Пример: 'Y9675623T'
    """
    import random

    letters = "ABCDEFGHJKLMNPQRSTVWXYZ"
    first = random.choice(letters)
    digits = f"{random.randint(0, 9_999_999):07d}"
    last = random.choice(letters)
    return f"{first}{digits}{last}"