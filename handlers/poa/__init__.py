"""
Пакет для генерации доверенностей (Powers of Attorney).

Содержит:
  - entry.router          — список типов ПОА, роутинг при выборе
  - gls_vollmacht.router  — GLS Paketabholung
  - poa_router            — объединённый роутер всех ПОА

Аналогично по структуре handlers/receipts/:
  • entry.py          ↔  receipts/entry.py
  • gls_vollmacht.py  ↔  receipts/amazon_de.py
  • poa_router        ↔  receipts_router
"""

from aiogram import Router

from handlers.poa import entry, gls_vollmacht


# ─── Роутер «список типов ПОА» (entry) ───
# Экспортируем под именем `router`, чтобы main.py регистрировал единый блок.
router = entry.router


# ─── Роутер конкретных типов ПОА ───
# Порядок include_router не критичен — у каждого типа свой callback-префикс
# (например, `poa:gls:`). По мере роста списка — добавляем include_router.
poa_router = Router(name="poa")
poa_router.include_router(gls_vollmacht.router)

__all__ = ["router", "poa_router"]