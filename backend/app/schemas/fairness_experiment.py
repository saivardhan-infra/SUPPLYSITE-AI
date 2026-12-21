from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    model_validator,
)

from .fairness_simulation import (
    FairnessSimulationAssumptions,
    FairnessSimulationResponse,
)


class FairnessExperimentScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: StrictStr = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    buyer_ids: list[StrictInt] = Field(min_length=2, max_length=5)
    assumptions: FairnessSimulationAssumptions

    @model_validator(mode="after")
    def validate_scenario(self) -> "FairnessExperimentScenarioRequest":
        if any(buyer_id <= 0 for buyer_id in self.buyer_ids):
            raise ValueError("buyer_ids must contain only positive integers")
        if len(self.buyer_ids) != len(set(self.buyer_ids)):
            raise ValueError("buyer_ids must not contain duplicates")

        quantity_buyer_ids = {
            item.buyer_id
            for item in self.assumptions.assumed_purchase_quantities
        }
        if quantity_buyer_ids != set(self.buyer_ids):
            raise ValueError(
                "Purchase quantities must be supplied for every selected "
                "buyer and no other buyer."
            )
        return self


class FairnessExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_id: StrictInt = Field(gt=0)
    scenarios: list[FairnessExperimentScenarioRequest] = Field(min_length=2)

    @model_validator(mode="after")
    def validate_experiment(self) -> "FairnessExperimentRequest":
        scenario_ids = [
            scenario.scenario_id.casefold() for scenario in self.scenarios
        ]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("scenario_id values must be unique")

        currencies = {
            scenario.assumptions.currency for scenario in self.scenarios
        }
        decimal_places = {
            scenario.assumptions.currency_decimal_places
            for scenario in self.scenarios
        }
        if len(currencies) != 1 or len(decimal_places) != 1:
            raise ValueError(
                "All scenarios in one experiment must use the same currency "
                "and currency_decimal_places."
            )
        return self


class FairnessExperimentScenarioResult(BaseModel):
    scenario_id: StrictStr
    buyer_ids: list[int]
    normalized_assumptions: FairnessSimulationAssumptions
    simulation: FairnessSimulationResponse


class FairnessExperimentResponse(BaseModel):
    methodology_version: Literal["fairness-simulation-v1"]
    vehicle_id: int
    scenario_relationship: Literal["independent_alternatives_not_additive"]
    scenario_results: list[FairnessExperimentScenarioResult]
