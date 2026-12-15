"""
Универсальный рендерер PDF-чеков (Playwright + Chromium).

Принцип:
  1. Читаем HTML-шаблон.
  2. Через BeautifulSoup подставляем значения в плейсхолдеры:
     • ТЕКСТОВЫЕ   {{__KEY__}}  → заменяются на текст (экранируется)
     • HTML        {{__KEY__}}  → заменяются на HTML-узлы (SVG, img, ...)
  3. Рендерим в PDF через Chromium (Playwright).

Браузер запускается ОДИН РАЗ при старте бота (start_playwright),
переиспользуется для всех рендеров, закрывается при остановке
(stop_playwright).

Все методы — async, потому что Playwright async API.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag
from playwright.async_api import (
    async_playwright,
    Browser,
    Playwright,
)

from utils.logger import logger


# ─── Глобальный singleton ──────────────────────────────────────
_playwright: Playwright | None = None
_browser: Browser | None = None


# ─── Регулярка для плейсхолдеров ───────────────────────────────
PLACEHOLDER_RE = re.compile(r"\{\{__([A-Z0-9_]+)__\}\}")


# ─── Ключи, значения которых нужно вставлять как HTML ─────────
# Значения из этого множества НЕ экранируются, а парсятся как HTML.
# Пример: QR_CODE приходит как <svg>...</svg>, и его нужно вставить
# как реальный DOM-узел, а не как текст.
HTML_PLACEHOLDER_KEYS: set[str] = {
    "QR_CODE",
    "SIGNATURE_SVG",
    "BARCODE",
}
"""Ключи плейсхолдеров, значения которых вставляются как HTML."""


# ═══════════════════════════════════════════════════════════════
# ЖИЗНЕННЫЙ ЦИКЛ БРАУЗЕРА
# ═══════════════════════════════════════════════════════════════

async def start_playwright() -> None:
    """
    Запускает Chromium один раз при старте бота.
    Вызывается из main.py перед polling.
    """
    global _playwright, _browser
    if _browser is not None:
        logger.debug("Playwright уже запущен")
        return

    logger.info("Запуск Playwright (Chromium)…")
    _playwright = await async_playwright().start()
    _browser = await _playwright.chromium.launch(
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--font-render-hinting=none",   # чётче шрифты
        ],
    )
    logger.info("Playwright Chromium запущен")


async def stop_playwright() -> None:
    """
    Закрывает браузер. Вызывается при остановке бота.
    """
    global _playwright, _browser
    if _browser is not None:
        try:
            await _browser.close()
            logger.info("Playwright Chromium остановлен")
        except Exception as e:
            logger.warning("Ошибка при остановке браузера: {}", e)
        _browser = None

    if _playwright is not None:
        try:
            await _playwright.stop()
        except Exception as e:
            logger.warning("Ошибка при остановке Playwright: {}", e)
        _playwright = None


# ═══════════════════════════════════════════════════════════════
# ОСНОВНАЯ ФУНКЦИЯ РЕНДЕРА
# ═══════════════════════════════════════════════════════════════

async def render_receipt_pdf(
    template_path: str | Path,
    substitutions: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """
    Рендерит HTML-шаблон в PDF с подстановкой значений.

    Плейсхолдеры вида {{__KEY__}} заменяются на значения из substitutions.
    Ключи из HTML_PLACEHOLDER_KEYS вставляются как HTML-узлы
    (используется для QR-кодов, inline-SVG, img и т.п.).

    :param template_path: путь к HTML-шаблону
    :param substitutions: словарь {KEY: value} для плейсхолдеров {{__KEY__}}
    :param output_path: путь к итоговому PDF
    :return: Path к созданному PDF
    """
    if _browser is None:
        raise RuntimeError(
            "Playwright не запущен. Вызовите start_playwright() при старте бота."
        )

    template_path = Path(template_path).resolve()
    output_path = Path(output_path).resolve()

    if not template_path.is_file():
        raise FileNotFoundError(f"Шаблон не найден: {template_path}")

    # ─── Читаем HTML ───
    html_text = template_path.read_text(encoding="utf-8")

    # ─── Парсим ───
    soup = BeautifulSoup(html_text, "html.parser")

    # ─── Сразу инжектим <base> в <head>, чтобы относительные пути
    #     (logo.png) резолвились в папку шаблона.
    base_dir = template_path.parent.as_uri() + "/"   # file:///C:/.../mediamarkt_nl/
    head = soup.find("head")
    if head is not None:
        base_tag = soup.new_tag("base", href=base_dir)
        head.insert(0, base_tag)
        logger.debug("PDF-рендер: <base href={}> добавлен", base_dir)

    # ─── Заменяем плейсхолдеры ───
    text_count, html_count = _replace_all_placeholders(soup, substitutions)

    logger.debug(
        "PDF-рендер {}: текст={}, html={}",
        template_path.name, text_count, html_count,
    )

    final_html = str(soup)

    # ─── Готовим output ───
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # ─── Рендерим через Chromium ───
    context = await _browser.new_context()
    try:
        page = await context.new_page()
        await page.set_content(final_html, wait_until="load")
        await page.pdf(
            path=str(output_path),
            format="A4",
            print_background=True,
            margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            prefer_css_page_size=True,
        )
    finally:
        await context.close()

    logger.info("PDF сгенерирован: {}", output_path)
    return output_path


def _replace_all_placeholders(
    soup: BeautifulSoup | Tag,
    substitutions: dict[str, Any],
) -> tuple[int, int]:
    """
    Обходит DOM и заменяет {{__KEY__}} на значения:

      1. В ТЕКСТОВЫХ нодах — как текст (экранируется автоматически).
      2. В АТРИБУТАХ — как текст (для атрибутов экранирование не нужно,
         BeautifulSoup сам корректно отдаст значение).

    Для ключей из HTML_PLACEHOLDER_KEYS (в текстовых нодах) — вставляет
    как HTML-узлы (SVG, img, ...). В атрибутах HTML-вставка не поддерживается.

    Возвращает (кол-во текстовых замен, кол-во HTML-замен).
    """
    text_count = 0
    html_count = 0

    # ─── 1. ТЕКСТОВЫЕ НОДЫ ───
    for node in soup.find_all(string=PLACEHOLDER_RE):
        original = str(node)

        single_match = PLACEHOLDER_RE.fullmatch(original.strip())
        if single_match and single_match.group(1) in HTML_PLACEHOLDER_KEYS:
            key = single_match.group(1)
            if key not in substitutions:
                logger.warning("HTML-плейсхолдер {} не найден", key)
                continue

            html_value = str(substitutions[key])
            try:
                fragment = BeautifulSoup(html_value, "html.parser")
                tag = fragment.find(True)
                if tag is not None:
                    node.replace_with(tag)
                else:
                    node.replace_with(NavigableString(""))
                html_count += 1
            except Exception as e:
                logger.warning(
                    "Не удалось вставить HTML для {}: {}", key, e,
                )
                node.replace_with(NavigableString(html_value))
                text_count += 1
            continue

        def repl(match: re.Match) -> str:
            key = match.group(1)
            if key not in substitutions:
                logger.warning("Плейсхолдер {} не найден", key)
                return match.group(0)
            return str(substitutions[key])

        new_text = PLACEHOLDER_RE.sub(repl, original)
        if new_text != original:
            node.replace_with(NavigableString(new_text))
            text_count += 1

    # ─── 2. АТРИБУТЫ ───
    for tag in soup.find_all(True):
        # Проверяем все атрибуты тега
        for attr_name, attr_value in list(tag.attrs.items()):
            # Пропускаем списки (class, style могут быть list в bs4)
            if isinstance(attr_value, list):
                continue

            if not isinstance(attr_value, str):
                continue

            if not PLACEHOLDER_RE.search(attr_value):
                continue

            def repl_attr(match: re.Match) -> str:
                key = match.group(1)
                if key not in substitutions:
                    logger.warning("Плейсхолдер {} не найден (атрибут)", key)
                    return match.group(0)
                return str(substitutions[key])

            new_value = PLACEHOLDER_RE.sub(repl_attr, attr_value)
            if new_value != attr_value:
                tag.attrs[attr_name] = new_value
                text_count += 1

    return text_count, html_count