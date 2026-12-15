"""
Пакет хэндлеров.

Каждый модуль — отдельный роутер, который регистрируется в main.py.

Модули:
  • start               — /start и публичные разделы
  • credits             — баланс и пополнение
  • demo                — демо-доступ
  • ai_generation       — ИИ-генерация (фото и видео)        ← НОВОЕ
  • user_commands       — команды юзера
  • receipts            — чеки (пакет)
  • poa                 — доверенности (пакет)
  • metadata            — удаление метаданных (пакет)
  • policies            — полисы (пакет)
  • admin_panel         — админ-панель
  • admin_credits       — кредиты (админ)
  • admin_content       — контент (админ)
  • admin_users         — пользователи (админ)
  • admin_export        — экспорт (админ)
  • admin_broadcast     — рассылка (админ)
  • admin_legit_policies — legit-полисы (админ)
  • admin_ai            — ИИ-генерации (админ)               ← НОВОЕ
"""

__all__ = [
    "start",
    "credits",
    "demo",
    "ai_generation",
    "examples",
    "user_commands",
    "receipts",
    "poa",
    "metadata",
    "policies",
    "postal",
    "admin_panel",
    "admin_credits",
    "admin_content",
    "admin_users",
    "admin_export",
    "admin_broadcast",
    "admin_legit_policies",
    "admin_ai",
    "admin_examples",
]