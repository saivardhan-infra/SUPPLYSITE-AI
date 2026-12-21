"""Batch independent fairness simulations without persisting results."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ..schemas.fairness_experiment import (
    FairnessExperimentRequest,
    FairnessExperimentResponse,
    FairnessExperimentScenarioResult,
)
from ..schemas.fairness_simulation import FairnessSimulationRequest
from .fairness_simulation_agent import (
    FairnessSimulationAgent,
    FairnessSimulationError,
)

if TYPE_CHECKING:
    from ..models.buyer import Buyer
    from ..models.vehicle import Vehicle


class FairnessExperimentError(ValueError):
    """Raised when an experiment or one of its scenarios cannot be evaluated."""


class FairnessExperimentAgent:
    """Run each requested group scenario through the existing simulator."""

    def run_experiment(
        self,
        buyers: Iterable[Buyer],
        vehicle: Vehicle,
        request: FairnessExperimentRequest,
    ) -> FairnessExperimentResponse:
        validated_request = self._validate_request(request)
        buyers_by_id = self._index_buyers(buyers)
        simulation_agent = FairnessSimulationAgent()
        results = []

        for scenario in sorted(
            validated_request.scenarios,
            key=lambda item: item.scenario_id,
        ):
            missing_ids = sorted(set(scenario.buyer_ids) - buyers_by_id.keys())
            if missing_ids:
                raise FairnessExperimentError(
                    f"Scenario '{scenario.scenario_id}' has unresolved "
                    f"buyer IDs: {missing_ids}."
                )

            selected_buyers = [
                buyers_by_id[buyer_id] for buyer_id in scenario.buyer_ids
            ]
            try:
                simulation_request = FairnessSimulationRequest(
                    buyer_ids=scenario.buyer_ids,
                    vehicle_id=validated_request.vehicle_id,
                    scenario=scenario.assumptions,
                )
                simulation = simulation_agent.simulate(
                    buyers=selected_buyers,
                    vehicle=vehicle,
                    request=simulation_request,
                )
            except FairnessSimulationError as error:
                raise FairnessExperimentError(
                    f"Scenario '{scenario.scenario_id}' failed validation or "
                    f"eligibility checks: {error}"
                ) from None
            except ValidationError:
                raise FairnessExperimentError(
                    f"Scenario '{scenario.scenario_id}' has invalid "
                    "simulation assumptions."
                ) from None

            results.append(
                FairnessExperimentScenarioResult(
                    scenario_id=scenario.scenario_id,
                    buyer_ids=simulation.buyer_group.buyer_ids,
                    normalized_assumptions=simulation.assumptions,
                    simulation=simulation,
                )
            )

        return FairnessExperimentResponse(
            methodology_version="fairness-simulation-v1",
            vehicle_id=validated_request.vehicle_id,
            scenario_relationship="independent_alternatives_not_additive",
            scenario_results=results,
        )

    @staticmethod
    def _validate_request(
        request: FairnessExperimentRequest,
    ) -> FairnessExperimentRequest:
        try:
            return FairnessExperimentRequest.model_validate(
                request.model_dump(mode="python")
            )
        except (AttributeError, TypeError, ValueError, ValidationError):
            raise FairnessExperimentError(
                "The experiment request is invalid."
            ) from None

    @staticmethod
    def _index_buyers(buyers: Iterable[Buyer]) -> dict[int, Buyer]:
        try:
            records = list(buyers)
        except TypeError:
            raise FairnessExperimentError("Buyer records are invalid.") from None

        buyers_by_id = {}
        for buyer in records:
            buyer_id = getattr(buyer, "id", None)
            if (
                not isinstance(buyer_id, int)
                or isinstance(buyer_id, bool)
                or buyer_id <= 0
            ):
                raise FairnessExperimentError(
                    "Buyer records must have positive integer IDs."
                )
            if buyer_id in buyers_by_id:
                raise FairnessExperimentError("Buyer record IDs must be unique.")
            buyers_by_id[buyer_id] = buyer
        return buyers_by_id
