"""
Рендерер полиса Нидерландов: собирает substitutions для HTML-шаблона.

Используется:
  • из handlers/policies/netherlands.py (fake — сразу после анкеты);
  • из handlers/admin_legit_policies.py (legit — после ввода номера, если country='netherlands').

Здесь живут:
  • build_substitutions_nl(data, legit_number=None) — единая точка входа;
  • build_payload_for_legit_nl(data)               — сохраняем в БД;
  • _build_recit(...) и _build_status_zaak(...)    — тексты рассказов;
  • _build_signature_data_url(...)                 — base64 подписи;
  • хелперы: _split_name_nl, _generate_email_nl, даты.
"""

from __future__ import annotations

import base64
import random
from datetime import date, datetime
from pathlib import Path
from typing import Any

from utils.logger import logger
from utils.policy_data import (
    NL_VOORKEURSCODE,
    NL_TYPE_WONING,
    NL_TANK_TYPE,
    NL_ENTREE_MODE,
    NL_AANTAL_GETUIGEN,
    NL_TYPE_LOCATIE,
    NL_RASSE,
    NL_ETHNICITEIT,
    NL_RESIDENT,
    NL_UITGANGSPROCEDURE,
    NL_DATUM_VOLTOOING,
    NL_TWEEDE_NAAM,
    NL_RIJBEWIJSNUMMER,
    NL_TAKNUMMER,
    NL_NAAM_WERKGEVER,
    NL_BEDRIJFSADRES,
    NL_SERIELNUMMER,
    NL_NUMMER_EIGENAAR,
)
from utils.policy_generators import (
    generate_body_params,
    generate_eye_color,
    generate_hair_color,
    calculate_age,
    generate_nl_report_number,
    generate_dutch_phone_pair,
    choose_nl_officers,
    generate_last4_digits,
    format_iso_date,
    format_dutch_long_date,
)


# ═══════════════════════════════════════════════════════════════
# ПУТИ К АССЕТАМ
# ═══════════════════════════════════════════════════════════════

ASSETS_ROOT = Path(__file__).resolve().parents[2] / "assets" / "policies"


# ═══════════════════════════════════════════════════════════════
# ЕДИНАЯ ТОЧКА ВХОДА
# ═══════════════════════════════════════════════════════════════

