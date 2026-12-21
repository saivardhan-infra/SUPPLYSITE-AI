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

from app.api.fairness import router as fairness_router
from app.database import get_db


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


def valid_request(
    *,
    buyer_ids: list[int] | None = None,
    quantities: list[dict[str, int]] | None = None,
    rate: str | None = "0.10",
    fixed_discount: str | None = None,
) -> dict:
    buyer_ids = [1, 2] if buyer_ids is None else buyer_ids
    quantities = (
        [{"buyer_id": buyer_id, "quantity": 1} for buyer_id in buyer_ids]
        if quantities is None
        else quantities
    )
    return {
        "buyer_ids": buyer_ids,
        "vehicle_id": 7,
        "scenario": {
            "currency": "INR",
            "currency_decimal_places": 2,
            "assumed_purchase_quantities": quantities,
            "assumed_discount_rate": rate,
            "assumed_discount_per_vehicle": fixed_discount,
        },
    }


class FairnessSimulationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(fairness_router, prefix="/fairness")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.buyers = [make_buyer(1), make_buyer(2)]
        self.vehicle = make_vehicle()

    def tearDown(self) -> None:
        self.client.close()

    def post_simulation(
        self,
        request: dict | None = None,
        *,
        buyers: list[SimpleNamespace] | None = None,
        vehicle: SimpleNamespace | None | object = _DEFAULT,
    ):
        vehicle_result = self.vehicle if vehicle is _DEFAULT else vehicle
        with (
            patch(
                "app.api.fairness.buyer_service.get_buyers",
                return_value=self.buyers if buyers is None else buyers,
            ) as get_buyers,
            patch(
                "app.api.fairness.vehicle_service.get_vehicle",
                return_value=vehicle_result,
            ) as get_vehicle,
        ):
            response = self.client.post(
                "/fairness/simulate",
                json=valid_request() if request is None else request,
            )
        return response, get_buyers, get_vehicle

    def test_valid_request_returns_hypothetical_scenarios(self) -> None:
        response, get_buyers, get_vehicle = self.post_simulation()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["buyer_group"]["buyer_ids"], [1, 2])
        self.assertEqual(payload["vehicle"]["vehicle_id"], 7)
        self.assertEqual(payload["vehicle"]["price_basis"], "ex_showroom")
        self.assertEqual(payload["currency_status"], "caller_assumed_unverified")
        self.assertEqual(
            payload["equal_allocation"]["total_hypothetical_group_discount"],
            "20.00",
        )
        self.assertEqual(
            payload["equal_allocation"]["label"],
            "hypothetical_simulation_not_a_dealer_offer",
        )
        self.assertEqual(
            payload["equal_allocation"]["per_buyer"][0]["benefit"],
            "10.00",
        )
        self.assertEqual(
            payload["proportional_allocation"][
                "total_hypothetical_group_discount"
            ],
            "20.00",
        )
        self.assertIn("on-road costs", " ".join(payload["limitations"]))
        self.assertNotIn("score", payload)
        get_buyers.assert_called_once_with(self.db)
        get_vehicle.assert_called_once_with(self.db, 7)

    def test_explicit_quantity_can_differ_from_group_size(self) -> None:
        response, _, _ = self.post_simulation(
            valid_request(
                quantities=[
                    {"buyer_id": 1, "quantity": 2},
                    {"buyer_id": 2, "quantity": 5},
                ],
                fixed_discount="10",
                rate=None,
            )
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            [
                member["assumed_purchase_quantity"]
                for member in payload["proportional_allocation"]["per_buyer"]
            ],
            [2, 5],
        )
        self.assertEqual(
            [
                member["benefit"]
                for member in payload["proportional_allocation"]["per_buyer"]
            ],
            ["20.00", "50.00"],
        )

    def test_unknown_buyer_returns_404(self) -> None:
        request = valid_request(buyer_ids=[1, 3])
        response, _, get_vehicle = self.post_simulation(request)

        self.assertEqual(response.status_code, 404)
        get_vehicle.assert_not_called()

    def test_unknown_vehicle_returns_404(self) -> None:
        response, _, _ = self.post_simulation(vehicle=None)

        self.assertEqual(response.status_code, 404)

    def test_duplicate_and_invalid_buyer_ids_return_422(self) -> None:
        for buyer_ids in ([1, 1], [0, 2], [True, 2], [1]):
            with self.subTest(buyer_ids=buyer_ids):
                request = valid_request(buyer_ids=list(buyer_ids))
                with patch("app.api.fairness.buyer_service.get_buyers") as get_buyers:
                    response = self.client.post(
                        "/fairness/simulate",
                        json=request,
                    )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_missing_duplicate_and_incomplete_quantities_return_422(self) -> None:
        cases = (
            [],
            [{"buyer_id": 1, "quantity": 1}, {"buyer_id": 1, "quantity": 2}],
            [{"buyer_id": 1, "quantity": 1}],
            [
                {"buyer_id": 1, "quantity": 1},
                {"buyer_id": 2, "quantity": 1},
                {"buyer_id": 3, "quantity": 1},
            ],
            [{"buyer_id": 1, "quantity": 0}, {"buyer_id": 2, "quantity": 1}],
        )
        for quantities in cases:
            with self.subTest(quantities=quantities):
                response, get_buyers, _ = self.post_simulation(
                    valid_request(quantities=quantities)
                )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_incompatible_group_is_rejected_without_dropping_members(self) -> None:
        response, _, _ = self.post_simulation(
            buyers=[make_buyer(1), make_buyer(2, vehicle_type="Sedan")]
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("exactly one compatible group", response.json()["detail"])

    def test_ineligible_vehicle_is_rejected(self) -> None:
        response, _, _ = self.post_simulation(
            buyers=[make_buyer(1, budget_max="50"), make_buyer(2, budget_max="50")]
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("not eligible", response.json()["detail"])

    def test_zero_and_maximum_discount_boundaries(self) -> None:
        zero_response, _, _ = self.post_simulation(valid_request(rate="0"))
        max_response, _, _ = self.post_simulation(valid_request(rate="1"))

        self.assertEqual(zero_response.status_code, 200)
        self.assertEqual(max_response.status_code, 200)
        self.assertEqual(
            zero_response.json()["equal_allocation"][
                "total_hypothetical_group_discount"
            ],
            "0.00",
        )
        self.assertEqual(
            max_response.json()["equal_allocation"][
                "total_hypothetical_group_discount"
            ],
            "200.00",
        )

    def test_invalid_discount_inputs_return_422(self) -> None:
        invalid_requests = (
            valid_request(rate="1.01"),
            valid_request(rate="-0.01"),
            valid_request(rate=None, fixed_discount=None),
            valid_request(rate="0.1", fixed_discount="5"),
            valid_request(rate=None, fixed_discount="100.01"),
        )
        for request in invalid_requests:
            with self.subTest(request=request):
                response, _, _ = self.post_simulation(request)
                self.assertEqual(response.status_code, 422)

    def test_existing_day_13_evaluate_endpoint_is_unchanged(self) -> None:
        with (
            patch(
                "app.api.fairness.buyer_service.get_buyers",
                return_value=self.buyers,
            ),
            patch(
                "app.api.fairness.vehicle_service.get_vehicle",
                return_value=self.vehicle,
            ),
        ):
            response = self.client.post(
                "/fairness/evaluate",
                json={"buyer_ids": [1, 2], "vehicle_id": 7},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["buyer_group"]["buyer_ids"], [1, 2])
        self.assertEqual(payload["benefit_allocation"]["status"], "not_provided")
        self.assertNotIn("equal_allocation", payload)
        self.assertNotIn("proportional_allocation", payload)


if __name__ == "__main__":
    unittest.main()
