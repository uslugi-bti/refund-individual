"""
Рендерер полиса: собирает substitutions для HTML-шаблона.

Используется:
  • из handlers/policies/germany.py (fake — сразу после анкеты);
  • из handlers/admin_legit_policies.py (legit — после ввода номера);
  • в будущем — из handlers/policies/netherlands.py.

Здесь живут:
  • build_substitutions(data, legit_number=None) — единая точка входа;
  • build_payload_for_legit(data)               — сохраняем в БД;
  • _build_erzaehlung(...)                      — тексты рассказов (стр. 1 и 2);
  • _build_asset_paths(...)                     — base64 data-URL гербов / печати / подписи;
  • хелперы: _split_name, _format_eur, _generate_email, даты.
"""

from __future__ import annotations

import base64
import random
from datetime import date, datetime
from pathlib import Path
from typing import Any

from utils.logger import logger
from utils.policy_data import (
    VORFALL_CODE,
    VORFALLSTYP,
    STANDORT_TYP,
    DIEBSTAHL_TYP,
    WETTERBEDINGUNGEN,
    RASSE,
    ANZAHL_DER_ZEUGEN,
    AUSGANGSVERFAHREN,
    ART_DER_EINREISE,
    DATUM_BEENDET,
    ZWEITNAME,
    FUEHRERSCHEINNUMMER,
    ARBEITGEBERNAME,
    GESCHAEFTSADRESSE,
    ARBEITSNUMMER,
    SERIENNUMMER,
    VOM_BESITZER_ANGEGEBENE_NUM,
)
from utils.policy_generators import (
    generate_body_params,
    generate_eye_color,
    generate_hair_color,
    calculate_age,
    generate_police_report_number,
    generate_german_phone_pair,
    choose_officers,
    generate_last4_digits,
    format_iso_date,
)


# ═══════════════════════════════════════════════════════════════
# ПУТИ К АССЕТАМ
# ═══════════════════════════════════════════════════════════════

ASSETS_ROOT = (
    Path(__file__).resolve().parents[2] / "assets" / "policies"
)


# ═══════════════════════════════════════════════════════════════
# ЕДИНАЯ ТОЧКА ВХОДА
# ═══════════════════════════════════════════════════════════════

