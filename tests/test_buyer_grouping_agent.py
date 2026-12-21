import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from backend.app.agents.buyer_grouping_agent import BuyerGroupingAgent


def make_buyer(
    buyer_id: int,
    budget_min: str = "20000",
    budget_max: str = "40000",
    vehicle_type: str | None = "SUV",
    fuel_preference: str | None = "hybrid",
    transmission: str | None = "automatic",
    location: str | None = "Pune",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal(budget_min),
        budget_max=Decimal(budget_max),
        vehicle_type=vehicle_type,
        fuel_preference=fuel_preference,
        transmission=transmission,
        location=location,
    )


class BuyerGroupingAgentTests(unittest.TestCase):
    def test_compatible_buyers_form_a_group(self) -> None:
        buyers = [
            make_buyer(1, "20000", "35000"),
            make_buyer(2, "25000", "40000"),
        ]

        result = BuyerGroupingAgent().group_buyers(buyers)

        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["buyer_ids"], [1, 2])
        self.assertEqual(group["member_count"], 2)
        self.assertEqual(group["common_budget_min"], Decimal("25000"))
        self.assertEqual(group["common_budget_max"], Decimal("35000"))
        self.assertEqual(result["ungrouped_buyers"], [])

    def test_non_overlapping_budgets_are_not_grouped(self) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(1, "10000", "20000"),
                make_buyer(2, "25000", "35000"),
            ]
        )

        self.assertEqual(result["groups"], [])
        self.assertEqual(
            [item["buyer_id"] for item in result["ungrouped_buyers"]],
            [1, 2],
        )
        self.assertTrue(all(item["reason"] for item in result["ungrouped_buyers"]))

    def test_missing_preferences_are_unknown_not_incompatible(self) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(
                    1,
                    vehicle_type=None,
                    fuel_preference="",
                    transmission=None,
                ),
                make_buyer(
                    2,
                    vehicle_type="SUV",
                    fuel_preference="Hybrid",
                    transmission="Automatic",
                ),
            ]
        )

        group = result["groups"][0]
        self.assertEqual(group["buyer_ids"], [1, 2])
        for field in ("vehicle_type", "fuel_preference", "transmission"):
            details = group["preference_compatibility"][field]
            self.assertEqual(details["unknown_buyer_ids"], [1])
            self.assertEqual(details["differing"], [])
        self.assertEqual(
            set(group["unresolved_unknowns"]),
            {
                "Buyer 1 has no recorded vehicle_type.",
                "Buyer 1 has no recorded fuel_preference.",
                "Buyer 1 has no recorded transmission.",
            },
        )
        self.assertIn("Unknown for buyers [1]", group["explanation"])

    def test_automatic_and_manual_buyers_cannot_share_a_group(self) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(
                    1,
                    transmission="Automatic",
                    location="Visakhapatnam",
                ),
                make_buyer(
                    3,
                    transmission="Manual",
                    location="Vijayawada",
                ),
                make_buyer(
                    4,
                    transmission="Manual",
                    location="Vijayawada",
                ),
                make_buyer(
                    5,
                    transmission="Manual",
                    location="Vijayawada",
                ),
            ]
        )

        self.assertEqual(
            [group["buyer_ids"] for group in result["groups"]],
            [[3, 4, 5]],
        )
        self.assertEqual(
            [item["buyer_id"] for item in result["ungrouped_buyers"]],
            [1],
        )
        self.assertIn("known vehicle type, fuel", result["ungrouped_buyers"][0]["reason"])

    def test_buyers_with_different_fuel_preferences_cannot_share_a_group(
        self,
    ) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(1, fuel_preference="Petrol"),
                make_buyer(2, fuel_preference="Diesel"),
            ]
        )

        self.assertEqual(result["groups"], [])
        self.assertEqual(
            [item["buyer_id"] for item in result["ungrouped_buyers"]],
            [1, 2],
        )

    def test_buyers_with_different_vehicle_types_cannot_share_a_group(
        self,
    ) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(1, vehicle_type="SUV"),
                make_buyer(2, vehicle_type="Sedan"),
            ]
        )

        self.assertEqual(result["groups"], [])
        self.assertEqual(
            [item["buyer_id"] for item in result["ungrouped_buyers"]],
            [1, 2],
        )

    def test_preference_and_location_normalization(self) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(
                    1,
                    vehicle_type=" SUV ",
                    location="New   York ",
                ),
                make_buyer(
                    2,
                    vehicle_type="suv",
                    location="new york",
                ),
            ]
        )

        group = result["groups"][0]
        vehicle_details = group["preference_compatibility"]["vehicle_type"]
        self.assertEqual(vehicle_details["matching"][0]["buyer_ids"], [1, 2])
        self.assertEqual(
            group["location_compatibility"]["matching"][0]["buyer_ids"],
            [1, 2],
        )

    def test_different_locations_are_reported_without_proximity_assumptions(
        self,
    ) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(1, location="Pune"),
                make_buyer(2, location="Mumbai"),
            ]
        )

        group = result["groups"][0]
        self.assertEqual(group["buyer_ids"], [1, 2])
        self.assertEqual(len(group["location_compatibility"]["differing"]), 2)
        self.assertIn(
            "geographic proximity is not inferred",
            group["explanation"].casefold(),
        )

    def test_same_location_is_preferred_when_selecting_group_members(self) -> None:
        result = BuyerGroupingAgent(max_group_size=3).group_buyers(
            [
                make_buyer(1, location="Vijayawada"),
                make_buyer(2, location="Visakhapatnam"),
                make_buyer(3, location=" Vijayawada "),
            ]
        )

        group = result["groups"][0]
        self.assertEqual(group["buyer_ids"], [1, 2, 3])
        self.assertEqual(
            group["location_compatibility"]["matching"][0]["buyer_ids"],
            [1, 3],
        )
        self.assertEqual(
            group["location_compatibility"]["differing"][1]["buyer_ids"],
            [2],
        )

    def test_minimum_group_size_is_enforced(self) -> None:
        result = BuyerGroupingAgent(min_group_size=3).group_buyers(
            [make_buyer(1), make_buyer(2)]
        )

        self.assertEqual(result["groups"], [])
        self.assertEqual(len(result["ungrouped_buyers"]), 2)
        self.assertTrue(
            all(
                "minimum group size is 3" in item["reason"]
                for item in result["ungrouped_buyers"]
            )
        )

    def test_maximum_group_size_splits_compatible_buyers_deterministically(
        self,
    ) -> None:
        result = BuyerGroupingAgent(max_group_size=3).group_buyers(
            [make_buyer(buyer_id) for buyer_id in range(1, 6)]
        )

        self.assertEqual(
            [group["buyer_ids"] for group in result["groups"]],
            [[1, 2, 3], [4, 5]],
        )
        self.assertTrue(
            all(group["member_count"] <= 3 for group in result["groups"])
        )

    def test_rejects_invalid_group_size_configuration(self) -> None:
        for options in (
            {"min_group_size": 1},
            {"min_group_size": True},
            {"max_group_size": 1},
            {"min_group_size": 4, "max_group_size": 3},
            {"max_group_size": 2.5},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    BuyerGroupingAgent(**options)

    def test_output_is_deterministic_for_repeated_and_reordered_inputs(self) -> None:
        buyers = [
            make_buyer(3, "15000", "25000"),
            make_buyer(1, "10000", "20000"),
            make_buyer(2, "18000", "30000"),
        ]
        agent = BuyerGroupingAgent()

        first = agent.group_buyers(buyers)
        repeated = agent.group_buyers(buyers)
        reordered = agent.group_buyers(list(reversed(buyers)))

        self.assertEqual(first, repeated)
        self.assertEqual(first, reordered)

    def test_buyers_who_cannot_be_grouped_get_reasons(self) -> None:
        result = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(1, "10000", "15000"),
                make_buyer(2, "30000", "35000"),
                make_buyer(3, "50000", "55000"),
            ]
        )

        self.assertEqual(result["groups"], [])
        self.assertEqual(
            [item["buyer_id"] for item in result["ungrouped_buyers"]],
            [1, 2, 3],
        )
        self.assertTrue(all(item["reason"] for item in result["ungrouped_buyers"]))

    def test_validates_the_whole_group_budget_intersection(self) -> None:
        buyers = [
            make_buyer(1, "10", "20"),
            make_buyer(2, "15", "25"),
            make_buyer(3, "22", "30"),
        ]
        original = deepcopy(buyers)

        result = BuyerGroupingAgent(max_group_size=3).group_buyers(buyers)

        self.assertEqual([group["buyer_ids"] for group in result["groups"]], [[1, 2]])
        self.assertEqual(result["groups"][0]["common_budget_min"], Decimal("15"))
        self.assertEqual(result["groups"][0]["common_budget_max"], Decimal("20"))
        self.assertEqual([item["buyer_id"] for item in result["ungrouped_buyers"]], [3])
        self.assertEqual(buyers, original)


if __name__ == "__main__":
    unittest.main()
