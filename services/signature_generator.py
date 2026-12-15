"""
Генератор SVG-подписи по Имени и Фамилии.

Особенности:
  • Каждая буква рисуется как скорописный штрих (латиница + кириллица).
  • Буквы слитно соединяются в слове.
  • Первая буква — крупная заглавная.
  • В конце — росчерк (flourish).
  • Имя АВТОМАТИЧЕСКИ СОКРАЩАЕТСЯ (10+ вариантов): "E Skry", "Skrynnyk", "E.S.", ...
  • Подпись ДЕТЕРМИНИРОВАНА от имени + variant.

Использование:
    from services.signature_generator import generate_signature_svg

    svg = generate_signature_svg("YEVHEN SKRYNNYK")
    substitutions["SIGNATURE_SVG"] = svg
"""

from __future__ import annotations

import hashlib
import math
import random
import unicodedata
from xml.sax.saxutils import escape

from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКИ ПО УМОЛЧАНИЮ
# ═══════════════════════════════════════════════════════════════

DEFAULT_STROKE = 2.4          # толщина линии (было 3.0 — чуть тоньше для компактности)
DEFAULT_VARIANT = 0
DEFAULT_SLANT = 14.0
UNIT = 18.0                   # было 26.0 — подпись меньше
PAD = 8                       # было 24 — меньше отступ

# ─── Цвета чернил (с уклоном в сине-чёрный) ───
COLOR_VARIANTS: tuple[str, ...] = (
    "#102a6b",   # navy (по умолчанию)
    "#0b1f52",   # глубокий синий
    "#1a3a8f",   # ярко-синий
    "#111111",   # почти чёрный
    "#1c1c1c",   # чёрный
    "#0d1b3e",   # тёмно-синий
)


# ═══════════════════════════════════════════════════════════════
# СКОРОПИСНЫЙ ШРИФТ
# ═══════════════════════════════════════════════════════════════
# (без изменений — глифы те же, что были)


def _dot(x, y):
    return [(x - 0.03, y - 0.02), (x + 0.05, y + 0.04)]


_LOOP_UP = [(0.1, 0.2), (0.35, 1.0), (0.5, 1.8), (0.4, 2.05), (0.22, 1.8)]
_BOWL_A = [(0.62, 0.88), (0.3, 0.96), (0.08, 0.62), (0.15, 0.15), (0.4, 0.04)]

G = {}

G["a"] = (0.95, _BOWL_A + [(0.66, 0.45), (0.7, 0.92), (0.72, 0.35), (0.95, 0.1)], [])
G["o"] = (1.0, [(0.45, 0.95), (0.15, 0.7), (0.12, 0.25), (0.42, 0.03), (0.72, 0.25),
                (0.7, 0.72), (0.45, 0.95), (0.75, 0.98), (1.0, 0.9)], [])
G["c"] = (0.85, [(0.72, 0.82), (0.4, 0.97), (0.12, 0.7), (0.12, 0.25), (0.4, 0.03),
                 (0.72, 0.12), (0.85, 0.2)], [])
G["e"] = (0.8, [(0.15, 0.4), (0.5, 0.62), (0.55, 0.9), (0.35, 0.98), (0.15, 0.78),
                (0.1, 0.3), (0.3, 0.03), (0.6, 0.1), (0.8, 0.2)], [])
G["i"] = (0.5, [(0.2, 0.85), (0.26, 0.45), (0.32, 0.08), (0.5, 0.1)], [_dot(0.22, 1.4)])
G["u"] = (1.0, [(0.1, 0.85), (0.15, 0.2), (0.4, 0.05), (0.65, 0.4), (0.7, 0.92),
                (0.72, 0.35), (0.8, 0.1), (1.0, 0.1)], [])
G["n"] = (0.95, [(0.1, 0.85), (0.12, 0.12), (0.15, 0.6), (0.4, 0.95), (0.7, 0.7),
                 (0.72, 0.12), (0.95, 0.1)], [])
G["m"] = (1.4, [(0.1, 0.85), (0.12, 0.12), (0.15, 0.6), (0.38, 0.95), (0.6, 0.65),
                (0.62, 0.12), (0.65, 0.6), (0.9, 0.95), (1.12, 0.65), (1.14, 0.12),
                (1.4, 0.1)], [])