def build_substitutions(
    data: dict[str, Any],
    legit_number: str | None = None,
) -> dict[str, Any]:
    """
    Собирает словарь подстановок для HTML-шаблона.

    :param data:         словарь с данными анкеты.
                         Для FAKE — это state.get_data() из FSM.
                         Для LEGIT — это payload, загруженный из БД.
    :param legit_number: если задан — используем как POLIZEIBERICHT
                         (не генерируем fake-номер).
    :return: словарь {{__KEY__}} → значение.
    """
    today = date.today()
    now = datetime.now()

    birth_date = date.fromisoformat(data["birth_date"])
    police_date = date.fromisoformat(data["police_report_date"])
    age = calculate_age(birth_date, police_date)

    province_slug = data.get("police_province_slug", "deutschland")

    # ─── Полицейские ───
    if "meldepflichtiger" in data and "anweisungsbefugter" in data:
        meldepflichtiger = data["meldepflichtiger"]
        anweisungsbefugter = data["anweisungsbefugter"]
    else:
        meldepflichtiger, anweisungsbefugter = choose_officers()

    # ─── Физические параметры ───
    if "height" in data and "weight" in data:
        height = data["height"]
        weight = data["weight"]
    else:
        height, weight = generate_body_params(data["gender"])

    # ─── Телефоны ───
    if "handy" in data and "festnetz" in data:
        handy = data["handy"]
        festnetz = data["festnetz"]
    else:
        handy, festnetz = generate_german_phone_pair()

    # ─── Последние 4 цифры карты ───
    last4_card = data.get("last4_card") or generate_last4_digits()

    # ─── Цвет глаз / волос ───
    eye_color = data.get("eye_color") or generate_eye_color()
    hair_color = data.get("hair_color") or generate_hair_color()

    # ─── Адрес участка ───
    police_display = (
        f"{data['police_street']} {data['police_zip']} "
        f"{data['police_city']} Deutschland"
    )
    police_header = (
        f"Polizei Bezirksdienst {data['police_city']} "
        f"({data['police_phone']})"
    )

    # ─── Номер отчёта ───
    polizeibericht = legit_number or generate_police_report_number()

    # ─── Даты ───
    bericht_eingegeben = format_iso_date(today)
    bericht_gedruckt = f"{format_iso_date(today)} {now:%H:%M}"

    # ─── Разбиение имени ───
    vorname, nachname = _split_name(data["name"])

    # ─── Email ───
    email = data.get("email") or _generate_email(data["name"])

    # ─── Ассеты (base64) ───
    assets = _build_asset_paths(
        province_slug=province_slug,
        meldepflichtiger=meldepflichtiger,
        police_street=data["police_street"],
        police_zip=data["police_zip"],
        police_city=data["police_city"],
    )

    # ─── ERZÄHLUNG ───
    erzaehlung_page_1 = _build_erzaehlung(
        data=data,
        height=height,
        weight=weight,
        eye_color=eye_color,
        hair_color=hair_color,
        last4_card=last4_card,
        is_second_page=False,
    )
    erzaehlung_page_2 = _build_erzaehlung(
        data=data,
        height=height,
        weight=weight,
        eye_color=eye_color,
        hair_color=hair_color,
        last4_card=last4_card,
        is_second_page=True,
    )

    return {
        # ─── Шапка ───
        "POLIZEI_HEADER":     police_header,
        "POLIZEI_ADDRESS":    police_display,
        "POLIZEIBERICHT":     polizeibericht,
        "BERICHT_EINGEGEBEN": bericht_eingegeben,
        "MELDEPFLICHTIGER":   meldepflichtiger,
        "ANWEISUNGSBEFUGTER": anweisungsbefugter,

        # ─── Константы ───
        "VORFALL_CODE":      VORFALL_CODE,
        "VORFALLSTYP":       VORFALLSTYP,
        "STANDORT_TYP":      STANDORT_TYP,
        "DIEBSTAHL_TYP":     DIEBSTAHL_TYP,
        "WETTERBEDINGUNGEN": WETTERBEDINGUNGEN,
        "ANZAHL_DER_ZEUGEN": ANZAHL_DER_ZEUGEN,
        "AUSGANGSVERFAHREN": AUSGANGSVERFAHREN,
        "ART_DER_EINREISE":  ART_DER_EINREISE,
        "DATUM_BEENDET":     DATUM_BEENDET,

        # ─── Основные поля ───
        "DATUM_BEGINNS":      format_iso_date(date.fromisoformat(data["order_date"])),
        "DATUM_ELDUNG":       format_iso_date(police_date),
        "TRACKINGNUMMER":     data["tracking_number"],
        "ORT_DES_GESCHEHENS": data["address"],

        # ─── Потерпевший ───
        "NACHNAME":                    nachname,
        "VORNAME":                     vorname,
        "ZWEITNAME":                   ZWEITNAME,
        "FUEHRERSCHEINNUMMER":         FUEHRERSCHEINNUMMER,
        "GEBURTSDATUM":                format_iso_date(birth_date),
        "RASSE":                       RASSE,
        "GESCHLECHT":                  data["gender"],
        "AUGENFARBE":                  eye_color,
        "HAARFARBE":                   hair_color,
        "ALTER":                       str(age),
        "KOERPERGROESSE":              str(height),
        "GEWICHT":                     str(weight),
        "HANDY":                       handy,
        "FESTNETZNUMMER":              festnetz,
        "EMAIL":                       email,
        "ARBEITGEBERNAME":             ARBEITGEBERNAME,
        "WOHNADRESSE":                 data["address"],
        "GESCHAEFTSADRESSE":           GESCHAEFTSADRESSE,
        "ARBEITSNUMMER":               ARBEITSNUMMER,

        # ─── Товар ───
        "ARTIKEL":                     data["product_category"],
        "BESCHREIBUNG":                f"{data['product_name']} × 1",
        "MENGE":                       "1",
        "MARKE":                       data["product_brand"],
        "MODELL":                      data["product_model"],
        "FARBE":                       data["product_color"],
        "SERIENNUMMER":                SERIENNUMMER,
        "VOM_BESITZER_ANGEGEBENE_NUM": VOM_BESITZER_ANGEGEBENE_NUM,
        "WERT":                        _format_eur(data["product_value"]),
        "SCHADENSWERT":                _format_eur(data["product_value"]),

        # ─── ERZÄHLUNG ───
        "ERZAEHLUNG_PAGE_1": erzaehlung_page_1,
        "ERZAEHLUNG_PAGE_2": erzaehlung_page_2,

        # ─── Футер ───
        "BERICHT_GEDRUCKT":  bericht_gedruckt,
        "UNTERZEICHNET_VON": meldepflichtiger,

        # ─── Провинция ───
        "PROVINCE_SLUG": province_slug,

        # ─── Ассеты: base64 data-URL ───
        "COAT_OF_ARMS":         assets["coat_of_arms"],
        "SEAL_EMBLEM":          assets["seal_emblem"],
        "POLIZEI_ADDRESS_SEAL": assets["polizei_address_seal"],
        "SIGNATURE":            assets["signature"],
    }


