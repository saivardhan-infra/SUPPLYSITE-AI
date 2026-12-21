import copy
import hashlib
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from scripts import build_fairness_research_comparative_analysis as analysis_builder


class FairnessResearchComparativeAnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.analysis = analysis_builder.build_analysis()
        self.synthetic = self.analysis["sources"]["synthetic_fixture"]
        self.day20 = self.analysis["sources"]["live_day20"]
        self.day22 = self.analysis["sources"]["live_day22"]

    def test_exact_live_sensitivity_values(self) -> None:
        expected = {
            "0": {
                "total": "0.00",
                "equal": ["0.00", "0.00", "0.00"],
                "proportional": ["0.00", "0.00", "0.00"],
                "spread": "0.00",
                "worst": [3, 4, 5],
            },
            "0.025": {
                "total": "164355.00",
                "equal": ["54785.00", "54785.00", "54785.00"],
                "proportional": ["27392.50", "54785.00", "82177.50"],
                "spread": "54785.00",
                "worst": [3],
            },
            "0.05": {
                "total": "328710.00",
                "equal": ["109570.00", "109570.00", "109570.00"],
                "proportional": ["54785.00", "109570.00", "164355.00"],
                "spread": "109570.00",
                "worst": [3],
            },
            "0.075": {
                "total": "493065.00",
                "equal": ["164355.00", "164355.00", "164355.00"],
                "proportional": ["82177.50", "164355.00", "246532.50"],
                "spread": "164355.00",
                "worst": [3],
            },
        }
        self.assertEqual(
            [
                scenario["discount_assumption"]["assumed_discount_rate"]
                for scenario in self.day22["scenarios"]
            ],
            list(expected),
        )
        for scenario in self.day22["scenarios"]:
            rate = scenario["discount_assumption"]["assumed_discount_rate"]
            with self.subTest(rate=rate):
                methods = scenario["methods"]
                self.assertEqual(
                    methods["equal_allocation"]["total_benefit"],
                    expected[rate]["total"],
                )
                self.assertEqual(
                    methods["quantity_proportional_allocation"][
                        "total_benefit"
                    ],
                    expected[rate]["total"],
                )
                self.assertEqual(
                    [
                        member["benefit"]
                        for member in methods["equal_allocation"][
                            "per_buyer_benefits"
                        ]
                    ],
                    expected[rate]["equal"],
                )
                proportional = methods["quantity_proportional_allocation"]
                self.assertEqual(
                    [
                        member["benefit"]
                        for member in proportional["per_buyer_benefits"]
                    ],
                    expected[rate]["proportional"],
                )
                self.assertEqual(
                    proportional["benefit_spread"],
                    expected[rate]["spread"],
                )
                self.assertEqual(
                    proportional["worst_off_buyer_ids"],
                    expected[rate]["worst"],
                )
                self.assertEqual(
                    methods["individual_baseline"]["total_benefit"],
                    "0.00",
                )

    def test_synthetic_and_live_evidence_remain_separate(self) -> None:
        sources = self.analysis["sources"]
        self.assertEqual(
            set(sources),
            {"synthetic_fixture", "live_day20", "live_day22"},
        )
        self.assertEqual(
            sources["synthetic_fixture"]["evidence_type"],
            "synthetic_mechanics_fixture",
        )
        self.assertEqual(
            sources["synthetic_fixture"]["dataset_label"],
            analysis_builder.SYNTHETIC_DATASET_LABEL,
        )
        self.assertEqual(
            sources["live_day20"]["evidence_type"],
            "postgresql_database_snapshot",
        )
        self.assertEqual(
            sources["live_day22"]["evidence_type"],
            "postgresql_database_snapshot",
        )
        self.assertIn("never pooled", self.analysis["evidence_separation"])
        self.assertNotIn("total_benefit", self.analysis)
        self.assertNotIn("scenarios", self.analysis)

    def test_day20_day22_reference_hash_and_five_percent_results_match(self) -> None:
        compatibility = self.analysis[
            "live_day20_day22_5_percent_compatibility"
        ]
        self.assertTrue(compatibility["compatible"])
        self.assertEqual(
            compatibility["day20_snapshot_hash"],
            compatibility["day22_day20_reference_snapshot_hash"],
        )
        self.assertTrue(compatibility["vehicle_metadata_matches"])
        self.assertTrue(compatibility["assumptions_match"])
        self.assertTrue(compatibility["all_method_metrics_match"])

        day20_scenario = self.day20["scenarios"][0]
        day22_scenario = next(
            scenario
            for scenario in self.day22["scenarios"]
            if scenario["discount_assumption"]["assumed_discount_rate"]
            == "0.05"
        )
        self.assertEqual(day20_scenario["methods"], day22_scenario["methods"])
        self.assertEqual(
            day20_scenario["discount_assumption"]["assumed_discount_rate"],
            "0.05",
        )

    def test_synthetic_decimal_rounding_and_equal_allocation_minor_unit(self) -> None:
        scenario = next(
            scenario
            for scenario in self.synthetic["scenarios"]
            if scenario["scenario_id"]
            == "round-half-up-largest-remainder-tie"
        )
        equal = scenario["methods"]["equal_allocation"]
        proportional = scenario["methods"]["quantity_proportional_allocation"]
        expected = {
            1: Decimal("0.01"),
            2: Decimal("0.01"),
            3: Decimal("0.00"),
        }
        for method in (equal, proportional):
            self.assertEqual(Decimal(method["total_benefit"]), Decimal("0.02"))
            self.assertEqual(
                Decimal(method["average_benefit"]),
                Decimal("0.006666666666666666666666666667"),
            )
            self.assertEqual(
                {
                    member["buyer_id"]: Decimal(member["benefit"])
                    for member in method["per_buyer_benefits"]
                },
                expected,
            )
            self.assertEqual(Decimal(method["benefit_spread"]), Decimal("0.01"))
            self.assertEqual(method["worst_off_buyer_ids"], [3])

    def test_equal_allocation_has_zero_spread_for_live_scenarios(self) -> None:
        scenarios = self.day20["scenarios"] + self.day22["scenarios"]
        for scenario in scenarios:
            with self.subTest(scenario=scenario["scenario_id"]):
                equal = scenario["methods"]["equal_allocation"]
                benefits = {
                    Decimal(member["benefit"])
                    for member in equal["per_buyer_benefits"]
                }
                self.assertEqual(equal["benefit_spread"], "0.00")
                self.assertEqual(len(benefits), 1)
                self.assertEqual(
                    equal["worst_off_buyer_ids"],
                    [3, 4, 5],
                )

    def test_proportional_benefits_follow_quantities_and_identify_worst_off(self) -> None:
        for scenario in self.day22["scenarios"]:
            rate = Decimal(
                scenario["discount_assumption"]["assumed_discount_rate"]
            )
            method = scenario["methods"][
                "quantity_proportional_allocation"
            ]
            benefits = [
                Decimal(member["benefit"])
                for member in method["per_buyer_benefits"]
            ]
            if rate == 0:
                self.assertEqual(benefits, [Decimal("0.00")] * 3)
                self.assertEqual(method["worst_off_buyer_ids"], [3, 4, 5])
            else:
                self.assertEqual(benefits[1], benefits[0] * 2)
                self.assertEqual(benefits[2], benefits[0] * 3)
                self.assertEqual(method["worst_off_buyer_ids"], [3])

    def test_zero_rate_has_zero_benefit_and_all_buyers_tied(self) -> None:
        scenario = self.day22["scenarios"][0]
        self.assertEqual(
            scenario["discount_assumption"]["assumed_discount_rate"],
            "0",
        )
        for method in scenario["methods"].values():
            self.assertEqual(method["total_benefit"], "0.00")
            self.assertEqual(method["benefit_spread"], "0.00")
            self.assertEqual(method["worst_off_buyer_ids"], [3, 4, 5])
            self.assertEqual(
                [member["benefit"] for member in method["per_buyer_benefits"]],
                ["0.00", "0.00", "0.00"],
            )

    def test_live_interpretation_distinguishes_zero_and_positive_rates(self) -> None:
        expected = (
            "Totals match at every tested rate. Per-buyer allocations differ "
            "at positive discount rates, while both methods give every buyer "
            "zero benefit at 0%."
        )
        live_interpretation = self.analysis["interpretation"]["live_snapshot"]
        self.assertIn(expected, live_interpretation)
        self.assertNotIn(
            "only the per-buyer distribution differs",
            " ".join(live_interpretation),
        )
        self.assertIn(
            expected,
            analysis_builder.render_markdown(self.analysis),
        )

    def test_tampered_reports_and_fixture_are_rejected(self) -> None:
        day20_source = analysis_builder.DAY20_REPORT_PATH.read_text(
            encoding="utf-8"
        )
        day22_source = analysis_builder.DAY22_REPORT_PATH.read_text(
            encoding="utf-8"
        )
        day20 = json.loads(day20_source)
        day22 = json.loads(day22_source)
        dataset = analysis_builder.load_dataset()

        cases: list[
            tuple[str, Callable[[dict[str, Any]], None], str]
        ] = [
            (
                "bad reference hash",
                lambda report: report["provenance"].update(
                    snapshot_hash="0" * 64
                ),
                "reference snapshot hash",
            ),
            (
                "bad method arithmetic",
                lambda report: report["scenarios"][0]["methods"][
                    "equal_allocation"
                ].update(total_benefit="1.00"),
                "metrics do not match",
            ),
            (
                "malformed decimal",
                lambda report: report["scenarios"][0]["methods"][
                    "equal_allocation"
                ].update(total_benefit="NaN"),
                "finite",
            ),
            (
                "missing method",
                lambda report: report["scenarios"][0]["methods"].pop(
                    "equal_allocation"
                ),
                "exactly the three supported allocation methods",
            ),
            (
                "duplicate rate",
                lambda report: report["sensitivity_analysis"].update(
                    rates=["0", "0.025", "0.05", "0.05"]
                ),
                "rates",
            ),
        ]
        for name, mutate, message in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                mutated_day20 = copy.deepcopy(day20)
                mutated_day22 = copy.deepcopy(day22)
                if name in {"bad reference hash", "bad method arithmetic"}:
                    mutate(mutated_day20)
                else:
                    mutate(mutated_day22)
                day20_path, day22_path = self._write_report_inputs(
                    Path(directory),
                    mutated_day20,
                    mutated_day22,
                )
                with self.assertRaisesRegex(
                    (ValueError, analysis_builder.ResearchAnalysisError),
                    message,
                ):
                    analysis_builder.build_analysis(
                        day20_report_path=day20_path,
                        day22_report_path=day22_path,
                    )

        dataset["dataset_label"] = analysis_builder.LIVE_DATASET_LABEL
        with tempfile.TemporaryDirectory() as directory:
            dataset_path = Path(directory) / "dataset.json"
            dataset_path.write_text(
                json.dumps(dataset),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                analysis_builder.ResearchAnalysisError,
                "only synthetic records",
            ):
                analysis_builder.build_analysis(dataset_path=dataset_path)

    def test_outputs_are_deterministic_and_contain_only_requested_files(self) -> None:
        first = analysis_builder.build_analysis()
        second = analysis_builder.build_analysis()
        first_json = json.dumps(first, ensure_ascii=False, indent=2, sort_keys=True)
        second_json = json.dumps(second, ensure_ascii=False, indent=2, sort_keys=True)
        self.assertEqual(first_json, second_json)
        first_markdown = analysis_builder.render_markdown(first)
        self.assertEqual(first_markdown, analysis_builder.render_markdown(second))

        with tempfile.TemporaryDirectory() as directory:
            json_path, markdown_path = analysis_builder.write_outputs(
                first,
                Path(directory),
            )
            self.assertEqual(
                {path.name for path in Path(directory).iterdir()},
                {"analysis.json", "analysis.md"},
            )
            self.assertEqual(
                json_path.read_text(encoding="utf-8"),
                first_json + "\n",
            )
            self.assertEqual(
                markdown_path.read_text(encoding="utf-8"),
                first_markdown,
            )
            self.assertIn("not dealer offers", first_markdown)
            self.assertIn("No statistical significance or causal claims", first_markdown)
            self.assertNotIn("visualization", first_markdown.casefold())

    def test_existing_artifacts_remain_unchanged(self) -> None:
        reports_directory = analysis_builder.PROJECT_ROOT / "reports"
        paths = [
            analysis_builder.SYNTHETIC_DATASET_PATH,
            analysis_builder.DAY20_REPORT_PATH,
            analysis_builder.DAY22_REPORT_PATH,
            *(
                path
                for path in reports_directory.rglob("*")
                if path.is_file()
                and "fairness_research_comparison_v1" not in path.parts
            ),
        ]
        before = {
            path: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths
        }
        analysis_builder.build_analysis()
        after = {
            path: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths
        }
        self.assertEqual(before, after)

    @staticmethod
    def _write_report_inputs(
        directory: Path,
        day20: dict[str, Any],
        day22: dict[str, Any],
    ) -> tuple[Path, Path]:
        day20_path = directory / "day20.json"
        day22_path = directory / "day22.json"
        day20_path.write_text(json.dumps(day20), encoding="utf-8")
        day22_path.write_text(json.dumps(day22), encoding="utf-8")
        return day20_path, day22_path


if __name__ == "__main__":
    unittest.main()
