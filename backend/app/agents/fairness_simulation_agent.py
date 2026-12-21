"""Deterministic hypothetical fairness simulations for group purchases."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import (
    ROUND_HALF_UP,
    Decimal,
    InvalidOperation,
    localcontext,
)
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ..schemas.buyer import BuyerGroupResponse
from ..schemas.fairness import FairnessVehicleFacts
from ..schemas.fairness_simulation import (
    FairnessSimulationAssumptions,
    FairnessSimulationBuyerBenefit,
    FairnessSimulationEligibility,
    FairnessSimulationRequest,
    FairnessSimulationResponse,
    FairnessSimulationScenarioResult,
)
from .buyer_grouping_agent import BuyerGroupingAgent
from .vehicle_matching_agent import VehicleMatchingAgent

if TYPE_CHECKING:
    from ..models.buyer import Buyer
    from ..models.vehicle import Vehicle


_HYPOTHETICAL_LABEL = "hypothetical_simulation_not_a_dealer_offer"
_EQUALITY_EXPLANATION = (
    "Absolute allocation spread is maximum benefit minus minimum benefit; "
    "zero means equal allocations and a larger spread means greater "
    "difference in simulated benefits. It is not an aggregate fairness score."
)
_METHODOLOGY = (
    "The individual baseline applies zero group discount. The equal scenario "
    "divides the hypothetical group discount equally among all eligible group "
    "members. The proportional scenario allocates benefits in proportion to "
    "each member's explicitly assumed purchase quantity. Currency precision "
    "uses ROUND_HALF_UP for the group total, then the largest-remainder method "
    "for member allocations; equal remainders are ordered by buyer ID."
)
_LIMITATIONS = [
    "All discounts and purchase quantities are hypothetical assumptions, not "
    "dealer offers or purchase commitments.",
    "The vehicle price basis is ex-showroom only; on-road costs and affordability "
    "are not assessed.",
    "The currency is caller-assumed and is not verified against the recorded "
    "vehicle price or buyer budgets.",
    "No aggregate fairness score is calculated.",
]


class FairnessSimulationError(ValueError):
    """Raised when simulation assumptions or eligible records are invalid."""


class FairnessSimulationAgent:
    """Compare zero-discount individual buying with two group allocations."""

    def simulate(
        self,
        buyers: Iterable[Buyer],
        vehicle: Vehicle,
        request: FairnessSimulationRequest,
    ) -> FairnessSimulationResponse:
        validated_request = self._validate_request(request)
        selected_buyers = self._validate_buyer_records(
            buyers,
            validated_request.buyer_ids,
        )
        buyer_group = self._build_group(selected_buyers)
        matching = self._check_vehicle_eligibility(buyer_group, vehicle)
        vehicle_facts = self._vehicle_facts(vehicle)
        quantities = {
            item.buyer_id: item.quantity
            for item in validated_request.scenario.assumed_purchase_quantities
        }
        sorted_buyer_ids = sorted(buyer_group.buyer_ids)

        price = vehicle_facts.ex_showroom_price
        assumptions = validated_request.scenario.model_copy(
            update={
                "assumed_purchase_quantities": sorted(
                    validated_request.scenario.assumed_purchase_quantities,
                    key=lambda item: item.buyer_id,
                )
            }
        )
        quantum = Decimal(1).scaleb(-assumptions.currency_decimal_places)
        self._validate_currency_precision(price, quantum, "ex-showroom price")
        unit_discount = self._unit_discount(price, assumptions)
        if assumptions.assumed_discount_per_vehicle is not None:
            self._validate_currency_precision(
                unit_discount,
                quantum,
                "per-vehicle discount",
            )
        total_quantity = sum(quantities.values())
        total_discount = self._total_discount(
            price,
            unit_discount,
            total_quantity,
            quantum,
        )
        total_minor_units = self._minor_units(
            total_discount,
            assumptions.currency_decimal_places,
        )
        baseline_total_spend = self._multiply_by_integer(price, total_quantity)
        if total_discount > baseline_total_spend:
            raise FairnessSimulationError(
                "Hypothetical group discount cannot exceed total ex-showroom spend."
            )

        individual_benefits = {buyer_id: 0 for buyer_id in sorted_buyer_ids}
        equal_minor_units = self._equal_allocation(
            total_minor_units,
            sorted_buyer_ids,
        )
        proportional_minor_units = self._quantity_proportional_allocation(
            total_minor_units,
            quantities,
            sorted_buyer_ids,
        )
        individual_baseline = self._scenario_result(
            scenario="individual_baseline",
            buyer_ids=sorted_buyer_ids,
            quantities=quantities,
            price=price,
            benefits=individual_benefits,
            currency_decimal_places=assumptions.currency_decimal_places,
            total_discount_minor_units=0,
            total_difference_minor_units=0,
        )
        equal_allocation = self._scenario_result(
            scenario="equal_allocation",
            buyer_ids=sorted_buyer_ids,
            quantities=quantities,
            price=price,
            benefits=equal_minor_units,
            currency_decimal_places=assumptions.currency_decimal_places,
            total_discount_minor_units=total_minor_units,
            total_difference_minor_units=total_minor_units,
        )
        proportional_allocation = self._scenario_result(
            scenario="quantity_proportional_allocation",
            buyer_ids=sorted_buyer_ids,
            quantities=quantities,
            price=price,
            benefits=proportional_minor_units,
            currency_decimal_places=assumptions.currency_decimal_places,
            total_discount_minor_units=total_minor_units,
            total_difference_minor_units=total_minor_units,
        )

        return FairnessSimulationResponse(
            buyer_group=buyer_group,
            vehicle=vehicle_facts,
            eligibility=FairnessSimulationEligibility(
                status="eligible",
                matching_reasons=matching["matching_reasons"],
                unknown_information=matching["unknown_information"],
            ),
            assumptions=assumptions,
            currency_status="caller_assumed_unverified",
            individual_baseline=individual_baseline,
            equal_allocation=equal_allocation,
            proportional_allocation=proportional_allocation,
            methodology=_METHODOLOGY,
            limitations=list(_LIMITATIONS),
        )

    @staticmethod
    def _validate_request(
        request: FairnessSimulationRequest,
    ) -> FairnessSimulationRequest:
        try:
            data = request.model_dump(mode="python")
            return FairnessSimulationRequest.model_validate(data)
        except (AttributeError, TypeError, ValueError, ValidationError):
            raise FairnessSimulationError(
                "Simulation request assumptions are invalid."
            ) from None

    @staticmethod
    def _validate_buyer_records(
        buyers: Iterable[Buyer],
        requested_ids: list[int],
    ) -> list[Buyer]:
        try:
            records = list(buyers)
        except TypeError:
            raise FairnessSimulationError("Buyer records are invalid.") from None
        records_by_id = {}
        for buyer in records:
            buyer_id = getattr(buyer, "id", None)
            if not isinstance(buyer_id, int) or isinstance(buyer_id, bool):
                raise FairnessSimulationError(
                    "Buyer records must have integer IDs."
                )
            if buyer_id in records_by_id:
                raise FairnessSimulationError("Buyer record IDs must be unique.")
            records_by_id[buyer_id] = buyer
        if set(records_by_id) != set(requested_ids):
            raise FairnessSimulationError(
                "Resolved buyer records must exactly match buyer_ids."
            )
        return [records_by_id[buyer_id] for buyer_id in requested_ids]

    @staticmethod
    def _build_group(buyers: list[Buyer]) -> BuyerGroupResponse:
        try:
            result = BuyerGroupingAgent(
                min_group_size=2,
                max_group_size=max(2, len(buyers)),
            ).group_buyers(buyers)
        except (TypeError, ValueError):
            raise FairnessSimulationError(
                "Selected buyers could not be grouped from their recorded data."
            ) from None

        requested_ids = {buyer.id for buyer in buyers}
        exact_groups = [
            group
            for group in result["groups"]
            if len(group["buyer_ids"]) == len(requested_ids)
            and set(group["buyer_ids"]) == requested_ids
        ]
        if len(exact_groups) != 1:
            raise FairnessSimulationError(
                "The selected buyers do not form exactly one compatible group."
            )
        try:
            return BuyerGroupResponse.model_validate(exact_groups[0])
        except ValidationError:
            raise FairnessSimulationError(
                "The generated buyer group is invalid."
            ) from None

    @staticmethod
    def _check_vehicle_eligibility(
        buyer_group: BuyerGroupResponse,
        vehicle: Vehicle,
    ) -> dict:
        try:
            matches = VehicleMatchingAgent().match_vehicles(
                buyer_group,
                [vehicle],
            )
        except (TypeError, ValueError):
            raise FairnessSimulationError(
                "Vehicle eligibility could not be verified from recorded data."
            ) from None
        if (
            len(matches) != 1
            or matches[0]["vehicle_id"] != getattr(vehicle, "id", None)
        ):
            raise FairnessSimulationError(
                "The vehicle is not eligible for the complete selected group."
            )
        return matches[0]

    @staticmethod
    def _decimal_price(value: object) -> Decimal:
        if isinstance(value, (bool, float)):
            raise FairnessSimulationError("Vehicle ex-showroom price is invalid.")
        try:
            price = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise FairnessSimulationError(
                "Vehicle ex-showroom price is invalid."
            ) from None
        if not price.is_finite() or price <= 0:
            raise FairnessSimulationError("Vehicle ex-showroom price is invalid.")
        return price

    @classmethod
    def _vehicle_facts(cls, vehicle: Vehicle) -> FairnessVehicleFacts:
        vehicle_id = getattr(vehicle, "id", None)
        if not isinstance(vehicle_id, int) or isinstance(vehicle_id, bool):
            raise FairnessSimulationError("Vehicle ID is invalid.")
        try:
            return FairnessVehicleFacts(
                vehicle_id=vehicle_id,
                manufacturer=vehicle.manufacturer,
                model=vehicle.model,
                variant=getattr(vehicle, "variant", None),
                ex_showroom_price=cls._decimal_price(
                    getattr(vehicle, "ex_showroom_price", None)
                ),
                price_city=vehicle.price_city,
                vehicle_type=getattr(vehicle, "vehicle_type", None),
                fuel_type=getattr(vehicle, "fuel_type", None),
                transmission=getattr(vehicle, "transmission", None),
                source_name=vehicle.source_name,
                source_url=vehicle.source_url,
            )
        except (AttributeError, TypeError, ValueError, ValidationError):
            raise FairnessSimulationError(
                "The selected vehicle record is incomplete or invalid."
            ) from None

    @staticmethod
    def _unit_discount(
        price: Decimal,
        assumptions: FairnessSimulationAssumptions,
    ) -> Decimal:
        if assumptions.assumed_discount_rate is not None:
            rate = assumptions.assumed_discount_rate
            if rate < 0 or rate > 1:
                raise FairnessSimulationError(
                    "assumed_discount_rate must be between zero and one."
                )
            with localcontext() as context:
                context.prec = max(
                    context.prec,
                    len(price.as_tuple().digits)
                    + len(rate.as_tuple().digits)
                    + 4,
                )
                return price * rate

        discount = assumptions.assumed_discount_per_vehicle
        if discount is None or discount < 0 or discount > price:
            raise FairnessSimulationError(
                "assumed_discount_per_vehicle must be between zero and the "
                "vehicle ex-showroom price."
            )
        return discount

    @staticmethod
    def _validate_currency_precision(
        value: Decimal,
        quantum: Decimal,
        label: str,
    ) -> None:
        try:
            with localcontext() as context:
                context.prec = max(
                    context.prec,
                    len(value.as_tuple().digits) + abs(value.as_tuple().exponent) + 4,
                )
                rounded = value.quantize(quantum)
        except InvalidOperation:
            raise FairnessSimulationError(
                f"{label} cannot be represented at the supplied currency precision."
            ) from None
        if rounded != value:
            raise FairnessSimulationError(
                f"{label} cannot be represented at the supplied currency precision."
            )

    @staticmethod
    def _multiply_by_integer(value: Decimal, multiplier: int) -> Decimal:
        with localcontext() as context:
            context.prec = max(
                context.prec,
                len(value.as_tuple().digits) + len(str(multiplier)) + 4,
            )
            return value * Decimal(multiplier)

    @classmethod
    def _total_discount(
        cls,
        price: Decimal,
        unit_discount: Decimal,
        total_quantity: int,
        quantum: Decimal,
    ) -> Decimal:
        raw_total = cls._multiply_by_integer(unit_discount, total_quantity)
        try:
            with localcontext() as context:
                context.prec = max(
                    context.prec,
                    len(raw_total.as_tuple().digits)
                    + abs(raw_total.as_tuple().exponent)
                    + 4,
                )
                total = raw_total.quantize(quantum, rounding=ROUND_HALF_UP)
        except InvalidOperation:
            raise FairnessSimulationError(
                "The hypothetical group discount exceeds supported precision."
            ) from None
        baseline_total = cls._multiply_by_integer(price, total_quantity)
        if total < 0 or total > baseline_total:
            raise FairnessSimulationError(
                "Hypothetical group discount cannot exceed total ex-showroom spend."
            )
        return total

    @staticmethod
    def _minor_units(amount: Decimal, decimal_places: int) -> int:
        with localcontext() as context:
            context.prec = max(
                context.prec,
                len(amount.as_tuple().digits) + decimal_places + 4,
            )
            scaled = amount.scaleb(decimal_places)
        integral = scaled.to_integral_value()
        if scaled != integral:
            raise FairnessSimulationError(
                "The group discount cannot be represented in currency minor units."
            )
        return int(integral)

    @staticmethod
    def _equal_allocation(
        total_minor_units: int,
        buyer_ids: list[int],
    ) -> dict[int, int]:
        base, remainder = divmod(total_minor_units, len(buyer_ids))
        return {
            buyer_id: base + (index < remainder)
            for index, buyer_id in enumerate(sorted(buyer_ids))
        }

    @staticmethod
    def _quantity_proportional_allocation(
        total_minor_units: int,
        quantities: dict[int, int],
        buyer_ids: list[int],
    ) -> dict[int, int]:
        total_quantity = sum(quantities.values())
        base_and_remainders = {
            buyer_id: divmod(
                total_minor_units * quantities[buyer_id],
                total_quantity,
            )
            for buyer_id in buyer_ids
        }
        allocation = {
            buyer_id: base_and_remainders[buyer_id][0]
            for buyer_id in buyer_ids
        }
        remaining_units = total_minor_units - sum(allocation.values())
        remainder_order = sorted(
            buyer_ids,
            key=lambda buyer_id: (
                -base_and_remainders[buyer_id][1],
                buyer_id,
            ),
        )
        for buyer_id in remainder_order[:remaining_units]:
            allocation[buyer_id] += 1
        return allocation

    @staticmethod
    def _amount_from_minor_units(
        amount: int,
        currency_decimal_places: int,
    ) -> Decimal:
        with localcontext() as context:
            context.prec = max(
                context.prec,
                len(str(abs(amount))) + currency_decimal_places + 4,
            )
            return Decimal(amount).scaleb(-currency_decimal_places)

    @classmethod
    def _scenario_result(
        cls,
        *,
        scenario: str,
        buyer_ids: list[int],
        quantities: dict[int, int],
        price: Decimal,
        benefits: dict[int, int],
        currency_decimal_places: int,
        total_discount_minor_units: int,
        total_difference_minor_units: int,
    ) -> FairnessSimulationScenarioResult:
        per_buyer = []
        benefit_amounts = {}
        for buyer_id in buyer_ids:
            benefit = cls._amount_from_minor_units(
                benefits[buyer_id],
                currency_decimal_places,
            )
            baseline_spend = cls._multiply_by_integer(
                price,
                quantities[buyer_id],
            )
            benefit_amounts[buyer_id] = benefit
            per_buyer.append(
                FairnessSimulationBuyerBenefit(
                    buyer_id=buyer_id,
                    assumed_purchase_quantity=quantities[buyer_id],
                    individual_baseline_spend=baseline_spend,
                    benefit=benefit,
                    difference_from_individual_baseline=benefit,
                )
            )

        minimum = min(benefit_amounts.values())
        maximum = max(benefit_amounts.values())
        total_discount = cls._amount_from_minor_units(
            total_discount_minor_units,
            currency_decimal_places,
        )
        total_difference = cls._amount_from_minor_units(
            total_difference_minor_units,
            currency_decimal_places,
        )
        with localcontext() as context:
            context.prec = max(
                context.prec,
                len(total_discount.as_tuple().digits) + len(str(len(buyer_ids))) + 12,
            )
            average = total_discount / Decimal(len(buyer_ids))

        difference_by_buyer = [
            item.model_copy(
                update={
                    "benefit": benefit_amounts[item.buyer_id],
                    "difference_from_individual_baseline": benefit_amounts[
                        item.buyer_id
                    ],
                }
            )
            for item in per_buyer
        ]
        return FairnessSimulationScenarioResult(
            scenario=scenario,
            label=_HYPOTHETICAL_LABEL,
            total_hypothetical_group_discount=total_discount,
            average_benefit=average,
            minimum_benefit=minimum,
            maximum_benefit=maximum,
            benefit_spread=maximum - minimum,
            equality_metric="absolute_allocation_spread",
            equality_explanation=_EQUALITY_EXPLANATION,
            worst_off_buyer_ids=sorted(
                buyer_id
                for buyer_id, benefit in benefit_amounts.items()
                if benefit == minimum
            ),
            per_buyer=per_buyer,
            total_difference_from_individual_baseline=total_difference,
            per_buyer_difference_from_individual_baseline=difference_by_buyer,
            rounding_policy=(
                "Group total rounded to the declared minor unit using "
                "ROUND_HALF_UP; member shares use the largest-remainder "
                "method, with equal remainders ordered by ascending buyer ID."
            ),
        )
