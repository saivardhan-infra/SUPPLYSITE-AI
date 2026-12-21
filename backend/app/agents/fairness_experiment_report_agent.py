"""Build deterministic research reports from existing fairness experiment results."""

from __future__ import annotations

from ..schemas.fairness_experiment import (
    FairnessExperimentResponse,
    FairnessExperimentScenarioResult,
)
from ..schemas.fairness_simulation import FairnessSimulationScenarioResult


class FairnessExperimentReportAgent:
    """Reshape experiment outputs into a report without recalculating benefits."""

    def build_report(
        self,
        experiment: FairnessExperimentResponse,
        *,
        dataset_version: str,
        dataset_label: str,
        dataset_description: str,
    ) -> dict[str, object]:
        scenario_results = sorted(
            experiment.scenario_results,
            key=lambda result: result.scenario_id,
        )
        if not scenario_results:
            raise ValueError("An experiment report requires scenario results.")

        first_simulation = scenario_results[0].simulation
        vehicle = first_simulation.vehicle
        return {
            "report_version": "fairness-experiment-report-v1",
            "dataset": {
                "version": dataset_version,
                "label": dataset_label,
                "description": dataset_description,
            },
            "methodology_version": experiment.methodology_version,
            "scenario_relationship": experiment.scenario_relationship,
            "vehicle": {
                "vehicle_id": vehicle.vehicle_id,
                "manufacturer": vehicle.manufacturer,
                "model": vehicle.model,
                "variant": vehicle.variant,
                "ex_showroom_price": str(vehicle.ex_showroom_price),
                "price_basis": vehicle.price_basis,
                "price_city": vehicle.price_city,
                "currency": vehicle.currency,
                "vehicle_type": vehicle.vehicle_type,
                "fuel_type": vehicle.fuel_type,
                "transmission": vehicle.transmission,
                "source_name": vehicle.source_name,
                "source_url": vehicle.source_url,
            },
            "methodology": first_simulation.methodology,
            "limitations": list(first_simulation.limitations),
            "scenarios": [
                self._scenario_report(result)
                for result in scenario_results
            ],
        }

    @classmethod
    def _scenario_report(
        cls,
        result: FairnessExperimentScenarioResult,
    ) -> dict[str, object]:
        simulation = result.simulation
        assumptions = result.normalized_assumptions
        return {
            "scenario_id": result.scenario_id,
            "buyer_ids": list(result.buyer_ids),
            "group_size": simulation.buyer_group.member_count,
            "currency": assumptions.currency,
            "currency_status": simulation.currency_status,
            "currency_decimal_places": assumptions.currency_decimal_places,
            "discount_assumption": {
                "assumed_discount_rate": (
                    str(assumptions.assumed_discount_rate)
                    if assumptions.assumed_discount_rate is not None
                    else None
                ),
                "assumed_discount_per_vehicle": (
                    str(assumptions.assumed_discount_per_vehicle)
                    if assumptions.assumed_discount_per_vehicle is not None
                    else None
                ),
                "label": "hypothetical_not_a_dealer_offer",
            },
            "purchase_quantities": [
                {
                    "buyer_id": item.buyer_id,
                    "quantity": item.quantity,
                }
                for item in assumptions.assumed_purchase_quantities
            ],
            "methods": {
                "individual_baseline": cls._method_report(
                    simulation.individual_baseline
                ),
                "equal_allocation": cls._method_report(
                    simulation.equal_allocation
                ),
                "quantity_proportional_allocation": cls._method_report(
                    simulation.proportional_allocation
                ),
            },
            "methodology": simulation.methodology,
            "limitations": list(simulation.limitations),
        }

    @staticmethod
    def _method_report(
        result: FairnessSimulationScenarioResult,
    ) -> dict[str, object]:
        return {
            "scenario": result.scenario,
            "label": result.label,
            "total_benefit": str(result.total_hypothetical_group_discount),
            "average_benefit": str(result.average_benefit),
            "minimum_benefit": str(result.minimum_benefit),
            "maximum_benefit": str(result.maximum_benefit),
            "benefit_spread": str(result.benefit_spread),
            "worst_off_buyer_ids": list(result.worst_off_buyer_ids),
            "per_buyer_benefits": [
                {
                    "buyer_id": item.buyer_id,
                    "assumed_purchase_quantity": item.assumed_purchase_quantity,
                    "individual_baseline_spend": str(
                        item.individual_baseline_spend
                    ),
                    "benefit": str(item.benefit),
                    "difference_from_individual_baseline": str(
                        item.difference_from_individual_baseline
                    ),
                }
                for item in result.per_buyer
            ],
            "total_difference_from_individual_baseline": str(
                result.total_difference_from_individual_baseline
            ),
            "equality_metric": result.equality_metric,
            "equality_explanation": result.equality_explanation,
            "rounding_policy": result.rounding_policy,
        }
