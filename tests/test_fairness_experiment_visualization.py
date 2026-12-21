import copy
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import matplotlib
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from matplotlib.text import Text

from scripts.generate_fairness_experiment_report import generate_report
from scripts.visualize_fairness_experiment_report import (
    CHART_DISCLAIMER,
    METHODS,
    _build_scenario_figures,
    _validate_report,
    generate_charts,
)


class FairnessExperimentVisualizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = generate_report()
        self.temp_directory = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temp_directory.name) / "charts"

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_all_three_chart_types_are_generated_as_valid_pngs(self) -> None:
        paths = generate_charts(self.report, self.output_dir)
        expected_paths = [
            self.output_dir / f"{scenario_id}_{chart_type}.png"
            for scenario_id in sorted(
                scenario["scenario_id"] for scenario in self.report["scenarios"]
            )
            for chart_type in (
                "total_benefit",
                "per_buyer_benefit",
                "benefit_range",
            )
        ]

        self.assertEqual(paths, expected_paths)
        self.assertEqual(len(paths), 15)
        for path in paths:
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 0)
            self.assertEqual(
                path.read_bytes()[:8],
                b"\x89PNG\r\n\x1a\n",
            )
        self.assertEqual(matplotlib.get_backend().lower(), "agg")

    def test_chart_titles_method_labels_disclaimers_and_quantities(self) -> None:
        _, scenarios = _validate_report(self.report)
        scenario = next(
            item
            for item in scenarios
            if item["scenario_id"] == "unequal-quantities-fixed-discount"
        )
        figures = _build_scenario_figures(scenario)
        try:
            self.assertEqual(
                [filename for filename, _ in figures],
                [
                    "unequal-quantities-fixed-discount_total_benefit.png",
                    "unequal-quantities-fixed-discount_per_buyer_benefit.png",
                    "unequal-quantities-fixed-discount_benefit_range.png",
                ],
            )
            all_text = []
            for _, figure in figures:
                chart_text = [
                    item.get_text()
                    for item in figure.findobj(match=Text)
                    if item.get_text()
                ]
                all_text.extend(chart_text)
                self.assertIn(CHART_DISCLAIMER, "\n".join(chart_text))
                joined_text = "\n".join(chart_text)
                self.assertIn("INR (caller-assumed/unverified)", joined_text)
                self.assertIn("price basis: ex-showroom", joined_text)
                self.assertIn(scenario["scenario_id"], joined_text)

            for _, label, _ in METHODS:
                self.assertIn(label, "\n".join(all_text))

            buyer_figure = figures[1][1]
            buyer_axis = buyer_figure.axes[0]
            self.assertIn(
                "INR; caller-assumed/unverified",
                figures[0][1].axes[0].get_ylabel(),
            )
            self.assertIn(
                "INR; caller-assumed/unverified",
                buyer_axis.get_ylabel(),
            )
            self.assertEqual(
                [tick.get_text() for tick in buyer_axis.get_xticklabels()],
                ["Buyer 1\nq=1", "Buyer 2\nq=2", "Buyer 3\nq=3"],
            )
            methods = scenario["methods"]
            for container, (method_key, _, _) in zip(
                buyer_axis.containers,
                METHODS,
            ):
                expected_values = [
                    float(
                        next(
                            member["benefit"]
                            for member in methods[method_key][
                                "per_buyer_benefits"
                            ]
                            if member["buyer_id"] == buyer_id
                        )
                    )
                    for buyer_id in scenario["buyer_ids"]
                ]
                self.assertEqual(
                    [bar.get_height() for bar in container],
                    expected_values,
                )
            expected_labels = [
                next(
                    member["benefit"]
                    for member in scenario["methods"][method_key][
                        "per_buyer_benefits"
                    ]
                    if member["buyer_id"] == buyer_id
                )
                for buyer_id in scenario["buyer_ids"]
                for method_key, _, _ in METHODS
            ]
            self.assertEqual(
                [text.get_text() for text in buyer_axis.texts],
                expected_labels,
            )
            self.assertEqual(
                sorted({text.get_position()[1] for text in buyer_axis.texts}),
                [5, 15, 25],
            )

            range_table = figures[2][1].axes[1].tables[0]
            range_text = "\n".join(
                cell.get_text().get_text()
                for cell in range_table.get_celld().values()
            )
            self.assertIn("Minimum", range_text)
            self.assertIn("Maximum", range_text)
            self.assertIn("Spread", range_text)
            self.assertIn("Worst-off ID(s)", range_text)
            self.assertIn("2.00", range_text)
            self.assertIn("3.00", range_text)
            self.assertIn("1, 2, 3", range_text)
            self.assertIn("1", range_text)
            self.assertEqual(len(figures[2][1].axes), 2)
        finally:
            for _, figure in figures:
                plt.close(figure)

    def test_output_directory_filenames_and_scenario_order_are_deterministic(
        self,
    ) -> None:
        paths = generate_charts(self.report, self.output_dir)
        reversed_report = copy.deepcopy(self.report)
        reversed_report["scenarios"].reverse()
        reversed_paths = generate_charts(
            reversed_report,
            Path(self.temp_directory.name) / "reversed",
        )

        self.assertEqual(
            [path.name for path in paths],
            [path.name for path in reversed_paths],
        )
        self.assertTrue(all(path.parent == self.output_dir for path in paths))
        self.assertEqual(
            [path.name for path in paths[:3]],
            [
                "equal-quantities-rate-discount_total_benefit.png",
                "equal-quantities-rate-discount_per_buyer_benefit.png",
                "equal-quantities-rate-discount_benefit_range.png",
            ],
        )

    def test_missing_and_invalid_report_fields_fail_clearly(self) -> None:
        missing_scenarios = copy.deepcopy(self.report)
        del missing_scenarios["scenarios"]
        with self.assertRaisesRegex(ValueError, "scenarios"):
            generate_charts(missing_scenarios, self.output_dir)

        missing_method = copy.deepcopy(self.report)
        del missing_method["scenarios"][0]["methods"]["equal_allocation"]
        with self.assertRaisesRegex(ValueError, "equal_allocation"):
            generate_charts(missing_method, self.output_dir)

        invalid_currency = copy.deepcopy(self.report)
        invalid_currency["scenarios"][0]["currency_status"] = "verified"
        with self.assertRaisesRegex(ValueError, "currency_status"):
            generate_charts(invalid_currency, self.output_dir)

        non_decimal_value = copy.deepcopy(self.report)
        non_decimal_value["scenarios"][0]["methods"]["individual_baseline"][
            "total_benefit"
        ] = 0.0
        with self.assertRaisesRegex(ValueError, "decimal string"):
            generate_charts(non_decimal_value, self.output_dir)

        unsafe_scenario_id = copy.deepcopy(self.report)
        unsafe_scenario_id["scenarios"][0]["scenario_id"] = "../outside"
        with self.assertRaisesRegex(ValueError, "unsafe characters"):
            generate_charts(unsafe_scenario_id, self.output_dir)

    def test_scenario_charts_are_not_saved_during_temporary_figure_inspection(
        self,
    ) -> None:
        captured: list[tuple[Figure, Path]] = []

        def capture_figure(figure: Figure, output_path: Path) -> None:
            captured.append((figure, output_path))

        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch(
                "scripts.visualize_fairness_experiment_report._save_figure",
                side_effect=capture_figure,
            ):
                paths = generate_charts(
                    self.report,
                    Path(temporary_directory) / "charts",
                )
            self.assertEqual(len(paths), 15)
            self.assertFalse(any(path.exists() for path in paths))
            self.assertEqual(len(captured), 15)


if __name__ == "__main__":
    unittest.main()
