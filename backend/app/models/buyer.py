from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Buyer(Base):
    __tablename__ = "buyers"
    __table_args__ = (
        CheckConstraint("budget_min > 0", name="ck_buyers_budget_min_positive"),
        CheckConstraint("budget_max > 0", name="ck_buyers_budget_max_positive"),
        CheckConstraint(
            "budget_min <= budget_max",
            name="ck_buyers_budget_range",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    budget_min: Mapped[Decimal] = mapped_column(Numeric(), nullable=False)
    budget_max: Mapped[Decimal] = mapped_column(Numeric(), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(100), nullable=False)
    fuel_preference: Mapped[str] = mapped_column(String(100), nullable=False)
    transmission: Mapped[str] = mapped_column(String(100), nullable=False)
    location: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
