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


class FairnessBenefitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_id: StrictInt = Field(gt=0)
    amount: Decimal = Field(ge=0, allow_inf_nan=False)
    currency: StrictStr = Field(pattern=r"^[A-Z]{3}$")
    benefit_basis: StrictStr = Field(min_length=1, max_length=64)

    @field_validator("amount", mode="before")
    @classmethod
    def reject_boolean_amount(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("amount must be a decimal amount")
        return value

    @field_validator("benefit_basis")
    @classmethod
    def normalize_benefit_basis(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("benefit_basis must not be empty")
        return value


class FairnessBenefitAllocationSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allocations: list[FairnessBenefitAllocation] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_allocations(self) -> "FairnessBenefitAllocationSet":
        buyer_ids = [allocation.buyer_id for allocation in self.allocations]
        if len(buyer_ids) != len(set(buyer_ids)):
            raise ValueError("benefit allocation buyer IDs must be unique")

        currencies = {allocation.currency for allocation in self.allocations}
        if len(currencies) > 1:
            raise ValueError("benefit allocations must use the same currency")

        bases = {
            allocation.benefit_basis.casefold()
            for allocation in self.allocations
        }
        if len(bases) > 1:
            raise ValueError("benefit allocations must use the same benefit basis")
        return self


class FairnessEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_ids: list[StrictInt] = Field(min_length=2)
    vehicle_id: StrictInt = Field(gt=0)
    hypothetical_benefit_allocations: FairnessBenefitAllocationSet | None = None

    @model_validator(mode="after")
    def validate_buyer_ids(self) -> "FairnessEvaluationRequest":
        if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
            raise ValueError("buyer_ids must contain only positive integers")
        if len(self.buyer_ids) != len(set(self.buyer_ids)):
            raise ValueError("buyer_ids must not contain duplicates")
        return self


class FairnessVehicleFacts(BaseModel):
    vehicle_id: int
    manufacturer: str
    model: str
    variant: str | None
    ex_showroom_price: Decimal
    price_basis: Literal["ex_showroom"] = "ex_showroom"
    price_city: str
    currency: None = None
    vehicle_type: str | None
    fuel_type: str | None
    transmission: str | None
    source_name: str
    source_url: str


class FairnessBudgetIndicator(BaseModel):
    buyer_id: int
    buyer_budget_max: Decimal | None
    ex_showroom_budget_ratio: Decimal | None
    status: Literal["available", "missing", "invalid"]
    explanation: str


class FairnessPreferenceCriterion(BaseModel):
    criterion: Literal["vehicle_type", "fuel_preference", "transmission"]
    buyer_value: str | None
    vehicle_value: str | None
    status: Literal["satisfied", "mismatch", "unknown"]
    explanation: str


class FairnessBuyerPreferences(BaseModel):
    buyer_id: int
    criteria: list[FairnessPreferenceCriterion]


class FairnessMemberBenefit(BaseModel):
    buyer_id: int
    amount: Decimal | None
    status: Literal["provided", "missing"]


class FairnessBenefitEvaluation(BaseModel):
    status: Literal["not_provided", "incomplete", "available"]
    provenance: Literal["caller_provided_hypothetical_unverified"] | None
    currency: str | None
    benefit_basis: str | None
    member_allocations: list[FairnessMemberBenefit]
    minimum: Decimal | None
    maximum: Decimal | None
    spread: Decimal | None
    worst_off_buyer_ids: list[int] | None
    missing_buyer_ids: list[int]
    explanation: str


class FairnessEvaluationResponse(BaseModel):
    buyer_group: BuyerGroupResponse
    vehicle: FairnessVehicleFacts
    budget_burden: list[FairnessBudgetIndicator]
    preference_satisfaction: list[FairnessBuyerPreferences]
    benefit_allocation: FairnessBenefitEvaluation
    missing_information: list[str]
    methodology: str
