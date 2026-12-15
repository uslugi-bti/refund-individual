"""
Пакет для генерации полисов.

Содержит:
  - entry.router         — точка входа (кнопка «📄 Создать полис»,
                           выбор legit/fake и страны)
  - germany.router       — FSM Германии
  - netherlands.router   — FSM Нидерландов
  - policy_router        — объединённый роутер полисов

Структура аналогична handlers/poa/ и handlers/receipts/:
  • entry.py          ↔  poa/entry.py,        receipts/entry.py
  • germany.py        ↔  poa/gls_vollmacht.py, receipts/amazon_de.py
  • netherlands.py    ↔  (другой магазин)
  • policy_router     ↔  poa_router,          receipts_router
"""

from aiogram import Router

from handlers.policies import entry, germany, netherlands


# ─── Роутер «точка входа» (entry) ───
# Экспортируем под именем `router`, чтобы main.py регистрировал единый блок.
router = entry.router


# ─── Роутер анкет по странам ───
# Порядок include_router не критичен: у каждой страны свой набор состояний
# (PolicyStates / PolicyNLStates), но callback'и «policy_confirm_render»,
# «policy_confirm_submit», «policy_cancel» — общие.
#
# ВАЖНО: germany.router и netherlands.router перехватывают одни и те же
# callback'и (confirm_render / confirm_submit / cancel). Aiogram пройдёт
# по роутерам сверху вниз и остановится на первом сработавшем хэндлере.
# Так как оба хэндлера внутри защищены StateFilter по своим StatesGroup,
# конфликта не будет — состояния не пересекаются.
policy_router = Router(name="policies")
policy_router.include_router(germany.router)
policy_router.include_router(netherlands.router)


__all__ = ["router", "policy_router"]