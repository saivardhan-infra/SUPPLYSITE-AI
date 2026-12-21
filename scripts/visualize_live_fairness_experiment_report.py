"""Render charts from a validated live database-sourced fairness report."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_REPORT_PATH = (
    PROJECT_ROOT
    / "reports"
    / "live_fairness_experiments"
    / "07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c"
    / "report.json"
)
OUTPUT_DIR = PROJECT_ROOT / "reports" / "live_fairness_experiment_v1"
METHODS = (
    ("individual_baseline", "Individual baseline", "#0072B2"),
    ("equal_allocation", "Equal allocation", "#E69F00"),
    (
        "quantity_proportional_allocation",
        "Quantity-proportional allocation",
        "#009E73",
    ),
)
_METHOD_KEYS = {key for key, _, _ in METHODS}
_SCENARIO_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SNAPSHOT_HASH_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
_LIVE_DATASET_LABEL = "database_sourced_live_records_hypothetical_assumptions"
_HYPOTHETICAL_LABEL = "hypothetical_simulation_not_a_dealer_offer"
_DISCOUNT_LABEL = "hypothetical_not_a_dealer_offer"
_DISCLOSURES = (
    "Buyer and vehicle inputs sourced from a PostgreSQL database snapshot.",
    "5% discount is hypothetical, not a dealer offer.",
    "INR is caller-assumed and unverified.",
    "Price basis is ex-showroom only.",
    "Purchase quantities are assumptions, not commitments.",
)


def _require_mapping(value: object, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"Report field '{field}' must be an object.")
    return value


def _require_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Report field '{field}' must be a non-empty string.")
    return value


def _require_positive_int(value: object, field: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value <= 0
    ):
        raise ValueError(f"Report field '{field}' must be a positive integer.")
    return value


def _require_decimal(value: object, field: str) -> Decimal:
    if not isinstance(value, str):
        raise ValueError(f"Report field '{field}' must be a decimal string.")
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ValueError(f"Report field '{field}' is not a valid decimal.") from None
    if not amount.is_finite():
        raise ValueError(f"Report field '{field}' must be finite.")
    return amount


def _validate_report(
    report: object,
) -> tuple[Mapping[str, Any], list[Mapping[str, Any]]]:
    root = _require_mapping(report, "root")
    if root.get("report_version") != "fairness-experiment-report-v1":
        raise ValueError("Report field 'report_version' is unsupported.")
    if root.get("methodology_version") != "fairness-simulation-v1":
        raise ValueError("Report field 'methodology_version' is unsupported.")
    if root.get("scenario_relationship") != "independent_alternatives_not_additive":
        raise ValueError(
            "Report field 'scenario_relationship' must identify independent "
            "non-additive alternatives."
        )

    dataset = _require_mapping(root.get("dataset"), "dataset")
    if dataset.get("label") != _LIVE_DATASET_LABEL:
        raise ValueError(
            f"Report field 'dataset.label' must be '{_LIVE_DATASET_LABEL}'."
        )
    if dataset.get("version") != "live-db-snapshot-v1":
        raise ValueError("Report field 'dataset.version' is unsupported.")

    provenance = _require_mapping(root.get("provenance"), "provenance")
    if provenance.get("input_source") != "postgresql_database_records":
        raise ValueError(
            "Report field 'provenance.input_source' must be "
            "'postgresql_database_records'."
        )
    snapshot_hash = _require_string(
        provenance.get("snapshot_hash"),
        "provenance.snapshot_hash",
    )
    if not _SNAPSHOT_HASH_PATTERN.fullmatch(snapshot_hash):
        raise ValueError(
            "Report field 'provenance.snapshot_hash' must be a 64-character "
            "SHA-256 hexadecimal digest."
        )
    if provenance.get("snapshot_hash_algorithm") != "SHA-256":
        raise ValueError(
            "Report field 'provenance.snapshot_hash_algorithm' must be 'SHA-256'."
        )
    _require_string(
        provenance.get("snapshot_hash_scope"),
        "provenance.snapshot_hash_scope",
    )
    retrieved_at = _require_string(
        provenance.get("retrieved_at_utc"),
        "provenance.retrieved_at_utc",
    )
    try:
        datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(
            "Report field 'provenance.retrieved_at_utc' must be an ISO timestamp."
        ) from None

    vehicle = _require_mapping(root.get("vehicle"), "vehicle")
    vehicle_id = _require_positive_int(
        vehicle.get("vehicle_id"),
        "vehicle.vehicle_id",
    )
    vehicle_price = _require_decimal(
        vehicle.get("ex_showroom_price"),
        "vehicle.ex_showroom_price",
    )
    if vehicle_price <= 0:
        raise ValueError("Report field 'vehicle.ex_showroom_price' must be positive.")
    if vehicle.get("price_basis") != "ex_showroom":
        raise ValueError("Report field 'vehicle.price_basis' must be 'ex_showroom'.")

    raw_scenarios = root.get("scenarios")
    if not isinstance(raw_scenarios, list) or len(raw_scenarios) != 1:
        raise ValueError(
            "Report field 'scenarios' must contain exactly one supported scenario."
        )

    assumptions = _require_mapping(
        provenance.get("assumptions"),
        "provenance.assumptions",
    )
    if provenance.get("vehicle_id") != vehicle_id:
        raise ValueError(
            "Report field 'provenance.vehicle_id' must match vehicle.vehicle_id."
        )
    if assumptions.get("currency") != "INR":
        raise ValueError("Report field 'provenance.assumptions.currency' must be INR.")
    if assumptions.get("currency_status") != "caller_assumed_unverified":
        raise ValueError(
            "Report field 'provenance.assumptions.currency_status' must disclose "
            "caller-assumed, unverified currency."
        )
    if assumptions.get("discount_label") != _DISCOUNT_LABEL:
        raise ValueError(
            "Report field 'provenance.assumptions.discount_label' must identify "
            "a hypothetical discount."
        )

    scenario = _require_mapping(raw_scenarios[0], "scenarios[0]")
    scenario_id = _require_string(scenario.get("scenario_id"), "scenarios[0].scenario_id")
    if not _SCENARIO_ID_PATTERN.fullmatch(scenario_id):
        raise ValueError("Report field 'scenarios[0].scenario_id' contains unsafe characters.")
    group_size = _require_positive_int(scenario.get("group_size"), "scenarios[0].group_size")
    buyer_ids = scenario.get("buyer_ids")
    if (
        not isinstance(buyer_ids, list)
        or not 2 <= len(buyer_ids) <= 5
        or len(buyer_ids) != group_size
    ):
        raise ValueError(
            "Report field 'scenarios[0].buyer_ids' must match group_size "
            "and contain 2 to 5 buyers."
        )
    normalized_buyer_ids = [
        _require_positive_int(buyer_id, "scenarios[0].buyer_ids")
        for buyer_id in buyer_ids
    ]
    if len(set(normalized_buyer_ids)) != group_size:
        raise ValueError("Report field 'scenarios[0].buyer_ids' must be unique.")

    provenance_buyer_ids = provenance.get("buyer_ids")
    if (
        not isinstance(provenance_buyer_ids, list)
        or len(provenance_buyer_ids) != len(normalized_buyer_ids)
        or {
            _require_positive_int(item, "provenance.buyer_ids")
            for item in provenance_buyer_ids
        }
        != set(normalized_buyer_ids)
    ):
        raise ValueError(
            "Report field 'provenance.buyer_ids' must match the scenario buyers."
        )

    currency = _require_string(scenario.get("currency"), "scenarios[0].currency")
    if currency != "INR":
        raise ValueError("Report field 'scenarios[0].currency' must be INR.")
    if scenario.get("currency_status") != "caller_assumed_unverified":
        raise ValueError(
            "Report field 'scenarios[0].currency_status' must disclose "
            "caller-assumed, unverified currency."
        )
    decimal_places = scenario.get("currency_decimal_places")
    if (
        not isinstance(decimal_places, int)
        or isinstance(decimal_places, bool)
        or not 0 <= decimal_places <= 6
    ):
        raise ValueError(
            "Report field 'scenarios[0].currency_decimal_places' must be "
            "an integer from 0 to 6."
        )

    discount = _require_mapping(
        scenario.get("discount_assumption"),
        "scenarios[0].discount_assumption",
    )
    if discount.get("label") != _DISCOUNT_LABEL:
        raise ValueError(
            "Report field 'scenarios[0].discount_assumption.label' must identify "
            "a hypothetical discount."
        )
    if discount.get("assumed_discount_per_vehicle") is not None:
        raise ValueError(
            "Report field 'scenarios[0].discount_assumption' must use the "
            "supported 5% rate assumption."
        )
    discount_rate = _require_decimal(
        discount.get("assumed_discount_rate"),
        "scenarios[0].discount_assumption.assumed_discount_rate",
    )
    if discount_rate != Decimal("0.05"):
        raise ValueError(
            "Report field 'scenarios[0].discount_assumption.assumed_discount_rate' "
            "must be the supported 5% assumption."
        )
    if _require_decimal(
        assumptions.get("assumed_discount_rate"),
        "provenance.assumptions.assumed_discount_rate",
    ) != discount_rate:
        raise ValueError(
            "Report field 'provenance.assumptions.assumed_discount_rate' must "
            "match the scenario discount rate."
        )

    quantities = scenario.get("purchase_quantities")
    if not isinstance(quantities, list):
        raise ValueError(
            "Report field 'scenarios[0].purchase_quantities' must be an array."
        )
    quantities_by_buyer: dict[int, int] = {}
    for index, item in enumerate(quantities):
        record = _require_mapping(item, f"scenarios[0].purchase_quantities[{index}]")
        buyer_id = _require_positive_int(
            record.get("buyer_id"),
            "scenarios[0].purchase_quantities.buyer_id",
        )
        quantity = _require_positive_int(
            record.get("quantity"),
            "scenarios[0].purchase_quantities.quantity",
        )
        if buyer_id in quantities_by_buyer:
            raise ValueError("Report field 'purchase_quantities' has duplicate buyers.")
        quantities_by_buyer[buyer_id] = quantity
    if set(quantities_by_buyer) != set(normalized_buyer_ids):
        raise ValueError(
            "Report field 'scenarios[0].purchase_quantities' must cover exactly "
            "the scenario buyers."
        )
    assumed_quantities = assumptions.get("assumed_purchase_quantities")
    if not isinstance(assumed_quantities, list):
        raise ValueError(
            "Report field 'provenance.assumptions.assumed_purchase_quantities' "
            "must be an array."
        )
    assumed_quantity_map: dict[int, int] = {}
    for index, item in enumerate(assumed_quantities):
        record = _require_mapping(
            item,
            f"provenance.assumptions.assumed_purchase_quantities[{index}]",
        )
        buyer_id = _require_positive_int(
            record.get("buyer_id"),
            "provenance.assumptions.assumed_purchase_quantities.buyer_id",
        )
        quantity = _require_positive_int(
            record.get("quantity"),
            "provenance.assumptions.assumed_purchase_quantities.quantity",
        )
        if buyer_id in assumed_quantity_map:
            raise ValueError("Report field 'assumed_purchase_quantities' has duplicates.")
        assumed_quantity_map[buyer_id] = quantity
    if assumed_quantity_map != quantities_by_buyer:
        raise ValueError(
            "Report field 'provenance.assumptions.assumed_purchase_quantities' "
            "must match scenario quantities."
        )

    methods = _require_mapping(scenario.get("methods"), "scenarios[0].methods")
    if set(methods) != _METHOD_KEYS:
        raise ValueError(
            "Report field 'scenarios[0].methods' must contain exactly the "
            "three supported allocation methods."
        )
    for method_key, _, _ in METHODS:
        method = _require_mapping(
            methods.get(method_key),
            f"scenarios[0].methods.{method_key}",
        )
        if method.get("scenario") != method_key:
            raise ValueError(
                f"Report field 'methods.{method_key}.scenario' does not match "
                "its method key."
            )
        if method.get("label") != _HYPOTHETICAL_LABEL:
            raise ValueError(
                f"Report field 'methods.{method_key}.label' must identify a "
                "hypothetical result."
            )
        amounts: dict[str, Decimal] = {}
        for field in (
            "total_benefit",
            "average_benefit",
            "minimum_benefit",
            "maximum_benefit",
            "benefit_spread",
        ):
            amount = _require_decimal(
                method.get(field),
                f"methods.{method_key}.{field}",
            )
            if amount < 0:
                raise ValueError(f"Report field 'methods.{method_key}.{field}' cannot be negative.")
            amounts[field] = amount
        if amounts["maximum_benefit"] < amounts["minimum_benefit"]:
            raise ValueError(f"Report method '{method_key}' has an invalid benefit range.")
        if amounts["benefit_spread"] != (
            amounts["maximum_benefit"] - amounts["minimum_benefit"]
        ):
            raise ValueError(f"Report method '{method_key}' has an inconsistent benefit spread.")

        worst_off = method.get("worst_off_buyer_ids")
        if not isinstance(worst_off, list) or not worst_off:
            raise ValueError(
                f"Report field 'methods.{method_key}.worst_off_buyer_ids' "
                "must be a non-empty array."
            )
        worst_off_ids = [
            _require_positive_int(item, f"methods.{method_key}.worst_off_buyer_ids")
            for item in worst_off
        ]
        if (
            len(set(worst_off_ids)) != len(worst_off_ids)
            or not set(worst_off_ids).issubset(normalized_buyer_ids)
        ):
            raise ValueError(
                f"Report field 'methods.{method_key}.worst_off_buyer_ids' "
                "must contain unique scenario buyers."
            )

        per_buyer = method.get("per_buyer_benefits")
        if not isinstance(per_buyer, list) or len(per_buyer) != group_size:
            raise ValueError(
                f"Report field 'methods.{method_key}.per_buyer_benefits' must "
                "contain exactly one record per scenario buyer."
            )
        seen_buyer_ids: set[int] = set()
        buyer_benefits: dict[int, Decimal] = {}
        for index, item in enumerate(per_buyer):
            member = _require_mapping(
                item,
                f"methods.{method_key}.per_buyer_benefits[{index}]",
            )
            buyer_id = _require_positive_int(
                member.get("buyer_id"),
                f"methods.{method_key}.per_buyer_benefits.buyer_id",
            )
            if buyer_id not in quantities_by_buyer or buyer_id in seen_buyer_ids:
                raise ValueError(
                    f"Report field 'methods.{method_key}.per_buyer_benefits' "
                    "contains a duplicate or non-member buyer."
                )
            seen_buyer_ids.add(buyer_id)
            if member.get("assumed_purchase_quantity") != quantities_by_buyer[buyer_id]:
                raise ValueError(
                    f"Report field 'methods.{method_key}.per_buyer_benefits' "
                    "has a mismatched purchase quantity."
                )
            for amount_field in (
                "individual_baseline_spend",
                "benefit",
                "difference_from_individual_baseline",
            ):
                amount = _require_decimal(
                    member.get(amount_field),
                    f"methods.{method_key}.per_buyer_benefits[{index}].{amount_field}",
                )
                if amount < 0:
                    raise ValueError(
                        f"Report field 'methods.{method_key}.per_buyer_benefits."
                        f"{amount_field}' cannot be negative."
                    )
            buyer_benefits[buyer_id] = _require_decimal(
                member.get("benefit"),
                f"methods.{method_key}.per_buyer_benefits[{index}].benefit",
            )
        if seen_buyer_ids != set(normalized_buyer_ids):
            raise ValueError(
                f"Report field 'methods.{method_key}.per_buyer_benefits' must "
                "cover every scenario buyer."
            )
        actual_minimum = min(buyer_benefits.values())
        actual_maximum = max(buyer_benefits.values())
        actual_worst_off = {
            buyer_id
            for buyer_id, benefit in buyer_benefits.items()
            if benefit == actual_minimum
        }
        if (
            amounts["minimum_benefit"] != actual_minimum
            or amounts["maximum_benefit"] != actual_maximum
            or set(worst_off_ids) != actual_worst_off
            or amounts["total_benefit"] != sum(buyer_benefits.values())
        ):
            raise ValueError(
                f"Report method '{method_key}' summary metrics do not match "
                "its per-buyer benefits."
            )

    return vehicle, [scenario]


def _format_amount(value: Decimal, decimal_places: int) -> str:
    return format(value, f",.{decimal_places}f")


def _chart_disclosure(scenario: Mapping[str, Any]) -> str:
    quantities = ", ".join(
        f"{item['buyer_id']}:{item['quantity']}"
        for item in scenario["purchase_quantities"]
    )
    return (
        "\n".join(_DISCLOSURES)
        + f"\nAssumed quantities (buyer:vehicles): {quantities}."
    )


def _build_scenario_figures(
    scenario: Mapping[str, Any],
) -> list[tuple[str, Figure]]:
    scenario_id = scenario["scenario_id"]
    methods = scenario["methods"]
    decimal_places = scenario["currency_decimal_places"]
    method_names = [label for _, label, _ in METHODS]
    method_colors = [color for _, _, color in METHODS]
    disclosure = _chart_disclosure(scenario)
    axis_label = "Hypothetical benefit (INR; caller-assumed/unverified)"
    formatter = FuncFormatter(
        lambda value, _: f"{value:,.{decimal_places}f}"
    )

    total_figure, total_axis = plt.subplots(figsize=(9, 6))
    totals = [
        Decimal(methods[key]["total_benefit"])
        for key, _, _ in METHODS
    ]
    bars = total_axis.bar(
        range(len(METHODS)),
        [float(value) for value in totals],
        color=method_colors,
    )
    total_axis.bar_label(
        bars,
        labels=[_format_amount(value, decimal_places) for value in totals],
        padding=3,
    )
    total_axis.set_xticks(range(len(METHODS)), method_names)
    total_axis.set_xlabel("Allocation method")
    total_axis.set_ylabel(axis_label)
    total_axis.yaxis.set_major_formatter(formatter)
    total_figure.suptitle(
        f"Total Hypothetical Group Benefit by Method — {scenario_id}",
        fontsize=13,
        fontweight="bold",
    )
    total_figure.text(
        0.5,
        0.91,
        disclosure,
        ha="center",
        va="top",
        fontsize=8,
        wrap=True,
    )
    total_figure.tight_layout(rect=(0.04, 0.05, 0.96, 0.69))

    buyer_ids = scenario["buyer_ids"]
    quantities = {
        item["buyer_id"]: item["quantity"]
        for item in scenario["purchase_quantities"]
    }
    buyer_figure, buyer_axis = plt.subplots(figsize=(10, 6))
    positions = list(range(len(buyer_ids)))
    bar_width = 0.8 / len(METHODS)
    all_values: list[list[Decimal]] = []
    bar_groups = []
    for method_index, (method_key, label, color) in enumerate(METHODS):
        members_by_id = {
            member["buyer_id"]: member
            for member in methods[method_key]["per_buyer_benefits"]
        }
        values = [
            Decimal(members_by_id[buyer_id]["benefit"])
            for buyer_id in buyer_ids
        ]
        offsets = [
            position - 0.4 + bar_width * (method_index + 0.5)
            for position in positions
        ]
        bars = buyer_axis.bar(
            offsets,
            [float(value) for value in values],
            width=bar_width,
            label=label,
            color=color,
        )
        bar_groups.append(bars)
        all_values.append(values)
    for buyer_index, buyer_id in enumerate(buyer_ids):
        maximum = max(values[buyer_index] for values in all_values)
        for method_index, (method_key, _, _) in enumerate(METHODS):
            member = next(
                item
                for item in methods[method_key]["per_buyer_benefits"]
                if item["buyer_id"] == buyer_id
            )
            bar = bar_groups[method_index][buyer_index]
            buyer_axis.annotate(
                _format_amount(Decimal(member["benefit"]), decimal_places),
                xy=(bar.get_x() + bar.get_width() / 2, float(maximum)),
                xytext=(0, 4 + method_index * 9),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=7,
                annotation_clip=False,
            )
    max_benefit = max(
        (value for values in all_values for value in values),
        default=Decimal("0"),
    )
    headroom = max(
        max_benefit * Decimal("0.45"),
        Decimal(1).scaleb(-decimal_places) * Decimal("10"),
    )
    buyer_axis.set_ylim(bottom=0, top=float(max_benefit + headroom))
    buyer_axis.set_xticks(
        positions,
        [f"Buyer {buyer_id}\nq={quantities[buyer_id]}" for buyer_id in buyer_ids],
    )
    buyer_axis.set_xlabel("Database-sourced buyer ID and assumed quantity")
    buyer_axis.set_ylabel(axis_label)
    buyer_axis.yaxis.set_major_formatter(formatter)
    buyer_axis.legend(frameon=False)
    buyer_figure.suptitle(
        f"Per-Buyer Hypothetical Benefit by Method — {scenario_id}",
        fontsize=13,
        fontweight="bold",
    )
    buyer_figure.text(
        0.5,
        0.91,
        disclosure,
        ha="center",
        va="top",
        fontsize=8,
        wrap=True,
    )
    buyer_figure.tight_layout(rect=(0.04, 0.05, 0.96, 0.69))

    range_figure = plt.figure(figsize=(11, 8))
    grid = range_figure.add_gridspec(
        2,
        1,
        height_ratios=(3.2, 1.5),
        left=0.12,
        right=0.98,
        top=0.70,
        bottom=0.05,
        hspace=0.20,
    )
    range_axis = range_figure.add_subplot(grid[0])
    summary_axis = range_figure.add_subplot(grid[1])
    minimum_values: list[str] = []
    maximum_values: list[str] = []
    spread_values: list[str] = []
    worst_off_values: list[str] = []
    upper_values: list[float] = []
    for index, (method_key, _, color) in enumerate(METHODS):
        method = methods[method_key]
        minimum = Decimal(method["minimum_benefit"])
        maximum = Decimal(method["maximum_benefit"])
        range_axis.vlines(
            index,
            float(minimum),
            float(maximum),
            color=color,
            linewidth=5,
        )
        range_axis.scatter(
            [index, index],
            [float(minimum), float(maximum)],
            color=color,
            marker="_",
            s=180,
            zorder=3,
        )
        minimum_values.append(_format_amount(minimum, decimal_places))
        maximum_values.append(_format_amount(maximum, decimal_places))
        spread_values.append(
            _format_amount(Decimal(method["benefit_spread"]), decimal_places)
        )
        worst_off_values.append(
            ", ".join(str(item) for item in method["worst_off_buyer_ids"])
        )
        upper_values.append(float(maximum))
    range_axis.set_xticks(range(len(METHODS)), method_names)
    range_axis.set_xlabel("Allocation method")
    range_axis.set_ylabel(axis_label)
    range_axis.yaxis.set_major_formatter(formatter)
    maximum_value = max(upper_values, default=0.0)
    minor_unit = float(Decimal(1).scaleb(-decimal_places))
    range_axis.set_ylim(
        bottom=0,
        top=maximum_value * 1.35 if maximum_value > 0 else minor_unit * 5,
    )
    summary_axis.axis("off")
    table = summary_axis.table(
        cellText=[
            minimum_values,
            maximum_values,
            spread_values,
            worst_off_values,
        ],
        rowLabels=["Minimum", "Maximum", "Spread", "Worst-off buyer ID(s)"],
        colLabels=method_names,
        cellLoc="center",
        colLoc="center",
        loc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.25)
    range_figure.suptitle(
        f"Benefit Range and Worst-Off Buyers by Method — {scenario_id}",
        fontsize=13,
        fontweight="bold",
    )
    range_figure.text(
        0.5,
        0.91,
        disclosure
        + "\nSpread is maximum minus minimum; it is not an aggregate fairness score.",
        ha="center",
        va="top",
        fontsize=8,
        wrap=True,
    )

    return [
        (f"{scenario_id}_total_benefit.png", total_figure),
        (f"{scenario_id}_per_buyer_benefit.png", buyer_figure),
        (f"{scenario_id}_benefit_range.png", range_figure),
    ]


def _save_figure(figure: Figure, output_path: Path) -> None:
    figure.savefig(
        output_path,
        format="png",
        dpi=300,
        bbox_inches="tight",
        metadata={"Software": "Suplicit AI live fairness visualization"},
    )


def read_report(report_path: Path) -> object:
    try:
        with report_path.open(encoding="utf-8") as report_file:
            return json.load(report_file)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Could not parse report JSON at '{report_path}': {error.msg}."
        ) from None


def generate_charts(
    report: object,
    output_dir: Path = OUTPUT_DIR,
) -> list[Path]:
    _, scenarios = _validate_report(report)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_paths: list[Path] = []
    for scenario in scenarios:
        for filename, figure in _build_scenario_figures(scenario):
            output_path = output_dir / filename
            try:
                _save_figure(figure, output_path)
            finally:
                plt.close(figure)
            output_paths.append(output_path)
    return output_paths


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Generate visualizations from a live fairness experiment report."
    )
    parser.add_argument(
        "report_path",
        nargs="?",
        type=Path,
        default=DEFAULT_REPORT_PATH,
        help="Path to the live JSON report (defaults to the Day 20 report).",
    )
    args = parser.parse_args(argv)
    try:
        report = read_report(args.report_path)
        _, scenarios = _validate_report(report)
        paths = generate_charts(report)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    for scenario in scenarios:
        print(f"Scenario ID: {scenario['scenario_id']}")
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
