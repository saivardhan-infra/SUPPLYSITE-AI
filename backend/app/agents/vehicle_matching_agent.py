"""Deterministic matching of vehicle records to a validated buyer group."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from ..schemas.buyer import BuyerGroupResponse

if TYPE_CHECKING:
    from ..models.vehicle import Vehicle

_PREFERENCE_FIELDS = {
    "vehicle_type": "vehicle_type",
    "fuel_preference": "fuel_type",
    "transmission": "transmission",
}

_UNAVAILABLE_INFORMATION = (
    "Currency is not recorded; cross-currency compatibility is not verified.",
    "Only ex-showroom price is available; on-road affordability is not assessed.",
    "New-vehicle status is not recorded.",
    "Dealer availability is not recorded.",
)


@dataclass(frozen=True)
class _VehicleSnapshot:
    vehicle_id: int
    manufacturer: str
    model: str
    variant: str | None
    model_year: int
    ex_showroom_price: Decimal
    vehicle_type: str | None
    fuel_type: str | None
    transmission: str | None


class VehicleMatchingAgent:
    """Filter and rank vehicles using only recorded group and vehicle data."""

    def match_vehicles(
        self,
        buyer_group: BuyerGroupResponse | Mapping[str, object],
        vehicles: Iterable[Vehicle],
    ) -> list[dict[str, Any]]:
        """Return eligible vehicles without modifying the inputs.

        ``match_score=100`` means the vehicle passed all known eligibility
        constraints. It is not a ranking-quality score, probability, or
        confidence percentage. Mapping inputs with float budget bounds may
        already have lost precision before Pydantic converts them to Decimal;
        use Decimal or string bounds when exact budget precision is required.
        """
        group = self._validated_group(buyer_group)
        snapshots = [self._vehicle_snapshot(vehicle) for vehicle in vehicles]
        vehicle_ids = [vehicle.vehicle_id for vehicle in snapshots]
        if len(vehicle_ids) != len(set(vehicle_ids)):
            raise ValueError("Vehicle IDs must be unique")

        preferences = self._group_preferences(group)
        matches = []
        for vehicle in snapshots:
            reasons = self._matching_reasons(group, vehicle, preferences)
            if reasons is None:
                continue
            matches.append(
                {
                    "vehicle_id": vehicle.vehicle_id,
                    "manufacturer": vehicle.manufacturer,
                    "model": vehicle.model,
                    "variant": vehicle.variant,
                    "model_year": vehicle.model_year,
                    "ex_showroom_price": vehicle.ex_showroom_price,
                    "price_basis": "ex_showroom",
                    "match_score": 100,
                    "matching_reasons": reasons,
                    "unknown_information": self._unknown_information(
                        group,
                        vehicle,
                        preferences,
                    ),
                }
            )

        return sorted(
            matches,
            key=lambda match: (-match["match_score"], match["vehicle_id"]),
        )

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
    ) -> dict[str, tuple[str | None, list[int]]]:
        preferences: dict[str, tuple[str | None, list[int]]] = {}
        member_ids = set(group.buyer_ids)

        for group_field in _PREFERENCE_FIELDS:
            details = getattr(group.preference_compatibility, group_field)
            observed_signatures = cls._value_group_signatures(
                details.observed_values,
                group_field,
                member_ids,
            )
            matching_signatures = cls._value_group_signatures(
                details.matching,
                group_field,
                member_ids,
            )
            differing_signatures = cls._value_group_signatures(
                details.differing,
                group_field,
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
                raise ValueError(
                    f"buyer_group has inconsistent {group_field} "
                    "matching/differing/observed_values"
                )
            if len(details.observed_values) > 1:
                raise ValueError(
                    f"buyer_group has conflicting known {group_field} values"
                )

            known_ids: list[int] = []
            normalized_preference = None
            if details.observed_values:
                observed = details.observed_values[0]
                known_ids = observed.buyer_ids
                original_values = {
                    cls._normalize(value) for value in observed.original_values
                }
                if (
                    not known_ids
                    or len(known_ids) != len(set(known_ids))
                    or not observed.original_values
                    or len(original_values) != 1
                    or None in original_values
                ):
                    raise ValueError(
                        f"buyer_group has invalid {group_field} details"
                    )
                normalized_preference = next(iter(original_values))
                if cls._normalize(observed.normalized_value) != normalized_preference:
                    raise ValueError(
                        f"buyer_group has inconsistent {group_field} details"
                    )

            unknown_ids = details.unknown_buyer_ids
            if (
                len(unknown_ids) != len(set(unknown_ids))
                or set(known_ids).intersection(unknown_ids)
                or set(known_ids).union(unknown_ids) != member_ids
            ):
                raise ValueError(
                    f"buyer_group has incomplete {group_field} details"
                )
            preferences[group_field] = (
                normalized_preference,
                unknown_ids,
            )

        return preferences

    @classmethod
    def _value_group_signatures(
        cls,
        value_groups: list[Any],
        field: str,
        member_ids: set[int],
    ) -> tuple[tuple[str, tuple[tuple[int, str], ...]], ...]:
        signatures = []
        seen_values = set()
        seen_buyer_ids = set()
        for value_group in value_groups:
            buyer_ids = value_group.buyer_ids
            original_values = value_group.original_values
            normalized_value = cls._normalize(value_group.normalized_value)
            if (
                normalized_value is None
                or normalized_value in seen_values
                or not buyer_ids
                or len(buyer_ids) != len(original_values)
                or len(buyer_ids) != len(set(buyer_ids))
                or not set(buyer_ids).issubset(member_ids)
                or seen_buyer_ids.intersection(buyer_ids)
            ):
                raise ValueError(
                    f"buyer_group has invalid {field} compatibility details"
                )

            normalized_originals = [
                cls._normalize(value) for value in original_values
            ]
            if any(value != normalized_value for value in normalized_originals):
                raise ValueError(
                    f"buyer_group has inconsistent {field} compatibility details"
                )

            seen_values.add(normalized_value)
            seen_buyer_ids.update(buyer_ids)
            signatures.append(
                (
                    normalized_value,
                    tuple(
                        sorted(zip(buyer_ids, normalized_originals))
                    ),
                )
            )
        return tuple(sorted(signatures))

    @staticmethod
    def _decimal_price(value: object, vehicle_id: int) -> Decimal:
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid ex-showroom price")
        try:
            price = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(
                f"Vehicle {vehicle_id} has an invalid ex-showroom price"
            ) from None
        if not price.is_finite() or price <= 0:
            raise ValueError(f"Vehicle {vehicle_id} has an invalid ex-showroom price")
        return price

    @classmethod
    def _vehicle_snapshot(cls, vehicle: object) -> _VehicleSnapshot:
        vehicle_id = getattr(vehicle, "id", None)
        if not isinstance(vehicle_id, int) or isinstance(vehicle_id, bool):
            raise ValueError("Each vehicle must have an integer ID")

        manufacturer = cls._required_text(vehicle, "manufacturer", vehicle_id)
        model = cls._required_text(vehicle, "model", vehicle_id)
        variant = getattr(vehicle, "variant", None)
        if variant is not None and not isinstance(variant, str):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid variant")

        model_year = getattr(vehicle, "model_year", None)
        if (
            not isinstance(model_year, int)
            or isinstance(model_year, bool)
            or model_year < 1886
        ):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid model_year")

        return _VehicleSnapshot(
            vehicle_id=vehicle_id,
            manufacturer=manufacturer,
            model=model,
            variant=variant,
            model_year=model_year,
            ex_showroom_price=cls._decimal_price(
                getattr(vehicle, "ex_showroom_price", None),
                vehicle_id,
            ),
            vehicle_type=cls._optional_text(vehicle, "vehicle_type", vehicle_id),
            fuel_type=cls._optional_text(vehicle, "fuel_type", vehicle_id),
            transmission=cls._optional_text(vehicle, "transmission", vehicle_id),
        )

    @staticmethod
    def _required_text(vehicle: object, field: str, vehicle_id: int) -> str:
        value = getattr(vehicle, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}")
        return value

    @staticmethod
    def _optional_text(
        vehicle: object,
        field: str,
        vehicle_id: int,
    ) -> str | None:
        value = getattr(vehicle, field, None)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Vehicle {vehicle_id} has an invalid {field}")
        if value is None or not value.strip():
            return None
        return value

    @staticmethod
    def _normalize(value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.strip().casefold()

    @classmethod
    def _matching_reasons(
        cls,
        group: BuyerGroupResponse,
        vehicle: _VehicleSnapshot,
        preferences: dict[str, tuple[str | None, list[int]]],
    ) -> list[str] | None:
        price = vehicle.ex_showroom_price
        if not group.common_budget_min <= price <= group.common_budget_max:
            return None

        reasons = [
            "Ex-showroom price "
            f"{price} is within the group's ex-showroom budget interval "
            f"[{group.common_budget_min}, {group.common_budget_max}]."
        ]
        for group_field, vehicle_field in _PREFERENCE_FIELDS.items():
            preference, _ = preferences[group_field]
            if preference is None:
                continue
            vehicle_value = cls._normalize(getattr(vehicle, vehicle_field))
            if vehicle_value is None or vehicle_value != preference:
                return None
            reasons.append(
                f"Vehicle {vehicle_field.replace('_', ' ')} matches the "
                f"group's known {group_field.replace('_', ' ')} preference."
            )
        return reasons

    @classmethod
    def _unknown_information(
        cls,
        group: BuyerGroupResponse,
        vehicle: _VehicleSnapshot,
        preferences: dict[str, tuple[str | None, list[int]]],
    ) -> list[str]:
        information = list(_UNAVAILABLE_INFORMATION)
        for group_field, vehicle_field in _PREFERENCE_FIELDS.items():
            preference, unknown_buyer_ids = preferences[group_field]
            if unknown_buyer_ids:
                information.append(
                    f"{group_field.replace('_', ' ').capitalize()} is unknown "
                    f"for buyer IDs {unknown_buyer_ids}."
                )
            if preference is None:
                information.append(
                    f"The group has no known {group_field.replace('_', ' ')} "
                    "preference."
                )
            if getattr(vehicle, vehicle_field) is None:
                information.append(
                    f"Vehicle {vehicle.vehicle_id} has no recorded "
                    f"{vehicle_field.replace('_', ' ')}."
                )
        return information
