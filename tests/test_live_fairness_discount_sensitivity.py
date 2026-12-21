import copy
import json
import struct
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import matplotlib.pyplot as plt
from matplotlib.text import Text

from scripts import generate_live_fairness_experiment_report as day_20
from scripts import generate_live_fairness_discount_sensitivity as sensitivity
from scripts import live_fairness_experiment_data as live_data
from scripts import visualize_live_fairness_discount_sensitivity as visualizer


def make_buyer(buyer_id: int, *, budget_max: str = "2000000") -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Private Buyer {buyer_id}",
        budget_min=Decimal("100000"),
        budget_max=Decimal(budget_max),
        vehicle_type="SUV",
        fuel_preference="Electric",
        transmission="Automatic",
        location=f"Private Location {buyer_id}",
    )


def make_vehicle(
    *,
    vehicle_id: int = 7,
    price: str = "1000000.00",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model="Example SUV",
        variant="Long Range",
        model_year=2026,
        ex_showroom_price=Decimal(price),
        price_city="Example City",
        vehicle_type="SUV",
        fuel_type="Electric",
        transmission="Automatic",
        source_name="Example source",
        source_url="https://example.invalid/vehicle",
    )


class LiveFairnessDiscountSensitivityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.buyers = [make_buyer(buyer_id) for buyer_id in live_data.BUYER_IDS]
        self.vehicle = make_vehicle()
        self.retrieved_at = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
        self.report = sensitivity.build_sensitivity_report(
            self.buyers,
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        self.temp_directory = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_all_four_rates_are_present_once_and_report_is_reproducible(self) -> None:
        rates = [
            scenario["discount_assumption"]["assumed_discount_rate"]
            for scenario in self.report["scenarios"]
        ]
        self.assertEqual(rates, ["0", "0.025", "0.05", "0.075"])

        repeated = sensitivity.build_sensitivity_report(
            list(reversed(self.buyers)),
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        self.assertEqual(self.report, repeated)

    def test_zero_rate_has_zero_benefit_and_all_buyers_tied_worst_off(self) -> None:
        zero_scenario = next(
            scenario
            for scenario in self.report["scenarios"]
            if scenario["discount_assumption"]["assumed_discount_rate"] == "0"
        )
        for method in zero_scenario["methods"].values():
            self.assertEqual(method["total_benefit"], "0.00")
            self.assertEqual(method["benefit_spread"], "0.00")
            self.assertEqual(method["worst_off_buyer_ids"], [3, 4, 5])
            self.assertEqual(
                [member["benefit"] for member in method["per_buyer_benefits"]],
                ["0.00", "0.00", "0.00"],
            )

    def test_totals_are_monotonic_and_allocation_metrics_are_correct(self) -> None:
        totals = []
        for scenario in self.report["scenarios"]:
            methods = scenario["methods"]
            equal = methods["equal_allocation"]
            proportional = methods["quantity_proportional_allocation"]
            totals.append(Decimal(equal["total_benefit"]))
            self.assertEqual(
                equal["total_benefit"],
                proportional["total_benefit"],
            )
            self.assertEqual(equal["benefit_spread"], "0.00")
            self.assertEqual(
                [member["benefit"] for member in equal["per_buyer_benefits"]],
                [
                    equal["per_buyer_benefits"][0]["benefit"],
                    equal["per_buyer_benefits"][0]["benefit"],
                    equal["per_buyer_benefits"][0]["benefit"],
                ],
            )
        self.assertEqual(totals, sorted(totals))

        rate_5 = self.report["scenarios"][2]["methods"]
        self.assertEqual(rate_5["equal_allocation"]["total_benefit"], "300000.00")
        self.assertEqual(
            [
                item["benefit"]
                for item in rate_5["quantity_proportional_allocation"][
                    "per_buyer_benefits"
                ]
            ],
            ["50000.00", "100000.00", "150000.00"],
        )
        self.assertEqual(
            rate_5["quantity_proportional_allocation"]["benefit_spread"],
            "100000.00",
        )
        self.assertEqual(
            rate_5["quantity_proportional_allocation"]["worst_off_buyer_ids"],
            [3],
        )

    def test_day_20_results_are_compared_only_for_identical_snapshot(self) -> None:
        day_20_report = day_20.build_live_report(
            self.buyers,
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        self.assertTrue(
            sensitivity.compare_day20_5_percent_results(
                self.report,
                day_20_report,
                buyers=self.buyers,
                vehicle=self.vehicle,
            )
        )

        changed_inputs = [make_buyer(3, budget_max="2100000"), *self.buyers[1:]]
        changed_report = sensitivity.build_sensitivity_report(
            changed_inputs,
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        self.assertFalse(
            sensitivity.compare_day20_5_percent_results(
                changed_report,
                day_20_report,
                buyers=changed_inputs,
                vehicle=self.vehicle,
            )
        )

    def test_day_20_metadata_mutations_never_match_with_retained_hash(self) -> None:
        day_20_report = day_20.build_live_report(
            self.buyers,
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        original_hash = day_20_report["provenance"]["snapshot_hash"]
        scenario = day_20_report["scenarios"][0]

        mutations = [
            ("report version", lambda report: report.update(report_version="other")),
            ("methodology version", lambda report: report.update(methodology_version="other")),
            (
                "scenario relationship",
                lambda report: report.update(scenario_relationship="additive"),
            ),
            ("dataset label", lambda report: report["dataset"].update(label="synthetic")),
            ("dataset version", lambda report: report["dataset"].update(version="other")),
            (
                "dataset description",
                lambda report: report["dataset"].update(description="altered"),
            ),
            ("vehicle ID", lambda report: report["vehicle"].update(vehicle_id=8)),
            (
                "vehicle manufacturer",
                lambda report: report["vehicle"].update(manufacturer="altered"),
            ),
            ("vehicle model", lambda report: report["vehicle"].update(model="altered")),
            ("vehicle variant", lambda report: report["vehicle"].update(variant="altered")),
            (
                "vehicle price",
                lambda report: report["vehicle"].update(ex_showroom_price="1.00"),
            ),
            (
                "vehicle price basis",
                lambda report: report["vehicle"].update(price_basis="on_road"),
            ),
            ("vehicle city", lambda report: report["vehicle"].update(price_city="Other")),
            ("vehicle currency", lambda report: report["vehicle"].update(currency="INR")),
            (
                "vehicle type",
                lambda report: report["vehicle"].update(vehicle_type="Other"),
            ),
            ("vehicle fuel", lambda report: report["vehicle"].update(fuel_type="Other")),
            (
                "vehicle transmission",
                lambda report: report["vehicle"].update(transmission="Other"),
            ),
            (
                "vehicle source",
                lambda report: report["vehicle"].update(source_name="Other"),
            ),
            (
                "vehicle source URL",
                lambda report: report["vehicle"].update(source_url="https://invalid.test"),
            ),
            (
                "scenario buyers",
                lambda report: report["scenarios"][0].update(buyer_ids=[3, 4, 6]),
            ),
            (
                "scenario group size",
                lambda report: report["scenarios"][0].update(group_size=2),
            ),
            (
                "scenario currency",
                lambda report: report["scenarios"][0].update(currency="USD"),
            ),
            (
                "scenario currency status",
                lambda report: report["scenarios"][0].update(
                    currency_status="verified"
                ),
            ),
            (
                "scenario precision",
                lambda report: report["scenarios"][0].update(
                    currency_decimal_places=0
                ),
            ),
            (
                "scenario discount rate",
                lambda report: report["scenarios"][0]["discount_assumption"].update(
                    assumed_discount_rate="0.025"
                ),
            ),
            (
                "scenario discount label",
                lambda report: report["scenarios"][0]["discount_assumption"].update(
                    label="dealer_offer"
                ),
            ),
            (
                "scenario quantities",
                lambda report: report["scenarios"][0].update(
                    purchase_quantities=[{"buyer_id": 3, "quantity": 1}]
                ),
            ),
            (
                "provenance source",
                lambda report: report["provenance"].update(input_source="synthetic"),
            ),
            (
                "provenance buyers",
                lambda report: report["provenance"].update(buyer_ids=[3, 4, 6]),
            ),
            (
                "provenance vehicle",
                lambda report: report["provenance"].update(vehicle_id=8),
            ),
            (
                "provenance methodology",
                lambda report: report["provenance"].update(
                    methodology_version="other"
                ),
            ),
            (
                "hash algorithm",
                lambda report: report["provenance"].update(
                    snapshot_hash_algorithm="MD5"
                ),
            ),
            (
                "hash scope",
                lambda report: report["provenance"].update(
                    snapshot_hash_scope="altered"
                ),
            ),
            (
                "retrieval timestamp",
                lambda report: report["provenance"].update(
                    retrieved_at_utc="not-a-timestamp"
                ),
            ),
            (
                "assumed rate metadata",
                lambda report: report["provenance"]["assumptions"].update(
                    assumed_discount_rate="0.025"
                ),
            ),
            (
                "assumed quantity metadata",
                lambda report: report["provenance"]["assumptions"].update(
                    assumed_purchase_quantities=[{"buyer_id": 3, "quantity": 1}]
                ),
            ),
            (
                "assumed currency metadata",
                lambda report: report["provenance"]["assumptions"].update(
                    currency="USD"
                ),
            ),
            (
                "assumed currency status",
                lambda report: report["provenance"]["assumptions"].update(
                    currency_status="verified"
                ),
            ),
            (
                "assumed precision",
                lambda report: report["provenance"]["assumptions"].update(
                    currency_decimal_places=0
                ),
            ),
            (
                "assumption discount label",
                lambda report: report["provenance"]["assumptions"].update(
                    discount_label="dealer_offer"
                ),
            ),
        ]
        self.assertEqual(scenario["discount_assumption"]["assumed_discount_rate"], "0.05")
        for field, mutate in mutations:
            with self.subTest(field=field):
                mutated_report = copy.deepcopy(day_20_report)
                mutate(mutated_report)
                self.assertEqual(
                    mutated_report["provenance"]["snapshot_hash"],
                    original_hash,
                )
                self.assertFalse(
                    sensitivity.compare_day20_5_percent_results(
                        self.report,
                        mutated_report,
                        buyers=self.buyers,
                        vehicle=self.vehicle,
                    )
                )

    def test_missing_day_20_metadata_never_matches_with_retained_hash(self) -> None:
        day_20_report = day_20.build_live_report(
            self.buyers,
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        original_hash = day_20_report["provenance"]["snapshot_hash"]
        removals = [
            ("dataset label", lambda report: report["dataset"].pop("label")),
            ("vehicle ID", lambda report: report["vehicle"].pop("vehicle_id")),
            (
                "scenario discount rate",
                lambda report: report["scenarios"][0]["discount_assumption"].pop(
                    "assumed_discount_rate"
                ),
            ),
            (
                "scenario quantities",
                lambda report: report["scenarios"][0].pop("purchase_quantities"),
            ),
            ("provenance source", lambda report: report["provenance"].pop("input_source")),
            (
                "provenance buyers",
                lambda report: report["provenance"].pop("buyer_ids"),
            ),
            (
                "provenance assumptions",
                lambda report: report["provenance"].pop("assumptions"),
            ),
            (
                "provenance timestamp",
                lambda report: report["provenance"].pop("retrieved_at_utc"),
            ),
            (
                "provenance hash algorithm",
                lambda report: report["provenance"].pop("snapshot_hash_algorithm"),
            ),
            (
                "provenance hash scope",
                lambda report: report["provenance"].pop("snapshot_hash_scope"),
            ),
        ]
        for field, remove in removals:
            with self.subTest(field=field):
                mutated_report = copy.deepcopy(day_20_report)
                remove(mutated_report)
                self.assertEqual(
                    mutated_report["provenance"]["snapshot_hash"],
                    original_hash,
                )
                self.assertFalse(
                    sensitivity.compare_day20_5_percent_results(
                        self.report,
                        mutated_report,
                        buyers=self.buyers,
                        vehicle=self.vehicle,
                    )
                )

    def test_missing_buyers_and_vehicle_fail_in_mocked_read_only_retrieval(self) -> None:
        session = SimpleNamespace(close=lambda: None)
        with (
            patch.object(live_data, "SessionLocal", return_value=session),
            patch.object(
                live_data.buyer_service,
                "get_buyer",
                side_effect=lambda _db, buyer_id: (
                    None if buyer_id == 5 else next(
                        buyer for buyer in self.buyers if buyer.id == buyer_id
                    )
                ),
            ),
            patch.object(live_data.vehicle_service, "get_vehicle") as get_vehicle,
        ):
            with self.assertRaisesRegex(live_data.LiveFairnessDataError, "Buyer"):
                live_data.retrieve_live_records()
            get_vehicle.assert_not_called()

        session = SimpleNamespace(close=lambda: None)
        with (
            patch.object(live_data, "SessionLocal", return_value=session),
            patch.object(
                live_data.buyer_service,
                "get_buyer",
                side_effect=lambda _db, buyer_id: next(
                    buyer for buyer in self.buyers if buyer.id == buyer_id
                ),
            ),
            patch.object(
                live_data.vehicle_service,
                "get_vehicle",
                return_value=None,
            ),
        ):
            with self.assertRaisesRegex(live_data.LiveFairnessDataError, "Vehicle"):
                live_data.retrieve_live_records()

    def test_invalid_record_ids_are_rejected(self) -> None:
        with self.assertRaisesRegex(
            sensitivity.LiveFairnessSensitivityError,
            "exactly match",
        ):
            sensitivity.build_sensitivity_report(
                self.buyers[:-1],
                self.vehicle,
                retrieved_at=self.retrieved_at,
            )
        with self.assertRaisesRegex(
            sensitivity.LiveFairnessSensitivityError,
            "vehicle record",
        ):
            sensitivity.build_sensitivity_report(
                self.buyers,
                make_vehicle(vehicle_id=8),
                retrieved_at=self.retrieved_at,
            )

    def test_invalid_provenance_and_malformed_values_are_rejected(self) -> None:
        invalid_provenance = copy.deepcopy(self.report)
        invalid_provenance["provenance"]["input_source"] = "synthetic_data"
        with self.assertRaisesRegex(ValueError, "provenance.input_source"):
            visualizer._validate_report(invalid_provenance)

        malformed_amount = copy.deepcopy(self.report)
        malformed_amount["scenarios"][0]["methods"]["equal_allocation"][
            "total_benefit"
        ] = "not-a-decimal"
        with self.assertRaisesRegex(ValueError, "decimal"):
            visualizer._validate_report(malformed_amount)

    def test_visualizer_writes_three_disclosed_300_dpi_pngs(self) -> None:
        output_dir = Path(self.temp_directory.name) / "charts"
        paths = visualizer.generate_charts(self.report, output_dir)
        self.assertEqual(
            [path.name for path in paths],
            [
                "total_benefit_by_rate.png",
                "per_buyer_benefit_by_rate.png",
                "benefit_spread_and_worst_off_by_rate.png",
            ],
        )
        disclosures = (
            "PostgreSQL database snapshot",
            "hypothetical, not dealer offers",
            "INR is caller-assumed and unverified",
            "ex-showroom only",
            "assumptions, not commitments",
        )
        for path in paths:
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertGreater(len(data), 0)
            self.assertAlmostEqual(self._png_dpi(data), 300, places=2)
        figures = visualizer._build_figures(
            visualizer._validate_report(self.report)[1]
        )
        try:
            for _, figure in figures:
                figure.canvas.draw()
                text = "\n".join(
                    item.get_text()
                    for item in figure.findobj(match=Text)
                    if item.get_text()
                )
                for disclosure in disclosures:
                    self.assertIn(disclosure, text)
                for rate in ("0%", "2.5%", "5%", "7.5%"):
                    self.assertIn(rate, text)
        finally:
            for _, figure in figures:
                plt.close(figure)

    def test_generator_output_path_and_json_are_deterministic(self) -> None:
        reports_dir = Path(self.temp_directory.name) / "reports"
        first_path = sensitivity.write_report(self.report, reports_dir)
        first_content = first_path.read_text(encoding="utf-8")
        second_path = sensitivity.write_report(
            copy.deepcopy(self.report),
            reports_dir,
        )
        self.assertEqual(first_path, second_path)
        self.assertEqual(first_path.parent.name, self.report["provenance"]["snapshot_hash"])
        self.assertEqual(first_content, second_path.read_text(encoding="utf-8"))
        serialized = json.loads(first_content)
        serialized_text = json.dumps(serialized)
        for buyer in self.buyers:
            self.assertNotIn(buyer.name, serialized_text)
            self.assertNotIn(buyer.location, serialized_text)
        self.assertNotIn("budget_min", json.dumps(serialized))

    @staticmethod
    def _png_dpi(data: bytes) -> float:
        offset = 8
        while offset < len(data):
            length = struct.unpack(">I", data[offset : offset + 4])[0]
            chunk_type = data[offset + 4 : offset + 8]
            chunk_data = data[offset + 8 : offset + 8 + length]
            if chunk_type == b"pHYs":
                x_ppm, y_ppm, unit = struct.unpack(">IIB", chunk_data)
                if unit != 1 or x_ppm != y_ppm:
                    raise AssertionError("PNG physical resolution is invalid.")
                return x_ppm * 0.0254
            offset += 12 + length
        raise AssertionError("PNG is missing physical-resolution metadata.")


if __name__ == "__main__":
    unittest.main()
