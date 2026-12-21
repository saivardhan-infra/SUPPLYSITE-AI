import copy
import json
import unittest
from decimal import Decimal

from backend.app.agents.fairness_experiment_report_agent import (
    FairnessExperimentReportAgent,
)
from scripts.generate_fairness_experiment_report import (
    build_report_from_dataset,
    load_dataset,
    run_experiment_from_dataset,
)


class FairnessExperimentReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dataset = load_dataset()
        self.experiment = run_experiment_from_dataset(self.dataset)
        self.report = build_report_from_dataset(self.dataset)

    def test_report_metrics_match_existing_simulation_outputs(self) -> None:
        report_scenarios = {
            scenario["scenario_id"]: scenario
            for scenario in self.report["scenarios"]
        }
        for experiment_scenario in self.experiment.scenario_results:
            with self.subTest(scenario_id=experiment_scenario.scenario_id):
                scenario_report = report_scenarios[
                    experiment_scenario.scenario_id
                ]
                simulation = experiment_scenario.simulation
                self.assertEqual(
                    scenario_report["group_size"],
                    simulation.buyer_group.member_count,
                )
                self.assertEqual(
                    scenario_report["buyer_ids"],
                    experiment_scenario.buyer_ids,
                )
                self.assertEqual(
                    scenario_report["purchase_quantities"],
                    [
                        {
                            "buyer_id": item.buyer_id,
                            "quantity": item.quantity,
                        }
                        for item in experiment_scenario.normalized_assumptions
                        .assumed_purchase_quantities
                    ],
                )

                method_pairs = (
                    (
                        "individual_baseline",
                        simulation.individual_baseline,
                    ),
                    ("equal_allocation", simulation.equal_allocation),
                    (
                        "quantity_proportional_allocation",
                        simulation.proportional_allocation,
                    ),
                )
                for method_name, simulation_result in method_pairs:
                    report_method = scenario_report["methods"][method_name]
                    self.assertEqual(
                        report_method["total_benefit"],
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
                            report_method[field],
                            str(getattr(simulation_result, field)),
                        )
                    self.assertEqual(
                        report_method["worst_off_buyer_ids"],
                        simulation_result.worst_off_buyer_ids,
                    )
                    self.assertEqual(
                        [
                            {
                                "buyer_id": item["buyer_id"],
                                "benefit": item["benefit"],
                            }
                            for item in report_method["per_buyer_benefits"]
                        ],
                        [
                            {
                                "buyer_id": item.buyer_id,
                                "benefit": str(item.benefit),
                            }
                            for item in simulation_result.per_buyer
                        ],
                    )

    def test_report_is_deterministic(self) -> None:
        repeated_report = build_report_from_dataset(self.dataset)

        self.assertEqual(
            json.dumps(self.report, sort_keys=True),
            json.dumps(repeated_report, sort_keys=True),
        )

    def test_reversed_input_scenario_order_keeps_report_order_and_content(
        self,
    ) -> None:
        reversed_dataset = copy.deepcopy(self.dataset)
        reversed_dataset["request"]["scenarios"].reverse()

        reversed_report = build_report_from_dataset(reversed_dataset)

        self.assertEqual(
            [scenario["scenario_id"] for scenario in self.report["scenarios"]],
            [scenario["scenario_id"] for scenario in reversed_report["scenarios"]],
        )
        self.assertEqual(self.report, reversed_report)

    def test_scenarios_remain_independent_and_are_never_aggregated(self) -> None:
        self.assertEqual(
            self.report["scenario_relationship"],
            "independent_alternatives_not_additive",
        )
        self.assertEqual(
            len(self.report["scenarios"]),
            len(self.dataset["request"]["scenarios"]),
        )
        self.assertNotIn("total_benefit", self.report)
        self.assertNotIn("total_across_scenarios", self.report)
        self.assertNotIn("aggregate_fairness_score", self.report)

    def test_decimal_precision_and_hypothetical_limitations_are_preserved(
        self,
    ) -> None:
        rounding_scenario = next(
            item
            for item in self.experiment.scenario_results
            if item.scenario_id == "round-half-up-largest-remainder-tie"
        )
        report_scenario = next(
            item
            for item in self.report["scenarios"]
            if item["scenario_id"]
            == "round-half-up-largest-remainder-tie"
        )
        expected_average = str(
            rounding_scenario.simulation.equal_allocation.average_benefit
        )
        self.assertEqual(
            report_scenario["methods"]["equal_allocation"]["average_benefit"],
            expected_average,
        )
        self.assertEqual(
            expected_average,
            "0.006666666666666666666666666667",
        )
        self.assertIsInstance(expected_average, str)

        self.assertEqual(
            self.report["dataset"]["version"],
            "fairness-experiment-dataset-v1",
        )
        self.assertEqual(
            self.report["methodology_version"],
            "fairness-simulation-v1",
        )
        self.assertEqual(self.report["vehicle"]["price_basis"], "ex_showroom")
        self.assertIsNone(self.report["vehicle"]["currency"])
        for scenario in self.report["scenarios"]:
            self.assertEqual(
                scenario["currency_status"],
                "caller_assumed_unverified",
            )
            for method in scenario["methods"].values():
                self.assertEqual(
                    method["label"],
                    "hypothetical_simulation_not_a_dealer_offer",
                )
            self.assertEqual(
                scenario["discount_assumption"]["label"],
                "hypothetical_not_a_dealer_offer",
            )
            self.assertEqual(
                scenario["limitations"],
                self.report["limitations"],
            )
        self.assertTrue(self.report["limitations"])
        self.assertIn("on-road costs", " ".join(self.report["limitations"]))

    def test_report_agent_sorts_scenario_results(self) -> None:
        reversed_experiment = self.experiment.model_copy(
            update={
                "scenario_results": list(
                    reversed(self.experiment.scenario_results)
                )
            }
        )
        report = FairnessExperimentReportAgent().build_report(
            reversed_experiment,
            dataset_version=self.dataset["dataset_version"],
            dataset_label=self.dataset["dataset_label"],
            dataset_description=self.dataset["description"],
        )

        self.assertEqual(report, self.report)


if __name__ == "__main__":
    unittest.main()