def build_substitutions_nl(
    data: dict[str, Any],
    legit_number: str | None = None,
) -> dict[str, Any]:
    """
    Собирает словарь подстановок для NL-шаблона.

    :param data:         словарь с данными анкеты.
                         Для FAKE — state.get_data() из FSM.
                         Для LEGIT — payload из БД.
    :param legit_number: если задан — используем как POLITIERAPPORT.
    :return: словарь {{__KEY__}} → значение.
    """
    today = date.today()
    now = datetime.now()

    birth_date = date.fromisoformat(data["birth_date"])
    police_date = date.fromisoformat(data["police_report_date"])
    age = calculate_age(birth_date, police_date)

    # ─── Полицейские ───
    if "ingezonden_door" in data and "ordonnateur" in data:
        ingezonden_door = data["ingezonden_door"]
        ordonnateur = data["ordonnateur"]
    else:
        ingezonden_door, ordonnateur = choose_nl_officers()

    # ─── Физические параметры ───
    if "height" in data and "weight" in data:
        height = data["height"]
        weight = data["weight"]
    else:
        height, weight = generate_body_params(data["gender"])

    # ─── Телефоны ───
    if "mobile" in data and "landline" in data:
        mobile = data["mobile"]
        landline = data["landline"]
    else:
        mobile, landline = generate_dutch_phone_pair()

    # ─── Последние 4 цифры карты ───
    last4_card = data.get("last4_card") or generate_last4_digits()

    # ─── Цвет глаз / волос ───
    eye_color = data.get("eye_color") or generate_eye_color()
    hair_color = data.get("hair_color") or generate_hair_color()

    # ─── Адрес участка ───
    police_station_header = (
        f"Police Station {data['police_city']} | {data['police_phone']}"
    )
    police_station_address = (
        f"{data['police_street']}, {data['police_zip']} {data['police_city']}"
    )

    # ─── Номер отчёта ───
    politierapport = legit_number or generate_nl_report_number()

    # ─── Даты ───
    verslag_ontvangen = format_iso_date(today)
    verslag_afgedrukt = f"{format_iso_date(today)} {now:%H:%M}"

    # ─── Разбиение имени ───
    voornaam, achternaam = _split_name_nl(data["name"])

    # ─── Email ───
    email = data.get("email") or _generate_email_nl(data["name"])

    # ─── Подпись ───
    signature_data_url = _build_signature_data_url(ingezonden_door)

    # ─── Рассказы ───
    recit_text = _build_recit(
        data=data,
        height=height,
        weight=weight,
        eye_color=eye_color,
        hair_color=hair_color,
        last4_card=last4_card,
    )
    status_zaak_text = _build_status_zaak(
        data=data,
        last4_card=last4_card,
    )

    return {
        # ─── Шапка ───
        "POLICE_STATION_HEADER":  police_station_header,
        "POLICE_STATION_ADDRESS": police_station_address,
        "POLITIERAPPORT":         politierapport,
        "VERSLAG_ONTVANGEN":      verslag_ontvangen,
        "INGEZONDEN_DOOR":        ingezonden_door,
        "ORDONNATEUR":            ordonnateur,

        # ─── Константы ───
        "VOORKEURSCODE":       NL_VOORKEURSCODE,
        "TYPE_WONING":         NL_TYPE_WONING,
        "TANK_TYPE":           NL_TANK_TYPE,
        "ENTREE_MODE":         NL_ENTREE_MODE,
        "AANTAL_GETUIGEN":     NL_AANTAL_GETUIGEN,
        "TYPE_LOCATIE":        NL_TYPE_LOCATIE,
        "RASSE":               NL_RASSE,
        "ETHNICITEIT":         NL_ETHNICITEIT,
        "RESIDENT":            NL_RESIDENT,
        "UITGANGSPROCEDURE":   NL_UITGANGSPROCEDURE,
        "DATUM_VOLTOOING":     NL_DATUM_VOLTOOING,
        "TWEEDE_NAAM":         NL_TWEEDE_NAAM,
        "RIJBEWIJSNUMMER":     NL_RIJBEWIJSNUMMER,
        "TAKNUMMER":           NL_TAKNUMMER,
        "NAAM_WERKGEVER":      NL_NAAM_WERKGEVER,
        "BEDRIJFSADRES":       NL_BEDRIJFSADRES,
        "SERIELNUMMER":        NL_SERIELNUMMER,
        "NUMMER_EIGENAAR":     NL_NUMMER_EIGENAAR,

        # ─── Основные поля ───
        "BEGINDATUM":          format_iso_date(date.fromisoformat(data["delivery_date"])),
        "VOLGNUMMER":          data["tracking_number"],
        "TYPE_LOCATIE_ADRES":  data["address"],

        # ─── Потерпевший ───
        "VOORNAAM":        voornaam,
        "ACHTERNAAM":      achternaam,
        "GEBOORTEDATUM":   format_iso_date(birth_date),
        "GESLACHT":        data["gender"],     # M / V
        "OOGKLEUR":        eye_color,
        "HAARKLEUR":       hair_color,
        "LEEFTIJD":        str(age),
        "LICHAAMSGROOTTE": str(height),
        "GEWICHT":         str(weight),
        "MOBILE":          mobile,
        "VAST_NUMMER":     landline,
        "EMAIL":           email,
        "ADRES_HUIS":      data["address"],

        # ─── Товар ───
        "ARTIKEL":       data["product_category"],
        "KWANTITEIT":    "1",
        "MERK":          data["product_brand"],
        "MODEL":         data["product_model"],
        "KLEUR":         data["product_color"],
        "WAARDE":        _format_eur_nl(data["product_value"]),
        "WAARDE_SCHADE": _format_eur_nl(data["product_value"]),
        "BESCHRIJVING":  data["product_name"],

        # ─── Рассказы ───
        "RECIT":          recit_text,
        "STATUS_VAN_ZAAK": status_zaak_text,

        # ─── Футер ───
        "VERSLAG_AFGEDRUKT":  verslag_afgedrukt,
        "ONDERTEKEND_DOOR":   ingezonden_door,

        # ─── Подпись (base64 data-URL) ───
        "SIGNATURE": signature_data_url,
    }


