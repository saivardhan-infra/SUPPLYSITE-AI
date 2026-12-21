import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from backend.app.agents.buyer_grouping_agent import BuyerGroupingAgent
from backend.app.agents.vehicle_matching_agent import VehicleMatchingAgent
from backend.app.schemas.buyer import BuyerGroupResponse


def make_buyer(
    buyer_id: int,
    *,
    budget_min: str = "10000",
    budget_max: str = "20000",
    vehicle_type: str | None = "SUV",
    fuel_preference: str | None = "Hybrid",
    transmission: str | None = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        budget_min=Decimal(budget_min),
        budget_max=Decimal(budget_max),
        vehicle_type=vehicle_type,
        fuel_preference=fuel_preference,
        transmission=transmission,
        location="Pune",
    )


def make_group(
    *,
    budget_min: str = "10000",
    budget_max: str = "20000",
    vehicle_type: str | None = "SUV",
    fuel_preference: str | None = "Hybrid",
    transmission: str | None = "Automatic",
) -> BuyerGroupResponse:
    grouping = BuyerGroupingAgent().group_buyers(
        [
            make_buyer(
                1,
                budget_min=budget_min,
                budget_max=budget_max,
                vehicle_type=vehicle_type,
                fuel_preference=fuel_preference,
                transmission=transmission,
            ),
            make_buyer(
                2,
                budget_min=budget_min,
                budget_max=budget_max,
                vehicle_type=vehicle_type,
                fuel_preference=fuel_preference,
                transmission=transmission,
            ),
        ]
    )
    return BuyerGroupResponse.model_validate(grouping["groups"][0])


def make_vehicle(
    vehicle_id: int,
    *,
    price: Decimal | str = Decimal("15000"),
    vehicle_type: str | None = "SUV",
    fuel_type: str | None = "Hybrid",
    transmission: str | None = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model="Example",
        variant="Premium",
        model_year=2026,
        ex_showroom_price=price if isinstance(price, Decimal) else Decimal(price),
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        transmission=transmission,
    )


class VehicleMatchingAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = VehicleMatchingAgent()

    def test_fully_matching_vehicle_is_returned_with_ex_showroom_basis(self) -> None:
        result = self.agent.match_vehicles(make_group(), [make_vehicle(1)])

        self.assertEqual(len(result), 1)
        match = result[0]
        self.assertEqual(
            {
                "vehicle_id": match["vehicle_id"],
                "manufacturer": match["manufacturer"],
                "model": match["model"],
                "variant": match["variant"],
                "model_year": match["model_year"],
                "ex_showroom_price": match["ex_showroom_price"],
                "price_basis": match["price_basis"],
                "match_score": match["match_score"],
            },
            {
                "vehicle_id": 1,
                "manufacturer": "Example Motors",
                "model": "Example",
                "variant": "Premium",
                "model_year": 2026,
                "ex_showroom_price": Decimal("15000"),
                "price_basis": "ex_showroom",
                "match_score": 100,
            },
        )
        self.assertEqual(len(match["matching_reasons"]), 4)
        self.assertTrue(match["unknown_information"])

    def test_vehicles_below_or_above_budget_are_filtered(self) -> None:
        result = self.agent.match_vehicles(
            make_group(),
            [
                make_vehicle(1, price="9999.99"),
                make_vehicle(2, price="20000.01"),
                make_vehicle(3, price="10000"),
                make_vehicle(4, price="20000"),
            ],
        )

        self.assertEqual([match["vehicle_id"] for match in result], [3, 4])

    def test_vehicle_type_mismatch_is_filtered(self) -> None:
        result = self.agent.match_vehicles(
            make_group(),
            [make_vehicle(1, vehicle_type="Sedan")],
        )
        self.assertEqual(result, [])

    def test_fuel_mismatch_is_filtered(self) -> None:
        result = self.agent.match_vehicles(
            make_group(),
            [make_vehicle(1, fuel_type="Petrol")],
        )
        self.assertEqual(result, [])

    def test_transmission_mismatch_is_filtered(self) -> None:
        result = self.agent.match_vehicles(
            make_group(),
            [make_vehicle(1, transmission="Manual")],
        )
        self.assertEqual(result, [])

    def test_unknown_buyer_preferences_do_not_cause_mismatches(self) -> None:
        result = self.agent.match_vehicles(
            make_group(
                vehicle_type=None,
                fuel_preference=None,
                transmission=None,
            ),
            [make_vehicle(1, vehicle_type="Sedan", fuel_type="Petrol")],
        )

        self.assertEqual([match["vehicle_id"] for match in result], [1])
        self.assertTrue(
            any(
                "no known vehicle type preference" in item
                for item in result[0]["unknown_information"]
            )
        )

    def test_partial_unknown_preference_enforces_known_value_and_reports_ids(
        self,
    ) -> None:
        group_data = BuyerGroupingAgent().group_buyers(
            [
                make_buyer(1, fuel_preference="Hybrid"),
                make_buyer(2, fuel_preference=None),
            ]
        )["groups"][0]
        group = BuyerGroupResponse.model_validate(group_data)

        result = self.agent.match_vehicles(
            group,
            [
                make_vehicle(1, fuel_type="Hybrid"),
                make_vehicle(2, fuel_type="Petrol"),
            ],
        )

        self.assertEqual([match["vehicle_id"] for match in result], [1])
        self.assertIn(
            "Fuel preference is unknown for buyer IDs [2].",
            result[0]["unknown_information"],
        )

    def test_contradictory_compatibility_details_are_rejected(self) -> None:
        base_group = make_group().model_dump(mode="python")
        mutations = (
            lambda details: details.update(matching=[]),
            lambda details: details.update(
                differing=deepcopy(details["observed_values"])
            ),
            lambda details: details.update(observed_values=[]),
        )

        for mutate in mutations:
            with self.subTest(mutation=mutate):
                group_data = deepcopy(base_group)
                details = group_data["preference_compatibility"]["vehicle_type"]
                mutate(details)

                with self.assertRaisesRegex(
                    ValueError,
                    "inconsistent vehicle_type matching/differing/observed_values",
                ):
                    self.agent.match_vehicles(
                        group_data,
                        [make_vehicle(1)],
                    )

    def test_actual_buyer_grouping_output_is_accepted(self) -> None:
        group_data = BuyerGroupingAgent().group_buyers(
            [make_buyer(1), make_buyer(2)]
        )["groups"][0]

        result = self.agent.match_vehicles(group_data, [make_vehicle(1)])

        self.assertEqual([match["vehicle_id"] for match in result], [1])

    def test_case_and_outer_whitespace_are_normalized(self) -> None:
        result = self.agent.match_vehicles(
            make_group(
                vehicle_type="  sUv ",
                fuel_preference=" hYbRiD ",
                transmission=" AUTOMATIC ",
            ),
            [
                make_vehicle(
                    1,
                    vehicle_type="SUV ",
                    fuel_type=" hybrid",
                    transmission="automatic",
                )
            ],
        )
        self.assertEqual([match["vehicle_id"] for match in result], [1])

    def test_decimal_precision_is_preserved_in_budget_comparison(self) -> None:
        group = make_group(
            budget_min="10000.000000000000000001",
            budget_max="20000.000000000000000001",
        )
        result = self.agent.match_vehicles(
            group,
            [
                make_vehicle(
                    1,
                    price=Decimal("10000.000000000000000000"),
                ),
                make_vehicle(
                    2,
                    price=Decimal("10000.000000000000000001"),
                ),
            ],
        )

        self.assertEqual([match["vehicle_id"] for match in result], [2])
        self.assertEqual(
            result[0]["ex_showroom_price"],
            Decimal("10000.000000000000000001"),
        )

    def test_empty_vehicle_list_returns_no_matches(self) -> None:
        self.assertEqual(self.agent.match_vehicles(make_group(), []), [])

    def test_ranking_is_deterministic_with_vehicle_id_tie_breaker(self) -> None:
        vehicles = [make_vehicle(3), make_vehicle(1), make_vehicle(2)]

        first = self.agent.match_vehicles(make_group(), vehicles)
        repeated = self.agent.match_vehicles(make_group(), list(reversed(vehicles)))

        self.assertEqual(
            [match["vehicle_id"] for match in first],
            [1, 2, 3],
        )
        self.assertEqual(first, repeated)

    def test_score_is_documented_as_eligibility_not_quality_or_confidence(
        self,
    ) -> None:
        matches = self.agent.match_vehicles(
            make_group(),
            [make_vehicle(1), make_vehicle(2)],
        )
        documentation = " ".join(
            (VehicleMatchingAgent.match_vehicles.__doc__ or "").split()
        )

        self.assertEqual([match["match_score"] for match in matches], [100, 100])
        self.assertIn("``match_score=100``", documentation)
        self.assertIn("passed all known eligibility constraints", documentation)
        self.assertIn(
            "not a ranking-quality score, probability, or",
            documentation,
        )
        self.assertIn(
            "float budget bounds may",
            documentation,
        )

    def test_buyer_group_and_vehicle_records_remain_unchanged(self) -> None:
        group = make_group()
        vehicle = make_vehicle(1)
        original_group = group.model_copy(deep=True)
        original_vehicle = deepcopy(vehicle)

        self.agent.match_vehicles(group, [vehicle])

        self.assertEqual(group, original_group)
        self.assertEqual(vehicle, original_vehicle)


if __name__ == "__main__":
    unittest.main()
