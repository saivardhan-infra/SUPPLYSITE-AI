from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from .buyer import BuyerGroupResponse
from .fairness import FairnessEvaluationResponse
from .fairness_simulation import (
    FairnessSimulationAssumptions,
    FairnessSimulationResponse,
)
from .negotiation import CollectiveNegotiationResponse
from .vehicle import (
    VehicleComparisonCriterion,
    VehicleComparisonResponse,
    VehicleMatchingResponse,
)

FairnessEvaluationMethod = Literal[
    "individual_baseline",
    "equal_allocation",
    "quantity_proportional_allocation",
]


class CollectivePurchaseWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_ids: list[StrictInt] = Field(min_length=2, max_length=5)
    min_group_size: StrictInt = Field(default=2, ge=2, le=5)
    max_group_size: StrictInt = Field(default=5, ge=2, le=5)
    comparison_vehicle_ids: list[StrictInt] = Field(min_length=1)
    selected_vehicle_id: StrictInt = Field(gt=0)
    comparison_criteria: list[VehicleComparisonCriterion] = Field(
        default_factory=lambda: [
            "ex_showroom_price",
            "mileage",
            "safety",
        ],
        min_length=1,
    )
    comparison_sort_by: Literal["pareto", "vehicle_id"] = "pareto"
    simulation_assumptions: FairnessSimulationAssumptions
    fairness_evaluation_method: FairnessEvaluationMethod

    @model_validator(mode="after")
    def validate_workflow_request(self) -> "CollectivePurchaseWorkflowRequest":
        if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
            raise ValueError("buyer_ids must contain only positive integers")
        if len(self.buyer_ids) != len(set(self.buyer_ids)):
            raise ValueError("buyer_ids must not contain duplicates")
        if not self.min_group_size <= len(self.buyer_ids) <= self.max_group_size:
            raise ValueError(
                "buyer_ids count must be within the configured group-size limits"
            )

        if any(vehicle_id <= 0 for vehicle_id in self.comparison_vehicle_ids):
            raise ValueError(
                "comparison_vehicle_ids must contain only positive integers"
            )
        if len(self.comparison_vehicle_ids) != len(
            set(self.comparison_vehicle_ids)
        ):
            raise ValueError("comparison_vehicle_ids must not contain duplicates")
        if self.selected_vehicle_id not in self.comparison_vehicle_ids:
            raise ValueError(
                "selected_vehicle_id must be in comparison_vehicle_ids"
            )
        if len(self.comparison_criteria) != len(set(self.comparison_criteria)):
            raise ValueError("comparison_criteria must not contain duplicates")

        quantity_buyer_ids = {
            item.buyer_id
            for item in self.simulation_assumptions.assumed_purchase_quantities
        }
        if quantity_buyer_ids != set(self.buyer_ids):
            raise ValueError(
                "Simulation quantities must be supplied for every selected "
                "buyer and no other buyer."
            )
        return self


class CollectivePurchaseWorkflowResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_group: BuyerGroupResponse
    vehicle_matching: VehicleMatchingResponse
    vehicle_comparison: VehicleComparisonResponse | None
    vehicle_comparison_status: Literal[
        "available",
        "not_available_insufficient_candidates",
    ]
    selected_vehicle_id: int
    negotiation_strategy: CollectiveNegotiationResponse
    fairness_simulation: FairnessSimulationResponse
    fairness_evaluation: FairnessEvaluationResponse
    fairness_evaluation_method: FairnessEvaluationMethod
    fairness_evaluation_allocation_source: Literal["fairness_simulation"]
    research_report: dict[str, object]
