from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from .buyer import BuyerGroupResponse
from .fairness import FairnessVehicleFacts


class FairnessSimulationPurchaseQuantity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_id: StrictInt = Field(gt=0)
    quantity: StrictInt = Field(gt=0)


class FairnessSimulationAssumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: StrictStr = Field(pattern=r"^[A-Z]{3}$")
    currency_decimal_places: StrictInt = Field(ge=0, le=6)
    assumed_purchase_quantities: list[FairnessSimulationPurchaseQuantity] = Field(
        min_length=2
    )
    assumed_discount_rate: Decimal | None = Field(
        default=None,
        ge=0,
        le=1,
        allow_inf_nan=False,
    )
    assumed_discount_per_vehicle: Decimal | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )

    @field_validator("assumed_discount_rate", "assumed_discount_per_vehicle", mode="before")
    @classmethod
    def reject_boolean_discounts(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("discount assumptions must be decimal values")
        return value

    @model_validator(mode="after")
    def validate_assumptions(self) -> "FairnessSimulationAssumptions":
        if (self.assumed_discount_rate is None) == (
            self.assumed_discount_per_vehicle is None
        ):
            raise ValueError(
                "Provide exactly one discount rate or per-vehicle discount."
            )
        buyer_ids = [
            item.buyer_id for item in self.assumed_purchase_quantities
        ]
        if len(buyer_ids) != len(set(buyer_ids)):
            raise ValueError("Purchase quantity buyer IDs must be unique.")
        return self


class FairnessSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_ids: list[StrictInt] = Field(min_length=2)
    vehicle_id: StrictInt = Field(gt=0)
    scenario: FairnessSimulationAssumptions

    @model_validator(mode="after")
    def validate_request(self) -> "FairnessSimulationRequest":
        if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
            raise ValueError("buyer_ids must contain only positive integers")
        if len(self.buyer_ids) != len(set(self.buyer_ids)):
            raise ValueError("buyer_ids must not contain duplicates")
        quantity_buyer_ids = {
            item.buyer_id for item in self.scenario.assumed_purchase_quantities
        }
        if quantity_buyer_ids != set(self.buyer_ids):
            raise ValueError(
                "Purchase quantities must be supplied for every selected buyer "
                "and no other buyer."
            )
        return self


class FairnessSimulationBuyerBenefit(BaseModel):
    buyer_id: int
    assumed_purchase_quantity: int
    individual_baseline_spend: Decimal
    benefit: Decimal
    difference_from_individual_baseline: Decimal


class FairnessSimulationScenarioResult(BaseModel):
    scenario: Literal[
        "individual_baseline",
        "equal_allocation",
        "quantity_proportional_allocation",
    ]
    label: Literal["hypothetical_simulation_not_a_dealer_offer"]
    total_hypothetical_group_discount: Decimal
    average_benefit: Decimal
    minimum_benefit: Decimal
    maximum_benefit: Decimal
    benefit_spread: Decimal
    equality_metric: Literal["absolute_allocation_spread"]
    equality_explanation: str
    worst_off_buyer_ids: list[int]
    per_buyer: list[FairnessSimulationBuyerBenefit]
    total_difference_from_individual_baseline: Decimal
    per_buyer_difference_from_individual_baseline: list[
        FairnessSimulationBuyerBenefit
    ]
    rounding_policy: str


class FairnessSimulationEligibility(BaseModel):
    status: Literal["eligible"]
    matching_reasons: list[str]
    unknown_information: list[str]


class FairnessSimulationResponse(BaseModel):
    buyer_group: BuyerGroupResponse
    vehicle: FairnessVehicleFacts
    eligibility: FairnessSimulationEligibility
    assumptions: FairnessSimulationAssumptions
    currency_status: Literal["caller_assumed_unverified"]
    individual_baseline: FairnessSimulationScenarioResult
    equal_allocation: FairnessSimulationScenarioResult
    proportional_allocation: FairnessSimulationScenarioResult
    methodology: str
    limitations: list[str]