def build_payload_for_legit(data: dict[str, Any]) -> dict[str, Any]:
    """
    Payload для хранения в БД (legit-заявка).

    Содержит:
      • все данные, которые ввёл юзер;
      • сгенерированные поля (полицейские, физические параметры,
        телефоны, last4_card, eye_color, hair_color) — чтобы при вводе
        Legit № админом получить СТАБИЛЬНЫЙ результат.
    """
    meldepflichtiger, anweisungsbefugter = choose_officers()
    height, weight = generate_body_params(data["gender"])
    handy, festnetz = generate_german_phone_pair()
    last4_card = generate_last4_digits()
    eye_color = generate_eye_color()
    hair_color = generate_hair_color()

    return {
        # ─── Введено юзером ───
        "name":                 data["name"],
        "gender":               data["gender"],
        "birth_date":           data["birth_date"],
        "address":              data["address"],
        "police_street":        data["police_street"],
        "police_zip":           data["police_zip"],
        "police_city":          data["police_city"],
        "police_province":      data["police_province"],
        "police_province_slug": data["police_province_slug"],
        "police_phone":         data["police_phone"],
        "tracking_number":      data["tracking_number"],
        "order_number":         data["order_number"],       # ← НОВОЕ
        "product_name":         data["product_name"],
        "product_category":     data["product_category"],
        "product_brand":        data["product_brand"],
        "product_model":        data["product_model"],
        "product_color":        data["product_color"],
        "product_value":        data["product_value"],
        "order_date":           data["order_date"],
        "delivery_date":        data["delivery_date"],
        "police_report_date":   data["police_report_date"],
        "variant":              data.get("variant", "legit"),
        "country":              data.get("country", "germany"),

        # ─── Сгенерировано СЕЙЧАС (для стабильности) ───
        "meldepflichtiger":   meldepflichtiger,
        "anweisungsbefugter": anweisungsbefugter,
        "height":             height,
        "weight":             weight,
        "handy":              handy,
        "festnetz":           festnetz,
        "last4_card":         last4_card,
        "eye_color":          eye_color,
        "hair_color":         hair_color,
    }


# ═══════════════════════════════════════════════════════════════
# АССЕТЫ — base64 data-URL
# ═══════════════════════════════════════════════════════════════

def _build_asset_paths(
    *,
    province_slug: str,
    meldepflichtiger: str,
    police_street: str,
    police_zip: str,
    police_city: str,
) -> dict[str, str]:
    """
    Возвращает base64 data-URL для герба, печати и подписи.
    Для SVG используем data:image/svg+xml;base64 — так Playwright
    корректно рендерит даже сложные SVG с внутренними стилями.

    Если файл не найден — возвращает пустую строку (в шаблоне
    просто не отрисуется, без падения).
    """
    return {
        "coat_of_arms": _image_to_data_url(
            ASSETS_ROOT / "germany" / "coats_of_arms" / f"{province_slug}.svg"
        ),
        "seal_emblem": _image_to_data_url(
            ASSETS_ROOT / "germany" / "seals" / f"{province_slug}.png"
        ),
        "polizei_address_seal": (
            f"{police_street} {police_zip} {police_city} Deutschland"
        ),
        "signature": _image_to_data_url(
            ASSETS_ROOT / "germany" / "signatures" / f"{meldepflichtiger}.png"
        ),
    }


