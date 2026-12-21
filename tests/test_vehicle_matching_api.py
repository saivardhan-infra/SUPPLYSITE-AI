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
from app.schemas.buyer import BuyerGroupResponse


def make_buyer(
    buyer_id: int,
    *,
    budget_min: str = "20000",
    budget_max: str = "40000",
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


def make_vehicle(
    vehicle_id: int = 1,
    *,
    price: str = "30000",
    vehicle_type: str = "SUV",
    fuel_type: str = "Hybrid",
    transmission: str = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model="Example",
        variant="Premium",
        model_year=2026,
        ex_showroom_price=Decimal(price),
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        transmission=transmission,
    )


class VehicleMatchingAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(vehicles_router, prefix="/vehicles")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def post_match(
        self,
        buyers: list[SimpleNamespace],
        vehicles: list[SimpleNamespace],
        request: dict | None = None,
    ):
        with (
            patch(
                "app.api.vehicles.buyer_service.get_buyers",
                return_value=buyers,
            ) as get_buyers,
            patch(
                "app.api.vehicles.vehicle_service.get_vehicles",
                return_value=vehicles,
            ) as get_vehicles,
        ):
            response = self.client.post(
                "/vehicles/match",
                json=request
                if request is not None
                else {"buyer_ids": [3, 4, 5]},
            )
        return response, get_buyers, get_vehicles

    def test_successfully_matches_buyers_3_4_and_5(self) -> None:
        buyers = [make_buyer(buyer_id) for buyer_id in (3, 4, 5)]

        response, get_buyers, get_vehicles = self.post_match(
            buyers,
            [make_vehicle()],
            {
                "buyer_ids": [3, 4, 5],
                "min_group_size": 2,
                "max_group_size": 5,
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["matches"]), 1)
        self.assertEqual(payload["matches"][0]["vehicle_id"], 1)
        self.assertEqual(payload["matches"][0]["price_basis"], "ex_showroom")
        get_buyers.assert_called_once_with(self.db)
        get_vehicles.assert_called_once_with(self.db)

    def test_missing_buyer_id_returns_404_without_loading_vehicles(self) -> None:
        response, _, get_vehicles = self.post_match(
            [make_buyer(3), make_buyer(4)],
            [make_vehicle()],
            {"buyer_ids": [3, 5]},
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("5", response.json()["detail"])
        get_vehicles.assert_not_called()

    def test_duplicate_buyer_ids_are_rejected_before_service_calls(self) -> None:
        with (
            patch("app.api.vehicles.buyer_service.get_buyers") as get_buyers,
            patch("app.api.vehicles.vehicle_service.get_vehicles") as get_vehicles,
        ):
            response = self.client.post(
                "/vehicles/match",
                json={"buyer_ids": [3, 3]},
            )

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_not_called()
        get_vehicles.assert_not_called()

    def test_empty_nonpositive_and_noninteger_buyer_ids_are_rejected(self) -> None:
        for buyer_ids in ([], [0, 3], [-1, 3], [True, 3]):
            with self.subTest(buyer_ids=buyer_ids):
                with patch("app.api.vehicles.buyer_service.get_buyers") as get_buyers:
                    response = self.client.post(
                        "/vehicles/match",
                        json={"buyer_ids": buyer_ids},
                    )

                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_invalid_group_size_configuration_is_rejected(self) -> None:
        for request in (
            {"buyer_ids": [3, 4], "min_group_size": 1},
            {
                "buyer_ids": [3, 4],
                "min_group_size": 4,
                "max_group_size": 3,
            },
        ):
            with self.subTest(request=request):
                with patch("app.api.vehicles.buyer_service.get_buyers") as get_buyers:
                    response = self.client.post("/vehicles/match", json=request)

                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_incompatible_selected_buyers_return_422(self) -> None:
        response, _, get_vehicles = self.post_match(
            [
                make_buyer(3, fuel_preference="Hybrid"),
                make_buyer(4, fuel_preference="Petrol"),
            ],
            [make_vehicle()],
            {
                "buyer_ids": [3, 4],
                "min_group_size": 2,
                "max_group_size": 2,
            },
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("exactly one compatible group", response.json()["detail"])
        get_vehicles.assert_not_called()

    def test_empty_vehicle_catalog_returns_empty_matches(self) -> None:
        response, _, get_vehicles = self.post_match(
            [make_buyer(buyer_id) for buyer_id in (3, 4, 5)],
            [],
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"matches": []})
        get_vehicles.assert_called_once_with(self.db)

    def test_no_eligible_vehicle_returns_empty_matches(self) -> None:
        response, _, _ = self.post_match(
            [make_buyer(buyer_id) for buyer_id in (3, 4, 5)],
            [make_vehicle(price="50000")],
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"matches": []})

    def test_decimal_price_serialization_and_ex_showroom_basis(self) -> None:
        buyers = [
            make_buyer(
                buyer_id,
                budget_min="1234567890.00",
                budget_max="1234567899.00",
            )
            for buyer_id in (3, 4, 5)
        ]

        response, _, _ = self.post_match(
            buyers,
            [make_vehicle(price="1234567890.12")],
        )

        self.assertEqual(response.status_code, 200)
        match = response.json()["matches"][0]
        self.assertEqual(match["ex_showroom_price"], "1234567890.12")
        self.assertEqual(match["price_basis"], "ex_showroom")

    def test_agent_receives_regenerated_group_not_client_group_data(self) -> None:
        buyers = [
            make_buyer(
                buyer_id,
                budget_min="21000",
                budget_max="39000",
            )
            for buyer_id in (3, 4, 5)
        ]

        with patch("app.api.vehicles.VehicleMatchingAgent") as agent_class:
            agent_class.return_value.match_vehicles.return_value = []
            response, _, _ = self.post_match(
                buyers,
                [make_vehicle()],
                {
                    "buyer_ids": [3, 4, 5],
                    "buyer_group": {
                        "buyer_ids": [999],
                        "common_budget_min": "1",
                        "common_budget_max": "1",
                    },
                },
            )

        self.assertEqual(response.status_code, 200)
        passed_group = agent_class.return_value.match_vehicles.call_args.args[0]
        self.assertIsInstance(passed_group, BuyerGroupResponse)
        self.assertEqual(passed_group.buyer_ids, [3, 4, 5])
        self.assertEqual(passed_group.common_budget_min, Decimal("21000"))
        self.assertEqual(passed_group.common_budget_max, Decimal("39000"))

    def test_existing_vehicle_list_endpoint_behavior_is_preserved(self) -> None:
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
