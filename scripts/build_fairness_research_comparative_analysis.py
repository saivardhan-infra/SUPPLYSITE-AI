"""Build a source-separated research report from saved fairness artifacts."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.generate_fairness_experiment_report import (
    build_report_from_dataset,
    load_dataset,
)
from scripts.visualize_fairness_experiment_report import (
    _validate_report as validate_synthetic_report,
)
from scripts.visualize_live_fairness_discount_sensitivity import (
    _validate_report as validate_day22_report,
)
from scripts.visualize_live_fairness_experiment_report import (
    _validate_report as validate_day20_report,
)


SYNTHETIC_DATASET_PATH = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "fairness_experiment_dataset_v1.json"
)
DAY20_REPORT_PATH = (
    PROJECT_ROOT
    / "reports"
    / "live_fairness_experiments"
    / "07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c"
    / "report.json"
)
DAY22_REPORT_PATH = (
    PROJECT_ROOT
    / "reports"
    / "live_fairness_discount_sensitivity"
    / "591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e"
    / "report.json"
)
OUTPUT_DIRECTORY = (
    PROJECT_ROOT / "reports" / "fairness_research_comparison_v1"
)

REPORT_VERSION = "fairness-experiment-report-v1"
METHODOLOGY_VERSION = "fairness-simulation-v1"
SCENARIO_RELATIONSHIP = "independent_alternatives_not_additive"
SYNTHETIC_DATASET_LABEL = (
    "synthetic_test_data_not_real_buyers_or_dealer_offers"
)
LIVE_DATASET_LABEL = "database_sourced_live_records_hypothetical_assumptions"
LIVE_DATASET_VERSION = "live-db-snapshot-v1"
LIVE_INPUT_SOURCE = "postgresql_database_records"
DISCOUNT_LABEL = "hypothetical_not_a_dealer_offer"
METHOD_LABEL = "hypothetical_simulation_not_a_dealer_offer"
CURRENCY = "INR"
CURRENCY_STATUS = "caller_assumed_unverified"
CURRENCY_DECIMAL_PLACES = 2
BUYER_IDS = [3, 4, 5]
PURCHASE_QUANTITIES = [
    {"buyer_id": 3, "quantity": 1},
    {"buyer_id": 4, "quantity": 2},
    {"buyer_id": 5, "quantity": 3},
]
DISCOUNT_RATES = [Decimal("0"), Decimal("0.025"), Decimal("0.05"), Decimal("0.075")]
METHOD_KEYS = (
    "individual_baseline",
    "equal_allocation",
    "quantity_proportional_allocation",
)
METHOD_METRICS = (
    "total_benefit",
    "average_benefit",
    "minimum_benefit",
    "maximum_benefit",
    "benefit_spread",
)
MEMBER_METRICS = (
    "individual_baseline_spend",
    "benefit",
    "difference_from_individual_baseline",
)
SNAPSHOT_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
LIMITATIONS = [
    "Discount rates and fixed discounts are hypothetical assumptions, not dealer offers.",
    "No completed purchases or realized savings are represented.",
    "INR is caller-assumed and unverified.",
    "Vehicle pricing is ex-showroom only, not on-road pricing.",
    "Live results describe one database snapshot and three buyers only.",
    "No statistical significance or causal claims are supported.",
    "Synthetic results are mechanics tests, not empirical observations.",
]


class ResearchAnalysisError(ValueError):
    """Raised when source artifacts cannot support a safe analysis."""


def _require_mapping(value: object, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ResearchAnalysisError(f"'{field}' must be an object.")
    return value


def _require_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResearchAnalysisError(f"'{field}' must be a non-empty string.")
    return value


def _require_positive_int(value: object, field: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value <= 0
    ):
        raise ResearchAnalysisError(f"'{field}' must be a positive integer.")
    return value


def _require_decimal(value: object, field: str) -> Decimal:
    if not isinstance(value, str):
        raise ResearchAnalysisError(f"'{field}' must be a decimal string.")
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ResearchAnalysisError(f"'{field}' is not a valid decimal.") from None
    if not amount.is_finite():
        raise ResearchAnalysisError(f"'{field}' must be finite.")
    return amount


def _read_json(path: Path) -> object:
    try:
        with path.open(encoding="utf-8") as source_file:
            return json.load(source_file)
    except (OSError, json.JSONDecodeError) as error:
        raise ResearchAnalysisError(
            f"Could not read JSON artifact '{path}': {error}"
        ) from None


def _expected_average(total: Decimal, member_count: int) -> Decimal:
    with localcontext() as context:
        context.prec = max(
            context.prec,
            len(total.as_tuple().digits) + len(str(member_count)) + 12,
        )
        return total / Decimal(member_count)


def _multiply_by_quantity(price: Decimal, quantity: int) -> Decimal:
    with localcontext() as context:
        context.prec = max(
            context.prec,
            len(price.as_tuple().digits) + len(str(quantity)) + 4,
        )
        return price * Decimal(quantity)


def _normalize_method(
    method_value: object,
    *,
    method_key: str,
    buyer_ids: list[int],
    quantities: dict[int, int],
    vehicle_price: Decimal,
) -> dict[str, Any]:
    method = _require_mapping(method_value, f"methods.{method_key}")
    if method.get("scenario") != method_key:
        raise ResearchAnalysisError(
            f"Method '{method_key}' does not match its scenario key."
        )
    if method.get("label") != METHOD_LABEL:
        raise ResearchAnalysisError(
            f"Method '{method_key}' is not labeled hypothetical."
        )
    if method.get("equality_metric") != "absolute_allocation_spread":
        raise ResearchAnalysisError(
            f"Method '{method_key}' has an unsupported equality metric."
        )
    equality_explanation = _require_string(
        method.get("equality_explanation"),
        f"methods.{method_key}.equality_explanation",
    )
    rounding_policy = _require_string(
        method.get("rounding_policy"),
        f"methods.{method_key}.rounding_policy",
    )

    metrics = {
        field: _require_decimal(
            method.get(field),
            f"methods.{method_key}.{field}",
        )
        for field in METHOD_METRICS
    }
    if any(value < 0 for value in metrics.values()):
        raise ResearchAnalysisError(
            f"Method '{method_key}' contains a negative benefit metric."
        )

    raw_members = method.get("per_buyer_benefits")
    if not isinstance(raw_members, list) or len(raw_members) != len(buyer_ids):
        raise ResearchAnalysisError(
            f"Method '{method_key}' must contain one value per buyer."
        )
    members_by_id: dict[int, dict[str, Any]] = {}
    for index, raw_member in enumerate(raw_members):
        member = _require_mapping(
            raw_member,
            f"methods.{method_key}.per_buyer_benefits[{index}]",
        )
        buyer_id = _require_positive_int(
            member.get("buyer_id"),
            f"methods.{method_key}.per_buyer_benefits.buyer_id",
        )
        if buyer_id not in quantities or buyer_id in members_by_id:
            raise ResearchAnalysisError(
                f"Method '{method_key}' has an unknown or duplicate buyer."
            )
        quantity = _require_positive_int(
            member.get("assumed_purchase_quantity"),
            f"methods.{method_key}.per_buyer_benefits.assumed_purchase_quantity",
        )
        if quantity != quantities[buyer_id]:
            raise ResearchAnalysisError(
                f"Method '{method_key}' has a mismatched quantity for buyer "
                f"{buyer_id}."
            )

        amounts = {
            field: _require_decimal(
                member.get(field),
                f"methods.{method_key}.per_buyer_benefits[{index}].{field}",
            )
            for field in MEMBER_METRICS
        }
        if any(value < 0 for value in amounts.values()):
            raise ResearchAnalysisError(
                f"Method '{method_key}' has a negative buyer amount."
            )
        if amounts["individual_baseline_spend"] != _multiply_by_quantity(
            vehicle_price,
            quantity,
        ):
            raise ResearchAnalysisError(
                f"Method '{method_key}' baseline spend does not match the "
                f"ex-showroom price and quantity for buyer {buyer_id}."
            )
        if amounts["difference_from_individual_baseline"] != amounts["benefit"]:
            raise ResearchAnalysisError(
                f"Method '{method_key}' buyer difference does not match benefit."
            )
        members_by_id[buyer_id] = {
            "buyer_id": buyer_id,
            "assumed_purchase_quantity": quantity,
            **{
                field: str(amount)
                for field, amount in amounts.items()
            },
        }

    if set(members_by_id) != set(buyer_ids):
        raise ResearchAnalysisError(
            f"Method '{method_key}' does not cover every scenario buyer."
        )
    members = [members_by_id[buyer_id] for buyer_id in buyer_ids]
    benefits = {
        item["buyer_id"]: Decimal(item["benefit"])
        for item in members
    }
    minimum = min(benefits.values())
    maximum = max(benefits.values())
    worst_off = sorted(
        buyer_id for buyer_id, benefit in benefits.items() if benefit == minimum
    )
    reported_worst_off = method.get("worst_off_buyer_ids")
    if (
        metrics["total_benefit"] != sum(benefits.values())
        or metrics["average_benefit"]
        != _expected_average(metrics["total_benefit"], len(buyer_ids))
        or metrics["minimum_benefit"] != minimum
        or metrics["maximum_benefit"] != maximum
        or metrics["benefit_spread"] != maximum - minimum
        or reported_worst_off != worst_off
    ):
        raise ResearchAnalysisError(
            f"Method '{method_key}' summary metrics do not match per-buyer values."
        )

    raw_worst_off = method.get("worst_off_buyer_ids")
    if (
        not isinstance(raw_worst_off, list)
        or any(
            not isinstance(buyer_id, int)
            or isinstance(buyer_id, bool)
            for buyer_id in raw_worst_off
        )
        or raw_worst_off != worst_off
    ):
        raise ResearchAnalysisError(
            f"Method '{method_key}' has invalid worst-off buyer IDs."
        )

    total_difference = _require_decimal(
        method.get("total_difference_from_individual_baseline"),
        f"methods.{method_key}.total_difference_from_individual_baseline",
    )
    if total_difference != sum(
        Decimal(item["difference_from_individual_baseline"])
        for item in members
    ):
        raise ResearchAnalysisError(
            f"Method '{method_key}' total difference is inconsistent."
        )
    if method_key == "individual_baseline" and (
        metrics["total_benefit"] != 0
        or any(benefits.values())
        or total_difference != 0
    ):
        raise ResearchAnalysisError("Individual baseline must have zero benefit.")

    return {
        "scenario": method_key,
        "label": METHOD_LABEL,
        **{field: str(value) for field, value in metrics.items()},
        "worst_off_buyer_ids": worst_off,
        "per_buyer_benefits": members,
        "total_difference_from_individual_baseline": str(total_difference),
        "equality_metric": "absolute_allocation_spread",
        "equality_explanation": equality_explanation,
        "rounding_policy": rounding_policy,
    }


def _normalize_scenario(
    scenario_value: object,
    *,
    vehicle_price: Decimal,
    source: str,
) -> dict[str, Any]:
    scenario = _require_mapping(scenario_value, f"{source}.scenario")
    scenario_id = _require_string(scenario.get("scenario_id"), "scenario_id")
    raw_buyer_ids = scenario.get("buyer_ids")
    if not isinstance(raw_buyer_ids, list) or len(raw_buyer_ids) < 2:
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' must have at least two buyer IDs."
        )
    buyer_ids = [
        _require_positive_int(value, f"{scenario_id}.buyer_ids")
        for value in raw_buyer_ids
    ]
    if len(set(buyer_ids)) != len(buyer_ids):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' has duplicate buyer IDs."
        )
    group_size = _require_positive_int(
        scenario.get("group_size"),
        f"{scenario_id}.group_size",
    )
    if group_size != len(buyer_ids):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' group size does not match its buyers."
        )

    if scenario.get("currency") != CURRENCY:
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' must use {CURRENCY}."
        )
    if scenario.get("currency_status") != CURRENCY_STATUS:
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' currency must remain caller-assumed "
            "and unverified."
        )
    if scenario.get("currency_decimal_places") != CURRENCY_DECIMAL_PLACES:
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' must use two decimal places."
        )

    discount = _require_mapping(
        scenario.get("discount_assumption"),
        f"{scenario_id}.discount_assumption",
    )
    if discount.get("label") != DISCOUNT_LABEL:
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' is not labeled hypothetical."
        )
    rate_value = discount.get("assumed_discount_rate")
    fixed_value = discount.get("assumed_discount_per_vehicle")
    if (rate_value is None) == (fixed_value is None):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' must have exactly one discount assumption."
        )
    if rate_value is not None:
        rate = _require_decimal(
            rate_value,
            f"{scenario_id}.assumed_discount_rate",
        )
        if not Decimal("0") <= rate <= Decimal("1"):
            raise ResearchAnalysisError(
                f"Scenario '{scenario_id}' has an invalid discount rate."
            )
    else:
        fixed_discount = _require_decimal(
            fixed_value,
            f"{scenario_id}.assumed_discount_per_vehicle",
        )
        if not Decimal("0") <= fixed_discount <= vehicle_price:
            raise ResearchAnalysisError(
                f"Scenario '{scenario_id}' has an invalid fixed discount."
            )

    raw_quantities = scenario.get("purchase_quantities")
    if not isinstance(raw_quantities, list):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' purchase quantities must be an array."
        )
    quantities: dict[int, int] = {}
    for record in raw_quantities:
        quantity_record = _require_mapping(
            record,
            f"{scenario_id}.purchase_quantities",
        )
        buyer_id = _require_positive_int(
            quantity_record.get("buyer_id"),
            f"{scenario_id}.purchase_quantities.buyer_id",
        )
        quantity = _require_positive_int(
            quantity_record.get("quantity"),
            f"{scenario_id}.purchase_quantities.quantity",
        )
        if buyer_id in quantities:
            raise ResearchAnalysisError(
                f"Scenario '{scenario_id}' has duplicate purchase quantities."
            )
        quantities[buyer_id] = quantity
    if set(quantities) != set(buyer_ids):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' quantities must cover exactly its buyers."
        )

    raw_methods = _require_mapping(
        scenario.get("methods"),
        f"{scenario_id}.methods",
    )
    if set(raw_methods) != set(METHOD_KEYS):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' must contain exactly the three methods."
        )
    methods = {
        key: _normalize_method(
            raw_methods[key],
            method_key=key,
            buyer_ids=buyer_ids,
            quantities=quantities,
            vehicle_price=vehicle_price,
        )
        for key in METHOD_KEYS
    }
    if (
        methods["equal_allocation"]["total_benefit"]
        != methods["quantity_proportional_allocation"]["total_benefit"]
    ):
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' allocation methods have different totals."
        )

    methodology = _require_string(
        scenario.get("methodology"),
        f"{scenario_id}.methodology",
    )
    limitations = scenario.get("limitations")
    if not isinstance(limitations, list) or not limitations:
        raise ResearchAnalysisError(
            f"Scenario '{scenario_id}' must retain its limitations."
        )
    return {
        "scenario_id": scenario_id,
        "buyer_ids": buyer_ids,
        "group_size": group_size,
        "currency": CURRENCY,
        "currency_status": CURRENCY_STATUS,
        "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
        "discount_assumption": {
            "assumed_discount_rate": (
                str(rate_value) if rate_value is not None else None
            ),
            "assumed_discount_per_vehicle": (
                str(fixed_value) if fixed_value is not None else None
            ),
            "label": DISCOUNT_LABEL,
        },
        "purchase_quantities": [
            {"buyer_id": buyer_id, "quantity": quantities[buyer_id]}
            for buyer_id in buyer_ids
        ],
        "methods": methods,
        "methodology": methodology,
        "limitations": list(limitations),
    }


def _validate_vehicle(report: Mapping[str, Any], source: str) -> tuple[dict[str, Any], Decimal]:
    vehicle = _require_mapping(report.get("vehicle"), f"{source}.vehicle")
    vehicle_id = _require_positive_int(
        vehicle.get("vehicle_id"),
        f"{source}.vehicle.vehicle_id",
    )
    if vehicle_id != 7:
        raise ResearchAnalysisError(f"{source} must describe vehicle 7.")
    price = _require_decimal(
        vehicle.get("ex_showroom_price"),
        f"{source}.vehicle.ex_showroom_price",
    )
    if price <= 0 or vehicle.get("price_basis") != "ex_showroom":
        raise ResearchAnalysisError(
            f"{source} must retain a positive ex-showroom price."
        )
    if vehicle.get("currency") is not None:
        raise ResearchAnalysisError(
            f"{source} must preserve the unverified vehicle currency status."
        )
    fields = (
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
    )
    normalized = {
        field: vehicle.get(field)
        for field in fields
    }
    return normalized, price


def _validate_live_provenance(
    report: Mapping[str, Any],
    *,
    source: str,
    expected_assumptions: Mapping[str, Any],
) -> dict[str, Any]:
    provenance = _require_mapping(
        report.get("provenance"),
        f"{source}.provenance",
    )
    snapshot_hash = _require_string(
        provenance.get("snapshot_hash"),
        f"{source}.provenance.snapshot_hash",
    )
    if (
        provenance.get("input_source") != LIVE_INPUT_SOURCE
        or provenance.get("snapshot_hash_algorithm") != "SHA-256"
        or not SNAPSHOT_HASH_PATTERN.fullmatch(snapshot_hash)
        or not isinstance(provenance.get("snapshot_hash_scope"), str)
        or not provenance["snapshot_hash_scope"].strip()
        or provenance.get("buyer_ids") != BUYER_IDS
        or provenance.get("vehicle_id") != 7
        or provenance.get("methodology_version") != METHODOLOGY_VERSION
        or provenance.get("assumptions") != expected_assumptions
    ):
        raise ResearchAnalysisError(
            f"{source} provenance metadata is missing or incompatible."
        )
    retrieved_at = _require_string(
        provenance.get("retrieved_at_utc"),
        f"{source}.provenance.retrieved_at_utc",
    )
    try:
        timestamp = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    except ValueError:
        raise ResearchAnalysisError(
            f"{source} retrieval timestamp must be ISO formatted."
        ) from None
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ResearchAnalysisError(
            f"{source} retrieval timestamp must include a timezone."
        )
    safe_fields = (
        "input_source",
        "retrieved_at_utc",
        "buyer_ids",
        "vehicle_id",
        "methodology_version",
        "snapshot_hash_algorithm",
        "snapshot_hash_scope",
        "snapshot_hash",
        "assumptions",
    )
    result = {field: provenance[field] for field in safe_fields}
    if "day20_reference_snapshot_hash" in provenance:
        reference_hash = _require_string(
            provenance["day20_reference_snapshot_hash"],
            f"{source}.provenance.day20_reference_snapshot_hash",
        )
        if not SNAPSHOT_HASH_PATTERN.fullmatch(reference_hash):
            raise ResearchAnalysisError(
                f"{source} Day 20 reference hash must be SHA-256."
            )
        result["day20_reference_snapshot_hash"] = reference_hash
    return result


def _validate_report_header(
    report: object,
    *,
    source: str,
    dataset_label: str,
    dataset_version: str,
) -> Mapping[str, Any]:
    root = _require_mapping(report, source)
    if (
        root.get("report_version") != REPORT_VERSION
        or root.get("methodology_version") != METHODOLOGY_VERSION
        or root.get("scenario_relationship") != SCENARIO_RELATIONSHIP
    ):
        raise ResearchAnalysisError(
            f"{source} report version, methodology, or scenario relationship "
            "is unsupported."
        )
    dataset = _require_mapping(root.get("dataset"), f"{source}.dataset")
    if (
        dataset.get("label") != dataset_label
        or dataset.get("version") != dataset_version
    ):
        raise ResearchAnalysisError(
            f"{source} dataset label or version is incompatible."
        )
    _require_string(
        dataset.get("description"),
        f"{source}.dataset.description",
    )
    _require_string(root.get("methodology"), f"{source}.methodology")
    limitations = root.get("limitations")
    if not isinstance(limitations, list) or not limitations:
        raise ResearchAnalysisError(f"{source} limitations are required.")
    return root


def _normalize_report_scenarios(
    scenarios: list[Mapping[str, Any]],
    *,
    vehicle_price: Decimal,
    source: str,
) -> list[dict[str, Any]]:
    result = [
        _normalize_scenario(
            scenario,
            vehicle_price=vehicle_price,
            source=source,
        )
        for scenario in scenarios
    ]
    scenario_ids = [scenario["scenario_id"] for scenario in result]
    if len(scenario_ids) != len(set(scenario_ids)):
        raise ResearchAnalysisError(f"{source} has duplicate scenario IDs.")
    return result


def _validate_synthetic(
    dataset: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    if (
        dataset.get("dataset_label") != SYNTHETIC_DATASET_LABEL
        or dataset.get("dataset_version") != "fairness-experiment-dataset-v1"
        or dataset.get("methodology_version") != METHODOLOGY_VERSION
        or not isinstance(dataset.get("vehicle"), Mapping)
        or dataset["vehicle"].get("synthetic") is not True
        or not isinstance(dataset.get("buyers"), list)
        or not dataset["buyers"]
        or any(
            not isinstance(buyer, Mapping) or buyer.get("synthetic") is not True
            for buyer in dataset["buyers"]
        )
    ):
        raise ResearchAnalysisError(
            "Synthetic fixture must identify only synthetic records and the "
            "supported methodology."
        )
    if not isinstance(dataset.get("request"), Mapping):
        raise ResearchAnalysisError("Synthetic fixture request is required.")
    if not isinstance(dataset["request"].get("scenarios"), list):
        raise ResearchAnalysisError(
            "Synthetic fixture scenarios must be an array."
        )
    _require_string(dataset.get("description"), "synthetic fixture description")

    report = build_report_from_dataset(dataset)
    root = _validate_report_header(
        report,
        source="synthetic report",
        dataset_label=SYNTHETIC_DATASET_LABEL,
        dataset_version=dataset.get("dataset_version"),
    )
    if root["dataset"].get("description") != dataset.get("description"):
        raise ResearchAnalysisError(
            "Synthetic report description does not match the fixture."
        )
    vehicle, price = _validate_vehicle(root, "synthetic report")
    _, scenarios = validate_synthetic_report(root)
    normalized_scenarios = _normalize_report_scenarios(
        scenarios,
        vehicle_price=price,
        source="synthetic report",
    )
    expected_ids = sorted(
        item["scenario_id"] for item in dataset["request"]["scenarios"]
    )
    if sorted(item["scenario_id"] for item in normalized_scenarios) != expected_ids:
        raise ResearchAnalysisError(
            "Synthetic report scenarios do not match the fixture request."
        )
    return (
        {
            "evidence_type": "synthetic_mechanics_fixture",
            "artifact_path": "tests/fixtures/fairness_experiment_dataset_v1.json",
            "dataset_version": dataset["dataset_version"],
            "dataset_label": SYNTHETIC_DATASET_LABEL,
            "dataset_description": dataset["description"],
            "report_version": REPORT_VERSION,
            "methodology_version": METHODOLOGY_VERSION,
            "scenario_relationship": SCENARIO_RELATIONSHIP,
            "vehicle": vehicle,
            "methodology": root["methodology"],
            "limitations": list(root["limitations"]),
            "scenarios": normalized_scenarios,
        },
        root,
    )


def _expected_day20_assumptions() -> dict[str, Any]:
    return {
        "assumed_purchase_quantities": PURCHASE_QUANTITIES,
        "assumed_discount_rate": "0.05",
        "discount_label": DISCOUNT_LABEL,
        "currency": CURRENCY,
        "currency_status": CURRENCY_STATUS,
        "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
    }


def _expected_day22_assumptions() -> dict[str, Any]:
    return {
        "assumed_purchase_quantities": PURCHASE_QUANTITIES,
        "assumed_discount_rates": ["0", "0.025", "0.05", "0.075"],
        "discount_label": DISCOUNT_LABEL,
        "currency": CURRENCY,
        "currency_status": CURRENCY_STATUS,
        "currency_decimal_places": CURRENCY_DECIMAL_PLACES,
    }


def _normalize_live_report(
    report_value: object,
    *,
    day: str,
) -> tuple[dict[str, Any], Mapping[str, Any], list[dict[str, Any]]]:
    if day == "day20":
        root = _validate_report_header(
            report_value,
            source="Day 20 report",
            dataset_label=LIVE_DATASET_LABEL,
            dataset_version=LIVE_DATASET_VERSION,
        )
        vehicle, raw_scenarios = validate_day20_report(root)
        expected_assumptions = _expected_day20_assumptions()
        safe_path = (
            "reports/live_fairness_experiments/"
            "07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c/"
            "report.json"
        )
    else:
        root = _validate_report_header(
            report_value,
            source="Day 22 report",
            dataset_label=LIVE_DATASET_LABEL,
            dataset_version=LIVE_DATASET_VERSION,
        )
        vehicle, raw_scenarios = validate_day22_report(root)
        sensitivity = _require_mapping(
            root.get("sensitivity_analysis"),
            "Day 22 sensitivity_analysis",
        )
        if sensitivity.get("relationship") != SCENARIO_RELATIONSHIP:
            raise ResearchAnalysisError(
                "Day 22 sensitivity relationship is unsupported."
            )
        expected_assumptions = _expected_day22_assumptions()
        safe_path = (
            "reports/live_fairness_discount_sensitivity/"
            "591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e/"
            "report.json"
        )

    provenance = _validate_live_provenance(
        root,
        source=f"{day} report",
        expected_assumptions=expected_assumptions,
    )
    normalized_vehicle, price = _validate_vehicle(root, f"{day} report")
    if dict(vehicle) != normalized_vehicle:
        raise ResearchAnalysisError(
            f"{day} report vehicle validation returned inconsistent metadata."
        )
    normalized_scenarios = _normalize_report_scenarios(
        raw_scenarios,
        vehicle_price=price,
        source=f"{day} report",
    )
    result = {
        "evidence_type": "postgresql_database_snapshot",
        "artifact_path": safe_path,
        "dataset_version": LIVE_DATASET_VERSION,
        "dataset_label": LIVE_DATASET_LABEL,
        "dataset_description": _require_string(
            root["dataset"].get("description"),
            f"{day}.dataset.description",
        ),
        "report_version": REPORT_VERSION,
        "methodology_version": METHODOLOGY_VERSION,
        "scenario_relationship": SCENARIO_RELATIONSHIP,
        "vehicle": normalized_vehicle,
        "provenance": provenance,
        "methodology": root["methodology"],
        "limitations": list(root["limitations"]),
        "scenarios": normalized_scenarios,
    }
    if day == "day22":
        result["sensitivity_analysis"] = {
            "parameter": "assumed_discount_rate",
            "rates": ["0", "0.025", "0.05", "0.075"],
            "relationship": SCENARIO_RELATIONSHIP,
        }
    return result, root, normalized_scenarios


def _compare_day20_day22(
    day20_report: Mapping[str, Any],
    day22_report: Mapping[str, Any],
    day20_source: Mapping[str, Any],
    day22_source: Mapping[str, Any],
) -> dict[str, Any]:
    day20_provenance = day20_source["provenance"]
    day22_provenance = day22_source["provenance"]
    if (
        day22_provenance.get("day20_reference_snapshot_hash")
        != day20_provenance.get("snapshot_hash")
    ):
        raise ResearchAnalysisError(
            "Day 22 reference snapshot hash does not match Day 20."
        )
    if (
        day20_source["vehicle"] != day22_source["vehicle"]
        or day20_source["methodology"] != day22_source["methodology"]
        or day20_source["limitations"] != day22_source["limitations"]
        or day20_report["dataset"] != day22_report["dataset"]
    ):
        raise ResearchAnalysisError(
            "Day 20 and Day 22 report metadata is not compatible."
        )

    day20_scenario = day20_source["scenarios"][0]
    day22_scenario = next(
        (
            scenario
            for scenario in day22_source["scenarios"]
            if Decimal(
                scenario["discount_assumption"]["assumed_discount_rate"]
            )
            == Decimal("0.05")
        ),
        None,
    )
    if day22_scenario is None:
        raise ResearchAnalysisError("Day 22 is missing its 5% scenario.")

    comparable_fields = (
        "buyer_ids",
        "group_size",
        "currency",
        "currency_status",
        "currency_decimal_places",
        "purchase_quantities",
        "methods",
        "methodology",
        "limitations",
    )
    if any(day20_scenario[field] != day22_scenario[field] for field in comparable_fields):
        raise ResearchAnalysisError(
            "Day 22 5% results or assumptions do not match Day 20."
        )
    if (
        day20_scenario["discount_assumption"]["assumed_discount_rate"]
        != "0.05"
        or day20_scenario["discount_assumption"]["assumed_discount_per_vehicle"]
        is not None
        or day22_scenario["discount_assumption"]["assumed_discount_rate"]
        != "0.05"
        or day22_scenario["discount_assumption"]["assumed_discount_per_vehicle"]
        is not None
    ):
        raise ResearchAnalysisError(
            "Day 20 and Day 22 comparison requires the same 5% rate assumption."
        )

    return {
        "compatible": True,
        "day20_snapshot_hash": day20_provenance["snapshot_hash"],
        "day22_day20_reference_snapshot_hash": day22_provenance[
            "day20_reference_snapshot_hash"
        ],
        "vehicle_metadata_matches": True,
        "assumptions_match": True,
        "all_method_metrics_match": True,
        "scope_note": (
            "Compatibility is validated from report metadata, reference hashes, "
            "assumptions, and 5% results. Raw database records are not included "
            "in these artifacts and are not independently rehashed here."
        ),
    }


def build_analysis(
    *,
    dataset_path: Path = SYNTHETIC_DATASET_PATH,
    day20_report_path: Path = DAY20_REPORT_PATH,
    day22_report_path: Path = DAY22_REPORT_PATH,
) -> dict[str, Any]:
    dataset = load_dataset(dataset_path)
    if not isinstance(dataset, dict):
        raise ResearchAnalysisError("Synthetic fixture root must be an object.")
    synthetic_source, _ = _validate_synthetic(dataset)
    day20_source, day20_report, _ = _normalize_live_report(
        _read_json(day20_report_path),
        day="day20",
    )
    day22_source, day22_report, _ = _normalize_live_report(
        _read_json(day22_report_path),
        day="day22",
    )
    compatibility = _compare_day20_day22(
        day20_report,
        day22_report,
        day20_source,
        day22_source,
    )

    ordered_day22 = day22_source["scenarios"]
    totals_by_rate = {
        scenario["discount_assumption"]["assumed_discount_rate"]: scenario[
            "methods"
        ]["equal_allocation"]["total_benefit"]
        for scenario in ordered_day22
    }
    for method_key in (
        "equal_allocation",
        "quantity_proportional_allocation",
    ):
        totals = [
            Decimal(scenario["methods"][method_key]["total_benefit"])
            for scenario in ordered_day22
        ]
        if totals != sorted(totals):
            raise ResearchAnalysisError(
                f"Day 22 {method_key} totals are not monotonic by rate."
            )

    return {
        "analysis_version": "fairness-research-comparative-analysis-v1",
        "methodology_version": METHODOLOGY_VERSION,
        "evidence_separation": (
            "Synthetic mechanics results and live database-snapshot results are "
            "reported in separate source sections and are never pooled."
        ),
        "sources": {
            "synthetic_fixture": synthetic_source,
            "live_day20": day20_source,
            "live_day22": day22_source,
        },
        "live_day20_day22_5_percent_compatibility": compatibility,
        "live_discount_sensitivity_totals": [
            {
                "assumed_discount_rate": rate,
                "equal_allocation_total_benefit": total,
                "quantity_proportional_total_benefit": next(
                    scenario["methods"]["quantity_proportional_allocation"][
                        "total_benefit"
                    ]
                    for scenario in ordered_day22
                    if scenario["discount_assumption"][
                        "assumed_discount_rate"
                    ]
                    == rate
                ),
            }
            for rate, total in totals_by_rate.items()
        ],
        "interpretation": {
            "synthetic_mechanics": [
                "Synthetic scenarios demonstrate the simulator's allocation and rounding behavior only; they are not observations about buyers or dealers.",
                "With unequal quantities, equal allocation gives equal absolute benefits, while quantity-proportional allocation follows the assumed quantities.",
                "Currency rounding can make equal-allocation benefits differ by a minor unit in the tiny synthetic rounding case.",
            ],
            "live_snapshot": [
                "Totals match at every tested rate. Per-buyer allocations differ at positive discount rates, while both methods give every buyer zero benefit at 0%.",
                "Equal allocation has zero absolute benefit spread in the live sensitivity report and ties all buyers as worst-off.",
                "At positive tested rates, quantity-proportional allocation follows quantities 1:2:3 and identifies buyer 3 as worst-off; at 0%, all buyers tie.",
                "The reported live totals increase with the assumed rate for this vehicle price and quantity set.",
            ],
            "policy_tradeoff": (
                "Equal allocation prioritizes equal absolute benefit; quantity-proportional "
                "allocation prioritizes the stated purchase-quantity ratio. The spread "
                "and worst-off IDs describe these modeled allocations, not a universal "
                "fairness ranking."
            ),
        },
        "limitations": list(LIMITATIONS),
    }


def _display_decimal(value: str) -> str:
    return format(Decimal(value), ",f")


def _display_rate(value: str) -> str:
    percentage = format(Decimal(value) * Decimal("100"), "f")
    return f"{percentage.rstrip('0').rstrip('.') or '0'}%"


def _display_members(scenario: Mapping[str, Any], method_key: str) -> str:
    return "; ".join(
        f"{member['buyer_id']}: INR {_display_decimal(member['benefit'])}"
        for member in scenario["methods"][method_key]["per_buyer_benefits"]
    )


def _synthetic_markdown_table(source: Mapping[str, Any]) -> str:
    rows = [
        "| Scenario | Assumption | Quantities (buyer:vehicles) | Total (equal / proportional) | Equal benefits by buyer | Proportional benefits by buyer | Proportional spread; worst-off |",
        "|---|---|---|---:|---|---|---|",
    ]
    for scenario in source["scenarios"]:
        discount = scenario["discount_assumption"]
        if discount["assumed_discount_rate"] is not None:
            assumption = f"Rate {_display_rate(discount['assumed_discount_rate'])}"
        else:
            assumption = (
                "Fixed INR "
                + _display_decimal(discount["assumed_discount_per_vehicle"])
                + " per vehicle"
            )
        equal = scenario["methods"]["equal_allocation"]
        proportional = scenario["methods"]["quantity_proportional_allocation"]
        rows.append(
            "| "
            + " | ".join(
                (
                    scenario["scenario_id"],
                    assumption,
                    ", ".join(
                        f"{item['buyer_id']}:{item['quantity']}"
                        for item in scenario["purchase_quantities"]
                    ),
                    "INR "
                    + _display_decimal(equal["total_benefit"])
                    + " / INR "
                    + _display_decimal(proportional["total_benefit"]),
                    _display_members(scenario, "equal_allocation"),
                    _display_members(
                        scenario,
                        "quantity_proportional_allocation",
                    ),
                    "INR "
                    + _display_decimal(proportional["benefit_spread"])
                    + "; "
                    + ", ".join(
                        str(item)
                        for item in proportional["worst_off_buyer_ids"]
                    ),
                )
            )
            + " |"
        )
    return "\n".join(rows)


def _live_sensitivity_table(source: Mapping[str, Any]) -> str:
    rows = [
        "| Assumed rate | Baseline total | Equal / proportional total | Average (both allocations) | Equal benefits by buyer | Proportional benefits (buyers 3 / 4 / 5) | Proportional min / max / spread | Proportional worst-off |",
        "|---:|---:|---:|---:|---|---|---|---|",
    ]
    for scenario in source["scenarios"]:
        equal = scenario["methods"]["equal_allocation"]
        proportional = scenario["methods"]["quantity_proportional_allocation"]
        baseline = scenario["methods"]["individual_baseline"]
        equal_benefits = equal["per_buyer_benefits"]
        rows.append(
            "| "
            + " | ".join(
                (
                    _display_rate(
                        scenario["discount_assumption"][
                            "assumed_discount_rate"
                        ]
                    ),
                    "INR " + _display_decimal(baseline["total_benefit"]),
                    "INR "
                    + _display_decimal(equal["total_benefit"])
                    + " / INR "
                    + _display_decimal(proportional["total_benefit"]),
                    "INR " + _display_decimal(equal["average_benefit"]),
                    " / ".join(
                        "INR " + _display_decimal(member["benefit"])
                        for member in equal_benefits
                    ),
                    " / ".join(
                        "INR " + _display_decimal(member["benefit"])
                        for member in proportional["per_buyer_benefits"]
                    ),
                    "INR "
                    + _display_decimal(proportional["minimum_benefit"])
                    + " / INR "
                    + _display_decimal(proportional["maximum_benefit"])
                    + " / INR "
                    + _display_decimal(proportional["benefit_spread"]),
                    ", ".join(
                        str(item)
                        for item in proportional["worst_off_buyer_ids"]
                    ),
                )
            )
            + " |"
        )
    return "\n".join(rows)


def render_markdown(analysis: Mapping[str, Any]) -> str:
    sources = analysis["sources"]
    synthetic = sources["synthetic_fixture"]
    day20 = sources["live_day20"]
    day22 = sources["live_day22"]
    reference = analysis["live_day20_day22_5_percent_compatibility"]
    day20_scenario = day20["scenarios"][0]
    day20_rows = [
        "| Method | Total benefit | Average | Minimum | Maximum | Spread | Worst-off buyer IDs | Per-buyer benefits |",
        "|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for method_key in METHOD_KEYS:
        method = day20_scenario["methods"][method_key]
        day20_rows.append(
            "| "
            + " | ".join(
                (
                    method_key.replace("_", " "),
                    "INR " + _display_decimal(method["total_benefit"]),
                    "INR " + _display_decimal(method["average_benefit"]),
                    "INR " + _display_decimal(method["minimum_benefit"]),
                    "INR " + _display_decimal(method["maximum_benefit"]),
                    "INR " + _display_decimal(method["benefit_spread"]),
                    ", ".join(
                        str(item) for item in method["worst_off_buyer_ids"]
                    ),
                    _display_members(day20_scenario, method_key),
                )
            )
            + " |"
        )

    lines = [
        "# Suplicit AI Research Results and Comparative Analysis v1",
        "",
        "> All reported discounts and benefits are hypothetical model outputs, not dealer offers or realized savings. Synthetic and live results are distinct evidence sources and are not pooled.",
        "",
        "## Methodology and provenance",
        "",
        f"- Methodology: `{METHODOLOGY_VERSION}`.",
        "- Individual baseline applies zero group discount. Equal allocation divides the modeled group benefit equally; quantity-proportional allocation follows the assumed vehicle quantities.",
        "- Monetary values are retained as decimal strings and checked with exact `Decimal` arithmetic for totals, averages, ranges, spreads, baseline spends, and per-buyer differences.",
        f"- Synthetic input: `{synthetic['artifact_path']}` (`{synthetic['dataset_label']}`). Its report is built in memory; no existing synthetic report or chart is rewritten.",
        f"- Day 20 input: `{day20['artifact_path']}`; snapshot `{day20['provenance']['snapshot_hash']}`.",
        f"- Day 22 input: `{day22['artifact_path']}`; snapshot `{day22['provenance']['snapshot_hash']}`.",
        "- Live inputs are labeled PostgreSQL database snapshots. No database was accessed while building this report.",
        "",
        "## Synthetic mechanics results",
        "",
        "These constructed examples test simulation behavior; they are not empirical observations. The vehicle and buyer records in this fixture are synthetic.",
        "",
        _synthetic_markdown_table(synthetic),
        "",
        "The tiny-rate scenario also demonstrates that minor-unit rounding can prevent exact equality: its equal-allocation buyer benefits are "
        + _display_members(
            next(
                scenario
                for scenario in synthetic["scenarios"]
                if scenario["scenario_id"]
                == "round-half-up-largest-remainder-tie"
            ),
            "equal_allocation",
        )
        + ".",
        "",
        "## Live Day 20: single 5% scenario",
        "",
        f"Vehicle {day20['vehicle']['vehicle_id']} has a reported ex-showroom price of INR {_display_decimal(day20['vehicle']['ex_showroom_price'])}. Buyer IDs are {', '.join(map(str, day20_scenario['buyer_ids']))}, with assumed quantities 3:1, 4:2, and 5:3. Currency is INR, caller-assumed and unverified.",
        "",
        *day20_rows,
        "",
        "The individual baseline has zero group benefit. Equal and quantity-proportional allocation have the same total hypothetical benefit; their per-buyer benefits differ.",
        "",
        "## Live Day 22: discount sensitivity",
        "",
        "The table reports each rate separately. The rates are assumptions, not offers; equal and proportional totals are alternatives, not additive values.",
        "",
        _live_sensitivity_table(day22),
        "",
        "## Day 20 / Day 22 5% compatibility",
        "",
        f"Report-level compatibility: **{str(reference['compatible']).lower()}**. Day 22’s Day 20 reference hash matches Day 20’s snapshot hash, and the 5% assumptions and method metrics match. The Day 22 full snapshot hash differs because its hash includes the four-rate set. Raw database records are absent, so this report does not independently rehash those records.",
        "",
        "## Interpretation",
        "",
        "### Synthetic mechanics",
        "",
        *[f"- {item}" for item in analysis["interpretation"]["synthetic_mechanics"]],
        "",
        "### Live snapshot",
        "",
        *[f"- {item}" for item in analysis["interpretation"]["live_snapshot"]],
        "",
        analysis["interpretation"]["policy_tradeoff"],
        "",
        "## Limitations",
        "",
        *[f"- {item}" for item in analysis["limitations"]],
        "",
        "No statistical significance, causal effect, actual dealer discount, completed purchase, or realized savings is claimed.",
        "",
    ]
    return "\n".join(lines)


def write_outputs(
    analysis: Mapping[str, Any],
    output_directory: Path = OUTPUT_DIRECTORY,
) -> tuple[Path, Path]:
    output_directory.mkdir(parents=True, exist_ok=True)
    json_path = output_directory / "analysis.json"
    markdown_path = output_directory / "analysis.md"
    json_path.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(render_markdown(analysis), encoding="utf-8")
    return json_path, markdown_path


def main() -> None:
    analysis = build_analysis()
    json_path, markdown_path = write_outputs(analysis)
    print(f"Analysis version: {analysis['analysis_version']}")
    print(f"Generated: {json_path}")
    print(f"Generated: {markdown_path}")


if __name__ == "__main__":
    main()
