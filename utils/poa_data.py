"""
Данные о типах доверенностей (Powers of Attorney).

Хранится статически: список доступных видов доверенностей.
Код (code) — латиница/цифры/подчёркивания, используется в callback_data.
Отображаемое название (label) — то, что видит юзер.

Пока реализован один тип: GLS Paketabholung.

В будущем добавить сюда:
  - DHL Paketabholung
  - Hermes Paketabholung
  - DPD Paketabholung
  - Post Paketabholung
  - и т.д.
"""

from typing import Iterable


# ═══════════════════════════════════════════════════════════════
# СПИСОК ТИПОВ ДОВЕРЕННОСТЕЙ
# ═══════════════════════════════════════════════════════════════
#
# (code, label)
# code — уникальный, латиница/цифры/подчёркивания, до 32 символов.
# label — отображаемое название (в списке у юзера).

POA_TYPES: list[tuple[str, str]] = [
    ("gls_vollmacht", "GLS Paketabholung 🇩🇪"),
]


# ═══════════════════════════════════════════════════════════════
# ИНДЕКСЫ ДЛЯ БЫСТРОГО ДОСТУПА
# ═══════════════════════════════════════════════════════════════

_BY_CODE: dict[str, str] = {code: label for code, label in POA_TYPES}


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def is_valid_poa(code: str) -> bool:
    """True, если код ПОА существует в списке."""
    return code in _BY_CODE


def get_poa_label(code: str) -> str | None:
    """Возвращает отображаемое название по коду. None, если код неизвестен."""
    return _BY_CODE.get(code)


def iter_poa_types() -> Iterable[tuple[str, str]]:
    """Итератор по (code, label) в исходном порядке."""
    return iter(POA_TYPES)


def poa_count() -> int:
    """Общее количество типов ПОА в списке."""
    return len(POA_TYPES)