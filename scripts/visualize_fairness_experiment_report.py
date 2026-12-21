"""Render deterministic PNG charts from the fairness experiment JSON report."""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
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

from scripts.generate_fairness_experiment_report import generate_report


OUTPUT_DIR = PROJECT_ROOT / "reports" / "fairness_experiment_v1"
CHART_DISCLAIMER = (
    "Synthetic data; hypothetical discount, not a dealer offer."
)
METHODS = (
    ("individual_baseline", "Individual baseline", "#0072B2"),
    ("equal_allocation", "Equal allocation", "#E69F00"),
    (
        "quantity_proportional_allocation",
        "Quantity-proportional allocation",
        "#009E73",
    ),
)
_SCENARIO_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_EXPECTED_HYPOTHETICAL_LABEL = (
    "hypothetical_simulation_not_a_dealer_offer"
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


def _validate_report(report: object) -> tuple[Mapping[str, Any], list[Mapping[str, Any]]]:
    root = _require_mapping(report, "root")
    if root.get("scenario_relationship") != "independent_alternatives_not_additive":
        raise ValueError(
            "Report field 'scenario_relationship' must identify independent "
            "non-additive alternatives."
        )

    dataset = _require_mapping(root.get("dataset"), "dataset")
    dataset_label = _require_string(
        dataset.get("label"),
        "dataset.label",
    )
    if "synthetic" not in dataset_label.casefold():
        raise ValueError("Report field 'dataset.label' must identify synthetic data.")

    vehicle = _require_mapping(root.get("vehicle"), "vehicle")
    _require_positive_int(vehicle.get("vehicle_id"), "vehicle.vehicle_id")
    _require_decimal(
        vehicle.get("ex_showroom_price"),
        "vehicle.ex_showroom_price",
    )
    if vehicle.get("price_basis") != "ex_showroom":
        raise ValueError("Report field 'vehicle.price_basis' must be ex_showroom.")

    raw_scenarios = root.get("scenarios")
    if not isinstance(raw_scenarios, list) or not raw_scenarios:
        raise ValueError("Report field 'scenarios' must be a non-empty array.")

    validated_scenarios: list[Mapping[str, Any]] = []
    scenario_ids: set[str] = set()
    for index, raw_scenario in enumerate(raw_scenarios):
        prefix = f"scenarios[{index}]"
        scenario = _require_mapping(raw_scenario, prefix)
        scenario_id = _require_string(
            scenario.get("scenario_id"),
            f"{prefix}.scenario_id",
        )
        if not _SCENARIO_ID_PATTERN.fullmatch(scenario_id):
            raise ValueError(
                f"Report field '{prefix}.scenario_id' contains unsafe characters."
            )
        folded_id = scenario_id.casefold()
        if folded_id in scenario_ids:
            raise ValueError("Report scenario IDs must be unique.")
        scenario_ids.add(folded_id)

        group_size = _require_positive_int(
            scenario.get("group_size"),
            f"{prefix}.group_size",
        )
        buyer_ids = scenario.get("buyer_ids")
        if (
            not isinstance(buyer_ids, list)
            or len(buyer_ids) != group_size
            or len(buyer_ids) < 2
            or len(buyer_ids) > 5
        ):
            raise ValueError(
                f"Report field '{prefix}.buyer_ids' must match group_size "
                "and contain 2 to 5 buyers."
            )
        normalized_buyer_ids = [
            _require_positive_int(buyer_id, f"{prefix}.buyer_ids")
            for buyer_id in buyer_ids
        ]
        if len(set(normalized_buyer_ids)) != group_size:
            raise ValueError(f"Report field '{prefix}.buyer_ids' must be unique.")

        currency = _require_string(
            scenario.get("currency"),
            f"{prefix}.currency",
        )
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(
                f"Report field '{prefix}.currency' must be a 3-letter code."
            )
        if scenario.get("currency_status") != "caller_assumed_unverified":
            raise ValueError(
                f"Report field '{prefix}.currency_status' must disclose "
                "caller-assumed, unverified currency."
            )
        decimal_places = scenario.get("currency_decimal_places")
        if (
            not isinstance(decimal_places, int)
            or isinstance(decimal_places, bool)
            or not 0 <= decimal_places <= 6
        ):
            raise ValueError(
                f"Report field '{prefix}.currency_decimal_places' must be "
                "an integer from 0 to 6."
            )

        discount = _require_mapping(
            scenario.get("discount_assumption"),
            f"{prefix}.discount_assumption",
        )
        if discount.get("label") != "hypothetical_not_a_dealer_offer":
            raise ValueError(
                f"Report field '{prefix}.discount_assumption.label' must "
                "identify a hypothetical discount."
            )
        rate = discount.get("assumed_discount_rate")
        per_vehicle = discount.get("assumed_discount_per_vehicle")
        if (rate is None) == (per_vehicle is None):
            raise ValueError(
                f"Report scenario '{scenario_id}' must have exactly one "
                "discount assumption."
            )
        if rate is not None:
            parsed_rate = _require_decimal(
                rate,
                f"{prefix}.discount_assumption.assumed_discount_rate",
            )
            if not Decimal("0") <= parsed_rate <= Decimal("1"):
                raise ValueError(
                    f"Report scenario '{scenario_id}' has an invalid discount rate."
                )
        if per_vehicle is not None:
            parsed_discount = _require_decimal(
                per_vehicle,
                f"{prefix}.discount_assumption.assumed_discount_per_vehicle",
            )
            vehicle_price = _require_decimal(
                vehicle.get("ex_showroom_price"),
                "vehicle.ex_showroom_price",
            )
            if not Decimal("0") <= parsed_discount <= vehicle_price:
                raise ValueError(
                    f"Report scenario '{scenario_id}' has an invalid "
                    "per-vehicle discount."
                )

        quantities = scenario.get("purchase_quantities")
        if not isinstance(quantities, list):
            raise ValueError(
                f"Report field '{prefix}.purchase_quantities' must be an array."
            )
        quantities_by_buyer: dict[int, int] = {}
        for quantity_index, item in enumerate(quantities):
            quantity_record = _require_mapping(
                item,
                f"{prefix}.purchase_quantities[{quantity_index}]",
            )
            buyer_id = _require_positive_int(
                quantity_record.get("buyer_id"),
                f"{prefix}.purchase_quantities.buyer_id",
            )
            quantity = _require_positive_int(
                quantity_record.get("quantity"),
                f"{prefix}.purchase_quantities.quantity",
            )
            if buyer_id in quantities_by_buyer:
                raise ValueError(
                    f"Report scenario '{scenario_id}' has duplicate quantities."
                )
            quantities_by_buyer[buyer_id] = quantity
        if set(quantities_by_buyer) != set(normalized_buyer_ids):
            raise ValueError(
                f"Report scenario '{scenario_id}' quantities must cover "
                "exactly its buyer IDs."
            )

        methods = _require_mapping(scenario.get("methods"), f"{prefix}.methods")
        for method_key, _, _ in METHODS:
            method = _require_mapping(
                methods.get(method_key),
                f"{prefix}.methods.{method_key}",
            )
            if method.get("label") != _EXPECTED_HYPOTHETICAL_LABEL:
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}.label' "
                    "must identify a hypothetical result."
                )
            for metric in (
                "total_benefit",
                "average_benefit",
                "minimum_benefit",
                "maximum_benefit",
                "benefit_spread",
            ):
                _require_decimal(
                    method.get(metric),
                    f"{prefix}.methods.{method_key}.{metric}",
                )
            worst_off_ids = method.get("worst_off_buyer_ids")
            if not isinstance(worst_off_ids, list):
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}."
                    "worst_off_buyer_ids' must be an array."
                )
            if any(
                _require_positive_int(
                    buyer_id,
                    f"{prefix}.methods.{method_key}.worst_off_buyer_ids",
                )
                not in normalized_buyer_ids
                for buyer_id in worst_off_ids
            ):
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}."
                    "worst_off_buyer_ids' must refer to scenario buyers."
                )

            per_buyer = method.get("per_buyer_benefits")
            if not isinstance(per_buyer, list):
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}."
                    "per_buyer_benefits' must be an array."
                )
            method_buyer_ids: set[int] = set()
            for item_index, item in enumerate(per_buyer):
                member = _require_mapping(
                    item,
                    f"{prefix}.methods.{method_key}.per_buyer_benefits"
                    f"[{item_index}]",
                )
                buyer_id = _require_positive_int(
                    member.get("buyer_id"),
                    f"{prefix}.methods.{method_key}.per_buyer_benefits.buyer_id",
                )
                if buyer_id in method_buyer_ids:
                    raise ValueError(
                        f"Report field '{prefix}.methods.{method_key}."
                        "per_buyer_benefits' contains duplicate buyer IDs."
                    )
                method_buyer_ids.add(buyer_id)
                if buyer_id not in quantities_by_buyer:
                    raise ValueError(
                        f"Report field '{prefix}.methods.{method_key}."
                        "per_buyer_benefits' contains a non-member buyer."
                    )
                if member.get("assumed_purchase_quantity") != (
                    quantities_by_buyer[buyer_id]
                ):
                    raise ValueError(
                        f"Report field '{prefix}.methods.{method_key}."
                        "per_buyer_benefits' has a mismatched purchase quantity."
                    )
                for amount_field in (
                    "individual_baseline_spend",
                    "benefit",
                    "difference_from_individual_baseline",
                ):
                    _require_decimal(
                        member.get(amount_field),
                        f"{prefix}.methods.{method_key}.per_buyer_benefits"
                        f"[{item_index}].{amount_field}",
                    )
            if method_buyer_ids != set(normalized_buyer_ids):
                raise ValueError(
                    f"Report field '{prefix}.methods.{method_key}."
                    "per_buyer_benefits' must cover every scenario buyer."
                )

        validated_scenarios.append(scenario)

    return vehicle, sorted(
        validated_scenarios,
        key=lambda scenario: scenario["scenario_id"],
    )


