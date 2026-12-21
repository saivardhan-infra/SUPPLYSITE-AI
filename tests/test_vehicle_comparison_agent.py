import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from backend.app.agents.buyer_grouping_agent import BuyerGroupingAgent
from backend.app.agents.vehicle_comparison_agent import VehicleComparisonAgent
from backend.app.schemas.buyer import BuyerGroupResponse


def make_vehicle(
    vehicle_id: int,
    *,
    price: str = "20000",
    mileage: str | None = "18.5",
    mileage_unit: str | None = "km/l",
    safety_rating: str | None = "4",
    safety_rating_max: str | None = "5",
    safety_rating_system: str | None = "NCAP-A",
    model_year: int = 2026,
    vehicle_type: str | None = "SUV",
    fuel_type: str | None = "Hybrid",
    transmission: str | None = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model=f"Model {vehicle_id}",
        variant="Premium",
        model_year=model_year,
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        transmission=transmission,
        claimed_mileage=Decimal(mileage) if mileage is not None else None,
        mileage_unit=mileage_unit,
        safety_rating=(
            Decimal(safety_rating) if safety_rating is not None else None
        ),
        safety_rating_max=(
            Decimal(safety_rating_max) if safety_rating_max is not None else None
        ),
        safety_rating_system=safety_rating_system,
    )


def make_group(
    *,
    budget_min: str = "10000",
    budget_max: str = "40000",
    vehicle_type: str | None = "SUV",
    fuel_preference: str | None = "Hybrid",
    transmission: str | None = "Automatic",
) -> BuyerGroupResponse:
    buyers = [
        SimpleNamespace(
            id=buyer_id,
            budget_min=Decimal(budget_min),
            budget_max=Decimal(budget_max),
            vehicle_type=vehicle_type,
            fuel_preference=fuel_preference,
            transmission=transmission,
            location="Pune",
        )
        for buyer_id in (1, 2)
    ]
    return BuyerGroupResponse.model_validate(
        BuyerGroupingAgent().group_buyers(buyers)["groups"][0]
    )


class VehicleComparisonAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = VehicleComparisonAgent()

    def test_price_comparison_preserves_decimal_precision_and_has_no_score(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(2, price="10000.000000000000000002"),
                make_vehicle(1, price="10000.000000000000000001"),
            ],
            [2, 1],
            criteria=["ex_showroom_price"],
        )

        self.assertEqual(result.pareto_optimal_vehicle_ids, [1])
        first = result.comparisons[0]
        self.assertEqual(first.vehicle_id, 1)
        price_result = first.criterion_results[0]
        self.assertEqual(price_result.value, Decimal("10000.000000000000000001"))
        self.assertEqual(price_result.status, "available")
        self.assertIn("lower is preferred", price_result.explanation)
        self.assertFalse(hasattr(first, "score"))
        self.assertIn("No aggregate quality score", result.methodology)

    def test_mileage_compares_only_matching_units(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(1, mileage="15"),
                make_vehicle(2, mileage="20"),
            ],
            [1, 2],
            criteria=["mileage"],
        )

        mileage_results = [
            item.criterion_results[1] for item in result.comparisons
        ]
        self.assertTrue(all(item.status == "available" for item in mileage_results))
        self.assertEqual(result.pareto_optimal_vehicle_ids, [2])
        self.assertIn("higher is preferred", mileage_results[0].explanation)

        incomparable = self.agent.compare_vehicles(
            [
                make_vehicle(1, mileage="15", mileage_unit="km/l"),
                make_vehicle(2, mileage="20", mileage_unit="mpg"),
            ],
            [1, 2],
            criteria=["mileage"],
        )
        self.assertTrue(
            all(
                item.criterion_results[1].status == "incomparable"
                for item in incomparable.comparisons
            )
        )
        self.assertEqual(incomparable.pareto_optimal_vehicle_ids, [1, 2])

    def test_safety_uses_normalized_same_system_ratings(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(
                    1,
                    safety_rating="4",
                    safety_rating_max="5",
                ),
                make_vehicle(
                    2,
                    safety_rating="8",
                    safety_rating_max="10",
                ),
                make_vehicle(
                    3,
                    safety_rating="9",
                    safety_rating_max="10",
                ),
            ],
            [1, 2, 3],
            criteria=["safety"],
        )

        safety = {
            item.vehicle_id: item.criterion_results[2]
            for item in result.comparisons
        }
        self.assertEqual(safety[1].value, Decimal("0.8"))
        self.assertEqual(safety[2].value, Decimal("0.8"))
        self.assertEqual(safety[3].value, Decimal("0.9"))
        self.assertEqual(result.pareto_optimal_vehicle_ids, [3])

    def test_safety_system_mismatch_and_missing_data_are_reported(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(1, safety_rating="4", safety_rating_max="5"),
                make_vehicle(
                    2,
                    safety_rating="5",
                    safety_rating_max="5",
                    safety_rating_system="NCAP-B",
                ),
                make_vehicle(3, safety_rating=None),
            ],
            [1, 2, 3],
            criteria=["safety"],
        )

        statuses = {
            item.vehicle_id: item.criterion_results[2].status
            for item in result.comparisons
        }
        self.assertEqual(statuses, {1: "incomparable", 2: "incomparable", 3: "missing"})
        self.assertIn("rating is not recorded", result.comparisons[2].criterion_results[2].explanation)

    def test_missing_mileage_value_or_unit_is_not_invented(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(1, mileage=None),
                make_vehicle(2, mileage="16", mileage_unit=None),
            ],
            [1, 2],
            criteria=["mileage"],
        )

        statuses = [
            item.criterion_results[1].status for item in result.comparisons
        ]
        self.assertEqual(statuses, ["missing", "missing"])
        self.assertTrue(all(item.criterion_results[1].value is None for item in result.comparisons))

    def test_model_year_is_not_requested_unless_explicitly_selected(self) -> None:
        default = self.agent.compare_vehicles(
            [make_vehicle(1, model_year=2024), make_vehicle(2, model_year=2026)],
            [1, 2],
        )
        self.assertTrue(
            all(
                item.criterion_results[3].status == "not_requested"
                for item in default.comparisons
            )
        )

        requested = self.agent.compare_vehicles(
            [make_vehicle(1, model_year=2024), make_vehicle(2, model_year=2026)],
            [1, 2],
            criteria=["model_year"],
        )
        self.assertEqual(requested.pareto_optimal_vehicle_ids, [2])
        self.assertEqual(requested.comparisons[0].criterion_results[3].value, 2026)

    def test_pareto_dominance_and_ties(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(1, price="20000", mileage="15"),
                make_vehicle(2, price="18000", mileage="16"),
                make_vehicle(3, price="18000", mileage="16"),
                make_vehicle(4, price="19000", mileage="14"),
            ],
            [1, 2, 3, 4],
            criteria=["ex_showroom_price", "mileage"],
        )

        self.assertEqual(result.pareto_optimal_vehicle_ids, [2, 3])
        self.assertTrue(
            all(
                item.pareto_optimal
                for item in result.comparisons
                if item.vehicle_id in (2, 3)
            )
        )

    def test_output_order_is_deterministic_for_reversed_inputs(self) -> None:
        vehicles = [
            make_vehicle(4, price="22000"),
            make_vehicle(2, price="18000"),
            make_vehicle(1, price="18000"),
        ]
        first = self.agent.compare_vehicles(
            vehicles,
            [4, 2, 1],
            criteria=["ex_showroom_price"],
        )
        second = self.agent.compare_vehicles(
            list(reversed(vehicles)),
            [1, 4, 2],
            criteria=["ex_showroom_price"],
        )

        self.assertEqual(first, second)
        self.assertEqual(
            [item.vehicle_id for item in first.comparisons],
            [1, 2, 4],
        )

    def test_buyer_group_marks_conflicts_and_unverified_vehicles(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(1, price="20000"),
                make_vehicle(2, price="45000"),
                make_vehicle(3, vehicle_type=None),
            ],
            [1, 2, 3],
            buyer_group=make_group(),
            criteria=["ex_showroom_price"],
        )

        eligibility = {
            item.vehicle_id: item.eligibility for item in result.comparisons
        }
        self.assertEqual(eligibility, {1: "eligible", 2: "ineligible", 3: "unverified"})
        self.assertEqual(result.pareto_optimal_vehicle_ids, [1])
        self.assertTrue(
            any("outside" in reason for reason in result.comparisons[1].eligibility_reasons)
        )

    def test_incompatible_known_preference_is_not_silently_included(self) -> None:
        result = self.agent.compare_vehicles(
            [
                make_vehicle(1, vehicle_type="Sedan"),
                make_vehicle(2, vehicle_type="SUV"),
            ],
            [1, 2],
            buyer_group=make_group(),
            criteria=["ex_showroom_price"],
        )

        ineligible = next(item for item in result.comparisons if item.vehicle_id == 1)
        self.assertEqual(ineligible.eligibility, "ineligible")
        self.assertTrue(ineligible.eligibility_reasons)
        self.assertFalse(ineligible.pareto_optimal)

    def test_input_records_and_group_are_not_modified(self) -> None:
        vehicles = [make_vehicle(1), make_vehicle(2)]
        group = make_group()
        original_vehicles = deepcopy(vehicles)
        original_group = group.model_copy(deep=True)

        self.agent.compare_vehicles(
            vehicles,
            [2, 1],
            buyer_group=group,
        )

        self.assertEqual(vehicles, original_vehicles)
        self.assertEqual(group, original_group)

    def test_invalid_duplicate_and_unknown_ids_are_rejected(self) -> None:
        vehicles = [make_vehicle(1), make_vehicle(2)]
        for ids in ([1], [1, 1], [0, 2], [True, 2]):
            with self.subTest(ids=ids):
                with self.assertRaises(ValueError):
                    self.agent.compare_vehicles(vehicles, ids)

        with self.assertRaisesRegex(ValueError, "Unknown vehicle IDs"):
            self.agent.compare_vehicles(vehicles, [1, 3])

    def test_duplicate_vehicle_records_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "collection must be unique"):
            self.agent.compare_vehicles(
                [make_vehicle(1), make_vehicle(1)],
                [1, 2],
            )

    def test_vehicle_id_sort_option_is_deterministic(self) -> None:
        result = self.agent.compare_vehicles(
            [make_vehicle(3), make_vehicle(1), make_vehicle(2)],
            [3, 1, 2],
            sort_by="vehicle_id",
        )
        self.assertEqual([item.vehicle_id for item in result.comparisons], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
