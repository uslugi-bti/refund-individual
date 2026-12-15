"""
Данные и хелперы для ИИ-генерации.

Содержит:
  • DAMAGE_TYPES — список доступных типов дефектов для фото.
  • get_damage_label — человекочитаемое название.
  • is_valid_damage — проверка валидности кода.
"""

from typing import Iterable

# ═══════════════════════════════════════════════════════════════
# ТИПЫ ДЕФЕКТОВ
# ═══════════════════════════════════════════════════════════════
#
# (code, label)
# code — уникальный, используется в callback_data.
# label — отображаемое название.

DAMAGE_TYPES: list[tuple[str, str]] = [
    ("transport", "📦 Дефект при транспортировке"),
    ("overheat", "🔥 Дефект при перегреве"),
]

_BY_CODE: dict[str, str] = {code: label for code, label in DAMAGE_TYPES}

# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def is_valid_damage(code: str) -> bool:
    """True, если код дефекта существует в списке."""
    return code in _BY_CODE

def get_damage_label(code: str) -> str | None:
    """Возвращает отображаемое название по коду. None, если код неизвестен."""
    return _BY_CODE.get(code)

def iter_damage_types() -> Iterable[tuple[str, str]]:
    """Итератор по (code, label) в исходном порядке."""
    return iter(DAMAGE_TYPES)

def damage_count() -> int:
    """Общее количество типов дефектов."""
    return len(DAMAGE_TYPES)