def _discount_caption(scenario: Mapping[str, Any]) -> str:
    discount = scenario["discount_assumption"]
    if discount["assumed_discount_rate"] is not None:
        return f"Assumed rate: {discount['assumed_discount_rate']}"
    return (
        "Assumed per-vehicle discount: "
        f"{discount['assumed_discount_per_vehicle']} {scenario['currency']}"
    )


def _figure_caption(scenario: Mapping[str, Any]) -> str:
    quantities = ", ".join(
        f"{item['buyer_id']}:{item['quantity']}"
        for item in scenario["purchase_quantities"]
    )
    return (
        f"{CHART_DISCLAIMER}\n"
        f"Currency: {scenario['currency']} (caller-assumed/unverified); "
        "price basis: ex-showroom.\n"
        f"Group size: {scenario['group_size']}; quantities (buyer:vehicles): "
        f"{quantities}; {_discount_caption(scenario)}."
    )


def _decimal_values(method: Mapping[str, Any], field: str) -> Decimal:
    return Decimal(method[field])


def _build_scenario_figures(
    scenario: Mapping[str, Any],
) -> list[tuple[str, Figure]]:
    scenario_id = scenario["scenario_id"]
    currency = scenario["currency"]
    places = scenario["currency_decimal_places"]
    methods = scenario["methods"]
    method_names = [label for _, label, _ in METHODS]
    method_colors = [color for _, _, color in METHODS]
    caption = _figure_caption(scenario)
    currency_axis_label = (
        f"Benefit ({currency}; caller-assumed/unverified)"
    )

    total_figure, total_axis = plt.subplots(figsize=(8, 5))
    totals = [
        _decimal_values(methods[key], "total_benefit")
        for key, _, _ in METHODS
    ]
    bars = total_axis.bar(
        range(len(METHODS)),
        [float(value) for value in totals],
        color=method_colors,
    )
    total_axis.bar_label(
        bars,
        labels=[str(value) for value in totals],
        padding=3,
    )
    total_axis.set_xticks(range(len(METHODS)), method_names)
    total_axis.set_xlabel("Allocation method")
    total_axis.set_ylabel(
        f"Total hypothetical benefit ({currency}; caller-assumed/unverified)"
    )
    total_axis.yaxis.set_major_formatter(
        FuncFormatter(lambda value, _: f"{value:,.{places}f}")
    )
    total_figure.suptitle(
        f"Total Hypothetical Group Benefit by Method — {scenario_id}",
        fontsize=13,
        fontweight="bold",
    )
    total_figure.text(
        0.5,
        0.91,
        caption,
        ha="center",
        va="top",
        fontsize=8,
        wrap=True,
    )
    total_figure.tight_layout(rect=(0.03, 0.05, 0.97, 0.84))

    buyer_ids = scenario["buyer_ids"]
    quantities = {
        item["buyer_id"]: item["quantity"]
        for item in scenario["purchase_quantities"]
    }
    buyer_figure, buyer_axis = plt.subplots(figsize=(9, 5))
    positions = list(range(len(buyer_ids)))
    bar_width = 0.8 / len(METHODS)
    buyer_bars = []
    buyer_values_by_method = []
    for method_index, (method_key, label, color) in enumerate(METHODS):
        members_by_id = {
            member["buyer_id"]: member
            for member in methods[method_key]["per_buyer_benefits"]
        }
        offsets = [
            position - 0.4 + bar_width * (method_index + 0.5)
            for position in positions
        ]
        values = [
            Decimal(members_by_id[buyer_id]["benefit"])
            for buyer_id in buyer_ids
        ]
        bars = buyer_axis.bar(
            offsets,
            [float(value) for value in values],
            width=bar_width,
            label=label,
            color=color,
        )
        buyer_bars.append(bars)
        buyer_values_by_method.append(values)

    for buyer_index, buyer_id in enumerate(buyer_ids):
        group_maximum = max(
            values[buyer_index] for values in buyer_values_by_method
        )
        for method_index, (method_key, _, _) in enumerate(METHODS):
            bar = buyer_bars[method_index][buyer_index]
            member = next(
                item
                for item in methods[method_key]["per_buyer_benefits"]
                if item["buyer_id"] == buyer_id
            )
            buyer_axis.annotate(
                str(member["benefit"]),
                xy=(bar.get_x() + bar.get_width() / 2, float(group_maximum)),
                xytext=(0, 5 + method_index * 10),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8,
                annotation_clip=False,
            )

    maximum_benefit = max(
        (value for values in buyer_values_by_method for value in values),
        default=Decimal("0"),
    )
    label_headroom = max(
        maximum_benefit * Decimal("0.45"),
        Decimal(1).scaleb(-places) * Decimal("10"),
    )
    buyer_axis.set_ylim(
        bottom=0,
        top=float(maximum_benefit + label_headroom),
    )
    buyer_axis.set_xticks(
        positions,
        [f"Buyer {buyer_id}\nq={quantities[buyer_id]}" for buyer_id in buyer_ids],
    )
    buyer_axis.set_xlabel("Synthetic buyer ID and assumed purchase quantity")
    buyer_axis.set_ylabel(currency_axis_label)
    buyer_axis.yaxis.set_major_formatter(
        FuncFormatter(lambda value, _: f"{value:,.{places}f}")
    )
    buyer_axis.legend(frameon=False)
    buyer_figure.suptitle(
        f"Per-Buyer Hypothetical Benefit by Method — {scenario_id}",
        fontsize=13,
        fontweight="bold",
    )
    buyer_figure.text(
        0.5,
        0.91,
        caption,
        ha="center",
        va="top",
        fontsize=8,
        wrap=True,
    )
    buyer_figure.tight_layout(rect=(0.03, 0.05, 0.97, 0.84))

    range_figure = plt.figure(figsize=(11, 7))
    range_grid = range_figure.add_gridspec(
        2,
        1,
        height_ratios=(3.4, 1.5),
        left=0.12,
        right=0.98,
        top=0.74,
        bottom=0.06,
        hspace=0.20,
    )
    range_axis = range_figure.add_subplot(range_grid[0])
    summary_axis = range_figure.add_subplot(range_grid[1])
    all_maxima = []
    minimum_values = []
    maximum_values = []
    spread_values = []
    worst_off_values = []
    for index, (method_key, label, color) in enumerate(METHODS):
        method = methods[method_key]
        minimum = Decimal(method["minimum_benefit"])
        maximum = Decimal(method["maximum_benefit"])
        worst_off = ", ".join(
            str(buyer_id) for buyer_id in method["worst_off_buyer_ids"]
        ) or "none"
        minimum_value = float(minimum)
        maximum_value = float(maximum)
        all_maxima.append(maximum_value)
        minimum_values.append(str(minimum))
        maximum_values.append(str(maximum))
        spread_values.append(method["benefit_spread"])
        worst_off_values.append(worst_off)
        range_axis.vlines(
            index,
            minimum_value,
            maximum_value,
            color=color,
            linewidth=5,
        )
        range_axis.scatter(
            [index, index],
            [minimum_value, maximum_value],
            color=color,
            marker="_",
            s=180,
            zorder=3,
        )
    range_axis.set_xticks(range(len(METHODS)), method_names)
    range_axis.set_xlabel("Allocation method")
    range_axis.set_ylabel(currency_axis_label)
    range_axis.yaxis.set_major_formatter(
        FuncFormatter(lambda value, _: f"{value:,.{places}f}")
    )
    maximum_axis_value = max(all_maxima, default=0.0)
    minor_unit = float(Decimal(1).scaleb(-places))
    range_axis.set_ylim(
        bottom=0,
        top=maximum_axis_value * 1.35
        if maximum_axis_value > 0
        else minor_unit * 5,
    )
    summary_axis.axis("off")
    summary_table = summary_axis.table(
        cellText=[
            minimum_values,
            maximum_values,
            spread_values,
            worst_off_values,
        ],
        rowLabels=["Minimum", "Maximum", "Spread", "Worst-off ID(s)"],
        colLabels=method_names,
        cellLoc="center",
        colLoc="center",
        loc="center",
    )
    summary_table.auto_set_font_size(False)
    summary_table.set_fontsize(8)
    summary_table.scale(1, 1.25)
    range_figure.suptitle(
        f"Member Benefit Range by Method — {scenario_id}",
        fontsize=13,
        fontweight="bold",
    )
    range_figure.text(
        0.5,
        0.91,
        f"{caption}\nSpread is maximum minus minimum; it is not an aggregate "
        "fairness score. The table gives exact endpoints and worst-off IDs.",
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
        metadata={"Software": "Suplicit AI fairness research visualization"},
    )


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


def main() -> None:
    for path in generate_charts(generate_report()):
        print(path)


if __name__ == "__main__":
    main()