G["r"] = (0.75, [(0.1, 0.85), (0.12, 0.12), (0.16, 0.6), (0.38, 0.92), (0.62, 0.88),
                 (0.75, 0.82)], [])
G["s"] = (0.8, [(0.2, 0.8), (0.45, 0.95), (0.45, 0.7), (0.25, 0.45), (0.35, 0.1),
                (0.6, 0.08), (0.8, 0.12)], [])
G["l"] = (0.85, _LOOP_UP + [(0.3, 1.0), (0.42, 0.3), (0.55, 0.08), (0.85, 0.1)], [])
G["h"] = (1.2, _LOOP_UP + [(0.28, 1.0), (0.32, 0.12), (0.38, 0.6), (0.65, 0.95),
                           (0.92, 0.7), (0.94, 0.12), (1.2, 0.1)], [])
G["b"] = (1.05, _LOOP_UP + [(0.3, 1.0), (0.32, 0.2), (0.6, 0.95), (0.92, 0.7),
                            (0.9, 0.25), (0.6, 0.03), (1.05, 0.1)], [])
G["k"] = (0.95, _LOOP_UP + [(0.28, 1.0), (0.3, 0.12), (0.33, 0.45), (0.55, 0.85),
                            (0.7, 0.7), (0.45, 0.45), (0.4, 0.4), (0.6, 0.15),
                            (0.95, 0.1)], [])
G["t"] = (0.75, [(0.3, 1.45), (0.28, 0.8), (0.32, 0.2), (0.5, 0.05), (0.75, 0.15)],
          [[(0.0, 0.97), (0.35, 1.0), (0.65, 1.03)]])
G["f"] = (0.7, [(0.5, 0.8), (0.6, 1.7), (0.5, 2.05), (0.3, 1.85), (0.35, 1.0), (0.3, 0.0),
                (0.2, -0.7), (0.0, -0.9), (-0.1, -0.6), (0.15, -0.2), (0.45, 0.2),
                (0.7, 0.1)], [[(0.0, 0.97), (0.35, 1.0), (0.7, 1.03)]])
G["d"] = (1.05, _BOWL_A + [(0.62, 0.3), (0.7, 1.2), (0.78, 1.9), (0.6, 2.05), (0.5, 1.8),
                           (0.62, 1.0), (0.7, 0.3), (0.9, 0.1), (1.05, 0.1)], [])
G["g"] = (0.9, _BOWL_A + [(0.65, 0.4), (0.72, 0.9), (0.72, 0.2), (0.65, -0.6),
                          (0.4, -0.95), (0.12, -0.75), (0.2, -0.4), (0.55, -0.1),
                          (0.9, 0.1)], [])
G["p"] = (0.95, [(0.12, 0.85), (0.1, 0.0), (0.1, -0.95), (0.12, -0.3), (0.15, 0.4),
                 (0.45, 0.95), (0.8, 0.7), (0.78, 0.25), (0.45, 0.03), (0.95, 0.12)], [])
G["q"] = (1.0, _BOWL_A + [(0.65, 0.4), (0.72, 0.9), (0.72, 0.0), (0.7, -0.9),
                          (0.95, -0.4), (1.0, 0.1)], [])
G["y"] = (1.0, [(0.1, 0.85), (0.15, 0.2), (0.4, 0.05), (0.65, 0.4), (0.7, 0.92),
                (0.68, 0.0), (0.6, -0.7), (0.35, -0.95), (0.15, -0.7), (0.3, -0.35),
                (0.7, -0.1), (1.0, 0.1)], [])
G["j"] = (0.55, [(0.3, 0.85), (0.3, 0.0), (0.22, -0.7), (0.0, -0.9), (-0.1, -0.65),
                 (0.15, -0.3), (0.5, 0.1)], [_dot(0.3, 1.4)])
G["v"] = (1.0, [(0.1, 0.85), (0.35, 0.05), (0.55, 0.6), (0.8, 0.95), (1.0, 0.9)], [])
G["w"] = (1.2, [(0.1, 0.85), (0.28, 0.05), (0.45, 0.7), (0.62, 0.05), (0.8, 0.85),
                (1.0, 0.95), (1.2, 0.9)], [])
