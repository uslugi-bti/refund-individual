"""
Пакет для удаления метаданных из файлов.

Содержит:
  - entry.router     — список типов (фото / видео / документы)
  - cleaner.router   — сам FSM-хэндлер удаления метаданных
  - metadata_router  — объединённый роутер

Структура аналогична handlers/poa/ и handlers/receipts/:
  • entry.py       — точка входа, выбор типа
  • cleaner.py     — FSM-обработка конкретного типа
  • metadata_router — объединённый роутер
"""

from aiogram import Router

from handlers.metadata import entry, cleaner


# ─── Роутер «меню типов» (entry) ───
# Экспортируем под именем `router`, чтобы main.py регистрировал единый блок.
router = entry.router


# ─── Роутер обработки файлов ───
# Порядок include_router не критичен — у каждого типа свой callback-префикс
# (например, `meta:photo`, `meta:video`, `meta:doc`).
metadata_router = Router(name="metadata")
metadata_router.include_router(cleaner.router)

__all__ = ["router", "metadata_router"]