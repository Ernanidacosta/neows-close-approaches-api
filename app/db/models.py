from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Asteroid(Base):
    """Objeto próximo da Terra (NEO) catalogado pela NASA. Uma linha por asteroide."""

    __tablename__ = "asteroids"
    __table_args__ = (
        CheckConstraint("diameter_min_m >= 0", name="diameter_min_non_negative"),
        CheckConstraint("diameter_max_m >= diameter_min_m", name="diameter_range_valid"),
    )

    neo_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    absolute_magnitude_h: Mapped[Decimal | None] = mapped_column(Numeric)
    diameter_min_m: Mapped[Decimal | None] = mapped_column(Numeric)
    diameter_max_m: Mapped[Decimal | None] = mapped_column(Numeric)
    is_potentially_hazardous: Mapped[bool] = mapped_column(Boolean, index=True)
    nasa_jpl_url: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    close_approaches: Mapped[list["CloseApproach"]] = relationship(
        back_populates="asteroid",
        order_by="CloseApproach.approach_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CloseApproach(Base):
    """Uma passagem de um asteroide próximo a um corpo celeste em um instante (UTC)."""

    __tablename__ = "close_approaches"
    __table_args__ = (
        UniqueConstraint("neo_id", "approach_at"),
        CheckConstraint("velocity_km_s >= 0", name="velocity_non_negative"),
        CheckConstraint("miss_distance_km >= 0", name="miss_distance_km_non_negative"),
        CheckConstraint("miss_distance_lunar >= 0", name="miss_distance_lunar_non_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    neo_id: Mapped[str] = mapped_column(ForeignKey("asteroids.neo_id", ondelete="CASCADE"))
    approach_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    velocity_km_s: Mapped[Decimal] = mapped_column(Numeric)
    miss_distance_km: Mapped[Decimal] = mapped_column(Numeric)
    miss_distance_lunar: Mapped[Decimal] = mapped_column(Numeric)
    orbiting_body: Mapped[str] = mapped_column(String(32))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    asteroid: Mapped[Asteroid] = relationship(back_populates="close_approaches")