G["x"] = (0.9, [(0.1, 0.8), (0.5, 0.45), (0.9, 0.1)],
          [[(0.85, 0.85), (0.45, 0.45), (0.05, 0.05)]])
G["z"] = (0.85, [(0.1, 0.85), (0.7, 0.9), (0.15, 0.15), (0.4, 0.0), (0.85, 0.1)], [])

for _c, _l in {"а": "a", "о": "o", "е": "e", "с": "c", "р": "p", "у": "y", "и": "u",
               "п": "n", "т": "m", "і": "i", "х": "x"}.items():
    G[_c] = G[_l]

G["й"] = (G["u"][0], G["u"][1], [[(0.3, 1.38), (0.5, 1.22), (0.7, 1.38)]])
G["ё"] = (G["e"][0], G["e"][1], [_dot(0.3, 1.3), _dot(0.55, 1.3)])
G["ї"] = (G["i"][0], G["i"][1], [_dot(0.1, 1.3), _dot(0.35, 1.3)])
G["к"] = (0.9, [(0.1, 0.9), (0.1, 0.1), (0.15, 0.45), (0.55, 0.9), (0.4, 0.5), (0.3, 0.4),
                (0.55, 0.1), (0.9, 0.1)], [])
G["м"] = (1.05, [(0.1, 0.85), (0.1, 0.1), (0.12, 0.9), (0.4, 0.15), (0.68, 0.9),
                 (0.7, 0.1), (1.05, 0.1)], [])
G["н"] = (0.95, [(0.1, 0.85), (0.1, 0.1), (0.12, 0.5), (0.45, 0.5), (0.7, 0.9),
                 (0.72, 0.1), (0.95, 0.1)], [])
G["л"] = (0.95, [(0.05, 0.1), (0.3, 0.9), (0.55, 0.85), (0.7, 0.4), (0.72, 0.1),
                 (0.95, 0.1)], [])
G["в"] = (0.95, [(0.1, 0.95), (0.1, 0.1), (0.12, 0.5), (0.55, 0.85), (0.6, 0.62),
                 (0.3, 0.5), (0.7, 0.4), (0.78, 0.15), (0.4, 0.03), (0.95, 0.1)], [])
G["г"] = (0.9, [(0.1, 0.2), (0.15, 0.9), (0.7, 0.92), (0.9, 0.9)], [])
G["ґ"] = (G["г"][0], G["г"][1], [[(0.6, 1.3), (0.78, 1.15)]])
G["д"] = (0.95, [(0.1, 0.1), (0.3, 0.9), (0.62, 0.9), (0.64, 0.1), (0.66, -0.55),
                 (0.88, -0.6), (0.95, 0.1)], [])
G["б"] = (0.95, [(0.8, 1.75), (0.45, 1.7), (0.18, 1.0), (0.12, 0.4), (0.35, 0.03),
                 (0.7, 0.25), (0.62, 0.7), (0.3, 0.65), (0.95, 0.1)], [])
G["з"] = (0.8, [(0.1, 0.85), (0.45, 0.95), (0.55, 0.72), (0.3, 0.55), (0.6, 0.4),
                (0.6, 0.15), (0.35, 0.03), (0.8, 0.1)], [])
G["ж"] = (1.0, [(0.1, 0.9), (0.42, 0.5), (0.1, 0.1), (0.42, 0.5), (0.45, 0.95),
                (0.45, 0.05), (0.45, 0.5), (0.8, 0.9), (0.5, 0.5), (0.82, 0.1),
                (1.0, 0.1)], [])
G["ф"] = (G["o"][0], G["o"][1], [[(0.5, 1.6), (0.5, 0.4), (0.5, -0.9)]])
G["ц"] = (0.95, [(0.1, 0.85), (0.1, 0.1), (0.12, 0.5), (0.12, 0.05), (0.65, 0.1),
                 (0.7, 0.9), (0.68, 0.1), (0.7, -0.5), (0.9, -0.45)], [])
G["ч"] = (0.95, [(0.1, 0.9), (0.12, 0.6), (0.4, 0.45), (0.7, 0.5), (0.72, 0.9),
                 (0.72, 0.1), (0.95, 0.1)], [])
