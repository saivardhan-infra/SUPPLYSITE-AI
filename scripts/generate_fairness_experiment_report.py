"""Generate a deterministic JSON report from the versioned synthetic dataset."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.agents.fairness_experiment_agent import FairnessExperimentAgent
from backend.app.agents.fairness_experiment_report_agent import (
    FairnessExperimentReportAgent,
)
from backend.app.schemas.fairness_experiment import FairnessExperimentRequest
from backend.app.schemas.fairness_experiment import FairnessExperimentResponse


DATASET_PATH = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "fairness_experiment_dataset_v1.json"
)


def load_dataset(dataset_path: Path = DATASET_PATH) -> dict[str, Any]:
    with dataset_path.open(encoding="utf-8") as dataset_file:
        return json.load(dataset_file)


def run_experiment_from_dataset(
    dataset: dict[str, Any],
) -> FairnessExperimentResponse:
    buyers = [
        SimpleNamespace(
            id=record["id"],
            name=record["name"],
            budget_min=Decimal(str(record["budget_min"])),
            budget_max=Decimal(str(record["budget_max"])),
            vehicle_type=record["vehicle_type"],
            fuel_preference=record["fuel_preference"],
            transmission=record["transmission"],
            location=record["location"],
        )
        for record in dataset["buyers"]
    ]
    vehicle_record = dataset["vehicle"]
    vehicle = SimpleNamespace(
        id=vehicle_record["id"],
        manufacturer=vehicle_record["manufacturer"],
        model=vehicle_record["model"],
        variant=vehicle_record["variant"],
        model_year=vehicle_record["model_year"],
        ex_showroom_price=Decimal(
            str(vehicle_record["ex_showroom_price"])
        ),
        price_city=vehicle_record["price_city"],
        vehicle_type=vehicle_record["vehicle_type"],
        fuel_type=vehicle_record["fuel_type"],
        transmission=vehicle_record["transmission"],
        source_name=vehicle_record["source_name"],
        source_url=vehicle_record["source_url"],
    )
    request = FairnessExperimentRequest.model_validate(dataset["request"])
    return FairnessExperimentAgent().run_experiment(
        buyers=buyers,
        vehicle=vehicle,
        request=request,
    )


def build_report_from_dataset(dataset: dict[str, Any]) -> dict[str, object]:
    experiment = run_experiment_from_dataset(dataset)
    return FairnessExperimentReportAgent().build_report(
        experiment,
        dataset_version=dataset["dataset_version"],
        dataset_label=dataset["dataset_label"],
        dataset_description=dataset["description"],
    )


def generate_report(
    dataset_path: Path = DATASET_PATH,
) -> dict[str, object]:
    return build_report_from_dataset(load_dataset(dataset_path))


def main() -> None:
    print(
        json.dumps(
            generate_report(),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
