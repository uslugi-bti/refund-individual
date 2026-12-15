"""
Генератор QR-кодов для встраивания в PDF-шаблоны.

Использует segno (чистый Python, без зависимостей от Pillow/PIL).
Возвращает inline SVG-строку, которую можно вставить прямо в HTML —
Playwright (Chromium) отрендерит её нативно.

Пример:
    from services.qr_generator import generate_qr_svg

    qr_svg = generate_qr_svg(
        data="ONLNR|282054343|N601|742|2025-11-06|8104161481",
        size=75,          # ширина/высота в px (как в шаблоне)
        border=0,         # без белой рамки
    )
    substitutions["QR_CODE"] = qr_svg

Затем в шаблоне: {{__QR_CODE__}} → заменится на <svg>...</svg>
"""

from __future__ import annotations

import io
from typing import Any

import segno

from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКИ ПО УМОЛЧАНИЮ
# ═══════════════════════════════════════════════════════════════

DEFAULT_ERROR_LEVEL = "M"
"""Уровень коррекции ошибок (L/M/Q/H). M — оптимально для чеков."""

DEFAULT_SCALE = 1
"""Множитель модуля QR. При size=75 и 25 модулях QR scale=3."""


def generate_qr_svg(
    data: str,
    *,
    size: int | None = 75,
    border: int = 0,
    error_level: str = DEFAULT_ERROR_LEVEL,
    dark: str = "#000000",
    light: str | None = None,
) -> str:
    """
    Генерирует QR-код и возвращает его как inline SVG-строку.

    :param data: данные для кодирования (произвольная строка)
    :param size: желаемый размер в px (ширина и высота). None = авто.
    :param border: толщина рамки в модулях (0 = без рамки)
    :param error_level: уровень коррекции L/M/Q/H
    :param dark: цвет модулей (по умолчанию чёрный)
    :param light: цвет фона (None = прозрачный)
    :return: строка с <svg>...</svg>
    """
    if not data:
        raise ValueError("QR data не может быть пустым")

    qr = segno.make(data, error=error_level)

    # ─── Считаем scale так, чтобы попасть в нужный размер ───
    scale = DEFAULT_SCALE
    if size is not None:
        # Количество модулей в матрице QR + border с двух сторон
        modules = qr.symbol_size(scale=1, border=border)[0]
        if modules > 0:
            # Округляем scale так, чтобы итоговый размер был близок к size
            scale = max(1, round(size / modules))

    # ─── Генерируем SVG в буфер ───
    # segno.save() с kind='svg' пишет BYTES, поэтому BytesIO + decode.
    buffer = io.BytesIO()
    qr.save(
        buffer,
        kind="svg",
        scale=scale,
        border=border,
        dark=dark,
        light=light,
        xmldecl=False,
        svgns=True,
        nl=False,      # без лишних переводов строк
    )
    svg_str = buffer.getvalue().decode("utf-8")

    # ─── Чистим: убираем width/height, оставляем viewBox ───
    # Playwright/Chromium лучше работает, если размер задан через CSS,
    # а SVG масштабируется по viewBox.
    svg_str = _normalize_svg(svg_str)

    logger.debug(
        "QR сгенерирован: {} символов данных, {} символов SVG, scale={}",
        len(data), len(svg_str), scale,
    )
    return svg_str

def _normalize_svg(svg: str) -> str:
    """
    Убирает фиксированные width/height у <svg>, чтобы элемент
    подчинялся CSS-ширине/высоте, заданной в шаблоне.
    """
    import re

    # Убираем width="..." и height="..." (только у корневого <svg>)
    svg = re.sub(r'(<svg[^>]*?)\s+width="[^"]*"', r'\1', svg, count=1)
    svg = re.sub(r'(<svg[^>]*?)\s+height="[^"]*"', r'\1', svg, count=1)
    return svg


# ═══════════════════════════════════════════════════════════════
# ФАБРИКА ДЛЯ MEDIAMARKT NL
# ═══════════════════════════════════════════════════════════════

def build_mediamarkt_nl_qr_payload(
    bestelnummer: str,
    besteldatum_iso: str,
    factuurnummer: str,
) -> str:
    """
    Формирует payload QR-кода для MediaMarkt NL.

    Формат:
        ONLNR|{Bestelnummer}|N{3 цифры}|{3 цифры}|{Besteldatum ISO}|{Factuurnummer}

    Пример:
        ONLNR|282054343|N601|742|2025-11-06|8104161481

    :param bestelnummer: 9 цифр
    :param besteldatum_iso: дата в ISO-формате (YYYY-MM-DD)
    :param factuurnummer: 10 цифр
    :return: строка payload
    """
    import random

    n_prefix = f"N{random.randint(100, 999)}"
    middle = str(random.randint(100, 999))
    return f"ONLNR|{bestelnummer}|{n_prefix}|{middle}|{besteldatum_iso}|{factuurnummer}"