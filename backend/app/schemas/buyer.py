from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BuyerCreate(BaseModel):
    name: str = Field(min_length=1, strip_whitespace=True)
    budget_min: Decimal = Field(gt=0)
    budget_max: Decimal = Field(gt=0)
    vehicle_type: str
    fuel_preference: str
    transmission: str
    location: str = Field(min_length=1, strip_whitespace=True)

    @model_validator(mode="after")
    def validate_budget_range(self) -> "BuyerCreate":
        if self.budget_min > self.budget_max:
            raise ValueError("budget_min must not exceed budget_max")
        return self


class BuyerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    budget_min: Decimal
    budget_max: Decimal
    vehicle_type: str
    fuel_preference: str
    transmission: str
    location: str
    created_at: datetime


class BuyerProfileResponse(BaseModel):
    buyer_id: int
    buyer_name: str
    budget_min: Decimal
    budget_max: Decimal
    vehicle_type: str | None
    fuel_preference: str | None
    transmission: str | None
    location: str | None
    known_preferences: dict[str, Decimal | str]
    missing_information: list[str]
    profile_summary: str
    clarifying_questions: list[str]


class BuyerGroupingRequest(BaseModel):
    min_group_size: int = Field(default=2, ge=2)
    max_group_size: int = Field(default=5, ge=2)

    @model_validator(mode="after")
    def validate_group_size_range(self) -> "BuyerGroupingRequest":
        if self.max_group_size < self.min_group_size:
            raise ValueError(
                "max_group_size must be greater than or equal to min_group_size"
            )
        return self


class BuyerGroupingValueGroup(BaseModel):
    normalized_value: str
    buyer_ids: list[int]
    original_values: list[str]


class BuyerGroupingCompatibilityDetails(BaseModel):
    matching: list[BuyerGroupingValueGroup]
    differing: list[BuyerGroupingValueGroup]
    observed_values: list[BuyerGroupingValueGroup]
    unknown_buyer_ids: list[int]


class BuyerPreferenceCompatibility(BaseModel):
    vehicle_type: BuyerGroupingCompatibilityDetails
    fuel_preference: BuyerGroupingCompatibilityDetails
    transmission: BuyerGroupingCompatibilityDetails


class BuyerLocationCompatibility(BaseModel):
    matching: list[BuyerGroupingValueGroup]
    differing: list[BuyerGroupingValueGroup]
    observed_values: list[BuyerGroupingValueGroup]
    unknown_buyer_ids: list[int]


class BuyerGroupResponse(BaseModel):
    group_id: str
    buyer_ids: list[int]
    member_count: int
    common_budget_min: Decimal
    common_budget_max: Decimal
    preference_compatibility: BuyerPreferenceCompatibility
    location_compatibility: BuyerLocationCompatibility
    explanation: str
    unresolved_unknowns: list[str]


class BuyerUngroupedResponse(BaseModel):
    buyer_id: int
    reason: str


class BuyerGroupingResponse(BaseModel):
    groups: list[BuyerGroupResponse]
    ungrouped_buyers: list[BuyerUngroupedResponse]
