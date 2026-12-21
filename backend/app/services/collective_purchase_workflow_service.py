from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agents.buyer_grouping_agent import BuyerGroupingAgent
from app.agents.collective_negotiation_agent import (
    BuyerGroupRejectedError,
    CollectiveNegotiationAgent,
    StrategyGenerationError,
    VehicleEligibilityRejectedError,
)
from app.agents.fairness_evaluation_agent import (
    FairnessEvaluationAgent,
    FairnessEvaluationError,
)
from app.agents.fairness_experiment_report_agent import (
    FairnessExperimentReportAgent,
)
from app.agents.fairness_simulation_agent import (
    FairnessSimulationAgent,
    FairnessSimulationError,
)
from app.agents.vehicle_comparison_agent import VehicleComparisonAgent
from app.agents.vehicle_matching_agent import VehicleMatchingAgent
from app.rag.llm.groq_client import GroqClientError
from app.schemas.buyer import BuyerGroupResponse
from app.schemas.fairness import (
    FairnessBenefitAllocation,
    FairnessBenefitAllocationSet,
    FairnessEvaluationResponse,
)
from app.schemas.fairness_experiment import (
    FairnessExperimentResponse,
    FairnessExperimentScenarioResult,
)
from app.schemas.fairness_simulation import (
    FairnessSimulationRequest,
    FairnessSimulationScenarioResult,
)
from app.schemas.collective_purchase_workflow import (
    CollectivePurchaseWorkflowRequest,
    CollectivePurchaseWorkflowResponse,
)
from app.schemas.vehicle import VehicleMatchingResponse
from app.services import buyer_service, vehicle_service

if TYPE_CHECKING:
    from app.models.buyer import Buyer
    from app.models.vehicle import Vehicle


class WorkflowNotFoundError(LookupError):
    """Raised when a requested buyer or comparison vehicle does not exist."""


class WorkflowValidationError(ValueError):
    """Raised when workflow inputs cannot produce the requested full workflow."""


class WorkflowStrategyError(RuntimeError):
    """Raised when negotiation strategy generation fails."""


