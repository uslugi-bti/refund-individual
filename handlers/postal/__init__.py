"""
Пакет для генерации почтовых чеков.

Содержит:
  - entry.router          — список сервисов (пока DHL DE), роутинг при выборе
  - dhl_de.py             — FSM-генерация чека DHL DE
  - postal_router         — объединённый роутер всех почтовых сервисов

Аналогично структуре handlers/poa/ и handlers/receipts/:
  • entry.py       ↔  poa/entry.py
  • dhl_de.py      ↔  poa/gls_vollmacht.py
  • postal_router  ↔  poa_router
"""

from aiogram import Router

from handlers.postal import entry, dhl_de


# ─── Роутер «список сервисов» (entry) ───
# Экспортируем под именем `router`, чтобы main.py регистрировал единый блок.
router = entry.router


# ─── Роутер конкретных сервисов ───
# Порядок include_router не критичен — у каждого типа свой callback-префикс
# (например, `postal:dhl_de:`).
postal_router = Router(name="postal")
postal_router.include_router(dhl_de.router)

__all__ = ["router", "postal_router"]