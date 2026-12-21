import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts import generate_live_fairness_experiment_report as live_report
from app.agents.fairness_simulation_agent import (
    FairnessSimulationAgent as RealFairnessSimulationAgent,
)


class LiveFairnessExperimentReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.buyers = [
            SimpleNamespace(
                id=buyer_id,
                name=f"Private Buyer {buyer_id}",
                budget_min=Decimal("100000.00"),
                budget_max=Decimal("2000000.00"),
                vehicle_type="SUV",
                fuel_preference="Electric",
                transmission="Automatic",
                location=f"Private Location {buyer_id}",
            )
            for buyer_id in live_report.BUYER_IDS
        ]
        self.vehicle = SimpleNamespace(
            id=live_report.VEHICLE_ID,
            manufacturer="Example Motors",
            model="Example SUV",
            variant="Long Range",
            model_year=2026,
            ex_showroom_price=Decimal("1000000.00"),
            price_city="Example City",
            vehicle_type="SUV",
            fuel_type="Electric",
            transmission="Automatic",
            source_name="Example source",
            source_url="https://example.invalid/vehicle",
        )
        self.session = Mock()
        self.retrieved_at = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)

    def _run_with_records(
        self,
        output_directory: Path,
        *,
        buyers: list[SimpleNamespace] | None = None,
        vehicle: SimpleNamespace | None = None,
    ) -> Path:
        buyer_records = buyers if buyers is not None else self.buyers
        vehicle_record = vehicle if vehicle is not None else self.vehicle
        buyer_by_id = {buyer.id: buyer for buyer in buyer_records}
        with (
            patch.object(live_report, "SessionLocal", return_value=self.session),
            patch.object(
                live_report.buyer_service,
                "get_buyer",
                side_effect=lambda _db, buyer_id: buyer_by_id.get(buyer_id),
            ) as get_buyer,
            patch.object(
                live_report.vehicle_service,
                "get_vehicle",
                return_value=vehicle_record,
            ) as get_vehicle,
        ):
            result = live_report.generate_report(output_directory)
        self.assertEqual(get_buyer.call_count, 3)
        get_vehicle.assert_called_once_with(self.session, live_report.VEHICLE_ID)
        self.session.close.assert_called_once()
        return result

    def test_successful_report_uses_simulation_outputs(self) -> None:
        captured: list[object] = []
        requests: list[object] = []

        class RecordingSimulationAgent:
            def simulate(self, **kwargs: object) -> object:
                requests.append(kwargs["request"])
                result = RealFairnessSimulationAgent().simulate(**kwargs)
                captured.append(result)
                return result

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                live_report,
                "FairnessSimulationAgent",
                RecordingSimulationAgent,
            ):
                report_path = self._run_with_records(Path(directory))
            report = json.loads(report_path.read_text(encoding="utf-8"))

        simulation = captured[0]
        request = requests[0]
        self.assertEqual(request.buyer_ids, [3, 4, 5])
        self.assertEqual(request.vehicle_id, 7)
        self.assertEqual(
            [
                (item.buyer_id, item.quantity)
                for item in request.scenario.assumed_purchase_quantities
            ],
            [(3, 1), (4, 2), (5, 3)],
        )
        self.assertEqual(request.scenario.assumed_discount_rate, Decimal("0.05"))
        self.assertEqual(request.scenario.currency, "INR")
        self.assertEqual(request.scenario.currency_decimal_places, 2)
        self.assertEqual(report["methodology_version"], "fairness-simulation-v1")
        self.assertEqual(len(report["scenarios"]), 1)
        scenario = report["scenarios"][0]
        self.assertEqual(report["vehicle"]["price_basis"], "ex_showroom")
        self.assertEqual(
            scenario["discount_assumption"]["label"],
            "hypothetical_not_a_dealer_offer",
        )
        self.assertIn("on-road", " ".join(report["limitations"]))
        self.assertEqual(
            scenario["scenario_id"],
            live_report.SCENARIO_ID,
        )
        for method_key, simulation_result in (
            ("individual_baseline", simulation.individual_baseline),
            ("equal_allocation", simulation.equal_allocation),
            (
                "quantity_proportional_allocation",
                simulation.proportional_allocation,
            ),
        ):
            method = scenario["methods"][method_key]
            self.assertEqual(
                method["total_benefit"],
                str(simulation_result.total_hypothetical_group_discount),
            )
            for field in (
                "average_benefit",
                "minimum_benefit",
                "maximum_benefit",
                "benefit_spread",
                "total_difference_from_individual_baseline",
            ):
                self.assertEqual(
                    method[field],
                    str(getattr(simulation_result, field)),
                )
            self.assertEqual(
                method["worst_off_buyer_ids"],
                simulation_result.worst_off_buyer_ids,
            )
            self.assertEqual(
                method["equality_metric"],
                simulation_result.equality_metric,
            )
            self.assertEqual(
                method["rounding_policy"],
                simulation_result.rounding_policy,
            )
            self.assertEqual(
                method["per_buyer_benefits"],
                [
                    {
                        "buyer_id": item.buyer_id,
                        "assumed_purchase_quantity": item.assumed_purchase_quantity,
                        "individual_baseline_spend": str(
                            item.individual_baseline_spend
                        ),
                        "benefit": str(item.benefit),
                        "difference_from_individual_baseline": str(
                            item.difference_from_individual_baseline
                        ),
                    }
                    for item in simulation_result.per_buyer
                ],
            )
        self.assertEqual(
            report_path.parent.name,
            report["provenance"]["snapshot_hash"],
        )

    def test_exact_quantity_and_discount_assumptions_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._run_with_records(Path(directory))
            report = json.loads(report_path.read_text(encoding="utf-8"))

        scenario = report["scenarios"][0]
        self.assertEqual(
            scenario["purchase_quantities"],
            [
                {"buyer_id": 3, "quantity": 1},
                {"buyer_id": 4, "quantity": 2},
                {"buyer_id": 5, "quantity": 3},
            ],
        )
        self.assertEqual(
            scenario["discount_assumption"]["assumed_discount_rate"],
            "0.05",
        )
        self.assertIsNone(
            scenario["discount_assumption"]["assumed_discount_per_vehicle"]
        )
        self.assertEqual(scenario["currency"], "INR")
        self.assertEqual(scenario["currency_status"], "caller_assumed_unverified")
        self.assertEqual(scenario["currency_decimal_places"], 2)

    def test_missing_buyer_fails_without_partial_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            incomplete_buyers = self.buyers[:-1]
            with (
                patch.object(live_report, "SessionLocal", return_value=self.session),
                patch.object(
                    live_report.buyer_service,
                    "get_buyer",
                    side_effect=lambda _db, buyer_id: next(
                        (
                            buyer
                            for buyer in incomplete_buyers
                            if buyer.id == buyer_id
                        ),
                        None,
                    ),
                ),
                patch.object(
                    live_report.vehicle_service,
                    "get_vehicle",
                    return_value=self.vehicle,
                ),
            ):
                with self.assertRaisesRegex(
                    live_report.LiveFairnessExperimentError,
                    r"Buyer record\(s\) not found: \[5\]",
                ):
                    live_report.generate_report(Path(directory))
            self.assertEqual(list(Path(directory).rglob("report.json")), [])

    def test_missing_vehicle_fails_without_partial_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(live_report, "SessionLocal", return_value=self.session),
                patch.object(
                    live_report.buyer_service,
                    "get_buyer",
                    side_effect=lambda _db, buyer_id: next(
                        buyer
                        for buyer in self.buyers
                        if buyer.id == buyer_id
                    ),
                ),
                patch.object(
                    live_report.vehicle_service,
                    "get_vehicle",
                    return_value=None,
                ),
            ):
                with self.assertRaisesRegex(
                    live_report.LiveFairnessExperimentError,
                    "Vehicle record 7 was not found",
                ):
                    live_report.generate_report(Path(directory))
            self.assertEqual(list(Path(directory).rglob("report.json")), [])

    def test_incompatible_buyer_group_fails_without_report(self) -> None:
        incompatible_buyers = [
            self.buyers[0],
            self.buyers[1],
            SimpleNamespace(**{**vars(self.buyers[2]), "fuel_preference": "Gasoline"}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(
                live_report.LiveFairnessExperimentError,
                "failed group or vehicle validation",
            ):
                live_report.build_live_report(
                    incompatible_buyers,
                    self.vehicle,
                    retrieved_at=self.retrieved_at,
                )
            self.assertEqual(list(Path(directory).rglob("report.json")), [])

    def test_ineligible_vehicle_fails_without_report(self) -> None:
        ineligible_vehicle = SimpleNamespace(
            **{**vars(self.vehicle), "ex_showroom_price": Decimal("2500000.00")}
        )
        with self.assertRaisesRegex(
            live_report.LiveFairnessExperimentError,
            "failed group or vehicle validation",
        ):
            live_report.build_live_report(
                self.buyers,
                ineligible_vehicle,
                retrieved_at=self.retrieved_at,
            )

    def test_provenance_records_database_source_assumptions_and_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._run_with_records(Path(directory))
            report = json.loads(report_path.read_text(encoding="utf-8"))

        provenance = report["provenance"]
        self.assertEqual(
            provenance["input_source"],
            "postgresql_database_records",
        )
        self.assertEqual(
            provenance["retrieved_at_utc"],
            datetime.fromisoformat(
                provenance["retrieved_at_utc"]
            ).astimezone(timezone.utc).isoformat(),
        )
        self.assertEqual(provenance["buyer_ids"], [3, 4, 5])
        self.assertEqual(provenance["vehicle_id"], 7)
        self.assertEqual(
            provenance["methodology_version"],
            "fairness-simulation-v1",
        )
        self.assertEqual(provenance["snapshot_hash_algorithm"], "SHA-256")
        self.assertIn(
            "raw buyer records are not persisted",
            provenance["snapshot_hash_scope"],
        )
        self.assertRegex(provenance["snapshot_hash"], r"^[0-9a-f]{64}$")
        self.assertEqual(
            provenance["assumptions"]["assumed_discount_rate"],
            "0.05",
        )
        self.assertEqual(provenance["assumptions"]["currency"], "INR")
        self.assertEqual(
            provenance["assumptions"]["currency_status"],
            "caller_assumed_unverified",
        )

    def test_snapshot_hash_is_stable_for_identical_inputs(self) -> None:
        first = live_report.build_live_report(
            self.buyers,
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        second = live_report.build_live_report(
            list(reversed(self.buyers)),
            self.vehicle,
            retrieved_at=self.retrieved_at,
        )
        self.assertEqual(
            first["provenance"]["snapshot_hash"],
            second["provenance"]["snapshot_hash"],
        )

    def test_report_does_not_persist_buyer_names_or_location_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._run_with_records(Path(directory))
            serialized_report = report_path.read_text(encoding="utf-8")

        for buyer in self.buyers:
            self.assertNotIn(buyer.name, serialized_report)
            self.assertNotIn(buyer.location, serialized_report)
        self.assertNotIn('"budget_min"', serialized_report)
        self.assertNotIn('"budget_max"', serialized_report)

    def test_generation_does_not_modify_synthetic_fixture_v1(self) -> None:
        fixture_path = (
            live_report.PROJECT_ROOT
            / "tests"
            / "fixtures"
            / "fairness_experiment_dataset_v1.json"
        )
        before_hash = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            self._run_with_records(Path(directory))
        after_hash = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
        self.assertEqual(before_hash, after_hash)

    def test_live_report_directory_is_git_ignored(self) -> None:
        gitignore = (live_report.PROJECT_ROOT / ".gitignore").read_text(
            encoding="utf-8"
        )
        self.assertIn("reports/live_fairness_experiments/", gitignore)

    def test_script_disables_dotenv_before_backend_imports(self) -> None:
        self.assertEqual(os.environ["PYTHON_DOTENV_DISABLED"], "1")


if __name__ == "__main__":
    unittest.main()
