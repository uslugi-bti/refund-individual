"""
Генератор штрихкодов Code 39 для встраивания в PDF-шаблоны.

Генерирует PNG через python-barcode (ImageWriter) и возвращает
data-URL, который можно вставить прямо в <img src="...">.

Это надёжнее, чем SVG: Chromium рендерит <img> по точным размерам,
указанным в атрибутах width/height, без искажения пропорций.

Пример:
    from services.barcode_generator import generate_barcode_data_url

    data_url = generate_barcode_data_url("524R037319")
    substitutions["BARCODE"] = f'<img src="{data_url}" style="width:220px;height:50px;">'
"""

from __future__ import annotations

import base64
import io

import barcode
from barcode.writer import ImageWriter

from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКИ ПО УМОЛЧАНИЮ
# ═══════════════════════════════════════════════════════════════

DEFAULT_MODULE_WIDTH = 0.3
"""Ширина одного модуля (тонкой полосы) в mm. Меньше — компактнее."""

DEFAULT_MODULE_HEIGHT = 12.0
"""Высота полос в mm."""

DEFAULT_DPI = 400
"""DPI для рендера. Больше DPI — чётче штрихкод."""


def generate_barcode_data_url(
    data: str,
    *,
    module_width: float = DEFAULT_MODULE_WIDTH,
    module_height: float = DEFAULT_MODULE_HEIGHT,
    dpi: int = DEFAULT_DPI,
) -> str:
    """
    Генерирует штрихкод Code 39 и возвращает data-URL PNG.

    :param data: данные для кодирования (A–Z, 0–9, -, ., $, /, +, %, space)
    :param module_width: ширина модуля (тонкой полосы) в mm
    :param module_height: высота полос в mm
    :param dpi: разрешение рендера
    :return: строка вида "data:image/png;base64,..."
    """
    if not data:
        raise ValueError("Barcode data не может быть пустым")

    code39 = barcode.get_barcode_class("code39")
    instance = code39(data, writer=ImageWriter())

    options = {
        "module_width": module_width,
        "module_height": module_height,
        "quiet_zone": 0.0,          # без белых полей по бокам
        "write_text": False,         # без текста под штрихкодом
        "dpi": dpi,
    }

    buffer = io.BytesIO()
    instance.write(buffer, options=options)
    png_bytes = buffer.getvalue()

    b64 = base64.b64encode(png_bytes).decode("ascii")
    data_url = f"data:image/png;base64,{b64}"

    logger.debug(
        "Barcode Code39 сгенерирован: data='{}', {} байт PNG",
        data, len(png_bytes),
    )
    return data_url


def generate_barcode_img_html(
    data: str,
    *,
    width_px: int = 220,
    height_px: int = 50,
    **kwargs,
) -> str:
    """
    Удобная обёртка: сразу возвращает готовый <img>-тег с data-URL
    и фиксированными размерами.

    :param data: данные для кодирования
    :param width_px: ширина в пикселях
    :param height_px: высота в пикселях
    :return: HTML-строка <img src="..." style="...">
    """
    data_url = generate_barcode_data_url(data, **kwargs)
    return (
        f'<img src="{data_url}" '
        f'style="width:{width_px}px;height:{height_px}px;'
        f'display:block;image-rendering:pixelated;" alt="">'
    )