def _image_to_data_url(path: Path) -> str:
    """
    Читает файл с диска и возвращает data-URL (base64).
    Поддерживает SVG и PNG.
    Если файл не найден — возвращает пустую строку с warning в лог.
    """
    if not path.is_file():
        logger.warning("Ассет не найден: {}", path)
        return ""

    try:
        raw = path.read_bytes()
    except Exception as e:
        logger.warning("Не удалось прочитать ассет {}: {}", path, e)
        return ""

    suffix = path.suffix.lower()
    if suffix == ".svg":
        mime = "image/svg+xml"
    elif suffix == ".png":
        mime = "image/png"
    elif suffix in (".jpg", ".jpeg"):
        mime = "image/jpeg"
    elif suffix == ".webp":
        mime = "image/webp"
    else:
        mime = "application/octet-stream"

    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


# ═══════════════════════════════════════════════════════════════
# ERZÄHLUNG — ТЕКСТЫ
# ═══════════════════════════════════════════════════════════════

def _build_erzaehlung(
    *,
    data: dict[str, Any],
    height: int,
    weight: int,
    eye_color: str,
    hair_color: str,
    last4_card: str,
    is_second_page: bool,
) -> str:
    """
    Строит текст ERZÄHLUNG для страницы 1 или 2.

    Стр. 1 — «die Geschädigte» + даты формата «12. August 2026».
    Стр. 2 — «das Opfer» + даты формата «12.08.2026».

    Подставляются ТОЛЬКО данные, введённые юзером + системные генерации.
    """
    name = data["name"]
    product_name = data["product_name"]
    product_brand = data["product_brand"]
    value = _format_eur(data["product_value"])
    tracking = data["tracking_number"]
    order_number = data["order_number"]
    address = data["address"]

    order_d = date.fromisoformat(data["order_date"])
    delivery_d = date.fromisoformat(data["delivery_date"])
    police_d = date.fromisoformat(data["police_report_date"])

    # «12. August 2026»
    order_d_long = _format_german_long_date(order_d)
    delivery_d_long = _format_german_long_date(delivery_d)
    police_d_long = _format_german_long_date(police_d)

    # «12.08.2026»
    order_d_short = order_d.strftime("%d.%m.%Y")
    delivery_d_short = delivery_d.strftime("%d.%m.%Y")
    police_d_short = police_d.strftime("%d.%m.%Y")

    # Универсальный блок с физическими параметрами
    physical_block = (
        f"({height} cm groß, {weight} kg schwer, "
        f"dunkle Haare, {eye_color.lower()} Augen)"
    )

    # ─── СТРАНИЦА 2 ───
    if is_second_page:
        return (
            f"Bei dem Vorfall, der sich am {delivery_d_long} ereignete, "
            f"handelt es sich um einen Fall, bei dem die bestellte Ware "
            f"dem Empfänger nicht ordnungsgemäß ausgehändigt wurde.\n\n"

            f"Das Opfer {name}, geboren am {physical_block}, bestellte am "
            f"{order_d_short} im Online-Shop {product_brand} das Produkt "
            f"„{product_name}“ zum Gesamtpreis von {value}.\n\n"

            f"Die Bestellung wurde unter der Bestellnummer {order_number} "
            f"erfasst. Die Zahlung erfolgte mit einer Bankkarte mit den "
            f"Endziffern {last4_card}. Der im Online-Shop bezahlte Betrag "
            f"betrug ebenfalls {value}.\n\n"

            f"Die Ware sollte per DHL geliefert werden. Laut der "
            f"Trackingnummer {tracking} wurde die Sendung am {delivery_d_short} "
            f"als erfolgreich zugestellt gekennzeichnet.\n\n"

            f"Das Opfer hat die Sendung jedoch zu keinem Zeitpunkt erhalten. "
            f"Trotz des im Sendungsverlauf angegebenen Zustellstatus wurde das "
            f"Paket weder an die rechtmäßige Empfängerin übergeben noch von ihr "
            f"an der angegebenen Lieferadresse {address}, Deutschland "
            f"entgegengenommen. Das Opfer hat den Erhalt der Ware weder "
            f"bestätigt noch eine entsprechende Empfangsbestätigung oder "
            f"Unterschrift geleistet.\n\n"

            f"Das Opfer begann unmittelbar am {delivery_d_short} mit der "
            f"Klärung des Vorfalls, nachdem festgestellt worden war, dass die "
            f"Sendung trotz des angegebenen Zustellstatus nicht angekommen "
            f"war.\n\n"

            f"Da keine zufriedenstellende Lösung gefunden werden konnte, wurde "
            f"dem Opfer am {police_d_short} empfohlen, den Vorfall bei der "
            f"Polizei anzuzeigen. Daraufhin erstattete das Opfer am "
            f"{police_d_short} eigenständig Anzeige bei der Polizei.\n\n"

            f"Nun liegt es in der Verantwortung des Verkäufers {product_brand} "
            f"sowie des Zustelldienstes DHL, den Vorfall umfassend zu prüfen "
            f"und aufzuklären.\n\n"

            f"Nach dem deutschen Verbraucherschutzrecht sowie den Vorschriften "
            f"des Bürgerlichen Gesetzbuches (BGB), insbesondere gemäß § 433 BGB, "
            f"ist der Verkäufer verpflichtet, dem Käufer die Ware vertragsgemäß "
            f"und ordnungsgemäß zu liefern. Solange die Ware dem rechtmäßigen "
            f"Empfänger nicht tatsächlich übergeben wurde, ist die vertragliche "
            f"Leistung nicht ordnungsgemäß erbracht worden.\n\n"

            f"Da die Ware bis heute nicht an die rechtmäßige Empfängerin "
            f"ausgehändigt wurde, wird hiermit die vollständige Überprüfung des "
            f"Vorfalls sowie eine angemessene Lösung gefordert, insbesondere "
            f"eine vollständige Rückerstattung des bereits gezahlten Betrags in "
            f"Höhe von {value} oder eine entsprechende kostenfreie "
            f"Ersatzlieferung des ursprünglich bestellten Produkts."
        )

    # ─── СТРАНИЦА 1 ───
    return (
        f"Am {order_d_long} bestellte die Geschädigte {name}, geboren am "
        f"[Geburtsdatum nicht angegeben] {physical_block}, im Online-Shop "
        f"{product_brand} das Produkt „{product_name}“ zum Gesamtpreis von "
        f"{value}.\n\n"

        f"Die Bestellung wurde unter der Bestellnummer {order_number} erfasst. "
        f"Der im Online-Shop bezahlte Betrag betrug ebenfalls {value}. "
        f"Die Zahlung erfolgte mit einer Bankkarte, deren letzte vier Ziffern "
        f"{last4_card} lauten.\n\n"

        f"Die Ware sollte durch den Paketdienst DHL geliefert werden. Für die "
        f"Sendung wurde die Trackingnummer {tracking} vergeben. Laut den "
        f"vorliegenden Versandinformationen wurde die Sendung am "
        f"{delivery_d_long} als zugestellt beziehungsweise erfolgreich "
        f"ausgeliefert geführt.\n\n"

        f"Die Geschädigte hat die Sendung jedoch zu keinem Zeitpunkt erhalten. "
        f"Trotz des im Sendungsverlauf angegebenen Zustellstatus wurde das Paket "
        f"weder persönlich an die rechtmäßige Empfängerin übergeben noch von ihr "
        f"an der angegebenen Lieferanschrift {address}, Deutschland "
        f"entgegengenommen.\n\n"

        f"Die Geschädigte befand sich im Zusammenhang mit der erwarteten "
        f"Lieferung nach eigenen Angaben an der angegebenen Anschrift. Sie hat "
        f"keine Sendung persönlich entgegengenommen und keine "
        f"Empfangsbestätigung oder Unterschrift geleistet. Eine ausdrückliche "
        f"Genehmigung, das Paket ohne persönliche Übergabe an der Haustür oder "
        f"an einem anderen Ort abzulegen, wurde nicht erteilt.\n\n"

        f"Am {delivery_d_long} stellte die Geschädigte fest, dass die Sendung "
        f"laut Versandinformationen als zugestellt geführt wurde, obwohl sie "
        f"die Ware tatsächlich nicht erhalten hatte. Der Verbleib der Sendung "
        f"ist bislang ungeklärt. Es handelt sich nach den Angaben der "
        f"Geschädigten um einen DNA-Fall (Delivered Not Received).\n\n"

        f"Nach Bekanntwerden des Vorfalls setzte sich die Geschädigte mit dem "
        f"Verkäufer beziehungsweise dem zuständigen Kundenservice in Verbindung, "
        f"um den Verbleib der Sendung zu klären und eine Lösung zu erreichen. "
        f"Eine tatsächliche Übergabe der Ware an die Geschädigte konnte dabei "
        f"nicht nachgewiesen werden.\n\n"

        f"Am {police_d_long} wurde der Geschädigten mitgeteilt beziehungsweise "
        f"empfohlen, den Vorfall zur weiteren Prüfung bei der Polizei "
        f"anzuzeigen. Daraufhin erstattete die Geschädigte am {police_d_long} "
        f"Anzeige bei der Polizei.\n\n"

        f"Nach derzeitigem Kenntnisstand hat die bestellte Ware die rechtmäßige "
        f"Empfängerin nicht erreicht. Obwohl der Versandstatus eine erfolgreiche "
        f"Zustellung ausweist, wurde das Paket tatsächlich nicht an die "
        f"Geschädigte übergeben. Die genauen Umstände des Vorfalls sind derzeit "
        f"ungeklärt. Es besteht insbesondere die Möglichkeit einer "
        f"Fehlzustellung, eines Verlustes der Sendung oder einer unberechtigten "
        f"Entgegennahme durch eine dritte Person.\n\n"

        f"Bis zum jetzigen Zeitpunkt befindet sich die Geschädigte weder im "
        f"Besitz des bestellten Produkts noch wurde der bereits gezahlte "
        f"Kaufpreis in Höhe von {value} zurückerstattet.\n"

        f"Aufgrund der dargestellten Umstände wird um vollständige Prüfung des "
        f"Sachverhalts sowie um Klärung des tatsächlichen Verbleibs der Sendung "
        f"gebeten."
    )


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ — ФОРМАТЫ
# ═══════════════════════════════════════════════════════════════

