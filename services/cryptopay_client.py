"""
Обёртка над Crypto Pay API (Crypto Bot / CryptoTestnetBot).

Библиотека: aiocryptopay.

Единая точка входа для всех операций с Crypto Pay:
  • start_client()       — инициализация клиента при старте бота.
  • stop_client()        — закрытие при остановке.
  • is_enabled()         — включён ли Crypto Pay (токен + network).
  • create_invoice(...)  — создать инвойс.
  • get_invoices_by_ids()— получить статусы инвойсов.
  • get_invoice_status() — статус одного инвойса.

Если CRYPTOPAY_TOKEN пустой ИЛИ CRYPTOPAY_NETWORK='disabled':
  • is_enabled() = False
  • все операции возвращают None / пустой список
  • бот продолжает работать без Crypto Pay (кнопка «Пополнить»
    показывает «Пополнение временно недоступно»).

Все ошибки сети/API логируются, не роняют бота.
"""

from __future__ import annotations

from typing import Optional

from aiocryptopay import AioCryptoPay, Networks
from aiocryptopay.models.invoice import Invoice

from config import settings
from utils.logger import logger


# ═══════════════════════════════════════════════════════════════
# ГЛОБАЛЬНЫЙ КЛИЕНТ (singleton)
# ═══════════════════════════════════════════════════════════════

_client: Optional[AioCryptoPay] = None


# ═══════════════════════════════════════════════════════════════
# NETWORK
# ═══════════════════════════════════════════════════════════════

def _network_from_settings() -> Optional[Networks]:
    """
    Возвращает Networks (MAIN_NET / TEST_NET) или None, если disabled.
    """
    network = (settings.CRYPTOPAY_NETWORK or "").strip().lower()

    if network == "disabled":
        return None
    if network == "testnet":
        return Networks.TEST_NET
    if network == "mainnet":
        return Networks.MAIN_NET

    logger.warning(
        "Неизвестный CRYPTOPAY_NETWORK='{}'. Ожидается testnet / mainnet / disabled.",
        network,
    )
    return None


# ═══════════════════════════════════════════════════════════════
# ЖИЗНЕННЫЙ ЦИКЛ
# ═══════════════════════════════════════════════════════════════

async def start_client() -> None:
    """
    Инициализирует Crypto Pay клиент.

    Вызывается из main.py при старте бота.

    Если токен пустой или network='disabled' — клиент не создаётся,
    логируется предупреждение, бот продолжает работать.
    """
    global _client

    if _client is not None:
        logger.debug("Crypto Pay клиент уже инициализирован")
        return

    token = (settings.CRYPTOPAY_TOKEN or "").strip()
    if not token:
        logger.warning(
            "CRYPTOPAY_TOKEN не задан. Пополнение через Crypto Pay отключено."
        )
        return

    network = _network_from_settings()
    if network is None:
        logger.warning(
            "Crypto Pay отключён (CRYPTOPAY_NETWORK={}).",
            settings.CRYPTOPAY_NETWORK,
        )
        return

    try:
        _client = AioCryptoPay(token=token, network=network)
        # Проверим токен — get_me (в aiocryptopay это get_me)
        me = await _client.get_me()
        logger.info(
            "Crypto Pay: подключён ({}, app_id={}, name={})",
            settings.CRYPTOPAY_NETWORK,
            me.app_id,
            me.name,
        )
    except Exception as e:
        _client = None
        logger.error(
            "Не удалось инициализировать Crypto Pay: {}. "
            "Пополнение отключено до исправления.",
            e,
        )


async def stop_client() -> None:
    """Закрывает клиент при остановке бота."""
    global _client
    if _client is not None:
        try:
            await _client.close()
            logger.info("Crypto Pay клиент закрыт")
        except Exception as e:
            logger.warning("Ошибка при закрытии Crypto Pay: {}", e)
        _client = None


def is_enabled() -> bool:
    """True, если Crypto Pay готов к работе."""
    return _client is not None


# ═══════════════════════════════════════════════════════════════
# ХЕЛПЕРЫ ДЛЯ INVOICE
# ═══════════════════════════════════════════════════════════════

def _extract_pay_url(invoice: Invoice) -> Optional[str]:
    """
    Извлекает URL для оплаты из инвойса.
    Приоритет:
      1. bot_invoice_url (в Telegram — самый удобный)
      2. mini_app_invoice_url
      3. web_app_invoice_url
    """
    for attr in ("bot_invoice_url", "mini_app_invoice_url", "web_app_invoice_url"):
        url = getattr(invoice, attr, None)
        if url:
            return str(url)
    return None


