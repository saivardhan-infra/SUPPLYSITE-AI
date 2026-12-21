"""Deterministic fairness indicators for collective vehicle purchasing."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation, localcontext
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ..schemas.buyer import BuyerGroupResponse
from ..schemas.fairness import (
    FairnessBenefitAllocationSet,
    FairnessBenefitEvaluation,
    FairnessBudgetIndicator,
    FairnessBuyerPreferences,
    FairnessEvaluationResponse,
    FairnessMemberBenefit,
    FairnessPreferenceCriterion,
    FairnessVehicleFacts,
)
from .buyer_grouping_agent import BuyerGroupingAgent

if TYPE_CHECKING:
    from ..models.buyer import Buyer
    from ..models.vehicle import Vehicle


_PREFERENCE_FIELDS = (
    ("vehicle_type", "vehicle_type"),
    ("fuel_preference", "fuel_type"),
    ("transmission", "transmission"),
)
_METHODOLOGY = (
    "Budget burden is the recorded ex-showroom price divided by each buyer's "
    "recorded maximum budget. It is an indicative ratio only: currency is "
    "unverified and on-road affordability is unknown. Preference results "
    "compare recorded buyer values with recorded vehicle values after "
    "case-folding and whitespace normalization. Benefit equality is reported "
    "only when complete caller-provided per-buyer hypothetical allocations "
    "share one currency and basis. No individual benefits are inferred from "
    "group totals, and no aggregate fairness score is calculated."
)
_BASE_MISSING_INFORMATION = (
    "Currency for buyer budgets and the vehicle price is not recorded or verified.",
    "On-road costs, including taxes, insurance, and fees, are unavailable.",
    "Dealer discounts and actual dealer offers are not recorded.",
    "Purchase commitments are not recorded.",
)


class FairnessEvaluationError(ValueError):
    """Raised when the requested buyer group or its records are invalid."""


class FairnessEvaluationAgent:
    """Calculate explainable fairness indicators without invented benefits."""

    def evaluate(
        self,
        buyers: Iterable[Buyer],
        vehicle: Vehicle,
        buyer_ids: Iterable[int],
        hypothetical_benefit_allocations: (
            FairnessBenefitAllocationSet | Mapping[str, object] | None
        ) = None,
    ) -> FairnessEvaluationResponse:
        requested_ids = self._validated_buyer_ids(buyer_ids)
        selected_buyers = self._validated_buyer_records(buyers, requested_ids)
        buyer_group = self._build_group(selected_buyers, requested_ids)
        vehicle_facts = self._vehicle_facts(vehicle)
        allocations = self._validated_allocations(
            hypothetical_benefit_allocations,
            set(buyer_group.buyer_ids),
        )

        budget_indicators = [
            self._budget_indicator(buyer, vehicle_facts.ex_showroom_price)
            for buyer in sorted(selected_buyers, key=lambda item: item.id)
        ]
        preferences = [
            self._preference_results(buyer, vehicle_facts)
            for buyer in sorted(selected_buyers, key=lambda item: item.id)
        ]
        benefit_evaluation = self._evaluate_benefits(
            buyer_group.buyer_ids,
            allocations,
        )
        missing_information = list(_BASE_MISSING_INFORMATION)
        for preference in preferences:
            for criterion in preference.criteria:
                if criterion.status == "unknown":
                    missing_information.append(
                        f"Buyer {preference.buyer_id} or the vehicle has no "
                        f"usable recorded {criterion.criterion.replace('_', ' ')}."
                    )
        if benefit_evaluation.status == "not_provided":
            missing_information.append(
                "Per-buyer benefit allocations were not supplied; benefit "
                "equality and the least-benefit buyer cannot be determined."
            )
        elif benefit_evaluation.status == "incomplete":
            missing_information.append(
                "Benefit allocations are incomplete; equality and the "
                "least-benefit buyer cannot be determined."
            )

        return FairnessEvaluationResponse(
            buyer_group=buyer_group,
            vehicle=vehicle_facts,
            budget_burden=budget_indicators,
            preference_satisfaction=preferences,
            benefit_allocation=benefit_evaluation,
            missing_information=missing_information,
            methodology=_METHODOLOGY,
        )

    @staticmethod
    def _validated_buyer_ids(buyer_ids: Iterable[int]) -> list[int]:
        try:
            ids = list(buyer_ids)
        except TypeError:
            raise FairnessEvaluationError(
                "buyer_ids must be an iterable of positive integers."
            ) from None
        if len(ids) < 2:
            raise FairnessEvaluationError("At least two buyer IDs are required.")
        if any(
            not isinstance(buyer_id, int)
            or isinstance(buyer_id, bool)
            or buyer_id <= 0
            for buyer_id in ids
        ):
            raise FairnessEvaluationError(
                "buyer_ids must contain only positive integers."
            )
        if len(ids) != len(set(ids)):
            raise FairnessEvaluationError("buyer_ids must not contain duplicates.")
        return ids

    @staticmethod
    def _validated_buyer_records(
        buyers: Iterable[Buyer],
        requested_ids: list[int],
    ) -> list[Buyer]:
        try:
            records = list(buyers)
        except TypeError:
            raise FairnessEvaluationError("Buyer records are invalid.") from None
        records_by_id = {}
        for buyer in records:
            buyer_id = getattr(buyer, "id", None)
            if not isinstance(buyer_id, int) or isinstance(buyer_id, bool):
                raise FairnessEvaluationError("Buyer records must have integer IDs.")
            if buyer_id in records_by_id:
                raise FairnessEvaluationError("Buyer record IDs must be unique.")
            records_by_id[buyer_id] = buyer
        if set(records_by_id) != set(requested_ids):
            raise FairnessEvaluationError(
                "Resolved buyer records must exactly match buyer_ids."
            )
        return [records_by_id[buyer_id] for buyer_id in requested_ids]

    @staticmethod
    def _build_group(
        buyers: list[Buyer],
        requested_ids: list[int],
    ) -> BuyerGroupResponse:
        try:
            result = BuyerGroupingAgent(
                min_group_size=2,
                max_group_size=max(2, len(buyers)),
            ).group_buyers(buyers)
        except (TypeError, ValueError):
            raise FairnessEvaluationError(
                "Selected buyers could not be grouped from their recorded data."
            ) from None

        requested_set = set(requested_ids)
        exact_groups = [
            group
            for group in result["groups"]
            if len(group["buyer_ids"]) == len(requested_set)
            and set(group["buyer_ids"]) == requested_set
        ]
        if len(exact_groups) != 1:
            raise FairnessEvaluationError(
                "The selected buyers do not form exactly one compatible group."
            )
        try:
            return BuyerGroupResponse.model_validate(exact_groups[0])
        except ValidationError:
            raise FairnessEvaluationError(
                "The generated buyer group is invalid."
            ) from None

    @staticmethod
    def _decimal_value(value: object) -> Decimal | None:
        if isinstance(value, (bool, float)):
            return None
        try:
            result = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if not result.is_finite() or result <= 0:
            return None
        return result

    @classmethod
    def _budget_indicator(
        cls,
        buyer: Buyer,
        ex_showroom_price: Decimal,
    ) -> FairnessBudgetIndicator:
        raw_budget = getattr(buyer, "budget_max", None)
        if raw_budget is None:
            return FairnessBudgetIndicator(
                buyer_id=buyer.id,
                buyer_budget_max=None,
                ex_showroom_budget_ratio=None,
                status="missing",
                explanation="The buyer's maximum budget is not recorded.",
            )
        budget = cls._decimal_value(raw_budget)
        if budget is None:
            return FairnessBudgetIndicator(
                buyer_id=buyer.id,
                buyer_budget_max=None,
                ex_showroom_budget_ratio=None,
                status="invalid",
                explanation="The buyer's maximum budget is invalid.",
            )

        with localcontext() as context:
            context.prec = max(
                context.prec,
                len(ex_showroom_price.as_tuple().digits)
                + len(budget.as_tuple().digits)
                + 12,
            )
            ratio = ex_showroom_price / budget
        return FairnessBudgetIndicator(
            buyer_id=buyer.id,
            buyer_budget_max=budget,
            ex_showroom_budget_ratio=ratio,
            status="available",
            explanation=(
                "Indicative ex-showroom budget ratio only; currency is "
                "unverified and on-road affordability is unknown."
            ),
        )

    @staticmethod
    def _normalize_preference(value: object) -> str | None:
        if not isinstance(value, str) or not value.strip():
            return None
        return " ".join(value.casefold().split())

    @classmethod
    def _preference_results(
        cls,
        buyer: Buyer,
        vehicle: FairnessVehicleFacts,
    ) -> FairnessBuyerPreferences:
        criteria = []
        for buyer_field, vehicle_field in _PREFERENCE_FIELDS:
            buyer_value = getattr(buyer, buyer_field, None)
            vehicle_value = getattr(vehicle, vehicle_field)
            normalized_buyer = cls._normalize_preference(buyer_value)
            normalized_vehicle = cls._normalize_preference(vehicle_value)
            if normalized_buyer is None or normalized_vehicle is None:
                status = "unknown"
                explanation = (
                    "A buyer preference or vehicle value is missing or invalid."
                )
            elif normalized_buyer == normalized_vehicle:
                status = "satisfied"
                explanation = (
                    "The normalized recorded buyer preference matches the "
                    "vehicle value."
                )
            else:
                status = "mismatch"
                explanation = (
                    "The normalized recorded buyer preference differs from "
                    "the vehicle value."
                )
            criteria.append(
                FairnessPreferenceCriterion(
                    criterion=buyer_field,
                    buyer_value=buyer_value if isinstance(buyer_value, str) else None,
                    vehicle_value=(
                        vehicle_value if isinstance(vehicle_value, str) else None
                    ),
                    status=status,
                    explanation=explanation,
                )
            )
        return FairnessBuyerPreferences(
            buyer_id=buyer.id,
            criteria=criteria,
        )

    @staticmethod
    def _vehicle_facts(vehicle: Vehicle) -> FairnessVehicleFacts:
        try:
            price = FairnessEvaluationAgent._decimal_value(
                getattr(vehicle, "ex_showroom_price", None)
            )
            if price is None:
                raise ValueError("ex-showroom price is invalid")
            return FairnessVehicleFacts(
                vehicle_id=vehicle.id,
                manufacturer=vehicle.manufacturer,
                model=vehicle.model,
                variant=getattr(vehicle, "variant", None),
                ex_showroom_price=price,
                price_city=vehicle.price_city,
                vehicle_type=getattr(vehicle, "vehicle_type", None),
                fuel_type=getattr(vehicle, "fuel_type", None),
                transmission=getattr(vehicle, "transmission", None),
                source_name=vehicle.source_name,
                source_url=vehicle.source_url,
            )
        except (AttributeError, TypeError, ValueError, ValidationError):
            raise FairnessEvaluationError(
                "The selected vehicle record is incomplete or invalid."
            ) from None

    @staticmethod
    def _validated_allocations(
        allocations: FairnessBenefitAllocationSet | Mapping[str, object] | None,
        member_ids: set[int],
    ) -> FairnessBenefitAllocationSet | None:
        if allocations is None:
            return None
        try:
            data = (
                allocations.model_dump(mode="python")
                if isinstance(allocations, FairnessBenefitAllocationSet)
                else allocations
            )
            validated = FairnessBenefitAllocationSet.model_validate(data)
        except (AttributeError, TypeError, ValueError, ValidationError):
            raise FairnessEvaluationError(
                "Hypothetical benefit allocations are invalid."
            ) from None
        supplied_ids = {
            allocation.buyer_id for allocation in validated.allocations
        }
        if not supplied_ids.issubset(member_ids):
            raise FairnessEvaluationError(
                "Benefit allocations may only reference evaluated group members."
            )
        return validated

    @staticmethod
    def _evaluate_benefits(
        member_ids: list[int],
        allocations: FairnessBenefitAllocationSet | None,
    ) -> FairnessBenefitEvaluation:
        allocation_by_id = (
            {
                allocation.buyer_id: allocation
                for allocation in allocations.allocations
            }
            if allocations is not None
            else {}
        )
        member_allocations = [
            FairnessMemberBenefit(
                buyer_id=buyer_id,
                amount=(
                    allocation_by_id[buyer_id].amount
                    if buyer_id in allocation_by_id
                    else None
                ),
                status="provided" if buyer_id in allocation_by_id else "missing",
            )
            for buyer_id in sorted(member_ids)
        ]
        missing_ids = sorted(
            buyer_id
            for buyer_id in member_ids
            if buyer_id not in allocation_by_id
        )
        if allocations is None:
            return FairnessBenefitEvaluation(
                status="not_provided",
                provenance=None,
                currency=None,
                benefit_basis=None,
                member_allocations=member_allocations,
                minimum=None,
                maximum=None,
                spread=None,
                worst_off_buyer_ids=None,
                missing_buyer_ids=sorted(member_ids),
                explanation=(
                    "No per-buyer benefits were supplied; no allocation or "
                    "worst-off buyer is inferred."
                ),
            )
        if missing_ids:
            return FairnessBenefitEvaluation(
                status="incomplete",
                provenance="caller_provided_hypothetical_unverified",
                currency=(
                    allocations.allocations[0].currency
                    if allocations.allocations
                    else None
                ),
                benefit_basis=(
                    allocations.allocations[0].benefit_basis
                    if allocations.allocations
                    else None
                ),
                member_allocations=member_allocations,
                minimum=None,
                maximum=None,
                spread=None,
                worst_off_buyer_ids=None,
                missing_buyer_ids=missing_ids,
                explanation=(
                    "Caller-provided hypothetical allocations are incomplete; "
                    "equality and the worst-off buyer cannot be determined."
                ),
            )

        amounts = {
            buyer_id: allocation_by_id[buyer_id].amount
            for buyer_id in member_ids
        }
        minimum = min(amounts.values())
        maximum = max(amounts.values())
        return FairnessBenefitEvaluation(
            status="available",
            provenance="caller_provided_hypothetical_unverified",
            currency=allocations.allocations[0].currency,
            benefit_basis=allocations.allocations[0].benefit_basis,
            member_allocations=member_allocations,
            minimum=minimum,
            maximum=maximum,
            spread=maximum - minimum,
            worst_off_buyer_ids=sorted(
                buyer_id
                for buyer_id, amount in amounts.items()
                if amount == minimum
            ),
            missing_buyer_ids=[],
            explanation=(
                "Allocation equality is calculated only from complete "
                "caller-provided hypothetical amounts; these are not verified "
                "dealer offers or realized savings."
            ),
        )
