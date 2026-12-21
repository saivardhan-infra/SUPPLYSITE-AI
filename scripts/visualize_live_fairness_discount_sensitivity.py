"""Render comparative charts from a live discount sensitivity report."""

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

OUTPUT_DIRECTORY = PROJECT_ROOT / "reports" / "live_fairness_discount_sensitivity"
DISCOUNT_RATES = tuple(
    Decimal(rate) for rate in ("0", "0.025", "0.05", "0.075")
)
DISCOUNT_LABEL = "hypothetical_not_a_dealer_offer"
_EXPECTED_QUANTITIES = [
    {"buyer_id": 3, "quantity": 1},
    {"buyer_id": 4, "quantity": 2},
    {"buyer_id": 5, "quantity": 3},
]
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
_SNAPSHOT_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_DISCLOSURES = (
    "Buyer and vehicle inputs sourced from a PostgreSQL database snapshot.",
    "Discount rates are hypothetical, not dealer offers.",
    "INR is caller-assumed and unverified.",
    "Price basis is ex-showroom only.",
    "Purchase quantities are assumptions, not commitments.",
)


def _require_mapping(value: object, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"Report field '{field}' must be an object.")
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
    dataset = _require_mapping(root.get("dataset"), "dataset")
    if dataset.get("label") != (
        "database_sourced_live_records_hypothetical_assumptions"
    ):
        raise ValueError("Report field 'dataset.label' is not a live-data report.")
    if root.get("scenario_relationship") != "independent_alternatives_not_additive":
        raise ValueError(
            "Report field 'scenario_relationship' must identify independent "
            "non-additive alternatives."
        )
    provenance = _require_mapping(root.get("provenance"), "provenance")
    if provenance.get("input_source") != "postgresql_database_records":
        raise ValueError(
            "Report field 'provenance.input_source' must be "
            "'postgresql_database_records'."
        )
    snapshot_hash = provenance.get("snapshot_hash")
    if (
        not isinstance(snapshot_hash, str)
        or not _SNAPSHOT_HASH_PATTERN.fullmatch(snapshot_hash)
    ):
        raise ValueError(
            "Report field 'provenance.snapshot_hash' must be a SHA-256 digest."
        )
    if provenance.get("snapshot_hash_algorithm") != "SHA-256":
        raise ValueError(
            "Report field 'provenance.snapshot_hash_algorithm' must be SHA-256."
        )
    if not isinstance(provenance.get("snapshot_hash_scope"), str) or not (
        provenance["snapshot_hash_scope"].strip()
    ):
        raise ValueError("Report field 'provenance.snapshot_hash_scope' is required.")
    retrieved_at = provenance.get("retrieved_at_utc")
    if not isinstance(retrieved_at, str):
        raise ValueError("Report field 'provenance.retrieved_at_utc' is required.")
    try:
        datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(
            "Report field 'provenance.retrieved_at_utc' must be an ISO timestamp."
        ) from None

    vehicle = _require_mapping(root.get("vehicle"), "vehicle")
    if vehicle.get("vehicle_id") != 7:
        raise ValueError("Report field 'vehicle.vehicle_id' must be 7.")
    if vehicle.get("price_basis") != "ex_showroom":
        raise ValueError("Report field 'vehicle.price_basis' must be ex_showroom.")
    _require_decimal(vehicle.get("ex_showroom_price"), "vehicle.ex_showroom_price")

    assumptions = _require_mapping(
        provenance.get("assumptions"),
        "provenance.assumptions",
    )
    if provenance.get("vehicle_id") != vehicle["vehicle_id"]:
        raise ValueError(
            "Report field 'provenance.vehicle_id' must match vehicle.vehicle_id."
        )
    if provenance.get("buyer_ids") != [3, 4, 5]:
        raise ValueError("Report field 'provenance.buyer_ids' must be [3, 4, 5].")
    if assumptions.get("currency") != "INR":
        raise ValueError("Report field 'provenance.assumptions.currency' must be INR.")
    if assumptions.get("currency_status") != "caller_assumed_unverified":
        raise ValueError(
            "Report field 'provenance.assumptions.currency_status' must disclose "
            "caller-assumed, unverified currency."
        )
    if assumptions.get("discount_label") != DISCOUNT_LABEL:
        raise ValueError(
            "Report field 'provenance.assumptions.discount_label' must identify "
            "a hypothetical discount."
        )
    if assumptions.get("assumed_discount_rates") != [
        str(rate) for rate in DISCOUNT_RATES
    ]:
        raise ValueError(
            "Report field 'provenance.assumptions.assumed_discount_rates' "
            "must contain the four supported rates in order."
        )
    if assumptions.get("assumed_purchase_quantities") != _EXPECTED_QUANTITIES:
        raise ValueError(
            "Report field 'provenance.assumptions.assumed_purchase_quantities' "
            "must match the supported buyer quantities."
        )

    sensitivity = _require_mapping(
        root.get("sensitivity_analysis"),
        "sensitivity_analysis",
    )
    if sensitivity.get("parameter") != "assumed_discount_rate":
        raise ValueError(
            "Report field 'sensitivity_analysis.parameter' is unsupported."
        )
    if sensitivity.get("rates") != [str(rate) for rate in DISCOUNT_RATES]:
        raise ValueError(
            "Report field 'sensitivity_analysis.rates' must contain all four "
            "supported rates exactly once."
        )

    raw_scenarios = root.get("scenarios")
    if not isinstance(raw_scenarios, list) or len(raw_scenarios) != 4:
        raise ValueError("Report field 'scenarios' must contain four scenarios.")
    scenarios_by_rate: dict[Decimal, Mapping[str, Any]] = {}
    expected_buyer_ids = [3, 4, 5]
    for index, raw_scenario in enumerate(raw_scenarios):
        prefix = f"scenarios[{index}]"
        scenario = _require_mapping(raw_scenario, prefix)
        scenario_id = scenario.get("scenario_id")
        if (
            not isinstance(scenario_id, str)
            or not _SCENARIO_ID_PATTERN.fullmatch(scenario_id)
        ):
            raise ValueError(f"Report field '{prefix}.scenario_id' is unsafe.")
        if scenario.get("buyer_ids") != expected_buyer_ids:
            raise ValueError(f"Report field '{prefix}.buyer_ids' must be [3, 4, 5].")
        if scenario.get("group_size") != len(expected_buyer_ids):
            raise ValueError(f"Report field '{prefix}.group_size' must be 3.")
        if scenario.get("currency") != "INR":
            raise ValueError(f"Report field '{prefix}.currency' must be INR.")
        if scenario.get("currency_status") != "caller_assumed_unverified":
            raise ValueError(
                f"Report field '{prefix}.currency_status' is not caller-assumed "
                "and unverified."
            )
        if scenario.get("currency_decimal_places") != 2:
            raise ValueError(f"Report field '{prefix}.currency_decimal_places' must be 2.")
        discount = _require_mapping(
            scenario.get("discount_assumption"),
            f"{prefix}.discount_assumption",
        )
        if discount.get("label") != DISCOUNT_LABEL:
            raise ValueError(
                f"Report field '{prefix}.discount_assumption.label' is invalid."
            )
        rate = _require_decimal(
            discount.get("assumed_discount_rate"),
            f"{prefix}.discount_assumption.assumed_discount_rate",
        )
        if rate not in DISCOUNT_RATES or rate in scenarios_by_rate:
            raise ValueError(
                "Report scenarios must contain each supported discount rate "
                "exactly once."
            )
        if discount.get("assumed_discount_per_vehicle") is not None:
            raise ValueError(
                f"Report field '{prefix}.discount_assumption' must use a rate."
            )
        if scenario.get("purchase_quantities") != _EXPECTED_QUANTITIES:
            raise ValueError(
                f"Report field '{prefix}.purchase_quantities' is unsupported."
            )

        methods = _require_mapping(scenario.get("methods"), f"{prefix}.methods")
        if set(methods) != _METHOD_KEYS:
            raise ValueError(
                f"Report field '{prefix}.methods' must contain exactly the "
                "three supported allocation methods."
            )
        for method_key, _, _ in METHODS:
            method = _require_mapping(
                methods.get(method_key),
                f"{prefix}.methods.{method_key}",
            )
            if method.get("scenario") != method_key:
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}.scenario' "
                    "must match its method key."
                )
            if method.get("label") != "hypothetical_simulation_not_a_dealer_offer":
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}.label' "
                    "must identify a hypothetical result."
                )
            amounts = {
                field: _require_decimal(
                    method.get(field),
                    f"{prefix}.methods.{method_key}.{field}",
                )
                for field in (
                    "total_benefit",
                    "average_benefit",
                    "minimum_benefit",
                    "maximum_benefit",
                    "benefit_spread",
                )
            }
            if any(amount < 0 for amount in amounts.values()):
                raise ValueError(
                    f"Report method '{method_key}' contains a negative benefit."
                )
            per_buyer = method.get("per_buyer_benefits")
            if not isinstance(per_buyer, list) or len(per_buyer) != 3:
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}."
                    "per_buyer_benefits' must contain three buyers."
                )
            buyer_benefits: dict[int, Decimal] = {}
            for member_index, member_raw in enumerate(per_buyer):
                member = _require_mapping(
                    member_raw,
                    f"{prefix}.methods.{method_key}.per_buyer_benefits"
                    f"[{member_index}]",
                )
                buyer_id = member.get("buyer_id")
                if (
                    not isinstance(buyer_id, int)
                    or isinstance(buyer_id, bool)
                    or buyer_id not in expected_buyer_ids
                    or buyer_id in buyer_benefits
                ):
                    raise ValueError(
                        f"Report field '{prefix}.methods.{method_key}."
                        "per_buyer_benefits' has an invalid buyer ID."
                    )
                if member.get("assumed_purchase_quantity") != (
                    {3: 1, 4: 2, 5: 3}[buyer_id]
                ):
                    raise ValueError(
                        f"Report field '{prefix}.methods.{method_key}."
                        "per_buyer_benefits' has a mismatched quantity."
                    )
                for field in (
                    "individual_baseline_spend",
                    "benefit",
                    "difference_from_individual_baseline",
                ):
                    _require_decimal(
                        member.get(field),
                        f"{prefix}.methods.{method_key}.per_buyer_benefits"
                        f"[{member_index}].{field}",
                    )
                buyer_benefits[buyer_id] = _require_decimal(
                    member.get("benefit"),
                    f"{prefix}.methods.{method_key}.per_buyer_benefits"
                    f"[{member_index}].benefit",
                )
            if set(buyer_benefits) != set(expected_buyer_ids):
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}."
                    "per_buyer_benefits' must cover all buyers."
                )
            expected_minimum = min(buyer_benefits.values())
            expected_maximum = max(buyer_benefits.values())
            expected_worst = sorted(
                buyer_id
                for buyer_id, benefit in buyer_benefits.items()
                if benefit == expected_minimum
            )
            worst_off = method.get("worst_off_buyer_ids")
            if (
                amounts["total_benefit"] != sum(buyer_benefits.values())
                or amounts["minimum_benefit"] != expected_minimum
                or amounts["maximum_benefit"] != expected_maximum
                or amounts["benefit_spread"] != expected_maximum - expected_minimum
                or worst_off != expected_worst
            ):
                raise ValueError(
                    f"Report method '{method_key}' metrics do not match "
                    "per-buyer benefits."
                )
            if method_key == "individual_baseline" and any(buyer_benefits.values()):
                raise ValueError(
                    f"Report scenario '{rate}' has a nonzero individual baseline."
                )
            if method_key == "equal_allocation" and (
                amounts["benefit_spread"] != 0
                or len(set(buyer_benefits.values())) != 1
            ):
                raise ValueError(
                    f"Report scenario '{rate}' equal allocation is not equal."
                )
            if rate == 0 and (
                any(buyer_benefits.values())
                or worst_off != expected_buyer_ids
            ):
                raise ValueError(
                    "A 0% scenario must have zero benefits and all buyers "
                    "tied as worst-off."
                )
        scenarios_by_rate[rate] = scenario

    if set(scenarios_by_rate) != set(DISCOUNT_RATES):
        raise ValueError(
            "Report scenarios must contain each supported discount rate exactly once."
        )
    ordered_scenarios = [
        scenarios_by_rate[rate] for rate in DISCOUNT_RATES
    ]
    for method_key in (
        "equal_allocation",
        "quantity_proportional_allocation",
    ):
        totals = [
            Decimal(scenario["methods"][method_key]["total_benefit"])
            for scenario in ordered_scenarios
        ]
        if totals != sorted(totals):
            raise ValueError(
                f"Report method '{method_key}' total benefits must be "
                "monotonic across discount rates."
            )
    return vehicle, ordered_scenarios


