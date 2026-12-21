from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StrictInt,
    TypeAdapter,
    field_validator,
    model_validator,
)

_HTTP_URL_ADAPTER = TypeAdapter(HttpUrl)
_MIN_MODEL_YEAR = 1886
_MAX_MODEL_YEAR = date.today().year + 1
_REQUIRED_UPDATE_FIELDS = frozenset(
    {
        "manufacturer",
        "model",
        "model_year",
        "ex_showroom_price",
        "price_city",
        "vehicle_type",
        "fuel_type",
        "transmission",
        "source_name",
        "source_url",
    }
)


def _validate_source_url(value: str) -> str:
    if value != value.strip():
        raise ValueError("source_url must not contain surrounding whitespace")
    _HTTP_URL_ADAPTER.validate_python(value)
    return value


def _validate_safety_rating(
    rating: Decimal | None,
    rating_max: Decimal | None,
) -> None:
    if rating is not None and rating_max is not None and rating > rating_max:
        raise ValueError("safety_rating cannot exceed safety_rating_max")


class VehicleCreate(BaseModel):
    manufacturer: str = Field(min_length=1)
    model: str = Field(min_length=1)
    variant: str | None = None
    model_year: int = Field(ge=_MIN_MODEL_YEAR, le=_MAX_MODEL_YEAR)
    ex_showroom_price: Decimal = Field(gt=0, allow_inf_nan=False)
    price_city: str = Field(min_length=1)
    vehicle_type: str = Field(min_length=1)
    fuel_type: str = Field(min_length=1)
    transmission: str = Field(min_length=1)
    claimed_mileage: Decimal | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
    )
    mileage_unit: str | None = None
    safety_rating: Decimal | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    safety_rating_max: Decimal | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    safety_rating_system: str | None = None
    source_name: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    last_verified_at: datetime | None = None

    @field_validator(
        "manufacturer",
        "model",
        "price_city",
        "vehicle_type",
        "fuel_type",
        "transmission",
        "source_name",
    )
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Required text fields cannot be empty")
        return value

    @model_validator(mode="after")
    def validate_rating_range(self) -> "VehicleCreate":
        _validate_safety_rating(self.safety_rating, self.safety_rating_max)
        return self

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        return _validate_source_url(value)


class VehicleUpdate(BaseModel):
    manufacturer: str | None = Field(default=None, min_length=1)
    model: str | None = Field(default=None, min_length=1)
    variant: str | None = None
    model_year: int | None = Field(
        default=None,
        ge=_MIN_MODEL_YEAR,
        le=_MAX_MODEL_YEAR,
    )
    ex_showroom_price: Decimal | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
    )
    price_city: str | None = Field(default=None, min_length=1)
    vehicle_type: str | None = Field(
        default=None,
        min_length=1,
    )
    fuel_type: str | None = Field(default=None, min_length=1)
    transmission: str | None = Field(
        default=None,
        min_length=1,
    )
    claimed_mileage: Decimal | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
    )
    mileage_unit: str | None = None
    safety_rating: Decimal | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    safety_rating_max: Decimal | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    safety_rating_system: str | None = None
    source_name: str | None = Field(default=None, min_length=1)
    source_url: str | None = Field(default=None, min_length=1)
    last_verified_at: datetime | None = None

    @field_validator(
        "manufacturer",
        "model",
        "price_city",
        "vehicle_type",
        "fuel_type",
        "transmission",
        "source_name",
    )
    @classmethod
    def validate_required_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Required text fields cannot be empty")
        return value

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_source_url(value)

    @model_validator(mode="after")
    def validate_update(self) -> "VehicleUpdate":
        for field_name in _REQUIRED_UPDATE_FIELDS & self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        _validate_safety_rating(self.safety_rating, self.safety_rating_max)
        return self


class VehicleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    manufacturer: str
    model: str
    variant: str | None
    model_year: int
    ex_showroom_price: Decimal
    price_city: str
    vehicle_type: str
    fuel_type: str
    transmission: str
    claimed_mileage: Decimal | None
    mileage_unit: str | None
    safety_rating: Decimal | None
    safety_rating_max: Decimal | None
    safety_rating_system: str | None
    source_name: str
    source_url: str
    last_verified_at: datetime | None
    created_at: datetime


class VehicleMatchingRequest(BaseModel):
    buyer_ids: list[StrictInt] = Field(min_length=1)
    min_group_size: StrictInt = Field(default=2, ge=2)
    max_group_size: StrictInt = Field(default=5, ge=2)

    @model_validator(mode="after")
    def validate_group_request(self) -> "VehicleMatchingRequest":
        if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
            raise ValueError("buyer_ids must contain only positive integers")
        if len(self.buyer_ids) != len(set(self.buyer_ids)):
            raise ValueError("buyer_ids must not contain duplicates")
        if self.max_group_size < self.min_group_size:
            raise ValueError(
                "max_group_size must be greater than or equal to min_group_size"
            )
        return self


class VehicleMatchResponse(BaseModel):
    vehicle_id: int
    manufacturer: str
    model: str
    variant: str | None
    model_year: int
    ex_showroom_price: Decimal
    price_basis: Literal["ex_showroom"]
    match_score: int
    matching_reasons: list[str]
    unknown_information: list[str]


class VehicleMatchingResponse(BaseModel):
    matches: list[VehicleMatchResponse]


VehicleComparisonCriterion = Literal[
    "ex_showroom_price",
    "mileage",
    "safety",
    "model_year",
]


class VehicleComparisonRequest(BaseModel):
    vehicle_ids: list[StrictInt] = Field(min_length=2)
    buyer_ids: list[StrictInt] | None = None
    criteria: list[VehicleComparisonCriterion] = Field(
        default_factory=lambda: [
            "ex_showroom_price",
            "mileage",
            "safety",
        ],
        min_length=1,
    )
    sort_by: Literal["pareto", "vehicle_id"] = "pareto"
    min_group_size: StrictInt = Field(default=2, ge=2)
    max_group_size: StrictInt = Field(default=5, ge=2)

    @model_validator(mode="after")
    def validate_comparison_request(self) -> "VehicleComparisonRequest":
        if any(vehicle_id <= 0 for vehicle_id in self.vehicle_ids):
            raise ValueError("vehicle_ids must contain only positive integers")
        if len(self.vehicle_ids) != len(set(self.vehicle_ids)):
            raise ValueError("vehicle_ids must not contain duplicates")
        if self.buyer_ids is not None:
            if len(self.buyer_ids) < 2:
                raise ValueError("buyer_ids must contain at least two IDs")
            if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
                raise ValueError("buyer_ids must contain only positive integers")
            if len(self.buyer_ids) != len(set(self.buyer_ids)):
                raise ValueError("buyer_ids must not contain duplicates")
        if len(self.criteria) != len(set(self.criteria)):
            raise ValueError("criteria must not contain duplicates")
        if self.max_group_size < self.min_group_size:
            raise ValueError(
                "max_group_size must be greater than or equal to min_group_size"
            )
        return self


class VehicleComparisonCriterionResult(BaseModel):
    criterion: VehicleComparisonCriterion
    status: Literal["available", "missing", "incomparable", "not_requested"]
    value: Decimal | int | None
    unit: str | None
    explanation: str


class VehicleComparisonItem(BaseModel):
    vehicle_id: int
    manufacturer: str
    model: str
    variant: str | None
    model_year: int
    ex_showroom_price: Decimal
    price_city: str
    eligibility: Literal["eligible", "ineligible", "unverified"]
    eligibility_reasons: list[str]
    criterion_results: list[VehicleComparisonCriterionResult]
    pareto_optimal: bool


class VehicleComparisonResponse(BaseModel):
    comparisons: list[VehicleComparisonItem]
    pareto_optimal_vehicle_ids: list[int]
    methodology: str
