"""Deterministic, explainable comparison of recorded vehicle attributes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from ..schemas.buyer import BuyerGroupResponse
from ..schemas.vehicle import (
    VehicleComparisonCriterion,
    VehicleComparisonCriterionResult,
    VehicleComparisonItem,
    VehicleComparisonResponse,
)

if TYPE_CHECKING:
    from ..models.vehicle import Vehicle

_SUPPORTED_CRITERIA: tuple[VehicleComparisonCriterion, ...] = (
    "ex_showroom_price",
    "mileage",
    "safety",
    "model_year",
)
_DEFAULT_CRITERIA: tuple[VehicleComparisonCriterion, ...] = (
    "ex_showroom_price",
    "mileage",
    "safety",
)
_PREFERENCE_FIELDS = {
    "vehicle_type": "vehicle_type",
    "fuel_preference": "fuel_type",
    "transmission": "transmission",
}
_METHODOLOGY = (
    "Deterministic comparison of recorded values only. Lower ex-showroom "
    "price, higher same-unit mileage, higher normalized same-system safety "
    "rating, and newer model year are preferred when requested. Pareto "
    "dominance uses only criteria available for both eligible vehicles; "
    "missing or incomparable criteria are not inferred. Currency is not "
    "recorded, so cross-currency price comparability is not verified. No "
    "aggregate quality score is calculated."
)


class VehicleComparisonAgent:
    """Compare selected records without inventing specifications or scores.

    ``compare_vehicles`` requires at least two unique positive vehicle IDs.
    Criteria default to price, mileage, and safety; model year is intentionally
    excluded unless requested. Buyer-group data, when provided, is validated
    and used to mark each vehicle eligible, ineligible, or unverified.
    """

    def compare_vehicles(
        self,
        vehicles: Iterable[Vehicle],
        vehicle_ids: Iterable[int],
        buyer_group: BuyerGroupResponse | Mapping[str, object] | None = None,
        criteria: Iterable[VehicleComparisonCriterion] | None = None,
        sort_by: str = "pareto",
    ) -> VehicleComparisonResponse:
        """Return deterministic criterion results and Pareto-optimal IDs."""
        selected_ids = self._validated_ids(vehicle_ids)
        if sort_by not in ("pareto", "vehicle_id"):
            raise ValueError("sort_by must be 'pareto' or 'vehicle_id'")
        requested_criteria = self._validated_criteria(criteria)
        group = self._validated_group(buyer_group) if buyer_group is not None else None
        preference_values = self._group_preferences(group) if group else {}

        records: dict[int, object] = {}
        for vehicle in vehicles:
            vehicle_id = getattr(vehicle, "id", None)
            if not isinstance(vehicle_id, int) or isinstance(vehicle_id, bool):
                raise ValueError("Each vehicle must have an integer ID")
            if vehicle_id in records:
                raise ValueError("Vehicle IDs in the collection must be unique")
            records[vehicle_id] = vehicle

        missing_ids = sorted(set(selected_ids) - records.keys())
        if missing_ids:
            raise ValueError(f"Unknown vehicle IDs: {missing_ids}")

        selected = [
            self._snapshot(records[vehicle_id], vehicle_id)
            for vehicle_id in selected_ids
        ]
        criterion_data = self._criterion_values(selected, requested_criteria)
        eligibility = [
            self._eligibility(vehicle, group, preference_values)
            for vehicle in selected
        ]
        eligible_ids = {
            selected[index]["vehicle_id"]
            for index, item in enumerate(eligibility)
            if item[0] == "eligible"
        }
        results = [
            self._criterion_results(
                vehicle,
                criterion_data,
                requested_criteria,
                eligibility[index][0],
                eligible_ids,
            )
            for index, vehicle in enumerate(selected)
        ]
        pareto_ids = self._pareto_optimal_ids(
            selected,
            [item[0] for item in eligibility],
            requested_criteria,
            criterion_data,
        )
        pareto_set = set(pareto_ids)

        comparisons = [
            VehicleComparisonItem(
                vehicle_id=vehicle["vehicle_id"],
                manufacturer=vehicle["manufacturer"],
                model=vehicle["model"],
                variant=vehicle["variant"],
                model_year=vehicle["model_year"],
                ex_showroom_price=vehicle["ex_showroom_price"],
                price_city=vehicle["price_city"],
                eligibility=eligibility[index][0],
                eligibility_reasons=eligibility[index][1],
                criterion_results=results[index],
                pareto_optimal=vehicle["vehicle_id"] in pareto_set,
            )
            for index, vehicle in enumerate(selected)
        ]
        if sort_by == "pareto":
            comparisons.sort(
                key=lambda item: (
                    item.eligibility != "eligible",
                    not item.pareto_optimal,
                    item.vehicle_id,
                )
            )
        else:
            comparisons.sort(key=lambda item: item.vehicle_id)

        return VehicleComparisonResponse(
            comparisons=comparisons,
            pareto_optimal_vehicle_ids=sorted(pareto_ids),
            methodology=_METHODOLOGY,
        )

    @staticmethod
    def _validated_ids(vehicle_ids: Iterable[int]) -> list[int]:
        try:
            ids = list(vehicle_ids)
        except TypeError:
            raise ValueError("vehicle_ids must be an iterable of integers") from None
        if len(ids) < 2:
            raise ValueError("At least two vehicle IDs are required")
        if any(
            not isinstance(vehicle_id, int)
            or isinstance(vehicle_id, bool)
            or vehicle_id <= 0
            for vehicle_id in ids
        ):
            raise ValueError("vehicle_ids must contain only positive integers")
        if len(ids) != len(set(ids)):
            raise ValueError("vehicle_ids must not contain duplicates")
        return ids

    @classmethod
    def _validated_criteria(
        cls,
        criteria: Iterable[VehicleComparisonCriterion] | None,
    ) -> tuple[VehicleComparisonCriterion, ...]:
        if criteria is None:
            return _DEFAULT_CRITERIA
        selected = tuple(criteria)
        if not selected:
            raise ValueError("At least one comparison criterion is required")
        if any(criterion not in _SUPPORTED_CRITERIA for criterion in selected):
            raise ValueError("Unsupported vehicle comparison criterion")
        if len(selected) != len(set(selected)):
            raise ValueError("criteria must not contain duplicates")
        return tuple(criterion for criterion in _SUPPORTED_CRITERIA if criterion in selected)

    @staticmethod
    def _validated_group(
        buyer_group: BuyerGroupResponse | Mapping[str, object],
    ) -> BuyerGroupResponse:
        try:
            data = (
                buyer_group.model_dump(mode="python")
                if isinstance(buyer_group, BuyerGroupResponse)
                else buyer_group
            )
            group = BuyerGroupResponse.model_validate(data)
        except (AttributeError, TypeError, ValueError):
            raise ValueError("buyer_group must be a valid buyer group") from None
        if (
            group.member_count < 2
            or group.member_count != len(group.buyer_ids)
            or len(group.buyer_ids) != len(set(group.buyer_ids))
        ):
            raise ValueError("buyer_group has invalid member IDs or member_count")
        if (
            not group.common_budget_min.is_finite()
            or not group.common_budget_max.is_finite()
            or group.common_budget_min <= 0
            or group.common_budget_min > group.common_budget_max
        ):
            raise ValueError("buyer_group has an invalid common budget interval")
        return group

    @classmethod
    def _group_preferences(
        cls,
        group: BuyerGroupResponse,
    ) -> dict[str, str | None]:
        member_ids = set(group.buyer_ids)
        preferences: dict[str, str | None] = {}
        for field in _PREFERENCE_FIELDS:
            details = getattr(group.preference_compatibility, field)
            known_ids: list[int] = []
            normalized_values: set[str] = set()
            observed_signatures = cls._preference_signatures(
                details.observed_values,
                field,
                member_ids,
            )
            matching_signatures = cls._preference_signatures(
                details.matching,
                field,
                member_ids,
            )
            differing_signatures = cls._preference_signatures(
                details.differing,
                field,
                member_ids,
            )
            expected_matching = tuple(
                signature
                for signature in observed_signatures
                if len(signature[1]) > 1
            )
            expected_differing = (
                observed_signatures if len(observed_signatures) > 1 else ()
            )
            if (
                matching_signatures != expected_matching
                or differing_signatures != expected_differing
            ):
                raise ValueError(f"buyer_group has inconsistent {field} details")
            for observed in details.observed_values:
                normalized = cls._normalize(observed.normalized_value)
                if normalized is None or not observed.buyer_ids:
                    raise ValueError(f"buyer_group has invalid {field} details")
                if (
                    len(observed.buyer_ids) != len(set(observed.buyer_ids))
                    or not set(observed.buyer_ids).issubset(member_ids)
                    or set(known_ids).intersection(observed.buyer_ids)
                    or len(observed.buyer_ids) != len(observed.original_values)
                ):
                    raise ValueError(f"buyer_group has invalid {field} details")
                if any(
                    cls._normalize(value) != normalized
                    for value in observed.original_values
                ):
                    raise ValueError(f"buyer_group has inconsistent {field} details")
                known_ids.extend(observed.buyer_ids)
                normalized_values.add(normalized)
            unknown_ids = details.unknown_buyer_ids
            if (
                len(unknown_ids) != len(set(unknown_ids))
                or set(known_ids).intersection(unknown_ids)
                or set(known_ids).union(unknown_ids) != member_ids
            ):
                raise ValueError(f"buyer_group has incomplete {field} details")
            if len(normalized_values) > 1:
                raise ValueError(f"buyer_group has conflicting {field} values")
            preferences[field] = next(iter(normalized_values), None)
        return preferences

    @classmethod
    def _preference_signatures(
        cls,
        value_groups: list[Any],
        field: str,
        member_ids: set[int],
    ) -> tuple[tuple[str, tuple[tuple[int, str], ...]], ...]:
        signatures = []
        seen_values = set()
        seen_buyer_ids = set()
        for value_group in value_groups:
            normalized = cls._normalize(value_group.normalized_value)
            buyer_ids = value_group.buyer_ids
            original_values = value_group.original_values
            if (
                normalized is None
                or normalized in seen_values
                or not buyer_ids
                or len(buyer_ids) != len(original_values)
                or len(buyer_ids) != len(set(buyer_ids))
                or not set(buyer_ids).issubset(member_ids)
                or seen_buyer_ids.intersection(buyer_ids)
                or any(cls._normalize(value) != normalized for value in original_values)
            ):
                raise ValueError(f"buyer_group has invalid {field} details")
            seen_values.add(normalized)
            seen_buyer_ids.update(buyer_ids)
            signatures.append(
                (
                    normalized,
                    tuple(
                        sorted(
                            zip(
                                buyer_ids,
                                (cls._normalize(value) for value in original_values),
                            )
                        )
                    ),
                )
            )
        return tuple(sorted(signatures))

    @classmethod
    def _snapshot(cls, vehicle: object, vehicle_id: int) -> dict[str, Any]:
        manufacturer = cls._required_text(vehicle, "manufacturer", vehicle_id)
        model = cls._required_text(vehicle, "model", vehicle_id)
        variant = getattr(vehicle, "variant", None)
        if variant is not None and not isinstance(variant, str):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid variant")
        year = getattr(vehicle, "model_year", None)
        if not isinstance(year, int) or isinstance(year, bool) or year < 1886:
            raise ValueError(f"Vehicle {vehicle_id} has an invalid model_year")
        return {
            "vehicle_id": vehicle_id,
            "manufacturer": manufacturer,
            "model": model,
            "variant": variant,
            "model_year": year,
            "price_city": cls._required_text(vehicle, "price_city", vehicle_id),
            "ex_showroom_price": cls._decimal(
                getattr(vehicle, "ex_showroom_price", None),
                "ex_showroom_price",
                vehicle_id,
                positive=True,
            ),
            "vehicle_type": cls._optional_text(vehicle, "vehicle_type", vehicle_id),
            "fuel_type": cls._optional_text(vehicle, "fuel_type", vehicle_id),
            "transmission": cls._optional_text(vehicle, "transmission", vehicle_id),
            "claimed_mileage": cls._optional_decimal(
                getattr(vehicle, "claimed_mileage", None),
                "claimed_mileage",
                vehicle_id,
                positive=True,
            ),
            "mileage_unit": cls._optional_text(vehicle, "mileage_unit", vehicle_id),
            "safety_rating": cls._optional_decimal(
                getattr(vehicle, "safety_rating", None),
                "safety_rating",
                vehicle_id,
                positive=False,
            ),
            "safety_rating_max": cls._optional_decimal(
                getattr(vehicle, "safety_rating_max", None),
                "safety_rating_max",
                vehicle_id,
                positive=False,
            ),
            "safety_rating_system": cls._optional_text(
                vehicle,
                "safety_rating_system",
                vehicle_id,
            ),
        }

    @staticmethod
    def _required_text(vehicle: object, field: str, vehicle_id: int) -> str:
        value = getattr(vehicle, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}")
        return value

    @staticmethod
    def _optional_text(vehicle: object, field: str, vehicle_id: int) -> str | None:
        value = getattr(vehicle, field, None)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}")
        if value is None or not value.strip():
            return None
        return value

    @classmethod
    def _decimal(
        cls,
        value: object,
        field: str,
        vehicle_id: int,
        *,
        positive: bool,
    ) -> Decimal:
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}")
        try:
            result = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}") from None
        if not result.is_finite() or (positive and result <= 0) or (
            not positive and result < 0
        ):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}")
        return result

    @classmethod
    def _optional_decimal(
        cls,
        value: object,
        field: str,
        vehicle_id: int,
        *,
        positive: bool,
    ) -> Decimal | None:
        if value is None:
            return None
        return cls._decimal(value, field, vehicle_id, positive=positive)

    @staticmethod
    def _normalize(value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.strip().casefold()

    @classmethod
    def _eligibility(
        cls,
        vehicle: dict[str, Any],
        group: BuyerGroupResponse | None,
        preferences: dict[str, str | None],
    ) -> tuple[str, list[str]]:
        if group is None:
            return "eligible", []
        reasons = []
        uncertain = []
        price = vehicle["ex_showroom_price"]
        if not group.common_budget_min <= price <= group.common_budget_max:
            reasons.append(
                "Ex-showroom price is outside the group's common budget interval."
            )
        for group_field, vehicle_field in _PREFERENCE_FIELDS.items():
            expected = preferences[group_field]
            if expected is None:
                continue
            actual = cls._normalize(vehicle[vehicle_field])
            if actual is None:
                uncertain.append(
                    f"Vehicle has no recorded {vehicle_field.replace('_', ' ')}; "
                    "the known group preference cannot be verified."
                )
            elif actual != expected:
                reasons.append(
                    f"Vehicle {vehicle_field.replace('_', ' ')} conflicts with "
                    f"the group's known {group_field.replace('_', ' ')} preference."
                )
        if reasons:
            return "ineligible", reasons + uncertain
        if uncertain:
            return "unverified", uncertain
        return "eligible", [
            "Ex-showroom price and all known group preferences are satisfied."
        ]

    @classmethod
    def _criterion_values(
        cls,
        vehicles: list[dict[str, Any]],
        criteria: tuple[VehicleComparisonCriterion, ...],
    ) -> dict[str, dict[int, tuple[str, Decimal | int | None, str | None, Any]]]:
        values: dict[str, dict[int, tuple[str, Decimal | int | None, str | None, Any]]] = {}
        for criterion in criteria:
            by_id = {}
            for vehicle in vehicles:
                vehicle_id = vehicle["vehicle_id"]
                if criterion == "ex_showroom_price":
                    value = vehicle["ex_showroom_price"]
                    by_id[vehicle_id] = ("available", value, "ex_showroom", value)
                elif criterion == "model_year":
                    value = vehicle["model_year"]
                    by_id[vehicle_id] = ("available", value, "year", value)
                elif criterion == "mileage":
                    mileage = vehicle["claimed_mileage"]
                    unit = vehicle["mileage_unit"]
                    if mileage is None or unit is None:
                        by_id[vehicle_id] = (
                            "missing",
                            None,
                            unit,
                            None,
                        )
                    else:
                        by_id[vehicle_id] = (
                            "available",
                            mileage,
                            unit,
                            mileage,
                        )
                else:
                    rating = vehicle["safety_rating"]
                    maximum = vehicle["safety_rating_max"]
                    system = vehicle["safety_rating_system"]
                    if rating is None or maximum is None or system is None:
                        by_id[vehicle_id] = ("missing", None, None, None)
                    elif maximum <= 0 or rating > maximum:
                        by_id[vehicle_id] = ("missing", None, None, None)
                    else:
                        ratio = Fraction(rating) / Fraction(maximum)
                        with localcontext() as context:
                            context.prec = max(
                                28,
                                len(rating.as_tuple().digits)
                                + len(maximum.as_tuple().digits)
                                + 8,
                            )
                            display_ratio = rating / maximum
                        by_id[vehicle_id] = (
                            "available",
                            display_ratio,
                            system,
                            ratio,
                        )
            if criterion in ("mileage", "safety"):
                present = [
                    record
                    for record in by_id.values()
                    if record[0] == "available"
                ]
                units = {
                    record[2].strip().casefold()
                    for record in present
                    if isinstance(record[2], str)
                }
                if len(units) > 1:
                    for vehicle_id, record in by_id.items():
                        if record[0] == "available":
                            by_id[vehicle_id] = (
                                "incomparable",
                                record[1],
                                record[2],
                                record[3],
                            )
            values[criterion] = by_id
        return values

    @classmethod
    def _criterion_results(
        cls,
        vehicle: dict[str, Any],
        criterion_data: dict[
            str,
            dict[int, tuple[str, Decimal | int | None, str | None, Any]],
        ],
        requested: tuple[VehicleComparisonCriterion, ...],
        eligibility: str,
        eligible_ids: set[int],
    ) -> list[VehicleComparisonCriterionResult]:
        results = []
        vehicle_id = vehicle["vehicle_id"]
        for criterion in _SUPPORTED_CRITERIA:
            if criterion not in requested:
                results.append(
                    VehicleComparisonCriterionResult(
                        criterion=criterion,
                        status="not_requested",
                        value=None,
                        unit=None,
                        explanation="This criterion was not requested.",
                    )
                )
                continue
            status, value, unit, comparable_value = criterion_data[criterion][vehicle_id]
            if status == "missing":
                explanation = cls._missing_explanation(vehicle, criterion)
            elif status == "incomparable":
                explanation = (
                    f"Recorded {criterion.replace('_', ' ')} values use "
                    "incompatible units or rating systems across the selected "
                    "vehicles; no comparison is made."
                )
            else:
                explanation = cls._comparison_explanation(
                    vehicle_id,
                    criterion,
                    value,
                    comparable_value,
                    criterion_data[criterion],
                    eligibility,
                    eligible_ids,
                )
            results.append(
                VehicleComparisonCriterionResult(
                    criterion=criterion,
                    status=status,
                    value=value,
                    unit=unit,
                    explanation=explanation,
                )
            )
        return results

    @staticmethod
    def _missing_explanation(
        vehicle: dict[str, Any],
        criterion: str,
    ) -> str:
        if criterion == "mileage":
            if vehicle["claimed_mileage"] is None:
                return "No claimed mileage is recorded."
            return "Mileage unit is missing, so the recorded mileage cannot be interpreted."
        if criterion == "safety":
            missing = []
            for field, label in (
                ("safety_rating", "rating"),
                ("safety_rating_max", "maximum"),
                ("safety_rating_system", "rating system"),
            ):
                if vehicle[field] is None:
                    missing.append(label)
            if missing:
                return f"Safety {', '.join(missing)} is not recorded."
            return "Safety rating cannot be normalized with the recorded values."
        return "The required value is not recorded."

    @staticmethod
    def _comparison_explanation(
        vehicle_id: int,
        criterion: str,
        display_value: Any,
        value: Any,
        records: dict[int, tuple[str, Decimal | int | None, str | None, Any]],
        eligibility: str,
        eligible_ids: set[int],
    ) -> str:
        if eligibility != "eligible":
            return (
                f"Recorded value is {display_value}; it is not used for Pareto "
                "comparison because buyer-group eligibility is not confirmed."
            )
        direction = "lower" if criterion == "ex_showroom_price" else "higher"
        peers = {
            peer_id: record[3]
            for peer_id, record in records.items()
            if (
                peer_id != vehicle_id
                and peer_id in eligible_ids
                and record[0] == "available"
            )
        }
        if not peers:
            price_note = (
                " Currency is not recorded, so cross-currency comparability "
                "is not verified."
                if criterion == "ex_showroom_price"
                else ""
            )
            return (
                f"Recorded value is {display_value}; no other comparable available "
                f"value was supplied.{price_note}"
            )
        better = sorted(
            peer_id
            for peer_id, peer_value in peers.items()
            if (value < peer_value if direction == "lower" else value > peer_value)
        )
        tied = sorted(peer_id for peer_id, peer_value in peers.items() if value == peer_value)
        worse = sorted(
            peer_id
            for peer_id, peer_value in peers.items()
            if (value > peer_value if direction == "lower" else value < peer_value)
        )
        return (
            f"Recorded value is {display_value}; {direction} is preferred. "
            f"Better than vehicle IDs {better}; tied with {tied}; worse than {worse}."
            + (
                " Currency is not recorded, so cross-currency comparability is "
                "not verified."
                if criterion == "ex_showroom_price"
                else ""
            )
        )

    @staticmethod
    def _pareto_optimal_ids(
        vehicles: list[dict[str, Any]],
        eligibility: list[str],
        requested: tuple[VehicleComparisonCriterion, ...],
        criterion_data: dict[
            str,
            dict[int, tuple[str, Decimal | int | None, str | None, Any]],
        ],
    ) -> list[int]:
        eligible = [
            vehicle["vehicle_id"]
            for index, vehicle in enumerate(vehicles)
            if eligibility[index] == "eligible"
        ]
        directions = {
            "ex_showroom_price": -1,
            "mileage": 1,
            "safety": 1,
            "model_year": 1,
        }

        def dominates(left_id: int, right_id: int) -> bool:
            jointly_available = []
            for criterion in requested:
                left = criterion_data[criterion][left_id]
                right = criterion_data[criterion][right_id]
                if left[0] == "available" and right[0] == "available":
                    left_value, right_value = left[3], right[3]
                    direction = directions[criterion]
                    better = left_value < right_value if direction < 0 else left_value > right_value
                    worse = left_value > right_value if direction < 0 else left_value < right_value
                    jointly_available.append((better, worse))
            return bool(jointly_available) and any(
                better for better, _ in jointly_available
            ) and not any(worse for _, worse in jointly_available)

        return sorted(
            vehicle_id
            for vehicle_id in eligible
            if not any(
                other_id != vehicle_id and dominates(other_id, vehicle_id)
                for other_id in eligible
            )
        )
