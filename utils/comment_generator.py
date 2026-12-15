"""
Генератор комментариев к оплате.

Формат: {USERNAME}-{4 HEX}
  • username приводится к верхнему регистру
  • все не-буквенные символы (кроме цифр и подчёркивания) заменяются на _
  • если username нет — USER{user_id}
  • 4 hex-символа генерируются случайно

Примеры:
  • @manager_yurkov   →  MANAGER_YURKOV-A7X9
  • @ivan             →  IVAN-3F2B
  • без username      →  USER123456789-C4D8

Комментарий короткий (до 32 символов), чтобы влезал в любое поле
«назначение платежа» в банке или в блокчейне.
"""

from __future__ import annotations

import re
import secrets

from database.models import User


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКИ
# ═══════════════════════════════════════════════════════════════

HEX_SUFFIX_LENGTH = 4
"""Длина случайного hex-суффикса."""

MAX_USERNAME_PART = 20
"""Максимальная длина части из username (чтобы весь комментарий был коротким)."""


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАТОР
# ═══════════════════════════════════════════════════════════════

def generate_payment_comment(user: User) -> str:
    """
    Генерирует комментарий к оплате для юзера.

    Формат: {USERNAME_UPPER}-{4 HEX}  или  USER{user_id}-{4 HEX}

    :param user: объект User (нужны user.username и user.id)
    :return: строка вида 'MANAGER_YURKOV-A7X9'
    """
    suffix = _random_hex_suffix()

    if user.username:
        name_part = _sanitize_username(user.username)
    else:
        name_part = f"USER{user.id}"

    # Обрезаем, чтобы весь комментарий был ≤ 32 символов
    name_part = name_part[:MAX_USERNAME_PART]

    return f"{name_part}-{suffix}"


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ
# ═══════════════════════════════════════════════════════════════

def _sanitize_username(username: str) -> str:
    """
    Приводит username к безопасному виду:
      • к верхнему регистру
      • оставляет только A-Z, 0-9, _
      • всё остальное заменяет на _

    Пример: 'manager.yurkov' → 'MANAGER_YURKOV'
    """
    upper = username.upper()
    # Заменяем всё, что не буква/цифра/подчёркивание
    sanitized = re.sub(r"[^A-Z0-9_]", "_", upper)
    # Убираем повторяющиеся подчёркивания
    sanitized = re.sub(r"_+", "_", sanitized)
    # Убираем подчёркивания в начале/конце
    sanitized = sanitized.strip("_")
    # Если получилось пусто — fallback
    return sanitized or "USER"


def _random_hex_suffix() -> str:
    """
    4 случайных hex-символа (0-9, A-F).
    Использует secrets для криптостойкости.
    """
    return secrets.token_hex(2).upper()  # 2 байта = 4 hex-символа