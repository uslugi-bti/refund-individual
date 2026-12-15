"""
ORM-модели.

Система кредитов:
  • User.credits_balance — текущий баланс кредитов у юзера.
  • ServicePrice          — прайс на услуги в кредитах.
  • CreditTransaction     — история операций с кредитами (для админа и разбора).
  • Payment               — заявки на пополнение баланса.
  • Setting               — key-value (там же храним курс кредита в USDT).

ИИ-генерация:
  • AIGeneration          — лог запросов к Gemini/fal.ai (фото и видео).
                            Файлы не хранятся, только метаданные.

Примеры работ:
  • ExampleWork           — портфолио (фото и видео), загруженное админом.
                            Файлы хранятся на диске в data/examples/.

Демо-режим:
  • User.demo_checks_limit / used
  • User.demo_poa_limit / used
  Демо выдаётся один раз при первом /start и не сбрасывается.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.db import Base
from utils.datetime_utils import ensure_aware, utc_now


# ═══════════════════════════════════════════════════════════════
# КОНСТАНТЫ
# ═══════════════════════════════════════════════════════════════

# Коды услуг (для прайса и списаний)
SERVICE_CHECKS = "checks"
SERVICE_POA = "poa"
SERVICE_POLICY = "policy"
SERVICE_PHOTO = "photo"
SERVICE_VIDEO = "video"
SERVICE_POSTAL = "postal"

SERVICE_CODES = (SERVICE_CHECKS, SERVICE_POA, SERVICE_POLICY, SERVICE_PHOTO, SERVICE_VIDEO, SERVICE_POSTAL)

# Демо-лимиты (выдаются один раз при первом /start)
DEMO_CHECKS_LIMIT = 2
"""Сколько чеков можно создать в демо-режиме (раз на аккаунт)."""

DEMO_POA_LIMIT = 1
"""Сколько доверенностей можно создать в демо-режиме (раз на аккаунт)."""

# Границы покупки кредитов за раз
MIN_CREDITS_PER_PURCHASE = 1
MAX_CREDITS_PER_PURCHASE = 1000

# Ключи настроек (Setting)
SETTING_CREDIT_PRICE = "credit_price_usdt"
"""Курс: сколько USDT стоит 1 кредит. Хранится как строка."""


# ═══════════════════════════════════════════════════════════════
# ПОЛЬЗОВАТЕЛИ
# ═══════════════════════════════════════════════════════════════

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # telegram_id
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # ─── Баланс кредитов ───
    credits_balance: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    """Текущий баланс кредитов. Может быть 0 и более."""

    # ─── Бесплатный доступ к ресурсам ───
    #
    # Админ открывает доступ по каждому ресурсу отдельно через карточку юзера.
    # Приоритет списания в credits_service:
    #   1. Демо (checks / poa)
    #   2. Кредиты
    #   3. Бесплатный доступ (free_<resource> = True)
    #   4. Отказ
    free_checks: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    """Бесплатное создание чеков."""

    free_poa: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    """Бесплатное создание доверенностей."""

    free_policy: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    """Бесплатное создание полисов."""

    free_photo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    """Бесплатная генерация фото."""

    free_video: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    """Бесплатная генерация видео."""

    # ─── Демо-лимиты (раз на аккаунт, не сбрасываются) ───
    demo_checks_limit: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    demo_checks_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    demo_poa_limit: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    demo_poa_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # ─── Бан ───
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ban_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )  # None + is_banned=True == бан навсегда
    ban_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ─── Служебное ───
    last_reminder_sent_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Связи
    payments: Mapped[list["Payment"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    credit_transactions: Mapped[list["CreditTransaction"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    ai_generations: Mapped[list["AIGeneration"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    # ─── Хелперы (aware-safe) ───

    @property
    def ban_until_aware(self) -> Optional[datetime]:
        return ensure_aware(self.ban_until)

    @property
    def registered_at_aware(self) -> Optional[datetime]:
        return ensure_aware(self.registered_at)

    @property
    def is_ban_active(self) -> bool:
        """Активен ли бан сейчас (с учётом срока)."""
        if not self.is_banned:
            return False
        if self.ban_until is None:
            return True  # бан навсегда
        return ensure_aware(self.ban_until) > utc_now()

    # ─── Демо-хелперы ───

    def _remaining(self, limit: int, used: int) -> int:
        return max(0, limit - used)

    @property
    def demo_checks_remaining(self) -> int:
        return self._remaining(self.demo_checks_limit, self.demo_checks_used)

    @property
    def demo_poa_remaining(self) -> int:
        return self._remaining(self.demo_poa_limit, self.demo_poa_used)

    @property
    def has_demo_available(self) -> bool:
        return self.demo_checks_remaining > 0 or self.demo_poa_remaining > 0

    @property
    def demo_checks_available(self) -> bool:
        return self.demo_checks_remaining > 0

    @property
    def demo_poa_available(self) -> bool:
        return self.demo_poa_remaining > 0

    # ─── Кредиты ───

    @property
    def has_credits(self) -> bool:
        return self.credits_balance > 0

    # ─── Бесплатный доступ ───

    def has_free(self, resource: str) -> bool:
        """
        Есть ли бесплатный доступ к ресурсу.
        resource: 'checks' | 'poa' | 'policy' | 'photo' | 'video'
        """
        return bool(getattr(self, f"free_{resource}", False))

    @property
    def has_free_documents(self) -> bool:
        return self.free_checks or self.free_poa or self.free_policy

    @property
    def has_any_free(self) -> bool:
        return (
            self.free_checks
            or self.free_poa
            or self.free_policy
            or self.free_photo
            or self.free_video
        )

    def get_free_resources(self) -> list[str]:
        """
        Список ресурсов, к которым открыт бесплатный доступ.
        Порядок: checks, poa, policy, photo, video.
        """
        result: list[str] = []
        for resource in ("checks", "poa", "policy", "photo", "video"):
            if self.has_free(resource):
                result.append(resource)
        return result

    def __repr__(self) -> str:
        free = self.get_free_resources()
        free_str = f"free={free}" if free else "free=—"
        return (
            f"<User id={self.id} credits={self.credits_balance} "
            f"banned={self.is_banned} "
            f"demo_checks={self.demo_checks_remaining}/"
            f"{self.demo_checks_limit} "
            f"demo_poa={self.demo_poa_remaining}/{self.demo_poa_limit} "
            f"{free_str}>"
        )


# ═══════════════════════════════════════════════════════════════
# ПРАЙС УСЛУГ (в кредитах)
# ═══════════════════════════════════════════════════════════════

class ServicePrice(Base):
    """
    Прайс на услуги в кредитах.

    Записи: 'checks', 'poa', 'policy', 'photo', 'video'.
    Цена — целое число кредитов.

    Цена = 0 → услуга бесплатна.
    """
    __tablename__ = "service_prices"

    resource: Mapped[str] = mapped_column(String(16), primary_key=True)
    """'checks' | 'poa' | 'policy' | 'photo' | 'video'"""

    price_credits: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    """Сколько кредитов стоит одна услуга (целое число)."""

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<ServicePrice {self.resource} = {self.price_credits} кр.>"


# ═══════════════════════════════════════════════════════════════
# ИСТОРИЯ ОПЕРАЦИЙ С КРЕДИТАМИ
# ═══════════════════════════════════════════════════════════════

class CreditTransaction(Base):
    """
    Лог всех операций с кредитами.
    """
    __tablename__ = "credit_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    """'purchase' | 'grant' | 'spend' | 'revoke' | 'demo' | 'refund' | 'free_access'"""

    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    """
    Со знаком: положительное — начисление, отрицательное — списание.
    """

    resource: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    """'checks' | 'poa' | 'policy' | 'photo' | 'video'"""

    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    admin_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    related_payment_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    user: Mapped["User"] = relationship(back_populates="credit_transactions")

    def __repr__(self) -> str:
        return (
            f"<CreditTransaction id={self.id} user={self.user_id} "
            f"kind={self.kind} amount={self.amount} "
            f"resource={self.resource}>"
        )


# ═══════════════════════════════════════════════════════════════
# НАСТРОЙКИ (key-value)
# ═══════════════════════════════════════════════════════════════

class Setting(Base):
    """
    Универсальная таблица для текстовых настроек.
    """
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<Setting {self.key}>"


# ═══════════════════════════════════════════════════════════════
# ЗАЯВКИ НА ПОПОЛНЕНИЕ БАЛАНСА
# ═══════════════════════════════════════════════════════════════

class Payment(Base):
    """
    Заявка на покупку кредитов.
    """
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    provider: Mapped[str] = mapped_column(
        String(16), default="manual", nullable=False, index=True
    )
    """'manual' | 'cryptopay'"""

    kind: Mapped[str] = mapped_column(
        String(16), default="credits", nullable=False, index=True
    )
    """'credits'"""

    credits_amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    invoice_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    pay_url: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True
    )
    asset: Mapped[Optional[str]] = mapped_column(
        String(16), nullable=True
    )

    payment_comment: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(16), default="pending", nullable=False, index=True
    )
    """'pending' | 'approved' | 'rejected' | 'expired'"""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processed_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    user: Mapped["User"] = relationship(back_populates="payments")

    def __repr__(self) -> str:
        return (
            f"<Payment id={self.id} provider={self.provider} "
            f"user={self.user_id} credits={self.credits_amount} "
            f"amount={self.amount} status={self.status} "
            f"invoice_id={self.invoice_id}>"
        )


# ═══════════════════════════════════════════════════════════════
# ИСТОРИЯ РАССЫЛОК
# ═══════════════════════════════════════════════════════════════

class Broadcast(Base):
    """
    История массовых рассылок от админа.
    """
    __tablename__ = "broadcasts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    admin_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)

    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="text", index=True
    )
    """'text' | 'voice'"""

    text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    from_chat_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True
    )
    src_message_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    def __repr__(self) -> str:
        preview = ""
        if self.kind == "text" and self.text:
            preview = self.text[:30]
        elif self.kind == "voice":
            preview = f"voice(chat={self.from_chat_id},msg={self.src_message_id})"
        return (
            f"<Broadcast id={self.id} kind={self.kind} admin={self.admin_id} "
            f"total={self.total} sent={self.sent_count} "
            f"preview={preview!r}>"
        )


# ═══════════════════════════════════════════════════════════════
# ЗАЯВКИ НА LEGIT-ПОЛИС
# ═══════════════════════════════════════════════════════════════

class LegitPolicyRequest(Base):
    """
    Заявка на legit-полис.
    """
    __tablename__ = "legit_policy_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    country: Mapped[str] = mapped_column(String(16), nullable=False)
    variant: Mapped[str] = mapped_column(String(8), nullable=False, default="legit")

    payload_json: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", index=True
    )

    legit_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    pdf_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processed_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<LegitPolicyRequest id={self.id} user={self.user_id} "
            f"country={self.country} status={self.status} "
            f"legit_number={self.legit_number!r}>"
        )


# ═══════════════════════════════════════════════════════════════
# ИСТОРИЯ ИИ-ГЕНЕРАЦИЙ
# ═══════════════════════════════════════════════════════════════

class AIGeneration(Base):
    """
    Лог запросов к Gemini API (фото) и fal.ai (видео).

    Файлы результатов НЕ хранятся (удаляются после отправки юзеру).
    """
    __tablename__ = "ai_generations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    """'photo' | 'video'"""

    damage_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    """Для фото: 'transport' | 'overheat'. Для видео: NULL."""

    model: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", index=True
    )
    """'pending' | 'ok' | 'failed'"""

    credits_spent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship(back_populates="ai_generations")

    def __repr__(self) -> str:
        return (
            f"<AIGeneration id={self.id} user={self.user_id} kind={self.kind} "
            f"status={self.status} credits={self.credits_spent}>"
        )


class ExampleWork(Base):
    """
    Пример работы ИИ (фото или видео с дефектом).
    Файлы хранятся на диске в data/examples/.
    В БД — только путь к файлу + метаданные.
    """
    __tablename__ = "example_works"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    created_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<ExampleWork id={self.id} kind={self.kind} "
            f"file={self.file_path} caption={self.caption!r}>"
        )