"""Generate a reproducible live discount-rate sensitivity report."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
for import_root in (PROJECT_ROOT, BACKEND_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from app.agents.fairness_experiment_agent import (
    FairnessExperimentAgent,
    FairnessExperimentError,
)
from app.agents.fairness_experiment_report_agent import (
    FairnessExperimentReportAgent,
)
from app.schemas.fairness_experiment import FairnessExperimentRequest
from scripts import generate_live_fairness_experiment_report as day_20
from scripts.live_fairness_experiment_data import (
    DISCOUNT_LABEL,
    DISCOUNT_RATES,
    LiveFairnessDataError,
    day_20_assumptions_metadata,
    day_20_reference_snapshot_hash,
    purchase_quantity_metadata,
    retrieve_live_records,
    sensitivity_assumptions_metadata,
    sensitivity_snapshot_hash,
    validate_live_record_ids,
)

REPORTS_DIRECTORY = (
    PROJECT_ROOT / "reports" / "live_fairness_discount_sensitivity"
)
DAY_20_REPORT_PATH = (
    day_20.REPORTS_DIRECTORY
    / "07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c"
    / "report.json"
)
_SCENARIO_ID_PREFIX = "discount-rate-"
_DATASET_DESCRIPTION = (
    "Buyer and vehicle inputs were retrieved from the configured "
    "database. Discount and currency are caller-assumed; no dealer "
    "offer or realized saving is represented."
)
_DAY20_SNAPSHOT_HASH_SCOPE = (
    "Canonical buyer and vehicle inputs used by validation and simulation, "
    "plus assumptions; raw buyer records are not persisted."
)
_SENSITIVITY_SNAPSHOT_HASH_SCOPE = (
    "Canonical buyer and vehicle inputs used by validation and simulation, "
    "plus quantities, currency assumptions, and the full discount-rate set; "
    "raw buyer records are not persisted."
)
_EXPECTED_VEHICLE_FIELDS = {
    "vehicle_id",
    "manufacturer",
    "model",
    "variant",
    "ex_showroom_price",
    "price_basis",
    "price_city",
    "currency",
    "vehicle_type",
    "fuel_type",
    "transmission",
    "source_name",
    "source_url",
}


class LiveFairnessSensitivityError(RuntimeError):
    """Raised when a live sensitivity report cannot be built or verified."""


def _scenario_id(rate: Decimal) -> str:
    basis_points = int(rate * Decimal("10000"))
    return f"{_SCENARIO_ID_PREFIX}{basis_points:04d}bp"


def build_sensitivity_report(
    buyers: list[Any],
    vehicle: Any,
    *,
    retrieved_at: datetime | None = None,
) -> dict[str, object]:
    try:
        selected_buyers = validate_live_record_ids(buyers, vehicle)
    except LiveFairnessDataError as error:
        raise LiveFairnessSensitivityError(str(error)) from None

    scenarios = [
        {
            "scenario_id": _scenario_id(rate),
            "buyer_ids": list(day_20.BUYER_IDS),
            "assumptions": {
                "currency": day_20.CURRENCY,
                "currency_decimal_places": day_20.CURRENCY_DECIMAL_PLACES,
                "assumed_purchase_quantities": purchase_quantity_metadata(),
                "assumed_discount_rate": str(rate),
                "assumed_discount_per_vehicle": None,
            },
        }
        for rate in DISCOUNT_RATES
    ]
    try:
        request = FairnessExperimentRequest.model_validate(
            {
                "vehicle_id": day_20.VEHICLE_ID,
                "scenarios": scenarios,
            }
        )
        experiment = FairnessExperimentAgent().run_experiment(
            buyers=selected_buyers,
            vehicle=vehicle,
            request=request,
        )
    except FairnessExperimentError as error:
        raise LiveFairnessSensitivityError(
            f"Live records failed group or vehicle validation: {error}"
        ) from None
    except (TypeError, ValueError):
        raise LiveFairnessSensitivityError(
            "Live discount sensitivity assumptions are invalid."
        ) from None

    captured_at = retrieved_at or datetime.now(timezone.utc)
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone.")
    captured_at_utc = captured_at.astimezone(timezone.utc).isoformat()

    report = FairnessExperimentReportAgent().build_report(
        experiment,
        dataset_version="live-db-snapshot-v1",
        dataset_label="database_sourced_live_records_hypothetical_assumptions",
        dataset_description=_DATASET_DESCRIPTION,
    )
    report["sensitivity_analysis"] = {
        "parameter": "assumed_discount_rate",
        "rates": [str(rate) for rate in DISCOUNT_RATES],
        "relationship": "independent_alternatives_not_additive",
    }
    report["provenance"] = {
        "input_source": "postgresql_database_records",
        "retrieved_at_utc": captured_at_utc,
        "buyer_ids": list(day_20.BUYER_IDS),
        "vehicle_id": day_20.VEHICLE_ID,
        "assumptions": sensitivity_assumptions_metadata(),
        "methodology_version": day_20.METHODOLOGY_VERSION,
        "snapshot_hash_algorithm": "SHA-256",
        "snapshot_hash_scope": _SENSITIVITY_SNAPSHOT_HASH_SCOPE,
        "snapshot_hash": sensitivity_snapshot_hash(selected_buyers, vehicle),
        "day20_reference_snapshot_hash": day_20_reference_snapshot_hash(
            selected_buyers,
            vehicle,
        ),
    }
    return report


def _is_mapping(value: object) -> bool:
    return isinstance(value, Mapping)


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return timestamp.tzinfo is not None and timestamp.utcoffset() is not None


def _valid_decimal_string(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return Decimal(value).is_finite()
    except (InvalidOperation, ValueError):
        return False


def _vehicle_matches_source(
    vehicle_report: object,
    source_vehicle: Any,
) -> bool:
    if not _is_mapping(vehicle_report) or set(vehicle_report) != _EXPECTED_VEHICLE_FIELDS:
        return False
    source_fields = {
        "vehicle_id": "id",
        "manufacturer": "manufacturer",
        "model": "model",
        "variant": "variant",
        "price_city": "price_city",
        "vehicle_type": "vehicle_type",
        "fuel_type": "fuel_type",
        "transmission": "transmission",
        "source_name": "source_name",
        "source_url": "source_url",
    }
    if any(
        vehicle_report.get(field) != getattr(source_vehicle, attribute, None)
        for field, attribute in source_fields.items()
    ):
        return False
    reported_price = vehicle_report.get("ex_showroom_price")
    source_price = getattr(source_vehicle, "ex_showroom_price", None)
    if not _valid_decimal_string(reported_price):
        return False
    try:
        if Decimal(reported_price) != Decimal(str(source_price)):
            return False
    except (InvalidOperation, ValueError):
        return False
    return (
        vehicle_report.get("price_basis") == "ex_showroom"
        and vehicle_report.get("currency") is None
    )


def _provenance_matches(
    provenance: object,
    *,
    expected_hash: str,
    expected_scope: str,
    expected_assumptions: dict[str, object],
    sensitivity: bool,
    expected_day20_hash: str,
) -> bool:
    if not _is_mapping(provenance):
        return False
    if (
        provenance.get("input_source") != "postgresql_database_records"
        or provenance.get("buyer_ids") != list(day_20.BUYER_IDS)
        or provenance.get("vehicle_id") != day_20.VEHICLE_ID
        or provenance.get("methodology_version") != day_20.METHODOLOGY_VERSION
        or provenance.get("snapshot_hash_algorithm") != "SHA-256"
        or provenance.get("snapshot_hash_scope") != expected_scope
        or provenance.get("snapshot_hash") != expected_hash
        or provenance.get("assumptions") != expected_assumptions
        or not _valid_timestamp(provenance.get("retrieved_at_utc"))
    ):
        return False
    return (
        not sensitivity
        or provenance.get("day20_reference_snapshot_hash") == expected_day20_hash
    )


def _report_header_matches(
    sensitivity_report: Mapping[str, Any],
    day_20_report: Mapping[str, Any],
    source_vehicle: Any,
) -> bool:
    expected_dataset = {
        "version": "live-db-snapshot-v1",
        "label": "database_sourced_live_records_hypothetical_assumptions",
        "description": _DATASET_DESCRIPTION,
    }
    if any(
        sensitivity_report.get(field) != expected
        or day_20_report.get(field) != expected
        for field, expected in (
            ("report_version", "fairness-experiment-report-v1"),
            ("methodology_version", day_20.METHODOLOGY_VERSION),
            ("scenario_relationship", "independent_alternatives_not_additive"),
            ("dataset", expected_dataset),
        )
    ):
        return False
    if (
        not isinstance(sensitivity_report.get("methodology"), str)
        or not sensitivity_report["methodology"]
        or sensitivity_report.get("methodology")
        != day_20_report.get("methodology")
        or not isinstance(sensitivity_report.get("limitations"), list)
        or not sensitivity_report["limitations"]
        or sensitivity_report.get("limitations")
        != day_20_report.get("limitations")
    ):
        return False
    sensitivity_vehicle = sensitivity_report.get("vehicle")
    day_20_vehicle = day_20_report.get("vehicle")
    return (
        sensitivity_vehicle == day_20_vehicle
        and _vehicle_matches_source(sensitivity_vehicle, source_vehicle)
        and _vehicle_matches_source(day_20_vehicle, source_vehicle)
    )


def _scenario_metadata_matches(
    scenario: object,
    *,
    expected_scenario_id: str,
) -> bool:
    if not _is_mapping(scenario):
        return False
    expected_discount = {
        "assumed_discount_rate": str(day_20.DISCOUNT_RATE),
        "assumed_discount_per_vehicle": None,
        "label": DISCOUNT_LABEL,
    }
    return all(
        (
            scenario.get("scenario_id") == expected_scenario_id,
            scenario.get("buyer_ids") == list(day_20.BUYER_IDS),
            scenario.get("group_size") == len(day_20.BUYER_IDS),
            scenario.get("currency") == day_20.CURRENCY,
            scenario.get("currency_status") == "caller_assumed_unverified",
            scenario.get("currency_decimal_places")
            == day_20.CURRENCY_DECIMAL_PLACES,
            scenario.get("discount_assumption") == expected_discount,
            scenario.get("purchase_quantities") == purchase_quantity_metadata(),
            isinstance(scenario.get("methodology"), str),
            bool(scenario.get("methodology")),
            isinstance(scenario.get("limitations"), list),
            bool(scenario.get("limitations")),
        )
    )


def _methods_are_well_formed(methods: object) -> bool:
    expected_keys = {
        "individual_baseline",
        "equal_allocation",
        "quantity_proportional_allocation",
    }
    if not _is_mapping(methods) or set(methods) != expected_keys:
        return False
    for method_key in expected_keys:
        method = methods.get(method_key)
        if not _is_mapping(method):
            return False
        if (
            method.get("scenario") != method_key
            or method.get("label") != "hypothetical_simulation_not_a_dealer_offer"
        ):
            return False
        for amount_key in (
            "total_benefit",
            "average_benefit",
            "minimum_benefit",
            "maximum_benefit",
            "benefit_spread",
        ):
            if not _valid_decimal_string(method.get(amount_key)):
                return False
        members = method.get("per_buyer_benefits")
        if not isinstance(members, list) or len(members) != len(day_20.BUYER_IDS):
            return False
        for buyer_id, quantity, member in zip(
            day_20.BUYER_IDS,
            purchase_quantity_metadata(),
            members,
        ):
            if (
                not _is_mapping(member)
                or member.get("buyer_id") != buyer_id
                or member.get("assumed_purchase_quantity") != quantity["quantity"]
                or not all(
                    _valid_decimal_string(member.get(field))
                    for field in (
                        "individual_baseline_spend",
                        "benefit",
                        "difference_from_individual_baseline",
                    )
                )
            ):
                return False
        worst_off = method.get("worst_off_buyer_ids")
        if (
            not isinstance(worst_off, list)
            or not worst_off
            or any(buyer_id not in day_20.BUYER_IDS for buyer_id in worst_off)
        ):
            return False
    return True


def compare_day20_5_percent_results(
    sensitivity_report: object,
    day_20_report: object,
    *,
    buyers: list[Any],
    vehicle: Any,
) -> bool:
    """Return true only when source, assumptions, metadata, and results agree."""
    if not _is_mapping(sensitivity_report) or not _is_mapping(day_20_report):
        return False
    try:
        selected_buyers = validate_live_record_ids(buyers, vehicle)
        expected_day20_hash = day_20_reference_snapshot_hash(
            selected_buyers,
            vehicle,
        )
        expected_sensitivity_hash = sensitivity_snapshot_hash(
            selected_buyers,
            vehicle,
        )
    except (LiveFairnessDataError, day_20.LiveFairnessExperimentError,
            AttributeError, TypeError, ValueError):
        return False

    if not _report_header_matches(
        sensitivity_report,
        day_20_report,
        vehicle,
    ):
        return False
    if not _provenance_matches(
        sensitivity_report.get("provenance"),
        expected_hash=expected_sensitivity_hash,
        expected_scope=_SENSITIVITY_SNAPSHOT_HASH_SCOPE,
        expected_assumptions=sensitivity_assumptions_metadata(),
        sensitivity=True,
        expected_day20_hash=expected_day20_hash,
    ):
        return False
    if not _provenance_matches(
        day_20_report.get("provenance"),
        expected_hash=expected_day20_hash,
        expected_scope=_DAY20_SNAPSHOT_HASH_SCOPE,
        expected_assumptions=day_20_assumptions_metadata(),
        sensitivity=False,
        expected_day20_hash=expected_day20_hash,
    ):
        return False

    analysis = sensitivity_report.get("sensitivity_analysis")
    if not _is_mapping(analysis) or (
        analysis.get("parameter") != "assumed_discount_rate"
        or analysis.get("rates") != [str(rate) for rate in DISCOUNT_RATES]
        or analysis.get("relationship") != "independent_alternatives_not_additive"
    ):
        return False

    sensitivity_scenarios = sensitivity_report.get("scenarios")
    day_20_scenarios = day_20_report.get("scenarios")
    if (
        not isinstance(sensitivity_scenarios, list)
        or len(sensitivity_scenarios) != len(DISCOUNT_RATES)
        or not isinstance(day_20_scenarios, list)
        or len(day_20_scenarios) != 1
    ):
        return False
    sensitivity_5_percent = next(
        (
            scenario
            for scenario in sensitivity_scenarios
            if _is_mapping(scenario)
            and _is_mapping(scenario.get("discount_assumption"))
            and scenario["discount_assumption"].get("assumed_discount_rate")
            == str(day_20.DISCOUNT_RATE)
        ),
        None,
    )
    day_20_scenario = day_20_scenarios[0]
    if (
        not _scenario_metadata_matches(
            sensitivity_5_percent,
            expected_scenario_id=_scenario_id(day_20.DISCOUNT_RATE),
        )
        or not _scenario_metadata_matches(
            day_20_scenario,
            expected_scenario_id=day_20.SCENARIO_ID,
        )
        or sensitivity_5_percent.get("methodology")
        != day_20_scenario.get("methodology")
        or sensitivity_5_percent.get("limitations")
        != day_20_scenario.get("limitations")
    ):
        return False

    sensitivity_methods = sensitivity_5_percent.get("methods")
    day_20_methods = day_20_scenario.get("methods")
    return (
        _methods_are_well_formed(sensitivity_methods)
        and _methods_are_well_formed(day_20_methods)
        and sensitivity_methods == day_20_methods
    )


def read_report(report_path: Path) -> object:
    try:
        with report_path.open(encoding="utf-8") as report_file:
            return json.load(report_file)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Could not parse report JSON at '{report_path}': {error.msg}."
        ) from None


def write_report(
    report: dict[str, object],
    reports_directory: Path = REPORTS_DIRECTORY,
) -> Path:
    snapshot_hash = report["provenance"]["snapshot_hash"]
    output_path = Path(reports_directory) / str(snapshot_hash) / "report.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_path


def generate_report(
    reports_directory: Path = REPORTS_DIRECTORY,
) -> Path:
    buyers, vehicle, retrieved_at = retrieve_live_records()
    report = build_sensitivity_report(
        buyers,
        vehicle,
        retrieved_at=retrieved_at,
    )
    if DAY_20_REPORT_PATH.is_file():
        day_20_report = read_report(DAY_20_REPORT_PATH)
        compare_day20_5_percent_results(
            report,
            day_20_report,
            buyers=buyers,
            vehicle=vehicle,
        )
    return write_report(report, reports_directory)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Generate a live fairness discount sensitivity report."
    )
    parser.add_argument(
        "--reports-directory",
        type=Path,
        default=REPORTS_DIRECTORY,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)
    try:
        report_path = generate_report(args.reports_directory)
    except (OSError, ValueError, LiveFairnessDataError) as error:
        parser.error(str(error))
    print(f"Live fairness discount sensitivity report: {report_path}")
    print(f"Snapshot hash: {report_path.parent.name}")
    print(
        "Discount rates: "
        + ", ".join(f"{rate * Decimal('100')}%" for rate in DISCOUNT_RATES)
    )


if __name__ == "__main__":
    main()
