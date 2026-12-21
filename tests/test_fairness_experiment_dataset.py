import json
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError

from backend.app.agents.fairness_experiment_agent import (
    FairnessExperimentAgent,
    FairnessExperimentError,
)
from backend.app.schemas.fairness_experiment import FairnessExperimentRequest


FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "fairness_experiment_dataset_v1.json"
)


def load_dataset() -> dict:
    with FIXTURE_PATH.open(encoding="utf-8") as fixture_file:
        return json.load(fixture_file)


def make_buyer(record: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=record["id"],
        name=record["name"],
        budget_min=Decimal(record["budget_min"]),
        budget_max=Decimal(record["budget_max"]),
        vehicle_type=record["vehicle_type"],
        fuel_preference=record["fuel_preference"],
        transmission=record["transmission"],
        location=record["location"],
    )


def make_vehicle(record: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=record["id"],
        manufacturer=record["manufacturer"],
        model=record["model"],
        variant=record["variant"],
        model_year=record["model_year"],
        ex_showroom_price=Decimal(record["ex_showroom_price"]),
        price_city=record["price_city"],
        vehicle_type=record["vehicle_type"],
        fuel_type=record["fuel_type"],
        transmission=record["transmission"],
        source_name=record["source_name"],
        source_url=record["source_url"],
    )


class FairnessExperimentDatasetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dataset = load_dataset()
        self.agent = FairnessExperimentAgent()
        self.buyers = [
            make_buyer(record) for record in self.dataset["buyers"]
        ]
        self.vehicle = make_vehicle(self.dataset["vehicle"])

    def run_dataset(self, request_data: dict | None = None):
        request = FairnessExperimentRequest.model_validate(
            deepcopy(self.dataset["request"] if request_data is None else request_data)
        )
        return self.agent.run_experiment(self.buyers, self.vehicle, request)

    def test_fixture_is_versioned_synthetic_and_uses_stable_unique_scenario_ids(
        self,
    ) -> None:
        self.assertEqual(
            self.dataset["dataset_version"],
            "fairness-experiment-dataset-v1",
        )
        self.assertEqual(
            self.dataset["methodology_version"],
            "fairness-simulation-v1",
        )
        self.assertEqual(
            self.dataset["dataset_label"],
            "synthetic_test_data_not_real_buyers_or_dealer_offers",
        )
        self.assertTrue(self.dataset["vehicle"]["synthetic"])
        self.assertTrue(all(buyer["synthetic"] for buyer in self.dataset["buyers"]))
        self.assertIn("not actual savings", self.dataset["description"])

        scenario_ids = [
            scenario["scenario_id"]
            for scenario in self.dataset["request"]["scenarios"]
        ]
        self.assertEqual(len(scenario_ids), len(set(scenario_ids)))
        self.assertEqual(set(scenario_ids), set(self.dataset["expected"]))

    def test_results_match_independently_declared_fixture_expectations(self) -> None:
        result = self.run_dataset()
        actual_scenarios = {
            item.scenario_id: item.simulation
            for item in result.scenario_results
        }
        self.assertEqual(
            [item.scenario_id for item in result.scenario_results],
            sorted(self.dataset["expected"]),
        )

        for scenario_id, expected in self.dataset["expected"].items():
            with self.subTest(scenario_id=scenario_id):
                simulation = actual_scenarios[scenario_id]
                self.assertEqual(
                    simulation.individual_baseline.label,
                    "hypothetical_simulation_not_a_dealer_offer",
                )
                self.assertEqual(
                    simulation.equal_allocation.label,
                    "hypothetical_simulation_not_a_dealer_offer",
                )
                self.assertEqual(
                    simulation.proportional_allocation.label,
                    "hypothetical_simulation_not_a_dealer_offer",
                )
                self.assertNotIn(
                    "fairness_score",
                    simulation.model_dump(mode="python"),
                )

                self.assert_scenario_matches(
                    simulation.individual_baseline,
                    expected["individual_baseline"],
                )
                self.assert_scenario_matches(
                    simulation.equal_allocation,
                    expected["equal_allocation"],
                    expected["individual_baseline"][
                        "per_buyer_baseline_spend"
                    ],
                )
                self.assert_scenario_matches(
                    simulation.proportional_allocation,
                    expected["quantity_proportional_allocation"],
                    expected["individual_baseline"][
                        "per_buyer_baseline_spend"
                    ],
                )

    def test_repeated_execution_is_deterministic_and_does_not_mutate_inputs(
        self,
    ) -> None:
        request_data = deepcopy(self.dataset["request"])
        before = deepcopy((request_data, self.buyers, self.vehicle))

        first = self.run_dataset(request_data).model_dump(mode="json")
        second = self.run_dataset(request_data).model_dump(mode="json")

        self.assertEqual(first, second)
        self.assertEqual(
            (request_data, self.buyers, self.vehicle),
            before,
        )

    def test_round_half_up_and_buyer_id_break_equal_remainder_ties(self) -> None:
        result = self.run_dataset()
        rounding = next(
            item.simulation
            for item in result.scenario_results
            if item.scenario_id == "round-half-up-largest-remainder-tie"
        )

        for allocation in (
            rounding.equal_allocation,
            rounding.proportional_allocation,
        ):
            self.assertEqual(
                allocation.total_hypothetical_group_discount,
                Decimal("0.02"),
            )
            self.assertEqual(
                {
                    item.buyer_id: item.benefit
                    for item in allocation.per_buyer
                },
                {
                    1: Decimal("0.01"),
                    2: Decimal("0.01"),
                    3: Decimal("0.00"),
                },
            )
            self.assertEqual(allocation.worst_off_buyer_ids, [3])

    def test_schema_rejects_invalid_experiment_inputs(self) -> None:
        invalid_requests = []

        duplicate_scenario = deepcopy(self.dataset["request"])
        duplicate_scenario["scenarios"][1]["scenario_id"] = (
            duplicate_scenario["scenarios"][0]["scenario_id"].upper()
        )
        invalid_requests.append(duplicate_scenario)

        duplicate_buyer = deepcopy(self.dataset["request"])
        duplicate_buyer["scenarios"][0]["buyer_ids"] = [1, 1, 3]
        invalid_requests.append(duplicate_buyer)

        missing_quantity = deepcopy(self.dataset["request"])
        missing_quantity["scenarios"][0]["assumptions"][
            "assumed_purchase_quantities"
        ].pop()
        invalid_requests.append(missing_quantity)

        duplicate_quantity = deepcopy(self.dataset["request"])
        duplicate_quantity["scenarios"][0]["assumptions"][
            "assumed_purchase_quantities"
        ].append({"buyer_id": 3, "quantity": 1})
        invalid_requests.append(duplicate_quantity)

        extra_quantity = deepcopy(self.dataset["request"])
        extra_quantity["scenarios"][0]["assumptions"][
            "assumed_purchase_quantities"
        ].append({"buyer_id": 4, "quantity": 1})
        invalid_requests.append(extra_quantity)

        zero_quantity = deepcopy(self.dataset["request"])
        zero_quantity["scenarios"][0]["assumptions"][
            "assumed_purchase_quantities"
        ][0]["quantity"] = 0
        invalid_requests.append(zero_quantity)

        both_discounts = deepcopy(self.dataset["request"])
        both_discounts["scenarios"][0]["assumptions"][
            "assumed_discount_per_vehicle"
        ] = "1.00"
        invalid_requests.append(both_discounts)

        neither_discount = deepcopy(self.dataset["request"])
        assumptions = neither_discount["scenarios"][0]["assumptions"]
        assumptions["assumed_discount_rate"] = None
        invalid_requests.append(neither_discount)

        invalid_rate = deepcopy(self.dataset["request"])
        invalid_rate["scenarios"][0]["assumptions"][
            "assumed_discount_rate"
        ] = "1.01"
        invalid_requests.append(invalid_rate)

        different_currency = deepcopy(self.dataset["request"])
        different_currency["scenarios"][1]["assumptions"]["currency"] = "USD"
        invalid_requests.append(different_currency)

        for request_data in invalid_requests:
            with self.subTest(request_data=request_data), self.assertRaises(
                ValidationError
            ):
                FairnessExperimentRequest.model_validate(request_data)

    def test_agent_rejects_unknown_buyers_incompatible_groups_and_ineligible_vehicles(
        self,
    ) -> None:
        request = FairnessExperimentRequest.model_validate(
            self.dataset["request"]
        )
        with self.assertRaisesRegex(FairnessExperimentError, "unresolved buyer IDs"):
            self.agent.run_experiment(self.buyers[:2], self.vehicle, request)

        incompatible_buyers = list(self.buyers)
        incompatible_buyers[1] = make_buyer(
            {
                **self.dataset["buyers"][1],
                "vehicle_type": "Sedan",
            }
        )
        with self.assertRaisesRegex(FairnessExperimentError, "compatible group"):
            self.agent.run_experiment(
                incompatible_buyers,
                self.vehicle,
                request,
            )

        ineligible_vehicle = make_vehicle(
            {
                **self.dataset["vehicle"],
                "ex_showroom_price": "100.00",
            }
        )
        with self.assertRaisesRegex(FairnessExperimentError, "not eligible"):
            self.agent.run_experiment(
                self.buyers,
                ineligible_vehicle,
                request,
            )

    def test_agent_rejects_fixed_discount_above_vehicle_price(self) -> None:
        request_data = deepcopy(self.dataset["request"])
        scenario = next(
            item
            for item in request_data["scenarios"]
            if item["scenario_id"] == "unequal-quantities-fixed-discount"
        )
        scenario["assumptions"]["assumed_discount_per_vehicle"] = "10.01"
        request = FairnessExperimentRequest.model_validate(request_data)

        with self.assertRaisesRegex(
            FairnessExperimentError,
            "ex-showroom price",
        ):
            self.agent.run_experiment(self.buyers, self.vehicle, request)

    def assert_scenario_matches(
        self,
        actual,
        expected: dict,
        baseline_spend: dict[str, str] | None = None,
    ) -> None:
        decimal_fields = (
            "total_hypothetical_group_discount",
            "average_benefit",
            "minimum_benefit",
            "maximum_benefit",
            "benefit_spread",
            "total_difference_from_individual_baseline",
        )
        for field in decimal_fields:
            self.assertEqual(
                getattr(actual, field),
                Decimal(expected[field]),
                field,
            )
        self.assertEqual(actual.worst_off_buyer_ids, expected["worst_off_buyer_ids"])
        self.assertEqual(
            {
                str(item.buyer_id): item.benefit
                for item in actual.per_buyer
            },
            {
                buyer_id: Decimal(amount)
                for buyer_id, amount in expected["per_buyer_benefits"].items()
            },
        )

        if baseline_spend is not None:
            self.assertEqual(
                {
                    str(item.buyer_id): item.individual_baseline_spend
                    for item in actual.per_buyer
                },
                {
                    buyer_id: Decimal(amount)
                    for buyer_id, amount in baseline_spend.items()
                },
            )
        elif "per_buyer_baseline_spend" in expected:
            self.assertEqual(
                {
                    str(item.buyer_id): item.individual_baseline_spend
                    for item in actual.per_buyer
                },
                {
                    buyer_id: Decimal(amount)
                    for buyer_id, amount in expected[
                        "per_buyer_baseline_spend"
                    ].items()
                },
            )


if __name__ == "__main__":
    unittest.main()