G["ш"] = (1.1, [(0.1, 0.85), (0.1, 0.1), (0.28, 0.9), (0.4, 0.1), (0.55, 0.9),
                (0.7, 0.1), (0.88, 0.9), (0.9, 0.1), (1.1, 0.1)], [])
G["щ"] = (1.15, [(0.1, 0.85), (0.1, 0.1), (0.28, 0.9), (0.4, 0.1), (0.55, 0.9),
                 (0.7, 0.1), (0.88, 0.9), (0.9, 0.1), (0.95, -0.5), (1.15, -0.45)], [])
G["ы"] = (1.0, [(0.1, 0.85), (0.1, 0.1), (0.12, 0.55), (0.45, 0.75), (0.55, 0.4),
                (0.35, 0.05), (0.18, 0.18), (0.75, 0.9), (0.78, 0.1), (1.0, 0.1)], [])
G["ь"] = (0.8, [(0.1, 0.85), (0.1, 0.1), (0.12, 0.5), (0.45, 0.7), (0.55, 0.4),
                (0.4, 0.1), (0.12, 0.05), (0.75, 0.1)], [])
G["ъ"] = G["ь"]
G["э"] = (0.8, [(0.1, 0.85), (0.4, 0.97), (0.7, 0.7), (0.7, 0.25), (0.4, 0.03),
                (0.1, 0.15), (0.8, 0.1)], [[(0.3, 0.5), (0.5, 0.5), (0.7, 0.5)]])
G["є"] = G["э"]
G["ю"] = (1.1, [(0.1, 0.85), (0.1, 0.1), (0.12, 0.5), (0.3, 0.5), (0.55, 0.95),
                (0.85, 0.7), (0.85, 0.25), (0.58, 0.03), (1.1, 0.1)], [])
G["я"] = (0.95, [(0.72, 0.9), (0.4, 0.97), (0.15, 0.78), (0.4, 0.52), (0.72, 0.5),
                 (0.72, 0.05), (0.95, 0.1)], [])


def _glyph_for(ch):
    c = ch.lower()
    if c in G:
        return G[c]
    base = unicodedata.normalize("NFD", c)[0]
    return G.get(base, G["o"])


# ═══════════════════════════════════════════════════════════════
# СОКРАЩЕНИЕ ИМЕНИ (АВТОГРАФ)
# ═══════════════════════════════════════════════════════════════

def _clean_part(value: str) -> str:
    """Оставляет только буквы (убирает точки, пробелы, дефисы)."""
    return "".join(ch for ch in value if ch.isalpha())