def build_payload_for_legit_nl(data: dict[str, Any]) -> dict[str, Any]:
    """
    Payload для хранения в БД (legit-заявка NL).

    Содержит:
      • все данные, которые ввёл юзер;
      • сгенерированные поля (полицейские, физические параметры,
        телефоны, last4_card, eye_color, hair_color) — чтобы при вводе
        Legit № админом получить СТАБИЛЬНЫЙ результат.
    """
    ingezonden_door, ordonnateur = choose_nl_officers()
    height, weight = generate_body_params(data["gender"])
    mobile, landline = generate_dutch_phone_pair()
    last4_card = generate_last4_digits()
    eye_color = generate_eye_color()
    hair_color = generate_hair_color()

    return {
        # ─── Введено юзером ───
        "name":               data["name"],
        "gender":             data["gender"],
        "birth_date":         data["birth_date"],
        "address":            data["address"],
        "police_street":      data["police_street"],
        "police_zip":         data["police_zip"],
        "police_city":        data["police_city"],
        "police_phone":       data["police_phone"],
        "tracking_number":    data["tracking_number"],
        "order_number":       data["order_number"],
        "product_name":       data["product_name"],
        "product_category":   data["product_category"],
        "product_brand":      data["product_brand"],
        "product_model":      data["product_model"],
        "product_color":      data["product_color"],
        "product_value":      data["product_value"],
        "order_date":         data["order_date"],
        "delivery_date":      data["delivery_date"],
        "police_report_date": data["police_report_date"],
        "variant":            data.get("variant", "legit"),
        "country":            "netherlands",

        # ─── Сгенерировано СЕЙЧАС (для стабильности) ───
        "ingezonden_door": ingezonden_door,
        "ordonnateur":     ordonnateur,
        "height":          height,
        "weight":          weight,
        "mobile":          mobile,
        "landline":        landline,
        "last4_card":      last4_card,
        "eye_color":       eye_color,
        "hair_color":      hair_color,
    }


# ═══════════════════════════════════════════════════════════════
# ПОДПИСЬ (base64)
# ═══════════════════════════════════════════════════════════════

def _build_signature_data_url(officer_name: str) -> str:
    """
    Читает PNG подписи из assets/policies/netherlands/signatures/
    и возвращает data-URL (base64).
    """
    path = (
        ASSETS_ROOT / "netherlands" / "signatures" / f"{officer_name}.png"
    )
    if not path.is_file():
        logger.warning("Подпись не найдена: {}", path)
        return ""

    try:
        raw = path.read_bytes()
    except Exception as e:
        logger.warning("Не удалось прочитать подпись {}: {}", path, e)
        return ""

    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/png;base64,{b64}"


# ═══════════════════════════════════════════════════════════════
# РАССКАЗЫ
# ═══════════════════════════════════════════════════════════════

