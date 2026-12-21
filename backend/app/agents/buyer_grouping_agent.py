"""Deterministic grouping of buyers with compatible budget intervals."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..models.buyer import Buyer


_PREFERENCE_FIELDS = ("vehicle_type", "fuel_preference", "transmission")


@dataclass(frozen=True)
class _BuyerSnapshot:
    buyer_id: int
    budget_min: Decimal
    budget_max: Decimal
    vehicle_type: str | None
    fuel_preference: str | None
    transmission: str | None
    location: str | None


class BuyerGroupingAgent:
    """Build explainable groups using budgets and known preferences."""

    def __init__(
        self,
        min_group_size: int = 2,
        max_group_size: int = 5,
    ) -> None:
        if (
            not isinstance(min_group_size, int)
            or isinstance(min_group_size, bool)
            or min_group_size < 2
        ):
            raise ValueError("min_group_size must be an integer of at least 2")
        if (
            not isinstance(max_group_size, int)
            or isinstance(max_group_size, bool)
            or max_group_size < min_group_size
        ):
            raise ValueError(
                "max_group_size must be an integer at least min_group_size"
            )

        self.min_group_size = min_group_size
        self.max_group_size = max_group_size

    def group_buyers(self, buyers: Iterable[Buyer]) -> dict:
        """Group buyers by full-group budget overlap without mutating inputs."""
        snapshots = sorted(
            (self._snapshot(buyer) for buyer in buyers),
            key=lambda buyer: buyer.buyer_id,
        )
        buyer_ids = [buyer.buyer_id for buyer in snapshots]
        if len(buyer_ids) != len(set(buyer_ids)):
            raise ValueError("Buyer IDs must be unique")

        groups: list[dict] = []
        ungrouped: list[_BuyerSnapshot] = []
        remaining = snapshots

        while remaining:
            seed = remaining[0]
            members = [seed]
            candidates = remaining[1:]
            while len(members) < self.max_group_size:
                compatible_candidates = [
                    candidate
                    for candidate in candidates
                    if self._group_is_compatible(members + [candidate])
                ]
                if not compatible_candidates:
                    break
                candidate = min(
                    compatible_candidates,
                    key=lambda buyer: (
                        self._location_priority(members, buyer),
                        buyer.buyer_id,
                    ),
                )
                members.append(candidate)
                candidates.remove(candidate)

            if len(members) >= self.min_group_size:
                groups.append(
                    self._build_group(
                        len(groups) + 1,
                        sorted(members, key=lambda buyer: buyer.buyer_id),
                    )
                )
                member_ids = {member.buyer_id for member in members}
                remaining = [
                    buyer
                    for buyer in remaining
                    if buyer.buyer_id not in member_ids
                ]
            else:
                ungrouped.append(seed)
                remaining = remaining[1:]

        return {
            "groups": groups,
            "ungrouped_buyers": [
                {
                    "buyer_id": buyer.buyer_id,
                    "reason": self._ungrouped_reason(buyer, snapshots),
                }
                for buyer in ungrouped
            ],
        }

    @staticmethod
    def _decimal_budget(value: object, field: str, buyer_id: int) -> Decimal:
        if isinstance(value, bool):
            raise ValueError(f"Buyer {buyer_id} has an invalid {field}")
        try:
            budget = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(f"Buyer {buyer_id} has an invalid {field}") from None
        if not budget.is_finite():
            raise ValueError(f"Buyer {buyer_id} has an invalid {field}")
        return budget

    @staticmethod
    def _optional_text(buyer: Buyer, field: str) -> str | None:
        value = getattr(buyer, field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Buyer {buyer.id} has an invalid {field}")
        return value

    @classmethod
    def _snapshot(cls, buyer: Buyer) -> _BuyerSnapshot:
        buyer_id = getattr(buyer, "id", None)
        if (
            not isinstance(buyer_id, int)
            or isinstance(buyer_id, bool)
        ):
            raise ValueError("Each buyer must have an integer ID")

        budget_min = cls._decimal_budget(
            getattr(buyer, "budget_min", None),
            "budget_min",
            buyer_id,
        )
        budget_max = cls._decimal_budget(
            getattr(buyer, "budget_max", None),
            "budget_max",
            buyer_id,
        )
        if budget_min > budget_max:
            raise ValueError(f"Buyer {buyer_id} has an invalid budget interval")
        if budget_min <= 0 or budget_max <= 0:
            raise ValueError(f"Buyer {buyer_id} has an invalid budget interval")

        return _BuyerSnapshot(
            buyer_id=buyer_id,
            budget_min=budget_min,
            budget_max=budget_max,
            vehicle_type=cls._optional_text(buyer, "vehicle_type"),
            fuel_preference=cls._optional_text(buyer, "fuel_preference"),
            transmission=cls._optional_text(buyer, "transmission"),
            location=cls._optional_text(buyer, "location"),
        )

    @staticmethod
    def _common_budget(
        members: list[_BuyerSnapshot],
    ) -> tuple[Decimal, Decimal] | None:
        lower = max(member.budget_min for member in members)
        upper = min(member.budget_max for member in members)
        if lower > upper:
            return None
        return lower, upper

    @classmethod
    def _group_is_compatible(cls, members: list[_BuyerSnapshot]) -> bool:
        if cls._common_budget(members) is None:
            return False
        return cls._known_preferences_match(members)

    @classmethod
    def _known_preferences_match(
        cls,
        members: list[_BuyerSnapshot],
    ) -> bool:
        for field in _PREFERENCE_FIELDS:
            known_values = {
                cls._normalize_preference(getattr(member, field))
                for member in members
            }
            known_values.discard(None)
            if len(known_values) > 1:
                return False
        return True

    @classmethod
    def _location_priority(
        cls,
        members: list[_BuyerSnapshot],
        candidate: _BuyerSnapshot,
    ) -> int:
        candidate_location = cls._normalize_location(candidate.location)
        if candidate_location is None:
            return 1
        known_locations = {
            cls._normalize_location(member.location)
            for member in members
        }
        known_locations.discard(None)
        if not known_locations:
            return 1
        return 0 if candidate_location in known_locations else 2

    @staticmethod
    def _normalize_preference(value: str | None) -> str | None:
        return value.strip().casefold() if value and value.strip() else None

    @staticmethod
    def _normalize_location(value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return " ".join(value.split()).casefold()

    @staticmethod
    def _compatibility_details(
        members: list[_BuyerSnapshot],
        field: str,
        normalizer: Callable[[str | None], str | None],
    ) -> dict:
        value_groups: dict[str, list[tuple[int, str]]] = {}
        unknown_buyer_ids = []
        for member in members:
            original_value = getattr(member, field)
            normalized_value = normalizer(original_value)
            if normalized_value is None:
                unknown_buyer_ids.append(member.buyer_id)
            else:
                value_groups.setdefault(normalized_value, []).append(
                    (member.buyer_id, original_value)
                )

        groups = [
            {
                "normalized_value": normalized_value,
                "buyer_ids": [buyer_id for buyer_id, _ in values],
                "original_values": [value for _, value in values],
            }
            for normalized_value, values in sorted(value_groups.items())
        ]
        return {
            "matching": [
                value_group
                for value_group in groups
                if len(value_group["buyer_ids"]) > 1
            ],
            "differing": groups if len(groups) > 1 else [],
            "observed_values": groups,
            "unknown_buyer_ids": unknown_buyer_ids,
        }

    def _build_group(
        self,
        group_number: int,
        members: list[_BuyerSnapshot],
    ) -> dict:
        common_budget = self._common_budget(members)
        if common_budget is None:
            raise ValueError("Cannot build a group without a common budget")
        common_budget_min, common_budget_max = common_budget

        preferences = {
            field: self._compatibility_details(
                members,
                field,
                self._normalize_preference,
            )
            for field in _PREFERENCE_FIELDS
        }
        locations = self._compatibility_details(
            members,
            "location",
            self._normalize_location,
        )
        unresolved_unknowns = [
            f"Buyer {buyer_id} has no recorded {field}."
            for field, details in preferences.items()
            for buyer_id in details["unknown_buyer_ids"]
        ]
        unresolved_unknowns.extend(
            f"Buyer {buyer_id} has no recorded location."
            for buyer_id in locations["unknown_buyer_ids"]
        )

        explanation = [
            "All members share the budget interval "
            f"[{common_budget_min}, {common_budget_max}].",
            "Known vehicle type, fuel preference, and transmission values must "
            "match; unknown values do not conflict.",
        ]
        explanation.extend(
            self._describe_values(field, details)
            for field, details in preferences.items()
        )
        explanation.append(self._describe_locations(locations))

        return {
            "group_id": f"group-{group_number}",
            "buyer_ids": [member.buyer_id for member in members],
            "member_count": len(members),
            "common_budget_min": common_budget_min,
            "common_budget_max": common_budget_max,
            "preference_compatibility": preferences,
            "location_compatibility": locations,
            "explanation": " ".join(explanation),
            "unresolved_unknowns": unresolved_unknowns,
        }

    @staticmethod
    def _describe_values(field: str, details: dict) -> str:
        value_descriptions = [
            f"{value_group['original_values']!r} for buyers "
            f"{value_group['buyer_ids']}"
            for value_group in details["observed_values"]
        ]
        if details["differing"]:
            description = (
                f"Known {field} preferences differ: "
                + "; ".join(value_descriptions)
                + "."
            )
        elif details["matching"]:
            description = (
                f"Known {field} preferences match: "
                + "; ".join(value_descriptions)
                + "."
            )
        elif value_descriptions:
            description = (
                f"Known {field} preference recorded: "
                + "; ".join(value_descriptions)
                + "."
            )
        else:
            description = f"No {field} preferences are recorded."
        if details["unknown_buyer_ids"]:
            description += (
                f" Unknown for buyers {details['unknown_buyer_ids']}."
            )
        return description

    @staticmethod
    def _describe_locations(details: dict) -> str:
        value_descriptions = [
            f"{value_group['original_values']!r} for buyers "
            f"{value_group['buyer_ids']}"
            for value_group in details["observed_values"]
        ]
        if details["differing"]:
            description = (
                "Recorded locations differ: "
                + "; ".join(value_descriptions)
                + ". Geographic proximity is not inferred."
            )
        elif details["matching"]:
            description = (
                "Recorded locations match: "
                + "; ".join(value_descriptions)
                + "."
            )
        elif value_descriptions:
            description = (
                "Only one location value is recorded: "
                + "; ".join(value_descriptions)
                + "."
            )
        else:
            description = "No member has a recorded location."
        if details["unknown_buyer_ids"]:
            description += f" Unknown for buyers {details['unknown_buyer_ids']}."
        return description

    def _ungrouped_reason(
        self,
        buyer: _BuyerSnapshot,
        all_buyers: list[_BuyerSnapshot],
    ) -> str:
        buyer_count = len(all_buyers)
        if buyer_count < self.min_group_size:
            return (
                f"Only {buyer_count} buyer(s) were supplied; the configured "
                f"minimum group size is {self.min_group_size}."
            )

        budget_compatible = [
            other
            for other in all_buyers
            if other.buyer_id != buyer.buyer_id
            and self._common_budget([buyer, other]) is not None
        ]
        if not budget_compatible:
            return (
                "Could not form a group meeting the configured minimum size "
                f"of {self.min_group_size} with one common budget interval."
            )

        preference_compatible = [
            other
            for other in budget_compatible
            if self._known_preferences_match([buyer, other])
        ]
        if not preference_compatible:
            return (
                "Could not form a group meeting the configured minimum size "
                f"of {self.min_group_size}: known vehicle type, fuel "
                "preference, or transmission conflicts with every "
                "budget-compatible buyer."
            )

        return (
            "Could not form a group meeting the configured minimum size "
            f"of {self.min_group_size} under full-group budget and preference "
            "constraints."
        )