def _make_autograph_name(full_name: str, rng: random.Random) -> str:
    """
    Преобразует полное имя в сокращённую форму автографа.

    ~10 вариантов, выбирается случайно:

      "YEVHEN SKRYNNYK" может дать:
        • "E Skry"      — буква + 3-5 букв фамилии
        • "E. Skry"     — буква с точкой + часть фамилии
        • "E Skrynnyk"  — буква + вся фамилия (если короткая)
        • "Skrynnyk"    — только фамилия
        • "Skry"        — только часть фамилии
        • "E Sk"        — буква + 2 буквы фамилии
        • "YEVHEN S"    — имя + первая буква фамилии
        • "E.S."        — две буквы с точками
        • "ES"          — две буквы
        • "Skry E"      — фамилия + буква имени

    :param full_name: полное имя
    :param rng: random.Random, чтобы выбор был детерминированным
    :return: строка автографа
    """
    parts = full_name.strip().split()
    if not parts:
        return "A"

    # Только одно слово
    if len(parts) == 1:
        word = _clean_part(parts[0])
        if not word:
            return "A"
        if len(word) <= 5:
            return word.capitalize()
        # Разные обрезки
        choices = [
            word[: rng.randint(3, 5)].capitalize(),
            word[: rng.randint(4, 7)].capitalize(),
        ]
        return rng.choice(choices)

    first = _clean_part(parts[0])
    last = _clean_part(parts[-1])
    if not first:
        first = "A"
    if not last:
        last = "X"

    first_letter = first[0].upper()
    last_letter = last[0].upper()

    # ─── Все возможные варианты ───
    variants: list[str] = []

    # 1. E Skry (буква + часть фамилии)
    n = min(len(last), rng.randint(3, 5))
    variants.append(f"{first_letter} {last[:n].capitalize()}")

    # 2. E. Skry (с точкой)
    variants.append(f"{first_letter}. {last[:n].capitalize()}")

    # 3. E Sk (буква + 2 буквы фамилии — очень коротко)
    if len(last) >= 2:
        variants.append(f"{first_letter} {last[:2].capitalize()}")

    # 4. E Skrynnyk (буква + вся фамилия, если фамилия не слишком длинная)
    if len(last) <= 10:
        variants.append(f"{first_letter} {last.capitalize()}")

    # 5. Skrynnyk (только фамилия целиком, если не слишком длинная)
    if 4 <= len(last) <= 12:
        variants.append(last.capitalize())

    # 6. Skry (только часть фамилии)
    variants.append(last[: rng.randint(4, 6)].capitalize())

    # 7. YEVHEN S (имя + буква фамилии) — если имя не слишком длинное
    if len(first) <= 10:
        variants.append(f"{first.capitalize()} {last_letter}")

    # 8. E.S. (две буквы с точками)
    variants.append(f"{first_letter}.{last_letter}.")

    # 9. ES (две буквы)
    variants.append(f"{first_letter}{last_letter}")

    # 10. Skry E (фамилия + буква имени) — редко
    variants.append(f"{last[: rng.randint(3, 5)].capitalize()} {first_letter}")

    # ─── Иногда добавляем точку в конце (декоративно) ───
    chosen = rng.choice(variants)
    if rng.random() < 0.15 and not chosen.endswith("."):
        chosen += "."

    return chosen


# ═══════════════════════════════════════════════════════════════
# ГЕОМЕТРИЯ
# ═══════════════════════════════════════════════════════════════