def _invoice_to_dict(invoice: Invoice) -> dict:
    """Приводит Invoice к простому dict для удобства."""
    return {
        "invoice_id": int(invoice.invoice_id),
        "status": str(invoice.status),
        "asset": str(invoice.asset),
        "amount": str(invoice.amount),
        "pay_url": _extract_pay_url(invoice),
        "paid_at": invoice.paid_at,
        "bot_invoice_url": getattr(invoice, "bot_invoice_url", None),
        "mini_app_invoice_url": getattr(invoice, "mini_app_invoice_url", None),
        "web_app_invoice_url": getattr(invoice, "web_app_invoice_url", None),
    }


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ИНВОЙСА
# ═══════════════════════════════════════════════════════════════

async def create_invoice(
    amount_usdt: int,
    credits_amount: int,
    user_id: int,
) -> Optional[dict]:
    """
    Создаёт инвойс в Crypto Pay.

    :param amount_usdt:    сумма в USDT (целое число)
    :param credits_amount: сколько кредитов покупает юзер (для payload)
    :param user_id:        Telegram ID юзера (для payload)
    :return: dict с полями:
        {invoice_id, status, asset, amount, pay_url, ...}
        или None при ошибке.

    Не коммитит — это касается только API-запроса.
    """
    if not is_enabled():
        logger.warning("create_invoice: Crypto Pay не инициализирован")
        return None

    if amount_usdt <= 0:
        logger.warning("create_invoice: некорректная сумма {}", amount_usdt)
        return None

    asset = settings.CRYPTOPAY_ASSET or "USDT"
    expires_in = int(settings.CRYPTOPAY_INVOICE_TTL or 3600)

    # payload — короткая строка для связи с юзером
    # (Crypto Pay принимает до 4096 символов, но нам нужно немного)
    payload = f"u:{user_id}:c:{credits_amount}"

    description = f"Пополнение баланса: {credits_amount} кр."

    try:
        invoice = await _client.create_invoice(
            asset=asset,
            amount=float(amount_usdt),
            description=description,
            payload=payload,
            expires_in=expires_in,
            allow_comments=False,
            allow_anonymous=True,
        )
        data = _invoice_to_dict(invoice)
        logger.info(
            "Crypto Pay: создан инвойс #{} на {} {} для user_id={} ({} кр.)",
            data["invoice_id"], amount_usdt, asset, user_id, credits_amount,
        )
        return data
    except Exception as e:
        logger.error("Crypto Pay: ошибка создания инвойса: {}", e)
        return None


# ═══════════════════════════════════════════════════════════════
# ПОЛУЧЕНИЕ СТАТУСОВ
# ═══════════════════════════════════════════════════════════════

async def get_invoices_by_ids(
    invoice_ids: list[int],
) -> dict[int, dict]:
    """
    Возвращает словарь {invoice_id: invoice_dict} для списка ID.

    Если инвойс не найден в Crypto Pay — его не будет в результате.
    При ошибке — пустой словарь.

    Используется в polling для получения статусов pending-инвойсов.
    """
    if not is_enabled():
        return {}

    if not invoice_ids:
        return {}

    try:
        # aiocryptopay поддерживает фильтр invoice_ids
        invoices = await _client.get_invoices(
            invoice_ids=invoice_ids,
            count=len(invoice_ids),
        )
        return {
            int(inv.invoice_id): _invoice_to_dict(inv)
            for inv in invoices
        }
    except Exception as e:
        logger.error("Crypto Pay: ошибка получения инвойсов: {}", e)
        return {}


async def get_invoice_status(invoice_id: int) -> Optional[dict]:
    """
    Статус одного инвойса. Удобно для ручной проверки
    (кнопка «🔄 Проверить оплату»).

    :return: dict с полями invoice_id, status, pay_url, ... или None.
    """
    if not is_enabled():
        return None

    try:
        invoice = await _client.get_invoices(invoice_ids=[invoice_id])
        if not invoice:
            return None
        # get_invoices возвращает список; берём первый
        return _invoice_to_dict(invoice[0])
    except Exception as e:
        logger.error(
            "Crypto Pay: ошибка получения статуса инвойса #{}: {}",
            invoice_id, e,
        )
        return None