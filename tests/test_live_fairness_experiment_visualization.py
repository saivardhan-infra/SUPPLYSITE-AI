import copy
import struct
import tempfile
import unittest
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.text import Text

from scripts.visualize_live_fairness_experiment_report import (
    DEFAULT_REPORT_PATH,
    METHODS,
    _build_scenario_figures,
    _validate_report,
    generate_charts,
    read_report,
)


class LiveFairnessExperimentVisualizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = read_report(DEFAULT_REPORT_PATH)
        self.temp_directory = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temp_directory.name) / "charts"

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_day_20_report_generates_three_valid_300_dpi_pngs(self) -> None:
        paths = generate_charts(self.report, self.output_dir)
        scenario_id = self.report["scenarios"][0]["scenario_id"]
        self.assertEqual(
            [path.name for path in paths],
            [
                f"{scenario_id}_total_benefit.png",
                f"{scenario_id}_per_buyer_benefit.png",
                f"{scenario_id}_benefit_range.png",
            ],
        )
        self.assertEqual(len(paths), 3)
        for path in paths:
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 0)
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertAlmostEqual(self._png_dpi(data), 300, places=2)

    def test_every_chart_contains_all_required_disclosures(self) -> None:
        _, scenarios = _validate_report(self.report)
        figures = _build_scenario_figures(scenarios[0])
        required_disclosures = (
            "Buyer and vehicle inputs sourced from a PostgreSQL database snapshot.",
            "5% discount is hypothetical, not a dealer offer.",
            "INR is caller-assumed and unverified.",
            "Price basis is ex-showroom only.",
            "Purchase quantities are assumptions, not commitments.",
        )
        try:
            self.assertEqual(len(figures), 3)
            for _, figure in figures:
                chart_text = "\n".join(
                    item.get_text()
                    for item in figure.findobj(match=Text)
                    if item.get_text()
                )
                for disclosure in required_disclosures:
                    self.assertIn(disclosure, chart_text)
                for _, label, _ in METHODS:
                    self.assertIn(label, chart_text)
                self.assertIn(scenarios[0]["scenario_id"], chart_text)
        finally:
            for _, figure in figures:
                plt.close(figure)

    def test_rejects_invalid_dataset_label(self) -> None:
        report = copy.deepcopy(self.report)
        report["dataset"]["label"] = "synthetic_data"
        with self.assertRaisesRegex(ValueError, "dataset.label"):
            generate_charts(report, self.output_dir)

    def test_rejects_invalid_provenance(self) -> None:
        report = copy.deepcopy(self.report)
        report["provenance"]["input_source"] = "synthetic_fixture"
        with self.assertRaisesRegex(ValueError, "provenance.input_source"):
            generate_charts(report, self.output_dir)

    def test_rejects_missing_method_data(self) -> None:
        report = copy.deepcopy(self.report)
        del report["scenarios"][0]["methods"]["equal_allocation"]
        with self.assertRaisesRegex(ValueError, "methods"):
            generate_charts(report, self.output_dir)

    def test_rejects_invalid_decimal_values(self) -> None:
        report = copy.deepcopy(self.report)
        report["scenarios"][0]["methods"]["individual_baseline"][
            "total_benefit"
        ] = "not-a-decimal"
        with self.assertRaisesRegex(ValueError, "decimal"):
            generate_charts(report, self.output_dir)

    def test_rejects_missing_snapshot_metadata(self) -> None:
        report = copy.deepcopy(self.report)
        del report["provenance"]["snapshot_hash"]
        with self.assertRaisesRegex(ValueError, "snapshot_hash"):
            generate_charts(report, self.output_dir)

    def test_output_filenames_are_deterministic(self) -> None:
        first = generate_charts(self.report, self.output_dir)
        second_dir = Path(self.temp_directory.name) / "second"
        second = generate_charts(self.report, second_dir)
        self.assertEqual(
            [path.name for path in first],
            [path.name for path in second],
        )
        self.assertTrue(all(path.parent == self.output_dir for path in first))

    def _png_dpi(self, data: bytes) -> float:
        offset = 8
        while offset < len(data):
            chunk_length = struct.unpack(">I", data[offset : offset + 4])[0]
            chunk_type = data[offset + 4 : offset + 8]
            chunk_data = data[offset + 8 : offset + 8 + chunk_length]
            if chunk_type == b"pHYs":
                pixels_per_meter_x, pixels_per_meter_y, unit = struct.unpack(
                    ">IIB",
                    chunk_data,
                )
                if unit != 1:
                    raise AssertionError("PNG physical resolution is not in meters.")
                self.assertEqual(pixels_per_meter_x, pixels_per_meter_y)
                return pixels_per_meter_x * 0.0254
            offset += 12 + chunk_length
        raise AssertionError("PNG is missing its physical-resolution metadata.")


if __name__ == "__main__":
    unittest.main()
