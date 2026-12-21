from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Vehicle(Base):
    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint(
            "model_year >= 1886",
            name="ck_vehicles_model_year_valid",
        ),
        CheckConstraint(
            "ex_showroom_price > 0",
            name="ck_vehicles_ex_showroom_price_positive",
        ),
        CheckConstraint(
            "claimed_mileage IS NULL OR claimed_mileage > 0",
            name="ck_vehicles_claimed_mileage_positive",
        ),
        CheckConstraint(
            "safety_rating IS NULL OR safety_rating >= 0",
            name="ck_vehicles_safety_rating_nonnegative",
        ),
        CheckConstraint(
            "safety_rating_max IS NULL OR safety_rating_max >= 0",
            name="ck_vehicles_safety_rating_max_nonnegative",
        ),
        CheckConstraint(
            "safety_rating IS NULL OR safety_rating_max IS NULL "
            "OR safety_rating <= safety_rating_max",
            name="ck_vehicles_safety_rating_within_max",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    manufacturer: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(150), nullable=False)
    variant: Mapped[str | None] = mapped_column(String(150), nullable=True)
    model_year: Mapped[int] = mapped_column(Integer, nullable=False)
    ex_showroom_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    price_city: Mapped[str] = mapped_column(String(100), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(100), nullable=False)
    fuel_type: Mapped[str] = mapped_column(String(100), nullable=False)
    transmission: Mapped[str] = mapped_column(String(100), nullable=False)
    claimed_mileage: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    mileage_unit: Mapped[str | None] = mapped_column(String(50), nullable=True)
    safety_rating: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    safety_rating_max: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    safety_rating_system: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str] = mapped_column(String(2083), nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