def _build_recit(
    *,
    data: dict[str, Any],
    height: int,
    weight: int,
    eye_color: str,
    hair_color: str,
    last4_card: str,
) -> str:
    """
    Рассказ для страницы 1 (RECIT).

    Дата в длинном формате: '9 juni 2026'.
    Используется 'de koper' / 'het slachtoffer'.
    """
    name = data["name"]
    product_name = data["product_name"]
    product_brand = data["product_brand"]
    value = _format_eur_nl(data["product_value"])
    tracking = data["tracking_number"]
    order_number = data["order_number"]
    address = data["address"]

    order_d = date.fromisoformat(data["order_date"])
    delivery_d = date.fromisoformat(data["delivery_date"])
    police_d = date.fromisoformat(data["police_report_date"])

    order_d_long = format_dutch_long_date(order_d)
    delivery_d_long = format_dutch_long_date(delivery_d)
    police_d_long = format_dutch_long_date(police_d)

    delivery_d_short = delivery_d.strftime("%d.%m.%Y")
    police_d_short = police_d.strftime("%d.%m.%Y")

    return (
        f"Bij het incident dat plaatsvond op {delivery_d_long} gaat het om "
        f"een geval waarbij het bestelde product niet correct aan de ontvanger "
        f"werd geleverd.\n\n"

        f"Het slachtoffer, {name}, geboren op "
        f"{date.fromisoformat(data['birth_date']).strftime('%d.%m.%Y')} "
        f"({height} cm lang, {weight} kg zwaar, "
        f"{hair_color.lower()} haar, {eye_color.lower()} ogen), woonachtig aan "
        f"{address}, Nederland, bestelde op {order_d_long} via de online winkel "
        f"{product_brand} het product „{product_name}”.\n\n"

        f"De totale waarde van het product bedroeg {value}. De betaling werd "
        f"verricht met een betaalkaart waarvan de laatste vier cijfers "
        f"{last4_card} zijn. De bestelling werd geregistreerd onder ordernummer "
        f"{order_number}.\n\n"

        f"De levering zou plaatsvinden via de koeriersdienst DHL. Volgens de "
        f"trackinginformatie met verzendnummer {tracking} werd het pakket op "
        f"{delivery_d_short} gemarkeerd als succesvol afgeleverd op het "
        f"opgegeven adres. De koper bevestigt echter nadrukkelijk dat het pakket "
        f"nooit daadwerkelijk door haar is ontvangen.\n\n"

        f"Na het verschijnen van de status „geleverd” op {delivery_d_short} "
        f"werd vastgesteld dat de zending ontbrak en het bestelde product op "
        f"geen enkele wijze in het bezit van de koper is gekomen. Het pakket kon "
        f"niet worden gevonden op of rondom het afleveradres, noch is het "
        f"afgegeven bij directe buren of op een bekende veilige locatie. "
        f"Hoewel het trackingsysteem een succesvolle aflevering toont, ontbreekt "
        f"elk spoor van de goederen.\n\n"

        f"Na het constateren van de vermissing heeft de koper direct contact "
        f"opgenomen met de verkoper {product_brand} om tot een minnelijke "
        f"oplossing te komen, zoals een volledige terugbetaling of een "
        f"kosteloze vervanging van het product. Dit proces verliep moeizaam "
        f"omdat de transportdienst vasthield aan de status van een succesvolle "
        f"levering. Op {police_d_long} werd de koper formeel geadviseerd om een "
        f"officiële aangifte te doen bij de politie om het onderzoek voort te "
        f"kunnen zetten. Om verdere vertragingen in de schadeafwikkeling te "
        f"voorkomen, heeft {name} op {police_d_short} zelfstandig aangifte "
        f"gedaan bij de politie.\n\n"

        f"Op basis van de beschikbare informatie staat vast dat de zending "
        f"administratief als afgeleverd staat geregistreerd, maar dat de "
        f"feitelijke overdracht aan de rechtmatige koper nooit heeft "
        f"plaatsgevonden. Dit duidt op een ernstige onregelmatigheid, een "
        f"foutieve bezorging aan een onbevoegde derde, verlies tijdens de "
        f"laatste fase van het distributieproces of een ongeoorloofde "
        f"ontvreemding van de zending.\n\n"

        f"Conform de wettelijke bepalingen omtrent de consumentenkoop is de "
        f"verkoper verplicht om de overeengekomen goederen daadwerkelijk en in "
        f"goede orde aan de koper te leveren. Aangezien het bestelde product "
        f"tot op heden niet is aangekomen, wordt verzocht om een volledige "
        f"controle van dit incident en een passende structurele oplossing. Deze "
        f"dient te bestaan uit een kosteloze herlevering van het bestelde "
        f"product of een volledige terugstorting van het reeds betaalde "
        f"aankoopbedrag van {value}."
    )


