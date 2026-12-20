"""Database tables (ORM models)."""
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime) -> datetime:
    """SQLite hands back naive datetimes; treat them as UTC so comparisons work."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Link(Base):
    """One short link. `id` is assigned by our IdAllocator, NOT by the database."""

    __tablename__ = "links"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    long_url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Click(Base):
    """One redirect event. Append-only; the dashboard aggregates these rows."""

    __tablename__ = "clicks"
    __table_args__ = (Index("ix_clicks_link_time", "link_id", "clicked_at"),)

    # BigInteger on Postgres, plain Integer on SQLite (SQLite only auto-increments INTEGER keys).
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    link_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("links.id"))
    clicked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    referrer: Mapped[str] = mapped_column(String(255), default="direct")  # host only
    device: Mapped[str] = mapped_column(String(16), default="unknown")
