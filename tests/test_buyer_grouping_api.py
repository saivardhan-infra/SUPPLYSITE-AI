import sys
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_PATH = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_PATH not in sys.path:
    sys.path.insert(0, BACKEND_PATH)

from app.api.buyers import router as buyers_router
from app.database import get_db


def make_buyer(
    buyer_id: int,
    budget_min: str,
    budget_max: str,
    vehicle_type: str = "SUV",
    fuel_preference: str = "hybrid",
    transmission: str = "automatic",
    location: str = "Pune",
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


class BuyerGroupingAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(buyers_router, prefix="/buyers")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def post_group(
        self,
        buyers: list[SimpleNamespace],
        request: dict | None = None,
    ):
        with patch(
            "app.api.buyers.buyer_service.get_buyers",
            return_value=buyers,
        ) as get_buyers:
            response = self.client.post(
                "/buyers/group",
                json=request if request is not None else {},
            )
        return response, get_buyers

    def test_groups_compatible_buyers_and_reports_ungrouped_buyers(self) -> None:
        buyers = [
            make_buyer(1, "20000", "35000"),
            make_buyer(2, "25000", "40000"),
            make_buyer(3, "50000", "60000"),
        ]

        response, _ = self.post_group(buyers)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["groups"][0]["buyer_ids"], [1, 2])
        self.assertEqual(payload["groups"][0]["member_count"], 2)
        self.assertEqual(
            payload["ungrouped_buyers"],
            [
                {
                    "buyer_id": 3,
                    "reason": (
                        "Could not form a group meeting the configured minimum "
                        "size of 2 with one common budget interval."
                    ),
                }
            ],
        )

    def test_empty_buyer_list_returns_empty_result(self) -> None:
        response, _ = self.post_group([])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"groups": [], "ungrouped_buyers": []},
        )

    def test_custom_minimum_and_maximum_sizes_are_applied(self) -> None:
        buyers = [make_buyer(buyer_id, "20000", "40000") for buyer_id in range(1, 5)]

        response, _ = self.post_group(
            buyers,
            {"min_group_size": 3, "max_group_size": 3},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual([group["buyer_ids"] for group in payload["groups"]], [[1, 2, 3]])
        self.assertEqual(
            [item["buyer_id"] for item in payload["ungrouped_buyers"]],
            [4],
        )

    def test_invalid_minimum_group_size_is_rejected(self) -> None:
        response, get_buyers = self.post_group(
            [],
            {"min_group_size": 1, "max_group_size": 5},
        )

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_not_called()

    def test_maximum_smaller_than_minimum_is_rejected(self) -> None:
        response, get_buyers = self.post_group(
            [],
            {"min_group_size": 4, "max_group_size": 3},
        )

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_not_called()

    def test_decimal_budget_bounds_are_serialized_without_float_conversion(self) -> None:
        buyers = [
            make_buyer(1, "20000.123456789123456789", "35000.123456789123456789"),
            make_buyer(2, "25000.987654321987654321", "40000.987654321987654321"),
        ]

        response, _ = self.post_group(buyers)

        self.assertEqual(response.status_code, 200)
        group = response.json()["groups"][0]
        self.assertEqual(
            group["common_budget_min"],
            "25000.987654321987654321",
        )
        self.assertEqual(
            group["common_budget_max"],
            "35000.123456789123456789",
        )

    def test_buyers_are_retrieved_using_existing_service_and_database_session(self) -> None:
        response, get_buyers = self.post_group(
            [
                make_buyer(1, "20000", "35000"),
                make_buyer(2, "25000", "40000"),
            ]
        )

        self.assertEqual(response.status_code, 200)
        get_buyers.assert_called_once_with(self.db)

    def test_existing_buyer_objects_remain_unchanged(self) -> None:
        buyers = [
            make_buyer(1, "20000", "35000", vehicle_type=" SUV "),
            make_buyer(2, "25000", "40000", vehicle_type="suv"),
        ]
        original = deepcopy(buyers)

        response, _ = self.post_group(buyers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(buyers, original)


if __name__ == "__main__":
    unittest.main()
