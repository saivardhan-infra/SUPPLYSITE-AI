"""Generate a private report from current database records and hypothetical assumptions."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
for import_root in (PROJECT_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from sqlalchemy.exc import SQLAlchemyError

from app.agents.fairness_experiment_report_agent import (
    FairnessExperimentReportAgent,
)
from app.agents.fairness_simulation_agent import (
    FairnessSimulationAgent,
    FairnessSimulationError,
)
from app.database import SessionLocal
from app.schemas.fairness_experiment import (
    FairnessExperimentResponse,
    FairnessExperimentScenarioResult,
)
from app.schemas.fairness_simulation import FairnessSimulationRequest
from app.services import buyer_service, vehicle_service


BUYER_IDS = (3, 4, 5)
VEHICLE_ID = 7
PURCHASE_QUANTITIES = {3: 1, 4: 2, 5: 3}
DISCOUNT_RATE = Decimal("0.05")
CURRENCY = "INR"
CURRENCY_DECIMAL_PLACES = 2
METHODOLOGY_VERSION = "fairness-simulation-v1"
SCENARIO_ID = "live-db-buyers-3-4-5-vehicle-7-q1-2-3-rate-0.05"
REPORTS_DIRECTORY = PROJECT_ROOT / "reports" / "live_fairness_experiments"


class LiveFairnessExperimentError(RuntimeError):
    """Raised when live records cannot safely produce the requested report."""


def _decimal_text(value: object, field: str) -> str:
    if isinstance(value, (bool, float)):
        raise LiveFairnessExperimentError(
            f"Database field {field} is not an exact decimal value."
        )
    try:
        decimal_value = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise LiveFairnessExperimentError(
            f"Database field {field} is not a valid decimal value."
        ) from None
    if not decimal_value.is_finite():
        raise LiveFairnessExperimentError(
            f"Database field {field} is not a finite decimal value."
        )
    return str(decimal_value)


def _snapshot_hash(
    buyers: list[Any],
    vehicle: Any,
    assumptions: dict[str, object],
) -> str:
    buyer_records = []
    for buyer in sorted(buyers, key=lambda record: record.id):
        buyer_records.append(
            {
                "id": buyer.id,
                "budget_min": _decimal_text(buyer.budget_min, "budget_min"),
                "budget_max": _decimal_text(buyer.budget_max, "budget_max"),
                "vehicle_type": buyer.vehicle_type,
                "fuel_preference": buyer.fuel_preference,
                "transmission": buyer.transmission,
                "location": buyer.location,
            }
        )

    vehicle_record = {
        "id": vehicle.id,
        "manufacturer": vehicle.manufacturer,
        "model": vehicle.model,
        "variant": vehicle.variant,
        "model_year": vehicle.model_year,
        "ex_showroom_price": _decimal_text(
            vehicle.ex_showroom_price,
            "ex_showroom_price",
        ),
        "price_city": vehicle.price_city,
        "vehicle_type": vehicle.vehicle_type,
        "fuel_type": vehicle.fuel_type,
        "transmission": vehicle.transmission,
        "source_name": vehicle.source_name,
        "source_url": vehicle.source_url,
    }
    canonical_snapshot = {
        "buyer_records": buyer_records,
        "vehicle_record": vehicle_record,
        "assumptions": assumptions,
        "methodology_version": METHODOLOGY_VERSION,
    }
    encoded_snapshot = json.dumps(
        canonical_snapshot,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded_snapshot).hexdigest()


def build_live_report(
    buyers: list[Any],
    vehicle: Any,
    *,
    retrieved_at: datetime | None = None,
) -> dict[str, object]:
    buyer_records_by_id = {getattr(buyer, "id", None): buyer for buyer in buyers}
    if len(buyer_records_by_id) != len(buyers) or set(buyer_records_by_id) != set(
        BUYER_IDS
    ):
        raise LiveFairnessExperimentError(
            f"Resolved buyer records must exactly match IDs {list(BUYER_IDS)}."
        )
    if getattr(vehicle, "id", None) != VEHICLE_ID:
        raise LiveFairnessExperimentError(
            f"Resolved vehicle record must match ID {VEHICLE_ID}."
        )

    selected_buyers = [buyer_records_by_id[buyer_id] for buyer_id in BUYER_IDS]
    request = FairnessSimulationRequest.model_validate(
        {
            "buyer_ids": list(BUYER_IDS),
            "vehicle_id": VEHICLE_ID,
            "scenario": {
                "currency": CURRENCY,
                "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
                "assumed_purchase_quantities": [
                    {"buyer_id": buyer_id, "quantity": PURCHASE_QUANTITIES[buyer_id]}
                    for buyer_id in BUYER_IDS
                ],
                "assumed_discount_rate": str(DISCOUNT_RATE),
                "assumed_discount_per_vehicle": None,
            },
        }
    )

    try:
        simulation = FairnessSimulationAgent().simulate(
            buyers=selected_buyers,
            vehicle=vehicle,
            request=request,
        )
    except FairnessSimulationError as error:
        raise LiveFairnessExperimentError(
            f"Live records failed group or vehicle validation: {error}"
        ) from None

    experiment = FairnessExperimentResponse(
        methodology_version=METHODOLOGY_VERSION,
        vehicle_id=VEHICLE_ID,
        scenario_relationship="independent_alternatives_not_additive",
        scenario_results=[
            FairnessExperimentScenarioResult(
                scenario_id=SCENARIO_ID,
                buyer_ids=list(BUYER_IDS),
                normalized_assumptions=simulation.assumptions,
                simulation=simulation,
            )
        ],
    )
    captured_at = retrieved_at or datetime.now(timezone.utc)
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone.")
    captured_at_utc = captured_at.astimezone(timezone.utc).isoformat()

    assumptions_metadata: dict[str, object] = {
        "assumed_purchase_quantities": [
            {"buyer_id": buyer_id, "quantity": PURCHASE_QUANTITIES[buyer_id]}
            for buyer_id in BUYER_IDS
        ],
        "assumed_discount_rate": str(DISCOUNT_RATE),
        "discount_label": "hypothetical_not_a_dealer_offer",
        "currency": CURRENCY,
        "currency_status": "caller_assumed_unverified",
        "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
    }
    digest = _snapshot_hash(
        selected_buyers,
        vehicle,
        assumptions_metadata,
    )
    report = FairnessExperimentReportAgent().build_report(
        experiment,
        dataset_version="live-db-snapshot-v1",
        dataset_label="database_sourced_live_records_hypothetical_assumptions",
        dataset_description=(
            "Buyer and vehicle inputs were retrieved from the configured "
            "database. Discount and currency are caller-assumed; no dealer "
            "offer or realized saving is represented."
        ),
    )
    report["provenance"] = {
        "input_source": "postgresql_database_records",
        "retrieved_at_utc": captured_at_utc,
        "buyer_ids": list(BUYER_IDS),
        "vehicle_id": VEHICLE_ID,
        "assumptions": assumptions_metadata,
        "methodology_version": METHODOLOGY_VERSION,
        "snapshot_hash_algorithm": "SHA-256",
        "snapshot_hash_scope": (
            "Canonical buyer and vehicle inputs used by validation and "
            "simulation, plus assumptions; raw buyer records are not persisted."
        ),
        "snapshot_hash": digest,
    }
    return report


def generate_report(
    reports_directory: Path = REPORTS_DIRECTORY,
) -> Path:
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
                raise LiveFairnessExperimentError(
                    f"Buyer record(s) not found: {missing_buyer_ids}."
                )
            vehicle = vehicle_service.get_vehicle(db, VEHICLE_ID)
            if vehicle is None:
                raise LiveFairnessExperimentError(
                    f"Vehicle record {VEHICLE_ID} was not found."
                )
            retrieved_at = datetime.now(timezone.utc)
            report = build_live_report(
                [buyers_by_id[buyer_id] for buyer_id in BUYER_IDS],
                vehicle,
                retrieved_at=retrieved_at,
            )
        finally:
            db.close()
    except SQLAlchemyError:
        raise LiveFairnessExperimentError(
            "Database retrieval failed; connection details are suppressed."
        ) from None

    snapshot_hash = report["provenance"]["snapshot_hash"]
    output_path = Path(reports_directory) / str(snapshot_hash) / "report.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_path


def main() -> None:
    report_path = generate_report()
    print(f"Live fairness experiment report generated: {report_path}")


if __name__ == "__main__":
    main()
