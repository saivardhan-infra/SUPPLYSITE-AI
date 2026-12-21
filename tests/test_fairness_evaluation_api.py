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


def make_buyer(
    buyer_id: int,
    *,
    vehicle_type: str = "SUV",
    fuel_preference: str = "Hybrid",
    transmission: str = "Automatic",
    budget_max: str = "50000",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal("10000"),
        budget_max=Decimal(budget_max),
        vehicle_type=vehicle_type,
        fuel_preference=fuel_preference,
        transmission=transmission,
        location="Pune",
    )


def make_vehicle(vehicle_id: int = 7) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model="Example",
        variant="Premium",
        ex_showroom_price=Decimal("25000"),
        price_city="Pune",
        vehicle_type="SUV",
        fuel_type="Hybrid",
        transmission="Automatic",
        source_name="Example source",
        source_url="https://example.test/vehicle",
    )


def make_allocation(
    buyer_id: int,
    amount: str,
    currency: str = "INR",
    benefit_basis: str = "total",
) -> dict[str, object]:
    return {
        "buyer_id": buyer_id,
        "amount": amount,
        "currency": currency,
        "benefit_basis": benefit_basis,
    }


class FairnessEvaluationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(fairness_router, prefix="/fairness")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.buyers = [make_buyer(1), make_buyer(2, budget_max="40000")]
        self.vehicle = make_vehicle()
        self.request = {"buyer_ids": [1, 2], "vehicle_id": 7}

    def tearDown(self) -> None:
        self.client.close()

    def post_fairness(
        self,
        request: dict | None = None,
        *,
        buyers: list[SimpleNamespace] | None = None,
        vehicle: SimpleNamespace | None = None,
    ):
        with (
            patch(
                "app.api.fairness.buyer_service.get_buyers",
                return_value=self.buyers if buyers is None else buyers,
            ) as get_buyers,
            patch(
                "app.api.fairness.vehicle_service.get_vehicle",
                return_value=self.vehicle if vehicle is None else vehicle,
            ) as get_vehicle,
        ):
            response = self.client.post(
                "/fairness/evaluate",
                json=self.request if request is None else request,
            )
        return response, get_buyers, get_vehicle

    def test_valid_group_and_vehicle_return_fairness_sections(self) -> None:
        response, get_buyers, get_vehicle = self.post_fairness()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["buyer_group"]["buyer_ids"], [1, 2])
        self.assertEqual(payload["vehicle"]["vehicle_id"], 7)
        self.assertEqual(
            payload["vehicle"]["price_basis"],
            "ex_showroom",
        )
        self.assertEqual(
            [item["ex_showroom_budget_ratio"] for item in payload["budget_burden"]],
            ["0.5", "0.625"],
        )
        self.assertEqual(
            payload["benefit_allocation"]["status"],
            "not_provided",
        )
        self.assertNotIn("score", payload)
        get_buyers.assert_called_once_with(self.db)
        get_vehicle.assert_called_once_with(self.db, 7)

    def test_unknown_buyer_returns_404(self) -> None:
        response, _, get_vehicle = self.post_fairness(
            {"buyer_ids": [1, 3], "vehicle_id": 7}
        )

        self.assertEqual(response.status_code, 404)
        get_vehicle.assert_not_called()

    def test_unknown_vehicle_returns_404(self) -> None:
        with (
            patch(
                "app.api.fairness.buyer_service.get_buyers",
                return_value=self.buyers,
            ),
            patch(
                "app.api.fairness.vehicle_service.get_vehicle",
                return_value=None,
            ),
        ):
            response = self.client.post("/fairness/evaluate", json=self.request)

        self.assertEqual(response.status_code, 404)

    def test_duplicate_and_invalid_buyer_ids_are_rejected(self) -> None:
        for buyer_ids in ([1, 1], [0, 2], [True, 2], [1]):
            with self.subTest(buyer_ids=buyer_ids):
                with patch("app.api.fairness.buyer_service.get_buyers") as get_buyers:
                    response = self.client.post(
                        "/fairness/evaluate",
                        json={"buyer_ids": buyer_ids, "vehicle_id": 7},
                    )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_incompatible_buyers_are_not_silently_discarded(self) -> None:
        buyers = [make_buyer(1), make_buyer(2, vehicle_type="Sedan")]
        response, _, _ = self.post_fairness(buyers=buyers)

        self.assertEqual(response.status_code, 422)
        self.assertIn("exactly one compatible group", response.json()["detail"])

    def test_complete_allocations_are_labeled_hypothetical(self) -> None:
        request = {
            **self.request,
            "hypothetical_benefit_allocations": {
                "allocations": [
                    {
                        "buyer_id": 1,
                        "amount": "100.25",
                        "currency": "INR",
                        "benefit_basis": "total savings",
                    },
                    {
                        "buyer_id": 2,
                        "amount": "150.25",
                        "currency": "INR",
                        "benefit_basis": "total savings",
                    },
                ]
            },
        }
        response, _, _ = self.post_fairness(request)

        self.assertEqual(response.status_code, 200)
        evaluation = response.json()["benefit_allocation"]
        self.assertEqual(evaluation["status"], "available")
        self.assertEqual(evaluation["spread"], "50.00")
        self.assertEqual(evaluation["worst_off_buyer_ids"], [1])
        self.assertEqual(
            evaluation["provenance"],
            "caller_provided_hypothetical_unverified",
        )

    def test_incomplete_allocation_has_no_worst_off_buyer(self) -> None:
        request = {
            **self.request,
            "hypothetical_benefit_allocations": {
                "allocations": [
                    {
                        "buyer_id": 1,
                        "amount": "100",
                        "currency": "INR",
                        "benefit_basis": "total",
                    }
                ]
            },
        }
        response, _, _ = self.post_fairness(request)

        self.assertEqual(response.status_code, 200)
        evaluation = response.json()["benefit_allocation"]
        self.assertEqual(evaluation["status"], "incomplete")
        self.assertEqual(evaluation["missing_buyer_ids"], [2])
        self.assertIsNone(evaluation["worst_off_buyer_ids"])
        self.assertIsNone(evaluation["spread"])

    def test_non_member_duplicate_and_mixed_allocations_are_rejected(self) -> None:
        cases = [
            [
                make_allocation(3, "5"),
            ],
            [
                make_allocation(1, "5"),
                make_allocation(1, "6"),
            ],
            [
                make_allocation(1, "5"),
                make_allocation(2, "6", currency="USD"),
            ],
            [
                make_allocation(1, "5"),
                make_allocation(2, "6", benefit_basis="per unit"),
            ],
        ]
        for allocations in cases:
            with self.subTest(allocations=allocations):
                response, _, _ = self.post_fairness(
                    {
                        **self.request,
                        "hypothetical_benefit_allocations": {
                            "allocations": allocations
                        },
                    }
                )
                self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