def _format_amount(value: Decimal, decimal_places: int = 2) -> str:
    return format(value, f",.{decimal_places}f")


def _rate_label(rate: Decimal) -> str:
    percentage = format(rate * Decimal("100"), "f").rstrip("0").rstrip(".")
    return f"{percentage or '0'}%"


def _disclosure_text(scenario: Mapping[str, Any]) -> str:
    quantities = ", ".join(
        f"{item['buyer_id']}:{item['quantity']}"
        for item in scenario["purchase_quantities"]
    )
    return "\n".join(_DISCLOSURES) + f"\nQuantities (buyer:vehicles): {quantities}."


def _add_disclosure(
    figure: Figure,
    title: str,
    subtitle: str,
    scenario: Mapping[str, Any],
) -> None:
    figure.suptitle(title, fontsize=14, fontweight="bold", y=0.985)
    figure.text(
        0.5,
        0.93,
        f"{subtitle}\n{_disclosure_text(scenario)}",
        ha="center",
        va="top",
        fontsize=8,
        wrap=True,
    )


def _build_figures(
    scenarios: list[Mapping[str, Any]],
) -> list[tuple[str, Figure]]:
    rates = [
        _require_decimal(
            scenario["discount_assumption"]["assumed_discount_rate"],
            "scenario.discount_assumption.assumed_discount_rate",
        )
        for scenario in scenarios
    ]
    rate_labels = [_rate_label(rate) for rate in rates]
    rate_positions = list(range(len(rates)))
    width = 0.8 / len(METHODS)
    formatter = FuncFormatter(lambda value, _: f"{value:,.2f}")

    total_figure, total_axis = plt.subplots(figsize=(11, 7))
    for method_index, (method_key, label, color) in enumerate(METHODS):
        values = [
            Decimal(scenario["methods"][method_key]["total_benefit"])
            for scenario in scenarios
        ]
        positions = [
            index - 0.4 + width * (method_index + 0.5)
            for index in rate_positions
        ]
        bars = total_axis.bar(
            positions,
            [float(value) for value in values],
            width=width,
            color=color,
            label=label,
        )
        total_axis.bar_label(
            bars,
            labels=[_format_amount(value) for value in values],
            padding=2,
            fontsize=7,
            rotation=90,
        )
    total_axis.set_xticks(rate_positions, rate_labels)
    total_axis.set_xlabel("Hypothetical discount rate")
    total_axis.set_ylabel("Total hypothetical group benefit (INR)")
    total_axis.yaxis.set_major_formatter(formatter)
    total_axis.legend(frameon=False)
    _add_disclosure(
        total_figure,
        "Total Hypothetical Group Benefit by Discount Rate",
        "Allocation methods are independent alternatives; totals are not additive.",
        scenarios[0],
    )
    total_figure.tight_layout(rect=(0.04, 0.04, 0.96, 0.70))

    buyer_figure, buyer_axes = plt.subplots(
        nrows=3,
        ncols=1,
        figsize=(11, 10),
        sharex=True,
    )
    buyer_ids = scenarios[0]["buyer_ids"]
    quantities_by_buyer = {
        item["buyer_id"]: item["quantity"]
        for item in scenarios[0]["purchase_quantities"]
    }
    for buyer_axis, buyer_id in zip(buyer_axes, buyer_ids):
        for method_key, label, color in METHODS:
            values = [
                Decimal(
                    next(
                        member["benefit"]
                        for member in scenario["methods"][method_key][
                            "per_buyer_benefits"
                        ]
                        if member["buyer_id"] == buyer_id
                    )
                )
                for scenario in scenarios
            ]
            buyer_axis.plot(
                rate_labels,
                [float(value) for value in values],
                marker="o",
                label=label,
                color=color,
            )
        buyer_axis.set_title(
            f"Buyer {buyer_id} (assumed quantity {quantities_by_buyer[buyer_id]})"
        )
        buyer_axis.set_ylabel("Benefit (INR)")
        buyer_axis.yaxis.set_major_formatter(formatter)
        buyer_axis.grid(axis="y", alpha=0.25)
    buyer_axes[-1].set_xlabel("Hypothetical discount rate")
    buyer_axes[0].legend(frameon=False, ncol=3, loc="upper left")
    _add_disclosure(
        buyer_figure,
        "Per-Buyer Hypothetical Benefits by Discount Rate",
        "Line series compare the three allocation methods for each buyer.",
        scenarios[0],
    )
    buyer_figure.tight_layout(rect=(0.04, 0.04, 0.96, 0.70))

    spread_figure = plt.figure(figsize=(11, 9))
    grid = spread_figure.add_gridspec(
        2,
        1,
        height_ratios=(2.2, 1.5),
        left=0.12,
        right=0.98,
        top=0.70,
        bottom=0.06,
        hspace=0.28,
    )
    spread_axis = spread_figure.add_subplot(grid[0])
    table_axis = spread_figure.add_subplot(grid[1])
    for method_key, label, color in METHODS:
        spreads = [
            Decimal(scenario["methods"][method_key]["benefit_spread"])
            for scenario in scenarios
        ]
        spread_axis.plot(
            rate_labels,
            [float(value) for value in spreads],
            marker="o",
            label=label,
            color=color,
        )
    spread_axis.set_ylabel("Benefit spread (INR)")
    spread_axis.yaxis.set_major_formatter(formatter)
    spread_axis.set_xlabel("Hypothetical discount rate")
    spread_axis.grid(axis="y", alpha=0.25)
    spread_axis.legend(frameon=False)
    table_axis.axis("off")
    table = table_axis.table(
        cellText=[
            [
                ", ".join(
                    str(buyer_id)
                    for buyer_id in scenario["methods"][method_key][
                        "worst_off_buyer_ids"
                    ]
                )
                for scenario in scenarios
            ]
            for method_key, _, _ in METHODS
        ],
        rowLabels=[label for _, label, _ in METHODS],
        colLabels=rate_labels,
        cellLoc="center",
        colLoc="center",
        loc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.4)
    _add_disclosure(
        spread_figure,
        "Benefit Spread and Worst-Off Buyers by Rate",
        "Spread is maximum minus minimum; it is not an aggregate fairness score.",
        scenarios[0],
    )

    return [
        ("total_benefit_by_rate.png", total_figure),
        ("per_buyer_benefit_by_rate.png", buyer_figure),
        ("benefit_spread_and_worst_off_by_rate.png", spread_figure),
    ]


