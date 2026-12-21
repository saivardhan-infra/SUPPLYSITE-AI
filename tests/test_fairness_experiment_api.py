import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_PATH = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_PATH not in sys.path:
    sys.path.insert(0, BACKEND_PATH)

from backend.app.api.fairness import get_db, router as fairness_router


_DEFAULT = object()


def make_buyer(
    buyer_id: int,
    *,
    vehicle_type: str = "SUV",
    budget_max: str = "1000",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal("10"),
        budget_max=Decimal(budget_max),
        vehicle_type=vehicle_type,
        fuel_preference="Hybrid",
        transmission="Automatic",
        location="Pune",
    )


def make_vehicle(
    vehicle_id: int = 7,
    *,
    price: str = "100.00",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model="Example",
        variant="Premium",
        model_year=2025,
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type="SUV",
        fuel_type="Hybrid",
        transmission="Automatic",
        source_name="Example source",
        source_url="https://example.test/vehicle",
    )


def make_scenario(
    scenario_id: str,
    buyer_ids: tuple[int, ...] | list[int],
    *,
    quantities: dict[int, int] | None = None,
    rate: str | None = "0.10",
    fixed_discount: str | None = None,
    currency: str = "INR",
    currency_decimal_places: int = 2,
) -> dict:
    quantities = (
        {buyer_id: 1 for buyer_id in buyer_ids}
        if quantities is None
        else quantities
    )
    return {
        "scenario_id": scenario_id,
        "buyer_ids": list(buyer_ids),
        "assumptions": {
            "currency": currency,
            "currency_decimal_places": currency_decimal_places,
            "assumed_purchase_quantities": [
                {"buyer_id": buyer_id, "quantity": quantity}
                for buyer_id, quantity in quantities.items()
            ],
            "assumed_discount_rate": rate,
            "assumed_discount_per_vehicle": fixed_discount,
        },
    }


def valid_request(
    scenarios: list[dict] | None = None,
    *,
    vehicle_id: int = 7,
) -> dict:
    if scenarios is None:
        scenarios = [
            make_scenario(
                "zeta",
                (1, 2),
                quantities={1: 1, 2: 3},
                fixed_discount="10",
                rate=None,
            ),
            make_scenario(
                "alpha",
                (3, 4),
                quantities={3: 1, 4: 1},
                rate="0.05",
            ),
        ]
    return {"vehicle_id": vehicle_id, "scenarios": scenarios}


class FairnessExperimentAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(fairness_router, prefix="/fairness")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.buyers = [make_buyer(buyer_id) for buyer_id in range(1, 6)]
        self.vehicle = make_vehicle()

    def tearDown(self) -> None:
        self.client.close()

    def post_experiment(
        self,
        request: dict | None = None,
        *,
        buyers: list[SimpleNamespace] | None = None,
        vehicle: SimpleNamespace | None | object = _DEFAULT,
    ):
        vehicle_result = self.vehicle if vehicle is _DEFAULT else vehicle
        with (
            patch(
                "backend.app.api.fairness.buyer_service.get_buyers",
                return_value=self.buyers if buyers is None else buyers,
            ) as get_buyers,
            patch(
                "backend.app.api.fairness.vehicle_service.get_vehicle",
                return_value=vehicle_result,
            ) as get_vehicle,
        ):
            response = self.client.post(
                "/fairness/experiments/simulate",
                json=valid_request() if request is None else request,
            )
        return response, get_buyers, get_vehicle

    def test_multiple_scenarios_return_complete_results_in_sorted_order(self) -> None:
        response, get_buyers, get_vehicle = self.post_experiment()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            payload["methodology_version"],
            "fairness-simulation-v1",
        )
        self.assertEqual(
            payload["scenario_relationship"],
            "independent_alternatives_not_additive",
        )
        self.assertEqual(
            [item["scenario_id"] for item in payload["scenario_results"]],
            ["alpha", "zeta"],
        )
        self.assertEqual(
            payload["scenario_results"][1]["simulation"][
                "equal_allocation"
            ]["total_hypothetical_group_discount"],
            "40.00",
        )
        self.assertEqual(
            payload["scenario_results"][1]["normalized_assumptions"][
                "assumed_purchase_quantities"
            ],
            [
                {"buyer_id": 1, "quantity": 1},
                {"buyer_id": 2, "quantity": 3},
            ],
        )
        self.assertEqual(
            payload["scenario_results"][1]["simulation"]["vehicle"][
                "price_basis"
            ],
            "ex_showroom",
        )
        self.assertNotIn("total_benefit", payload)
        self.assertNotIn("fairness_score", payload)
        get_buyers.assert_called_once_with(self.db)
        get_vehicle.assert_called_once_with(self.db, 7)

    def test_unequal_quantities_produce_distinct_allocation_methods(self) -> None:
        request = valid_request(
            [
                make_scenario(
                    "unequal",
                    (1, 2),
                    quantities={1: 1, 2: 3},
                    fixed_discount="10",
                    rate=None,
                ),
                make_scenario("other", (3, 4), rate="0"),
            ]
        )
        response, _, _ = self.post_experiment(request)

        self.assertEqual(response.status_code, 200)
        simulation = response.json()["scenario_results"][1]["simulation"]
        self.assertEqual(
            [
                item["benefit"]
                for item in simulation["equal_allocation"]["per_buyer"]
            ],
            ["20.00", "20.00"],
        )
        self.assertEqual(
            [
                item["benefit"]
                for item in simulation["proportional_allocation"]["per_buyer"]
            ],
            ["10.00", "30.00"],
        )

    def test_unknown_buyer_returns_404_with_affected_scenario(self) -> None:
        request = valid_request(
            [
                make_scenario("known", (1, 2)),
                make_scenario("missing-buyer", (1, 99)),
            ]
        )
        response, _, get_vehicle = self.post_experiment(request)

        self.assertEqual(response.status_code, 404)
        self.assertIn("missing-buyer", response.json()["detail"])
        self.assertIn("99", response.json()["detail"])
        get_vehicle.assert_not_called()

    def test_unknown_vehicle_returns_404(self) -> None:
        response, _, _ = self.post_experiment(vehicle=None)

        self.assertEqual(response.status_code, 404)
        self.assertIn("Vehicle not found", response.json()["detail"])
        self.assertIn("alpha", response.json()["detail"])
        self.assertIn("zeta", response.json()["detail"])

    def test_invalid_scenario_ids_and_buyer_ids_return_422(self) -> None:
        cases = [
            [
                make_scenario("duplicate", (1, 2)),
                make_scenario("DUPLICATE", (2, 3)),
            ],
            [
                make_scenario("bad id", (1, 2)),
                make_scenario("other", (2, 3)),
            ],
            [
                make_scenario("duplicate-buyers", (1, 1)),
                make_scenario("other", (2, 3)),
            ],
            [
                make_scenario("invalid-buyer", (True, 2)),
                make_scenario("other", (2, 3)),
            ],
            [
                make_scenario("single-member", (1,)),
                make_scenario("other", (2, 3)),
            ],
            [
                make_scenario("six-members", (1, 2, 3, 4, 5, 6)),
                make_scenario("other", (2, 3)),
            ],
            [make_scenario("only-one", (1, 2))],
        ]
        for scenarios in cases:
            with self.subTest(scenarios=scenarios):
                with patch(
                    "backend.app.api.fairness.buyer_service.get_buyers"
                ) as get_buyers:
                    response = self.client.post(
                        "/fairness/experiments/simulate",
                        json=valid_request(scenarios),
                    )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_missing_duplicate_and_extra_quantities_return_422(self) -> None:
        invalid_quantities = [
            [{"buyer_id": 1, "quantity": 1}],
            [
                {"buyer_id": 1, "quantity": 1},
                {"buyer_id": 1, "quantity": 2},
            ],
            [
                {"buyer_id": 1, "quantity": 1},
                {"buyer_id": 2, "quantity": 1},
                {"buyer_id": 3, "quantity": 1},
            ],
            [
                {"buyer_id": 1, "quantity": 0},
                {"buyer_id": 2, "quantity": 1},
            ],
        ]
        for quantities in invalid_quantities:
            scenarios = [
                make_scenario("bad-quantities", (1, 2)),
                make_scenario("other", (3, 4)),
            ]
            scenarios[0]["assumptions"]["assumed_purchase_quantities"] = quantities
            with self.subTest(quantities=quantities):
                response, get_buyers, _ = self.post_experiment(
                    valid_request(scenarios)
                )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_mixed_currency_precision_and_invalid_discount_assumptions_return_422(
        self,
    ) -> None:
        invalid_scenarios = [
            [
                make_scenario("inr", (1, 2)),
                make_scenario("usd", (3, 4), currency="USD"),
            ],
            [
                make_scenario("two-decimals", (1, 2)),
                make_scenario(
                    "zero-decimals",
                    (3, 4),
                    currency_decimal_places=0,
                ),
            ],
            [
                make_scenario(
                    "both-discounts",
                    (1, 2),
                    rate="0.1",
                    fixed_discount="5",
                ),
                make_scenario("other", (3, 4)),
            ],
            [
                make_scenario(
                    "no-discount",
                    (1, 2),
                    rate=None,
                    fixed_discount=None,
                ),
                make_scenario("other", (3, 4)),
            ],
        ]
        for scenarios in invalid_scenarios:
            with self.subTest(scenarios=scenarios):
                response, get_buyers, _ = self.post_experiment(
                    valid_request(scenarios)
                )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_fixed_discount_above_price_returns_422(self) -> None:
        response, get_buyers, get_vehicle = self.post_experiment(
            valid_request(
                [
                    make_scenario(
                        "fixed-too-large",
                        (1, 2),
                        rate=None,
                        fixed_discount="100.01",
                    ),
                    make_scenario("other", (3, 4)),
                ]
            )
        )

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_called_once_with(self.db)
        get_vehicle.assert_called_once_with(self.db, 7)

    def test_two_and_five_member_scenarios_are_accepted(self) -> None:
        response, _, _ = self.post_experiment(
            valid_request(
                [
                    make_scenario("two", (1, 2)),
                    make_scenario("five", (1, 2, 3, 4, 5)),
                ]
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [
                item["simulation"]["buyer_group"]["member_count"]
                for item in response.json()["scenario_results"]
            ],
            [5, 2],
        )

    def test_whole_batch_is_rejected_with_failing_scenario_id(self) -> None:
        buyers = [
            make_buyer(1),
            make_buyer(2),
            make_buyer(3),
            make_buyer(4, vehicle_type="Sedan"),
            make_buyer(5),
        ]
        request = valid_request(
            [
                make_scenario("a-valid", (1, 2)),
                make_scenario("z-incompatible", (1, 4)),
            ]
        )
        response, _, _ = self.post_experiment(request, buyers=buyers)

        self.assertEqual(response.status_code, 422)
        self.assertIn("z-incompatible", response.json()["detail"])
        self.assertNotIn("scenario_results", response.json())

    def test_ineligible_vehicle_identifies_the_scenario(self) -> None:
        request = valid_request(
            [
                make_scenario("a-ineligible", (1, 2)),
                make_scenario("z-valid", (3, 4)),
            ]
        )
        response, _, _ = self.post_experiment(
            request,
            vehicle=make_vehicle(price="1001.00"),
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("a-ineligible", response.json()["detail"])

    def test_zero_and_maximum_discount_boundaries(self) -> None:
        response, _, _ = self.post_experiment(
            valid_request(
                [
                    make_scenario("zero", (1, 2), rate="0"),
                    make_scenario("maximum", (3, 4), rate="1"),
                    make_scenario(
                        "maximum-fixed",
                        (1, 2),
                        rate=None,
                        fixed_discount="100",
                    ),
                ]
            )
        )

        self.assertEqual(response.status_code, 200)
        by_id = {
            item["scenario_id"]: item["simulation"]
            for item in response.json()["scenario_results"]
        }
        self.assertEqual(
            by_id["zero"]["equal_allocation"][
                "total_hypothetical_group_discount"
            ],
            "0.00",
        )
        self.assertEqual(
            by_id["maximum"]["equal_allocation"][
                "total_hypothetical_group_discount"
            ],
            "200.00",
        )
        self.assertEqual(
            by_id["maximum-fixed"]["equal_allocation"][
                "total_hypothetical_group_discount"
            ],
            "200.00",
        )

    def test_existing_day_13_and_day_14_endpoints_remain_available(self) -> None:
        with (
            patch(
                "backend.app.api.fairness.buyer_service.get_buyers",
                return_value=self.buyers,
            ),
            patch(
                "backend.app.api.fairness.vehicle_service.get_vehicle",
                return_value=self.vehicle,
            ),
        ):
            evaluation = self.client.post(
                "/fairness/evaluate",
                json={"buyer_ids": [1, 2], "vehicle_id": 7},
            )
            simulation = self.client.post(
                "/fairness/simulate",
                json={
                    "buyer_ids": [1, 2],
                    "vehicle_id": 7,
                    "scenario": {
                        "currency": "INR",
                        "currency_decimal_places": 2,
                        "assumed_purchase_quantities": [
                            {"buyer_id": 1, "quantity": 1},
                            {"buyer_id": 2, "quantity": 1},
                        ],
                        "assumed_discount_rate": "0.1",
                    },
                },
            )

        self.assertEqual(evaluation.status_code, 200)
        self.assertEqual(
            evaluation.json()["benefit_allocation"]["status"],
            "not_provided",
        )
        self.assertEqual(simulation.status_code, 200)
        self.assertEqual(
            simulation.json()["equal_allocation"][
                "total_hypothetical_group_discount"
            ],
            "20.00",
        )


if __name__ == "__main__":
    unittest.main()
