"""Read-only live input retrieval and snapshot hashing for fairness experiments."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
for import_root in (PROJECT_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.services import buyer_service, vehicle_service
from scripts.generate_live_fairness_experiment_report import (
    BUYER_IDS,
    CURRENCY,
    CURRENCY_DECIMAL_PLACES,
    DISCOUNT_RATE as DAY_20_DISCOUNT_RATE,
    METHODOLOGY_VERSION,
    PURCHASE_QUANTITIES,
    VEHICLE_ID,
    _snapshot_hash,
)

DISCOUNT_RATES = (
    Decimal("0"),
    Decimal("0.025"),
    Decimal("0.05"),
    Decimal("0.075"),
)
DISCOUNT_LABEL = "hypothetical_not_a_dealer_offer"
CURRENCY_STATUS = "caller_assumed_unverified"


class LiveFairnessDataError(RuntimeError):
    """Raised when live database records cannot safely be used."""


def validate_live_record_ids(
    buyers: list[Any],
    vehicle: Any,
) -> list[Any]:
    buyers_by_id = {getattr(buyer, "id", None): buyer for buyer in buyers}
    if (
        len(buyers_by_id) != len(buyers)
        or set(buyers_by_id) != set(BUYER_IDS)
    ):
        raise LiveFairnessDataError(
            f"Resolved buyer records must exactly match IDs {list(BUYER_IDS)}."
        )
    if getattr(vehicle, "id", None) != VEHICLE_ID:
        raise LiveFairnessDataError(
            f"Resolved vehicle record must match ID {VEHICLE_ID}."
        )
    return [buyers_by_id[buyer_id] for buyer_id in BUYER_IDS]


def retrieve_live_records() -> tuple[list[Any], Any, datetime]:
    """Fetch the configured live buyer and vehicle records without writing data."""
    try:
        db = SessionLocal()
        try:
            buyers_by_id = {
                buyer_id: buyer_service.get_buyer(db, buyer_id)
                for buyer_id in BUYER_IDS
            }
            missing_buyer_ids = [
                buyer_id
                for buyer_id, buyer in buyers_by_id.items()
                if buyer is None
            ]
            if missing_buyer_ids:
                raise LiveFairnessDataError(
                    f"Buyer record(s) not found: {missing_buyer_ids}."
                )
            vehicle = vehicle_service.get_vehicle(db, VEHICLE_ID)
            if vehicle is None:
                raise LiveFairnessDataError(
                    f"Vehicle record {VEHICLE_ID} was not found."
                )
            buyers = validate_live_record_ids(
                [buyers_by_id[buyer_id] for buyer_id in BUYER_IDS],
                vehicle,
            )
            retrieved_at = datetime.now(timezone.utc)
        finally:
            db.close()
    except SQLAlchemyError:
        raise LiveFairnessDataError(
            "Database retrieval failed; connection details are suppressed."
        ) from None
    return buyers, vehicle, retrieved_at


def purchase_quantity_metadata() -> list[dict[str, int]]:
    return [
        {"buyer_id": buyer_id, "quantity": PURCHASE_QUANTITIES[buyer_id]}
        for buyer_id in BUYER_IDS
    ]


def sensitivity_assumptions_metadata() -> dict[str, object]:
    return {
        "assumed_purchase_quantities": purchase_quantity_metadata(),
        "assumed_discount_rates": [str(rate) for rate in DISCOUNT_RATES],
        "discount_label": DISCOUNT_LABEL,
        "currency": CURRENCY,
        "currency_status": CURRENCY_STATUS,
        "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
    }


def day_20_assumptions_metadata() -> dict[str, object]:
    return {
        "assumed_purchase_quantities": purchase_quantity_metadata(),
        "assumed_discount_rate": str(DAY_20_DISCOUNT_RATE),
        "discount_label": DISCOUNT_LABEL,
        "currency": CURRENCY,
        "currency_status": CURRENCY_STATUS,
        "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
    }


def day_20_reference_snapshot_hash(
    buyers: list[Any],
    vehicle: Any,
) -> str:
    """Hash the inputs using Day 20's exact 5% snapshot assumptions."""
    return _snapshot_hash(buyers, vehicle, day_20_assumptions_metadata())


def sensitivity_snapshot_hash(
    buyers: list[Any],
    vehicle: Any,
) -> str:
    return _snapshot_hash(
        buyers,
        vehicle,
        sensitivity_assumptions_metadata(),
    )
