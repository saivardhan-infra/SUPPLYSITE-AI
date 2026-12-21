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

from app.api.vehicles import router as vehicles_router
from app.database import get_db


def make_buyer(
    buyer_id: int,
    *,
    vehicle_type: str = "SUV",
    fuel_preference: str = "Hybrid",
    transmission: str = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        budget_min=Decimal("10000"),
        budget_max=Decimal("40000"),
        vehicle_type=vehicle_type,
        fuel_preference=fuel_preference,
        transmission=transmission,
        location="Pune",
    )


def make_vehicle(vehicle_id: int = 1, *, price: str = "20000") -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model=f"Model {vehicle_id}",
        variant="Premium",
        model_year=2026,
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type="SUV",
        fuel_type="Hybrid",
        transmission="Automatic",
        claimed_mileage=Decimal("18.5"),
        mileage_unit="km/l",
        safety_rating=Decimal("4"),
        safety_rating_max=Decimal("5"),
        safety_rating_system="NCAP-A",
    )


class VehicleComparisonAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(vehicles_router, prefix="/vehicles")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def post_compare(
        self,
        vehicles: list[SimpleNamespace],
        request: dict | None = None,
        buyers: list[SimpleNamespace] | None = None,
    ):
        with (
            patch(
                "app.api.vehicles.vehicle_service.get_vehicles_by_ids",
                return_value=vehicles,
            ) as get_vehicles,
            patch(
                "app.api.vehicles.buyer_service.get_buyers",
                return_value=buyers or [],
            ) as get_buyers,
        ):
            response = self.client.post(
                "/vehicles/compare",
                json=request
                if request is not None
                else {
                    "vehicle_ids": [1, 2],
                    "criteria": ["ex_showroom_price", "mileage", "safety"],
                },
            )
        return response, get_vehicles, get_buyers

    def test_comparison_response_uses_decimal_strings_and_dedicated_shape(self) -> None:
        response, get_vehicles, get_buyers = self.post_compare(
            [make_vehicle(1, price="20000.12"), make_vehicle(2, price="19000.45")]
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["pareto_optimal_vehicle_ids"], [2])
        self.assertEqual(
            payload["comparisons"][0]["ex_showroom_price"],
            "19000.45",
        )
        self.assertIn("criterion_results", payload["comparisons"][0])
        self.assertNotIn("match_score", payload["comparisons"][0])
        get_vehicles.assert_called_once_with(self.db, [1, 2])
        get_buyers.assert_not_called()

    def test_invalid_vehicle_ids_are_rejected_before_service_calls(self) -> None:
        for vehicle_ids in ([1], [], [1, 1], [0, 2], [True, 2]):
            with self.subTest(vehicle_ids=vehicle_ids):
                with patch(
                    "app.api.vehicles.vehicle_service.get_vehicles_by_ids"
                ) as get_vehicles:
                    response = self.client.post(
                        "/vehicles/compare",
                        json={"vehicle_ids": vehicle_ids},
                    )
                self.assertEqual(response.status_code, 422)
                get_vehicles.assert_not_called()

    def test_unknown_vehicle_id_returns_404(self) -> None:
        response, _, _ = self.post_compare(
            [make_vehicle(1)],
            {"vehicle_ids": [1, 2]},
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("2", response.json()["detail"])

    def test_buyer_ids_must_form_one_compatible_group(self) -> None:
        request = {
            "vehicle_ids": [1, 2],
            "buyer_ids": [10, 11],
            "criteria": ["ex_showroom_price"],
        }
        response, get_vehicles, get_buyers = self.post_compare(
            [make_vehicle(1), make_vehicle(2)],
            request,
            [
                make_buyer(10, fuel_preference="Hybrid"),
                make_buyer(11, fuel_preference="Petrol"),
            ],
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("compatible group", response.json()["detail"])
        get_buyers.assert_called_once_with(self.db)
        get_vehicles.assert_not_called()

    def test_unknown_buyer_id_returns_404(self) -> None:
        response, get_vehicles, _ = self.post_compare(
            [make_vehicle(1), make_vehicle(2)],
            {
                "vehicle_ids": [1, 2],
                "buyer_ids": [10, 12],
            },
            [make_buyer(10), make_buyer(11)],
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("12", response.json()["detail"])
        get_vehicles.assert_not_called()

    def test_compatible_buyer_group_is_used_for_eligibility(self) -> None:
        response, _, _ = self.post_compare(
            [make_vehicle(1), make_vehicle(2)],
            {
                "vehicle_ids": [1, 2],
                "buyer_ids": [10, 11],
                "criteria": ["ex_showroom_price"],
            },
            [make_buyer(10), make_buyer(11)],
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            all(item["eligibility"] == "eligible" for item in response.json()["comparisons"])
        )

    def test_existing_vehicle_list_endpoint_remains_available(self) -> None:
        with patch(
            "app.api.vehicles.vehicle_service.get_vehicles",
            return_value=[],
        ) as get_vehicles:
            response = self.client.get("/vehicles")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
        get_vehicles.assert_called_once_with(
            self.db,
            manufacturer=None,
            vehicle_type=None,
            fuel_type=None,
            transmission=None,
        )


if __name__ == "__main__":
    unittest.main()
