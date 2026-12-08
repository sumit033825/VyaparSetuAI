from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


class DemoAuditMixin:
    """Common demo-origin and timestamp columns preserved across all tables."""

    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    data_origin: Mapped[str] = mapped_column(String(32), nullable=False, default="operational")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