def _save_figure(figure: Figure, output_path: Path) -> None:
    figure.savefig(
        output_path,
        format="png",
        dpi=300,
        bbox_inches="tight",
        metadata={"Software": "Suplicit AI live discount sensitivity"},
    )


def generate_charts(
    report: object,
    output_dir: Path,
) -> list[Path]:
    _, scenarios = _validate_report(report)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for filename, figure in _build_figures(scenarios):
        path = output_dir / filename
        try:
            _save_figure(figure, path)
        finally:
            plt.close(figure)
        paths.append(path)
    return paths


def read_report(report_path: Path) -> object:
    try:
        with report_path.open(encoding="utf-8") as report_file:
            return json.load(report_file)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Could not parse report JSON at '{report_path}': {error.msg}."
        ) from None


def output_directory_for_report(report: object) -> Path:
    _, _ = _validate_report(report)
    provenance = report["provenance"]
    return (
        OUTPUT_DIRECTORY
        / provenance["snapshot_hash"]
        / "charts"
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Generate comparative charts from a live sensitivity report."
    )
    parser.add_argument(
        "report_path",
        type=Path,
        help="Path to the generated sensitivity report.json.",
    )
    args = parser.parse_args(argv)
    try:
        report = read_report(args.report_path)
        output_dir = output_directory_for_report(report)
        paths = generate_charts(report, output_dir)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    snapshot_hash = report["provenance"]["snapshot_hash"]
    print(f"Snapshot hash: {snapshot_hash}")
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
