"""
Подроутер для генерации чеков по магазинам.

Содержит:
  - entry.router          — список магазинов, роутинг при выборе
  - amazon_de.router      — Amazon DE
  - amazon_be.router      — Amazon BE
  - amazon_ae.router      — Amazon AE
  - amazon_ca.router      — Amazon CA
  - amazon_ie.router      — Amazon IE
  - amazon_se.router      — Amazon SE
  - receipts_router       — объединённый роутер магазинов
"""

from aiogram import Router

from handlers.receipts import (
    entry,
    amazon_de,
    amazon_be,
    amazon_ae,
    amazon_ca,
    amazon_ie,
    amazon_se,
    amazon_es,
    amazon_gb,
    mediamarkt_de,
    mediamarkt_nl,
    saturn_de,
    otto_de,
    galaxus_at,
    mediaexpert_pl,
    mielectro_es,
    fnac_es,
)


# ─── Роутер «список магазинов» (entry) ───
# Экспортируем под именем `router`, чтобы main.py работал без изменений
router = entry.router


# ─── Роутер магазинов (amazon_de, amazon_be, amazon_ae, amazon_ca, amazon_ie, amazon_se) ───
receipts_router = Router(name="receipts")
receipts_router.include_router(amazon_de.router)
receipts_router.include_router(amazon_gb.router)
receipts_router.include_router(amazon_be.router)
receipts_router.include_router(amazon_ae.router)
receipts_router.include_router(amazon_ca.router)
receipts_router.include_router(amazon_ie.router)
receipts_router.include_router(amazon_se.router)
receipts_router.include_router(amazon_es.router)

receipts_router.include_router(mediamarkt_de.router)
receipts_router.include_router(mediamarkt_nl.router)

receipts_router.include_router(saturn_de.router)

receipts_router.include_router(otto_de.router)

receipts_router.include_router(galaxus_at.router)

receipts_router.include_router(mediaexpert_pl.router)

receipts_router.include_router(mielectro_es.router)

receipts_router.include_router(fnac_es.router)

__all__ = ["router", "receipts_router"]