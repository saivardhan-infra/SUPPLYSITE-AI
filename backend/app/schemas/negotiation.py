from datetime import datetime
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


class HypotheticalNegotiationScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_unit_price: Decimal = Field(gt=0, allow_inf_nan=False)
    currency: StrictStr = Field(pattern=r"^[A-Z]{3}$")
    price_basis: StrictStr = Field(min_length=1, max_length=64)
    assumed_quantity: StrictInt = Field(gt=0)
    assumed_discount_rate: Decimal | None = Field(
        default=None,
        gt=0,
        le=1,
        allow_inf_nan=False,
    )
    assumed_discount_per_unit: Decimal | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
    )

    @field_validator("price_basis")
    @classmethod
    def validate_price_basis(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("price_basis must not be empty")
        return value

    @model_validator(mode="after")
    def validate_discount_assumption(self) -> "HypotheticalNegotiationScenario":
        if (self.assumed_discount_rate is None) == (
            self.assumed_discount_per_unit is None
        ):
            raise ValueError(
                "Provide exactly one of assumed_discount_rate or "
                "assumed_discount_per_unit"
            )
        if (
            self.assumed_discount_per_unit is not None
            and self.assumed_discount_per_unit > self.baseline_unit_price
        ):
            raise ValueError(
                "assumed_discount_per_unit cannot exceed baseline_unit_price"
            )
        return self


class CollectiveNegotiationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_ids: list[StrictInt] = Field(min_length=2)
    vehicle_id: StrictInt = Field(gt=0)
    min_group_size: StrictInt = Field(default=2, ge=2)
    max_group_size: StrictInt = Field(default=5, ge=2)
    scenario: HypotheticalNegotiationScenario | None = None

    @model_validator(mode="after")
    def validate_negotiation_request(self) -> "CollectiveNegotiationRequest":
        if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
            raise ValueError("buyer_ids must contain only positive integers")
        if len(self.buyer_ids) != len(set(self.buyer_ids)):
            raise ValueError("buyer_ids must not contain duplicates")
        if self.max_group_size < self.min_group_size:
            raise ValueError(
                "max_group_size must be greater than or equal to min_group_size"
            )
        if not self.min_group_size <= len(self.buyer_ids) <= self.max_group_size:
            raise ValueError(
                "buyer_ids count must be within the configured group-size limits"
            )
        return self


class NegotiationVehicleFacts(BaseModel):
    vehicle_id: int
    manufacturer: str
    model: str
    variant: str | None
    model_year: int
    ex_showroom_price: Decimal
    price_basis: Literal["ex_showroom"]
    price_city: str
    currency: None = None
    source_name: str
    source_url: str
    last_verified_at: datetime | None


class NegotiationMatchingFacts(BaseModel):
    matching_reasons: list[str]
    unknown_information: list[str]


class NegotiationRecordedFacts(BaseModel):
    buyer_group: BuyerGroupResponse
    vehicle: NegotiationVehicleFacts
    matching: NegotiationMatchingFacts


class NegotiationRetrievedEvidence(BaseModel):
    chunk_id: int | str
    page_number: int = Field(ge=1)
    similarity: float = Field(allow_inf_nan=False)
    text: str = Field(min_length=1)
    evidence_scope: Literal["general_model_level_only"] = (
        "general_model_level_only"
    )


class NegotiationLeverageAssessment(BaseModel):
    status: Literal["conditional_unverified"] = "conditional_unverified"
    explanation: str


class HypotheticalSavingsEstimate(BaseModel):
    label: Literal["hypothetical_only"] = "hypothetical_only"
    calculation: str
    baseline_unit_price: Decimal
    unit_savings: Decimal
    total_savings: Decimal
    assumed_quantity: int
    currency: str
    price_basis: str
    disclaimer: str


class CollectiveNegotiationResponse(BaseModel):
    recorded_facts: NegotiationRecordedFacts
    retrieved_evidence: list[NegotiationRetrievedEvidence]
    hypothetical_assumptions: HypotheticalNegotiationScenario | None
    strategy: StrictStr
    negotiation_priorities: list[StrictStr]
    dealer_questions: list[StrictStr]
    leverage_assessment: NegotiationLeverageAssessment
    savings_estimate: HypotheticalSavingsEstimate | None