class CollectivePurchaseWorkflowService:
    """Compose existing in-process agents into a read-only purchase workflow."""

    def __init__(
        self,
        *,
        grouping_agent: BuyerGroupingAgent | None = None,
        matching_agent: VehicleMatchingAgent | None = None,
        comparison_agent: VehicleComparisonAgent | None = None,
        negotiation_agent: CollectiveNegotiationAgent | None = None,
        simulation_agent: FairnessSimulationAgent | None = None,
        evaluation_agent: FairnessEvaluationAgent | None = None,
        report_agent: FairnessExperimentReportAgent | None = None,
    ) -> None:
        self._grouping_agent = grouping_agent or BuyerGroupingAgent()
        self._matching_agent = matching_agent or VehicleMatchingAgent()
        self._comparison_agent = comparison_agent or VehicleComparisonAgent()
        self._negotiation_agent = negotiation_agent or CollectiveNegotiationAgent()
        self._simulation_agent = simulation_agent or FairnessSimulationAgent()
        self._evaluation_agent = evaluation_agent or FairnessEvaluationAgent()
        self._report_agent = report_agent or FairnessExperimentReportAgent()

    def run(
        self,
        db: Session,
        request: CollectivePurchaseWorkflowRequest,
    ) -> CollectivePurchaseWorkflowResponse:
        buyers = buyer_service.get_buyers(db)
        requested_buyer_ids = set(request.buyer_ids)
        buyers_by_id: dict[int, Buyer] = {}
        for buyer in buyers:
            buyer_id = getattr(buyer, "id", None)
            if buyer_id in requested_buyer_ids:
                if not isinstance(buyer_id, int) or isinstance(buyer_id, bool):
                    raise WorkflowValidationError(
                        "A selected buyer record has an invalid ID."
                    )
                if buyer_id in buyers_by_id:
                    raise WorkflowValidationError(
                        "Selected buyer record IDs must be unique."
                    )
                buyers_by_id[buyer_id] = buyer

        missing_buyer_ids = sorted(requested_buyer_ids - buyers_by_id.keys())
        if missing_buyer_ids:
            raise WorkflowNotFoundError(
                f"Buyer(s) not found: {missing_buyer_ids}"
            )
        selected_buyers = [
            buyers_by_id[buyer_id] for buyer_id in request.buyer_ids
        ]

        try:
            grouping_agent = self._grouping_agent
            if (
                grouping_agent.min_group_size != request.min_group_size
                or grouping_agent.max_group_size != request.max_group_size
            ):
                grouping_agent = BuyerGroupingAgent(
                    min_group_size=request.min_group_size,
                    max_group_size=request.max_group_size,
                )
            grouping_result = grouping_agent.group_buyers(selected_buyers)
        except (TypeError, ValueError):
            raise WorkflowValidationError(
                "Selected buyers could not be grouped from their recorded data."
            ) from None

        requested_id_set = set(request.buyer_ids)
        exact_groups = [
            item
            for item in grouping_result["groups"]
            if set(item["buyer_ids"]) == requested_id_set
            and len(item["buyer_ids"]) == len(requested_id_set)
        ]
        if len(exact_groups) != 1:
            raise WorkflowValidationError(
                "The selected buyers do not form exactly one compatible group."
            )
        try:
            buyer_group = BuyerGroupResponse.model_validate(exact_groups[0])
        except ValidationError:
            raise WorkflowValidationError(
                "The generated buyer group is invalid."
            ) from None

        vehicle_records = vehicle_service.get_vehicles_by_ids(
            db,
            request.comparison_vehicle_ids,
        )
        vehicles_by_id: dict[int, Vehicle] = {}
        for vehicle in vehicle_records:
            vehicle_id = getattr(vehicle, "id", None)
            if not isinstance(vehicle_id, int) or isinstance(vehicle_id, bool):
                raise WorkflowValidationError(
                    "A comparison vehicle record has an invalid ID."
                )
            if vehicle_id in vehicles_by_id:
                raise WorkflowValidationError(
                    "Comparison vehicle record IDs must be unique."
                )
            vehicles_by_id[vehicle_id] = vehicle

        missing_vehicle_ids = sorted(
            set(request.comparison_vehicle_ids) - vehicles_by_id.keys()
        )
        if missing_vehicle_ids:
            raise WorkflowNotFoundError(
                f"Vehicle(s) not found: {missing_vehicle_ids}"
            )
        comparison_vehicles = [
            vehicles_by_id[vehicle_id]
            for vehicle_id in request.comparison_vehicle_ids
        ]

        try:
            raw_matches = self._matching_agent.match_vehicles(
                buyer_group,
                comparison_vehicles,
            )
            vehicle_matching = self._matching_response(raw_matches)
        except (TypeError, ValueError, ValidationError):
            raise WorkflowValidationError(
                "Vehicle matching could not be completed."
            ) from None

        matched_ids = {item.vehicle_id for item in vehicle_matching.matches}
        if len(matched_ids) < 2:
            if request.selected_vehicle_id not in matched_ids:
                raise WorkflowValidationError(
                    "selected_vehicle_id must identify an eligible matched vehicle."
                )
            vehicle_comparison = None
            vehicle_comparison_status = (
                "not_available_insufficient_candidates"
            )
            eligible_candidate_ids = matched_ids
        else:
            try:
                vehicle_comparison = self._comparison_agent.compare_vehicles(
                    vehicles=comparison_vehicles,
                    vehicle_ids=request.comparison_vehicle_ids,
                    buyer_group=buyer_group,
                    criteria=request.comparison_criteria,
                    sort_by=request.comparison_sort_by,
                )
            except (TypeError, ValueError, ValidationError):
                raise WorkflowValidationError(
                    "Vehicle comparison could not be completed."
                ) from None

            comparison_eligible_ids = {
                item.vehicle_id
                for item in vehicle_comparison.comparisons
                if item.eligibility == "eligible"
            }
            eligible_candidate_ids = matched_ids.intersection(
                comparison_eligible_ids
            )
            if len(eligible_candidate_ids) < 2:
                vehicle_comparison = None
                vehicle_comparison_status = (
                    "not_available_insufficient_candidates"
                )
            else:
                vehicle_comparison_status = "available"
        if request.selected_vehicle_id not in eligible_candidate_ids:
            raise WorkflowValidationError(
                "selected_vehicle_id must identify an eligible matched vehicle."
            )
        selected_vehicle = vehicles_by_id[request.selected_vehicle_id]

        try:
            negotiation_strategy = self._negotiation_agent.generate_strategy(
                buyer_group,
                selected_vehicle,
            )
        except (BuyerGroupRejectedError, VehicleEligibilityRejectedError):
            raise WorkflowValidationError(
                "Negotiation could not validate the selected group or vehicle."
            ) from None
        except (StrategyGenerationError, GroqClientError):
            raise WorkflowStrategyError(
                "Collective negotiation strategy generation failed."
            ) from None

        simulation_request = FairnessSimulationRequest(
            buyer_ids=request.buyer_ids,
            vehicle_id=selected_vehicle.id,
            scenario=request.simulation_assumptions,
        )
        try:
            fairness_simulation = self._simulation_agent.simulate(
                buyers=selected_buyers,
                vehicle=selected_vehicle,
                request=simulation_request,
            )
        except FairnessSimulationError:
            raise WorkflowValidationError(
                "Fairness simulation assumptions or eligibility are invalid."
            ) from None

        simulation_method = {
            "individual_baseline": fairness_simulation.individual_baseline,
            "equal_allocation": fairness_simulation.equal_allocation,
            "quantity_proportional_allocation": (
                fairness_simulation.proportional_allocation
            ),
        }[request.fairness_evaluation_method]
        evaluation_allocations = FairnessBenefitAllocationSet(
            allocations=[
                FairnessBenefitAllocation(
                    buyer_id=member.buyer_id,
                    amount=member.benefit,
                    currency=fairness_simulation.assumptions.currency,
                    benefit_basis="hypothetical_group_benefit_per_buyer",
                )
                for member in simulation_method.per_buyer
            ]
        )
        try:
            fairness_evaluation = self._evaluation_agent.evaluate(
                buyers=selected_buyers,
                vehicle=selected_vehicle,
                buyer_ids=request.buyer_ids,
                hypothetical_benefit_allocations=evaluation_allocations,
            )
        except FairnessEvaluationError:
            raise WorkflowValidationError(
                "Fairness evaluation could not use the selected simulation allocation."
            ) from None
        fairness_evaluation = fairness_evaluation.model_copy(
            update={
                "benefit_allocation": (
                    fairness_evaluation.benefit_allocation.model_copy(
                        update={
                            "provenance": None,
                            "explanation": (
                                "Per-buyer hypothetical allocations were "
                                "derived from the explicitly selected "
                                "fairness simulation method; they are not "
                                "verified dealer offers or realized savings."
                            ),
                        }
                    )
                ),
                "methodology": (
                    fairness_evaluation.methodology.replace(
                        "complete caller-provided per-buyer hypothetical "
                        "allocations",
                        "complete per-buyer hypothetical allocations",
                    )
                    + " In this workflow, the selected allocation is derived "
                    "from the fairness simulation."
                ),
            }
        )
        self._validate_fairness_evaluation_consistency(
            fairness_evaluation_method=request.fairness_evaluation_method,
            simulation_result=simulation_method,
            evaluation=fairness_evaluation,
            currency=fairness_simulation.assumptions.currency,
        )

        experiment_scenario = FairnessExperimentScenarioResult(
            scenario_id="collective-purchase-workflow",
            buyer_ids=fairness_simulation.buyer_group.buyer_ids,
            normalized_assumptions=fairness_simulation.assumptions,
            simulation=fairness_simulation,
        )
        experiment = FairnessExperimentResponse(
            methodology_version="fairness-simulation-v1",
            vehicle_id=selected_vehicle.id,
            scenario_relationship="independent_alternatives_not_additive",
            scenario_results=[experiment_scenario],
        )
        research_report = self._report_agent.build_report(
            experiment,
            dataset_version="collective-purchase-workflow-v1",
            dataset_label="database_sourced_records_hypothetical_assumptions",
            dataset_description=(
                "Buyer and vehicle records were retrieved through the "
                "application database services. Currency, discount and "
                "purchase quantities are caller-supplied hypothetical "
                "assumptions, not dealer offers or purchase commitments."
            ),
        )
        report_vehicle = research_report.get("vehicle")
        if not isinstance(report_vehicle, dict):
            raise WorkflowValidationError(
                "The research report is missing its selected vehicle details."
            )
        last_verified_at = getattr(selected_vehicle, "last_verified_at", None)
        if last_verified_at is not None and not isinstance(
            last_verified_at,
            datetime,
        ):
            raise WorkflowValidationError(
                "The selected vehicle verification timestamp is invalid."
            )
        report_vehicle["last_verified_at"] = (
            last_verified_at.isoformat()
            if last_verified_at is not None
            else None
        )
        research_report["fairness_evaluation_method"] = (
            request.fairness_evaluation_method
        )
        research_report["fairness_evaluation"] = (
            fairness_evaluation.model_dump(mode="json")
        )
        research_report["provenance"] = {
            "buyer_records": "database_sourced",
            "vehicle_record": "database_sourced",
            "currency_discount_and_purchase_quantity_assumptions": (
                "caller_supplied_hypothetical"
            ),
        }

        return CollectivePurchaseWorkflowResponse(
            buyer_group=buyer_group,
            vehicle_matching=vehicle_matching,
            vehicle_comparison=vehicle_comparison,
            vehicle_comparison_status=vehicle_comparison_status,
            selected_vehicle_id=selected_vehicle.id,
            negotiation_strategy=negotiation_strategy,
            fairness_simulation=fairness_simulation,
            fairness_evaluation=fairness_evaluation,
            fairness_evaluation_method=request.fairness_evaluation_method,
            fairness_evaluation_allocation_source="fairness_simulation",
            research_report=research_report,
        )

    @staticmethod
    def _validate_fairness_evaluation_consistency(
        *,
        fairness_evaluation_method: str,
        simulation_result: FairnessSimulationScenarioResult,
        evaluation: FairnessEvaluationResponse,
        currency: str,
    ) -> None:
        allocation = evaluation.benefit_allocation
        simulation_allocations = {
            member.buyer_id: member.benefit
            for member in simulation_result.per_buyer
        }
        evaluation_allocations = {
            member.buyer_id: member.amount
            for member in allocation.member_allocations
            if member.status == "provided" and member.amount is not None
        }
        if (
            simulation_result.scenario != fairness_evaluation_method
            or allocation.status != "available"
            or allocation.missing_buyer_ids
            or allocation.currency != currency
            or allocation.benefit_basis
            != "hypothetical_group_benefit_per_buyer"
            or len(evaluation_allocations)
            != len(allocation.member_allocations)
            or len(simulation_allocations)
            != len(simulation_result.per_buyer)
            or evaluation_allocations != simulation_allocations
            or allocation.minimum != simulation_result.minimum_benefit
            or allocation.maximum != simulation_result.maximum_benefit
            or allocation.spread != simulation_result.benefit_spread
            or len(set(allocation.worst_off_buyer_ids or []))
            != len(allocation.worst_off_buyer_ids or [])
            or set(allocation.worst_off_buyer_ids or [])
            != set(simulation_result.worst_off_buyer_ids)
        ):
            raise WorkflowValidationError(
                "Fairness evaluation results do not match the selected "
                "simulation allocation."
            )

    @staticmethod
    def _matching_response(
        matches: list[dict[str, object]],
    ) -> VehicleMatchingResponse:
        try:
            return VehicleMatchingResponse(matches=matches)
        except ValidationError:
            raise WorkflowValidationError(
                "Vehicle matching returned an invalid result."
            ) from None
