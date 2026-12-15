"""
ORM-модели (индивидуальная версия).

Только User и Setting.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.db import Base


# Коды услуг (оставлены для совместимости с хендлерами)
SERVICE_CHECKS = "checks"
SERVICE_POA = "poa"
SERVICE_POLICY = "policy"
SERVICE_PHOTO = "photo"
SERVICE_VIDEO = "video"
SERVICE_POSTAL = "postal"

SERVICE_CODES = (SERVICE_CHECKS, SERVICE_POA, SERVICE_POLICY, SERVICE_PHOTO, SERVICE_VIDEO, SERVICE_POSTAL)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username}>"


class Setting(Base):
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