def _catmull_rom_path(pts):
    if len(pts) < 2:
        return ""
    d = [f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"]
    n = len(pts)
    for i in range(n - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[i + 2] if i + 2 < n else pts[i + 1]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d.append(f"C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return " ".join(d)


def _build_word(word, x0, mult, unit, rise, rng):
    main, extras = [], []
    cursor = x0
    letters = [c for c in word if c.isalpha() or c == "."]
    # Уберём точки — они у нас не в глифах; просто пропускаем
    letters = [c for c in letters if c != "."]
    for i, ch in enumerate(letters):
        w, pts, ext = _glyph_for(ch)
        if i == 0:
            sx, sy = 1.55 * mult, 2.1 * mult
        else:
            fade = max(0.72, 1.0 - 0.05 * (i - 1))
            sx = sy = mult * fade * rng.uniform(0.93, 1.07)

        def place(px, py, jit=0.0):
            x = cursor + px * sx + rng.uniform(-jit, jit)
            y = py * sy + rise * (cursor + px * sx) + rng.uniform(-jit, jit)
            return (x * unit, -y * unit)

        main.extend(place(px, py, 0.03) for px, py in pts)
        for stroke in ext:
            extras.append([place(px, py) for px, py in stroke])
        cursor += w * sx * 0.9
    return main, extras, cursor


def _slant_points(pts, degrees):
    t = math.tan(math.radians(degrees))
    return [(px - py * t, py) for px, py in pts]


# ═══════════════════════════════════════════════════════════════
# ОСНОВНАЯ ФУНКЦИЯ
# ═══════════════════════════════════════════════════════════════

def generate_signature_svg(
    name: str,
    *,
    color: str | None = None,
    stroke: float = DEFAULT_STROKE,
    variant: int = DEFAULT_VARIANT,
    slant: float = DEFAULT_SLANT,
) -> str:
    """
    Генерирует SVG-подпись по имени.

    Имя автоматически сокращается в один из ~10 автографных вариантов.
    Цвет выбирается случайно из COLOR_VARIANTS (если не задан явно).

    :param name: Имя Фамилия (латиница или кириллица)
    :param color: цвет чернил. None = случайный
    :param stroke: толщина линии
    :param variant: номер варианта (0 = базовый)
    :param slant: наклон в градусах
    :return: строка <svg>...</svg>
    """
    if not name or not name.strip():
        raise ValueError("Имя для подписи не может быть пустым")

    # ─── Seed для воспроизводимости ───
    digest = hashlib.sha256(f"{name.strip().lower()}#{variant}".encode("utf-8")).hexdigest()
    seed = int(digest[:12], 16)
    rng = random.Random(seed)

    # ─── Сокращение имени ───
    autograph = _make_autograph_name(name, rng)

    # ─── Цвет ───
    chosen_color = color or rng.choice(COLOR_VARIANTS)

    # ─── Разбор автографа на слова ───
    words = [w for w in autograph.replace("-", " ").split() if any(c.isalpha() for c in w)]
    if not words:
        words = ["X"]

    unit = UNIT
    rise = rng.uniform(0.03, 0.08)

    strokes, extra_strokes = [], []
    x = 0.0
    for i, word in enumerate(words):
        mult = 1.0 if i < len(words) - 1 else 1.18
        main, extras, x_end = _build_word(word, x, mult, unit, rise, rng)
        strokes.append(_slant_points(main, slant))
        extra_strokes += [_slant_points(e, slant) for e in extras]
        x = x_end + 0.7 * mult

    all_pts = [p for s in strokes for p in s]
    if not all_pts:
        raise ValueError("Автограф пустой после сокращения имени")

    left, right = min(p[0] for p in all_pts), max(p[0] for p in all_pts)
    width = right - left
    sx_, sy_ = strokes[-1][-1]

    # ─── Росчерк ───
    base = 1.0 * unit
    flour = [
        (sx_, sy_),
        (sx_ + 0.04 * width, sy_ + 0.45 * base),
        (sx_ - 0.1 * width, sy_ + 0.9 * base),
        (left + 0.55 * width, sy_ + 1.0 * base),
        (left + 0.2 * width, sy_ + 0.85 * base),
        (left, sy_ + 0.5 * base),
    ]

    everything = all_pts + flour + [p for e in extra_strokes for p in e]
    min_x = min(p[0] for p in everything)
    max_x = max(p[0] for p in everything)
    min_y = min(p[1] for p in everything)
    max_y = max(p[1] for p in everything)
    pad = PAD
    vb_x, vb_y = min_x - pad, min_y - pad
    vb_w, vb_h = (max_x - min_x) + 2 * pad, (max_y - min_y) + 2 * pad

    # ─── SVG ───
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{vb_x:.1f} {vb_y:.1f} {vb_w:.1f} {vb_h:.1f}" '
        f'width="{vb_w:.0f}" height="{vb_h:.0f}" role="img" '
        f'aria-label="Подпись: {escape(name)}">',
        f"<title>Подпись: {escape(name)}</title>",
        f'<g fill="none" stroke="{escape(chosen_color)}" stroke-linecap="round" '
        f'stroke-linejoin="round">',
    ]

    for s in strokes:
        d = _catmull_rom_path(s)
        if d:
            out.append(f'<path d="{d}" stroke-width="{stroke:.2f}"/>')

    d = _catmull_rom_path(flour)
    if d:
        out.append(f'<path d="{d}" stroke-width="{stroke * 0.6:.2f}"/>')

    for e in extra_strokes:
        d = _catmull_rom_path(e)
        if d:
            out.append(f'<path d="{d}" stroke-width="{stroke * 0.8:.2f}"/>')

    out.append("</g></svg>")

    svg_str = "\n".join(out)

    logger.debug(
        "Подпись: original='{}', autograph='{}', variant={}, color={}, size={:.0f}x{:.0f}",
        name, autograph, variant, chosen_color, vb_w, vb_h,
    )
    return svg_str


# ═══════════════════════════════════════════════════════════════
# ОТЛАДКА
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import os

    out_dir = "_signature_test"
    os.makedirs(out_dir, exist_ok=True)

    name = "YEVHEN SKRYNNYK"
    for variant in range(20):
        svg = generate_signature_svg(name, variant=variant)
        filename = f"{out_dir}/sig_{variant:02d}.svg"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(svg)
        print(f"OK: {filename}")

    print(f"\nВсе файлы в папке: {out_dir}/")