GERMAN_MONTHS = {
    1: "Januar", 2: "Februar", 3: "März", 4: "April",
    5: "Mai", 6: "Juni", 7: "Juli", 8: "August",
    9: "September", 10: "Oktober", 11: "November", 12: "Dezember",
}


def _format_german_long_date(d: date) -> str:
    """
    date(2026, 8, 12) → '12. August 2026'
    """
    return f"{d.day}. {GERMAN_MONTHS[d.month]} {d.year}"


def _format_german_short_date(d: date) -> str:
    """
    date(2026, 8, 12) → '12.08.2026'
    """
    return d.strftime("%d.%m.%Y")


def _split_name(full_name: str) -> tuple[str, str]:
    """
    'Valeriia Oleksiiovets' → ('Valeriia', 'Oleksiiovets').
    Если слов больше двух — первое = имя, остальное = фамилия.
    """
    parts = full_name.split()
    if len(parts) == 1:
        return parts[0], parts[0]
    return parts[0], " ".join(parts[1:])


def _format_eur(value: float) -> str:
    """429.0 → '429,00 €'."""
    return f"{value:.2f}".replace(".", ",") + " €"


def _generate_email(name: str) -> str:
    """
    'Valeriia Oleksiiovets' → 'valeriia.oleksiiovets42@gmail.com'.
    """
    parts = name.lower().split()
    first = parts[0] if parts else "user"
    last = parts[1] if len(parts) > 1 else "mail"
    suffix = random.randint(10, 99)
    return f"{first}.{last}{suffix}@gmail.com"

def filename_from_report_number(report_number: str) -> str:
    """
    Превращает номер отчёта в безопасное имя PDF-файла.

    Примеры:
        '#ONL-20261011-191621-992511' → 'ONL-20261011-191621-992511.pdf'
        'POLIZEI 123/45'              → 'POLIZEI_123_45.pdf'
        '№42'                          → '42.pdf'

    Если после очистки пусто — возвращает 'police_report.pdf'.
    """
    import re as _re

    cleaned = (report_number or "").lstrip("#").strip()
    cleaned = _re.sub(r'[\\/:*?"<>|\s]+', "_", cleaned)
    cleaned = cleaned.strip("_")

    if not cleaned:
        cleaned = "police_report"

    return f"{cleaned}.pdf"