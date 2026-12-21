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

from app.agents.collective_negotiation_agent import (
    BuyerGroupRejectedError,
    VehicleEligibilityRejectedError,
)
from app.api.negotiations import router as negotiations_router
from app.database import get_db
from app.rag.llm.groq_client import GroqAPIError
from app.schemas.buyer import BuyerGroupResponse
from app.schemas.negotiation import (
    CollectiveNegotiationResponse,
    HypotheticalNegotiationScenario,
    NegotiationLeverageAssessment,
    NegotiationMatchingFacts,
    NegotiationRecordedFacts,
    NegotiationVehicleFacts,
)


def make_buyer(
    buyer_id: int,
    *,
    fuel_preference: str = "Hybrid",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal("20000"),
        budget_max=Decimal("45000"),
        vehicle_type="SUV",
        fuel_preference=fuel_preference,
        transmission="Automatic",
        location="Pune",
    )


def make_group() -> BuyerGroupResponse:
    from app.agents.buyer_grouping_agent import BuyerGroupingAgent

    return BuyerGroupResponse.model_validate(
        BuyerGroupingAgent().group_buyers(
            [make_buyer(1), make_buyer(2)]
        )["groups"][0]
    )


def make_response() -> CollectiveNegotiationResponse:
    return CollectiveNegotiationResponse(
        recorded_facts=NegotiationRecordedFacts(
            buyer_group=make_group(),
            vehicle=NegotiationVehicleFacts(
                vehicle_id=7,
                manufacturer="Hyundai",
                model="Creta",
                variant="Premium",
                model_year=2026,
                ex_showroom_price=Decimal("30000"),
                price_basis="ex_showroom",
                price_city="Pune",
                currency=None,
                source_name="Vehicle source",
                source_url="https://example.test/vehicle",
                last_verified_at=None,
            ),
            matching=NegotiationMatchingFacts(
                matching_reasons=["Ex-showroom price is within the group budget."],
                unknown_information=["Currency is not recorded."],
            ),
        ),
        retrieved_evidence=[],
        hypothetical_assumptions=None,
        strategy="Ask for a written itemized proposal.",
        negotiation_priorities=["Confirm the exact vehicle variant."],
        dealer_questions=["Can you provide the complete quote?"],
        leverage_assessment=NegotiationLeverageAssessment(
            explanation="Any group leverage remains conditional and unverified."
        ),
        savings_estimate=None,
    )


_DEFAULT_VEHICLE = object()


class CollectiveNegotiationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        app = FastAPI()
        app.include_router(negotiations_router, prefix="/negotiations")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.request = {"buyer_ids": [1, 2], "vehicle_id": 7}
        self.buyers = [make_buyer(1), make_buyer(2)]

    def tearDown(self) -> None:
        self.client.close()

    def post_strategy(
        self,
        request=None,
        buyers=None,
        vehicle=_DEFAULT_VEHICLE,
    ):
        with (
            patch(
                "app.api.negotiations.buyer_service.get_buyers",
                return_value=self.buyers if buyers is None else buyers,
            ) as get_buyers,
            patch(
                "app.api.negotiations.vehicle_service.get_vehicle",
                return_value=(
                    SimpleNamespace(id=7)
                    if vehicle is _DEFAULT_VEHICLE
                    else vehicle
                ),
            ) as get_vehicle,
            patch(
                "app.api.negotiations.collective_negotiation_agent.build_buyer_group",
                return_value=make_group(),
            ) as build_group,
            patch(
                "app.api.negotiations.collective_negotiation_agent.generate_strategy",
                return_value=make_response(),
            ) as generate_strategy,
        ):
            response = self.client.post(
                "/negotiations/strategy",
                json=self.request if request is None else request,
            )
        return response, get_buyers, get_vehicle, build_group, generate_strategy

    def test_response_separates_facts_and_optional_hypotheticals(self) -> None:
        (
            response,
            get_buyers,
            get_vehicle,
            build_group,
            generate_strategy,
        ) = self.post_strategy()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            set(payload),
            {
                "recorded_facts",
                "retrieved_evidence",
                "hypothetical_assumptions",
                "strategy",
                "negotiation_priorities",
                "dealer_questions",
                "leverage_assessment",
                "savings_estimate",
            },
        )
        self.assertIsNone(payload["hypothetical_assumptions"])
        self.assertIsNone(payload["savings_estimate"])
        get_buyers.assert_called_once_with(self.db)
        get_vehicle.assert_called_once_with(self.db, 7)
        build_group.assert_called_once()
        generate_strategy.assert_called_once()

    def test_unknown_buyer_returns_404_before_group_or_vehicle_lookup(self) -> None:
        response, _, get_vehicle, build_group, _ = self.post_strategy(
            buyers=[make_buyer(1)]
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("2", response.json()["detail"])
        get_vehicle.assert_not_called()
        build_group.assert_not_called()

    def test_duplicate_invalid_and_too_few_buyer_ids_return_422(self) -> None:
        for buyer_ids in ([1], [1, 1], [0, 2], [-1, 2], [True, 2]):
            with self.subTest(buyer_ids=buyer_ids):
                with patch(
                    "app.api.negotiations.buyer_service.get_buyers"
                ) as get_buyers:
                    response = self.client.post(
                        "/negotiations/strategy",
                        json={"buyer_ids": buyer_ids, "vehicle_id": 7},
                    )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_incompatible_group_returns_422_before_vehicle_lookup(self) -> None:
        with patch(
            "app.api.negotiations.collective_negotiation_agent.build_buyer_group",
            side_effect=BuyerGroupRejectedError(
                "The requested buyers do not form exactly one compatible group."
            ),
        ):
            with patch(
                "app.api.negotiations.buyer_service.get_buyers",
                return_value=self.buyers,
            ):
                with patch(
                    "app.api.negotiations.vehicle_service.get_vehicle"
                ) as get_vehicle:
                    response = self.client.post(
                        "/negotiations/strategy",
                        json=self.request,
                    )

        self.assertEqual(response.status_code, 422)
        get_vehicle.assert_not_called()

    def test_unknown_vehicle_returns_404_after_validating_group(self) -> None:
        response, _, _, build_group, generate_strategy = self.post_strategy(
            vehicle=None
        )

        self.assertEqual(response.status_code, 404)
        build_group.assert_called_once()
        generate_strategy.assert_not_called()

    def test_ineligible_vehicle_returns_422(self) -> None:
        with patch(
            "app.api.negotiations.collective_negotiation_agent.generate_strategy",
            side_effect=VehicleEligibilityRejectedError(
                "The selected vehicle does not satisfy the group's known constraints."
            ),
        ):
            with patch(
                "app.api.negotiations.buyer_service.get_buyers",
                return_value=self.buyers,
            ):
                with patch(
                    "app.api.negotiations.vehicle_service.get_vehicle",
                    return_value=SimpleNamespace(id=7),
                ):
                    with patch(
                        "app.api.negotiations.collective_"
                        "negotiation_agent.build_buyer_group",
                        return_value=make_group(),
                    ):
                        response = self.client.post(
                            "/negotiations/strategy",
                            json=self.request,
                        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("does not satisfy", response.json()["detail"])

    def test_missing_vehicle_or_invalid_group_size_is_rejected(self) -> None:
        for body in (
            {"buyer_ids": [1, 2]},
            {
                "buyer_ids": [1, 2],
                "vehicle_id": 0,
            },
            {
                "buyer_ids": [1, 2, 3],
                "vehicle_id": 7,
                "max_group_size": 2,
            },
            {
                "buyer_ids": [1, 2],
                "vehicle_id": 7,
                "min_group_size": 4,
                "max_group_size": 3,
            },
        ):
            with self.subTest(body=body):
                with patch(
                    "app.api.negotiations.buyer_service.get_buyers"
                ) as get_buyers:
                    response = self.client.post(
                        "/negotiations/strategy",
                        json=body,
                    )
                self.assertEqual(response.status_code, 422)
                get_buyers.assert_not_called()

    def test_incomplete_or_invalid_scenario_is_rejected_before_service_calls(
        self,
    ) -> None:
        response, *_ = self.post_strategy(
            request={
                **self.request,
                "scenario": {
                    "baseline_unit_price": "30000",
                    "currency": "INR",
                },
            }
        )
        self.assertEqual(response.status_code, 422)

    def test_explicit_scenario_preserves_price_basis(self) -> None:
        scenario = {
            "baseline_unit_price": "30000",
            "currency": "INR",
            "price_basis": "on-road",
            "assumed_quantity": 4,
            "assumed_discount_per_unit": "1000",
        }
        response, _, _, _, generate_strategy = self.post_strategy(
            request={**self.request, "scenario": scenario}
        )

        self.assertEqual(response.status_code, 200)
        passed_scenario = generate_strategy.call_args.kwargs["scenario"]
        self.assertIsInstance(passed_scenario, HypotheticalNegotiationScenario)
        self.assertEqual(passed_scenario.price_basis, "on-road")
        self.assertEqual(passed_scenario.assumed_quantity, 4)

    def test_groq_failure_returns_502(self) -> None:
        for error in (
            GroqAPIError("Groq chat completion request failed."),
        ):
            with self.subTest(error=error):
                with patch(
                    "app.api.negotiations.buyer_service.get_buyers",
                    return_value=self.buyers,
                ):
                    with patch(
                        "app.api.negotiations.vehicle_service.get_vehicle",
                        return_value=SimpleNamespace(id=7),
                    ):
                        with patch(
                            "app.api.negotiations.collective_"
                            "negotiation_agent.build_buyer_group",
                            return_value=make_group(),
                        ):
                            with patch(
                                "app.api.negotiations.collective_"
                                "negotiation_agent.generate_strategy",
                                side_effect=error,
                            ):
                                response = self.client.post(
                                    "/negotiations/strategy",
                                    json=self.request,
                                )
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("Groq chat completion", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