def _build_status_zaak(
    *,
    data: dict[str, Any],
    last4_card: str,
) -> str:
    """
    Рассказ для страницы 2 (STATUS VAN DE ZAAK).
    Тот же формат дат, но перефразирование.
    """
    name = data["name"]
    product_name = data["product_name"]
    product_brand = data["product_brand"]
    value = _format_eur_nl(data["product_value"])
    tracking = data["tracking_number"]
    order_number = data["order_number"]

    order_d = date.fromisoformat(data["order_date"])
    delivery_d = date.fromisoformat(data["delivery_date"])
    police_d = date.fromisoformat(data["police_report_date"])

    order_d_long = format_dutch_long_date(order_d)
    delivery_d_long = format_dutch_long_date(delivery_d)
    police_d_long = format_dutch_long_date(police_d)

    delivery_d_short = delivery_d.strftime("%d.%m.%Y")
    police_d_short = police_d.strftime("%d.%m.%Y")

    return (
        f"Op basis van de bovenstaande feiten kan worden vastgesteld dat de "
        f"koper, {name}, het bestelde product niet heeft ontvangen.\n\n"

        f"Hoewel het pakket volgens de trackinginformatie van DHL als geleverd "
        f"werd gemarkeerd op {delivery_d_short}, is de zending nooit "
        f"daadwerkelijk bij de koper aangekomen.\n\n"

        f"Dit betekent dat de levering feitelijk niet correct is uitgevoerd. "
        f"Het feit dat de zending als afgeleverd staat geregistreerd terwijl de "
        f"koper het pakket niet heeft ontvangen, wijst op een ernstige "
        f"tekortkoming in de nakoming van de overeenkomst, waarvoor de verkoper "
        f"{product_brand} verantwoordelijk blijft totdat het product "
        f"daadwerkelijk aan de koper is overgedragen.\n\n"

        f"De koper heeft de verkoper tijdig op de hoogte gesteld van het "
        f"probleem en verzocht om een passende oplossing. Tot op heden is er "
        f"echter geen adequate oplossing geboden, ondanks de duidelijke aard "
        f"van het probleem.\n\n"

        f"Volgens het Burgerlijk Wetboek, Boek 7, is de verkoper verplicht om "
        f"de gekochte goederen daadwerkelijk aan de koper te leveren. In dit "
        f"geval is hiervan duidelijk geen sprake, aangezien het bestelde "
        f"product „{product_name}” nooit door de koper is ontvangen, ondanks "
        f"dat de trackinginformatie anders aangeeft.\n\n"

        f"De bestelling met ordernummer {order_number} werd geplaatst op "
        f"{order_d_long}. De levering stond gepland via DHL onder "
        f"trackingnummer {tracking}. De koper heeft een bedrag van {value} "
        f"betaald met een betaalkaart waarvan de laatste vier cijfers "
        f"{last4_card} zijn.\n\n"

        f"Wij verzoeken daarom om een passende oplossing, bestaande uit een "
        f"terugbetaling van het door de koper betaalde bedrag van {value}, dan "
        f"wel een kosteloze levering van een vervangend product binnen een "
        f"redelijke termijn."
    )


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _split_name_nl(full_name: str) -> tuple[str, str]:
    """
    'Olena Holub' → ('Olena', 'Holub').
    Если слов больше двух — первое = имя, остальное = фамилия.
    """
    parts = full_name.split()
    if len(parts) == 1:
        return parts[0], parts[0]
    return parts[0], " ".join(parts[1:])


def _format_eur_nl(value: float) -> str:
    """669.99 → '669,99€'."""
    return f"{value:.2f}".replace(".", ",") + "€"


def _generate_email_nl(name: str) -> str:
    """'Olena Holub' → 'olena.holub42@gmail.com'."""
    parts = name.lower().split()
    first = parts[0] if parts else "user"
    last = parts[1] if len(parts) > 1 else "mail"
    suffix = random.randint(10, 99)
    return f"{first}.{last}{suffix}@gmail.com"


# ═══════════════════════════════════════════════════════════════
# ИМЯ ФАЙЛА ИЗ НОМЕРА ОТЧЁТА
# ═══════════════════════════════════════════════════════════════

def filename_from_report_number_nl(report_number: str) -> str:
    """
    Превращает номер отчёта в безопасное имя PDF-файла.

    Примеры:
        '#7289580'              → '7289580.pdf'
        '#ONL-20261012-123456'  → 'ONL-20261012-123456.pdf'
        'POLITIE 123/45'        → 'POLITIE_123_45.pdf'

    Если после очистки пусто — 'politierapport.pdf'.
    """
    import re as _re

    cleaned = (report_number or "").lstrip("#").strip()
    cleaned = _re.sub(r'[\\/:*?"<>|\s]+', "_", cleaned)
    cleaned = cleaned.strip("_")

    if not cleaned:
        cleaned = "politierapport"

    return f"{cleaned}.pdf"