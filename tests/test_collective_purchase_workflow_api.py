import json
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_PATH = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_PATH not in sys.path:
    sys.path.insert(0, BACKEND_PATH)

from app.agents.collective_negotiation_agent import CollectiveNegotiationAgent
from app.agents.vehicle_comparison_agent import VehicleComparisonAgent
from app.api.collective_purchase_workflow import (
    get_workflow_service,
    router as workflow_router,
)
from app.database import get_db
from app.rag.llm.groq_client import GroqAPIError
from app.services.collective_purchase_workflow_service import (
    CollectivePurchaseWorkflowService,
)


def make_buyer(
    buyer_id: int,
    *,
    fuel_preference: str = "Hybrid",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal("10000"),
        budget_max=Decimal("50000"),
        vehicle_type="SUV",
        fuel_preference=fuel_preference,
        transmission="Automatic",
        location="Pune",
    )


def make_vehicle(
    vehicle_id: int,
    *,
    price: str = "30000.00",
    fuel_type: str = "Hybrid",
    last_verified_at: datetime | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Example Motors",
        model="Crossover",
        variant="Premium",
        model_year=2026,
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type="SUV",
        fuel_type=fuel_type,
        transmission="Automatic",
        claimed_mileage=Decimal("18.5"),
        mileage_unit="km/l",
        safety_rating=Decimal("4"),
        safety_rating_max=Decimal("5"),
        safety_rating_system="NCAP-A",
        source_name="Example source",
        source_url="https://example.test/vehicle",
        last_verified_at=last_verified_at,
    )


def make_llm_response() -> str:
    return json.dumps(
        {
            "strategy": "Ask for a written, itemized proposal.",
            "negotiation_priorities": [
                "Confirm the exact vehicle variant.",
                "Request separate written totals for taxes and insurance.",
            ],
            "dealer_questions": [
                "Can you provide the complete written quote?",
                "Are group terms available, and what conditions apply?",
            ],
        }
    )


def valid_request() -> dict[str, object]:
    return {
        "buyer_ids": [1, 2],
        "min_group_size": 2,
        "max_group_size": 5,
        "comparison_vehicle_ids": [7, 8],
        "selected_vehicle_id": 7,
        "comparison_criteria": [
            "ex_showroom_price",
            "mileage",
            "safety",
        ],
        "simulation_assumptions": {
            "currency": "INR",
            "currency_decimal_places": 2,
            "assumed_purchase_quantities": [
                {"buyer_id": 1, "quantity": 1},
                {"buyer_id": 2, "quantity": 2},
            ],
            "assumed_discount_rate": "0.05",
            "assumed_discount_per_vehicle": None,
        },
        "fairness_evaluation_method": "quantity_proportional_allocation",
    }


class CollectivePurchaseWorkflowAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Mock()
        self.buyers = [make_buyer(1), make_buyer(2)]
        self.vehicles = [make_vehicle(7), make_vehicle(8, price="32000.00")]
        self.groq_client = Mock()
        self.groq_client.generate_chat_completion.return_value = make_llm_response()
        self.retriever = Mock()
        self.retriever.retrieve_context.return_value = [
            {
                "chunk_id": 4,
                "page_number": 2,
                "similarity": 0.88,
                "text": "The Crossover brochure describes its design.",
            }
        ]
        self.comparison_agent = Mock(wraps=VehicleComparisonAgent())
        self.service = CollectivePurchaseWorkflowService(
            comparison_agent=self.comparison_agent,
            negotiation_agent=CollectiveNegotiationAgent(
                groq_client=self.groq_client,
                retriever=self.retriever,
            )
        )
        app = FastAPI()
        app.include_router(workflow_router)
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_workflow_service] = lambda: self.service
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def post_workflow(
        self,
        request: dict[str, object] | None = None,
        *,
        buyers: list[SimpleNamespace] | None = None,
        vehicles: list[SimpleNamespace] | None = None,
    ):
        with (
            patch(
                "app.services.collective_purchase_workflow_service."
                "buyer_service.get_buyers",
                return_value=self.buyers if buyers is None else buyers,
            ) as get_buyers,
            patch(
                "app.services.collective_purchase_workflow_service."
                "vehicle_service.get_vehicles_by_ids",
                return_value=self.vehicles if vehicles is None else vehicles,
            ) as get_vehicles,
        ):
            response = self.client.post(
                "/workflow/collective-purchase",
                json=valid_request() if request is None else request,
            )
        return response, get_buyers, get_vehicles

    def test_complete_workflow_returns_results_and_in_memory_report(self) -> None:
        response, get_buyers, get_vehicles = self.post_workflow()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["buyer_group"]["buyer_ids"], [1, 2])
        self.assertEqual(
            [item["vehicle_id"] for item in payload["vehicle_matching"]["matches"]],
            [7, 8],
        )
        self.assertEqual(payload["selected_vehicle_id"], 7)
        self.assertEqual(payload["vehicle_comparison_status"], "available")
        self.assertIsNotNone(payload["vehicle_comparison"])
        self.assertEqual(
            payload["fairness_simulation"]["currency_status"],
            "caller_assumed_unverified",
        )
        self.assertEqual(
            payload["fairness_simulation"]["vehicle"]["price_basis"],
            "ex_showroom",
        )
        self.assertEqual(
            payload["fairness_evaluation_method"],
            "quantity_proportional_allocation",
        )
        self.assertEqual(
            payload["fairness_evaluation_allocation_source"],
            "fairness_simulation",
        )
        self.assertIsNone(
            payload["fairness_evaluation"]["benefit_allocation"]["provenance"]
        )
        self.assertIn(
            "derived from the explicitly selected",
            payload["fairness_evaluation"]["benefit_allocation"]["explanation"],
        )
        self.assertEqual(
            [
                member["amount"]
                for member in payload["fairness_evaluation"][
                    "benefit_allocation"
                ]["member_allocations"]
            ],
            ["1500.00", "3000.00"],
        )
        report = payload["research_report"]
        self.assertEqual(
            report["fairness_evaluation_method"],
            "quantity_proportional_allocation",
        )
        self.assertEqual(
            report["fairness_evaluation"],
            payload["fairness_evaluation"],
        )
        self.assertEqual(
            report["dataset"]["label"],
            "database_sourced_records_hypothetical_assumptions",
        )
        self.assertEqual(
            report["scenarios"][0]["discount_assumption"]["label"],
            "hypothetical_not_a_dealer_offer",
        )
        self.assertEqual(
            report["scenarios"][0]["currency_status"],
            "caller_assumed_unverified",
        )
        self.assertEqual(report["scenarios"][0]["currency"], "INR")
        self.assertIn("on-road costs", " ".join(report["limitations"]))
        self.assertEqual(report["vehicle"]["price_basis"], "ex_showroom")
        self.assertIsNone(report["vehicle"]["last_verified_at"])
        self.assertEqual(
            report["provenance"],
            {
                "buyer_records": "database_sourced",
                "vehicle_record": "database_sourced",
                "currency_discount_and_purchase_quantity_assumptions": (
                    "caller_supplied_hypothetical"
                ),
            },
        )
        self.assertNotIn("snapshot_hash", report)
        self.assertNotIn("retrieval_timestamp", report)
        self.assertNotIn("evidence_provenance", report)
        self.assertIsNone(payload["negotiation_strategy"]["savings_estimate"])
        get_buyers.assert_called_once_with(self.db)
        get_vehicles.assert_called_once_with(self.db, [7, 8])
        self.retriever.retrieve_context.assert_called_once()
        self.groq_client.generate_chat_completion.assert_called_once()
        self.comparison_agent.compare_vehicles.assert_called_once()

    def test_report_matches_selected_fairness_method_for_allocation_methods(
        self,
    ) -> None:
        simulation_method_keys = {
            "individual_baseline": "individual_baseline",
            "equal_allocation": "equal_allocation",
            "quantity_proportional_allocation": "proportional_allocation",
        }
        for method, simulation_key in simulation_method_keys.items():
            with self.subTest(method=method):
                request = valid_request()
                request["fairness_evaluation_method"] = method
                response, _, _ = self.post_workflow(request)

                self.assertEqual(response.status_code, 200)
                payload = response.json()
                report = payload["research_report"]
                selected_method_report = report["scenarios"][0]["methods"][method]
                selected_simulation = payload["fairness_simulation"][
                    simulation_key
                ]
                evaluation = report["fairness_evaluation"]["benefit_allocation"]

                self.assertEqual(report["fairness_evaluation_method"], method)
                self.assertEqual(
                    report["fairness_evaluation"],
                    payload["fairness_evaluation"],
                )
                self.assertEqual(
                    {
                        item["buyer_id"]: item["benefit"]
                        for item in selected_method_report["per_buyer_benefits"]
                    },
                    {
                        item["buyer_id"]: item["benefit"]
                        for item in selected_simulation["per_buyer"]
                    },
                )
                self.assertEqual(
                    {
                        item["buyer_id"]: item["amount"]
                        for item in evaluation["member_allocations"]
                    },
                    {
                        item["buyer_id"]: item["benefit"]
                        for item in selected_method_report["per_buyer_benefits"]
                    },
                )
                self.assertEqual(
                    selected_method_report["minimum_benefit"],
                    evaluation["minimum"],
                )
                self.assertEqual(
                    selected_method_report["maximum_benefit"],
                    evaluation["maximum"],
                )
                self.assertEqual(
                    selected_method_report["benefit_spread"],
                    evaluation["spread"],
                )
                self.assertEqual(
                    set(selected_method_report["worst_off_buyer_ids"]),
                    set(evaluation["worst_off_buyer_ids"]),
                )
                self.assertEqual(
                    selected_method_report["benefit_spread"],
                    selected_simulation["benefit_spread"],
                )
                self.assertEqual(
                    set(selected_method_report["worst_off_buyer_ids"]),
                    set(selected_simulation["worst_off_buyer_ids"]),
                )
                if method == "individual_baseline":
                    self.assertEqual(
                        set(selected_method_report["worst_off_buyer_ids"]),
                        {1, 2},
                    )
                    self.assertEqual(
                        set(
                            item["benefit"]
                            for item in selected_method_report[
                                "per_buyer_benefits"
                            ]
                        ),
                        {"0.00"},
                    )
                elif method == "equal_allocation":
                    self.assertEqual(
                        len(
                            {
                                item["benefit"]
                                for item in selected_method_report[
                                    "per_buyer_benefits"
                                ]
                            }
                        ),
                        1,
                    )
                    self.assertEqual(
                        selected_method_report["benefit_spread"],
                        "0.00",
                    )
                else:
                    benefits = {
                        item["buyer_id"]: Decimal(item["benefit"])
                        for item in selected_method_report[
                            "per_buyer_benefits"
                        ]
                    }
                    self.assertEqual(benefits[2], benefits[1] * 2)

    def test_report_includes_vehicle_verification_timestamp_when_available(
        self,
    ) -> None:
        verified_at = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
        response, _, _ = self.post_workflow(
            vehicles=[
                make_vehicle(7, last_verified_at=verified_at),
                make_vehicle(8, price="32000.00"),
            ]
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["research_report"]["vehicle"]["last_verified_at"],
            verified_at.isoformat(),
        )

    def test_mismatched_fairness_evaluation_is_rejected(self) -> None:
        original_agent = self.service._evaluation_agent
        inconsistent_agent = Mock()

        def evaluate_with_wrong_spread(**kwargs):
            result = original_agent.evaluate(**kwargs)
            benefit_allocation = result.benefit_allocation
            return result.model_copy(
                update={
                    "benefit_allocation": benefit_allocation.model_copy(
                        update={
                            "spread": benefit_allocation.spread + Decimal("1")
                        }
                    )
                }
            )

        inconsistent_agent.evaluate.side_effect = evaluate_with_wrong_spread
        self.service._evaluation_agent = inconsistent_agent

        response, _, _ = self.post_workflow()

        self.assertEqual(response.status_code, 422)
        self.assertIn(
            "do not match the selected simulation allocation",
            response.json()["detail"],
        )

    def test_one_eligible_vehicle_skips_comparison_and_completes_workflow(self) -> None:
        request = valid_request()
        request["comparison_vehicle_ids"] = [7]
        response, _, _ = self.post_workflow(
            request,
            vehicles=[make_vehicle(7)],
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["vehicle_comparison"], None)
        self.assertEqual(
            payload["vehicle_comparison_status"],
            "not_available_insufficient_candidates",
        )
        self.assertEqual(payload["selected_vehicle_id"], 7)
        self.assertTrue(payload["fairness_simulation"]["assumptions"])
        self.assertTrue(payload["research_report"]["scenarios"])
        self.comparison_agent.compare_vehicles.assert_not_called()
        self.groq_client.generate_chat_completion.assert_called_once()

    def test_zero_eligible_vehicles_rejects_before_comparison_or_negotiation(
        self,
    ) -> None:
        response, _, _ = self.post_workflow(
            vehicles=[
                make_vehicle(7, price="60000.00"),
                make_vehicle(8, price="65000.00"),
            ]
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("selected_vehicle_id", response.json()["detail"])
        self.comparison_agent.compare_vehicles.assert_not_called()
        self.groq_client.generate_chat_completion.assert_not_called()

    def test_missing_buyer_returns_404(self) -> None:
        response, _, get_vehicles = self.post_workflow(
            buyers=[make_buyer(1)]
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("2", response.json()["detail"])
        get_vehicles.assert_not_called()

    def test_missing_vehicle_returns_404(self) -> None:
        request = valid_request()
        request["comparison_vehicle_ids"] = [7, 99]
        response, _, get_vehicles = self.post_workflow(
            request,
            vehicles=[make_vehicle(7)],
        )

        self.assertEqual(response.status_code, 404)
        self.assertIn("99", response.json()["detail"])
        get_vehicles.assert_called_once_with(self.db, [7, 99])

    def test_rag_retriever_initialization_failure_returns_sanitized_502(
        self,
    ) -> None:
        secret_details = "private retriever path and credential material"
        with patch.object(
            self.service._negotiation_agent,
            "_get_retriever",
            side_effect=RuntimeError(secret_details),
        ):
            response, _, _ = self.post_workflow()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            "Collective negotiation strategy generation failed",
        )
        self.assertNotIn(secret_details, response.text)

    def test_rag_retrieval_failure_returns_sanitized_502(self) -> None:
        secret_details = "private prompt content and retrieval credentials"
        self.retriever.retrieve_context.side_effect = RuntimeError(secret_details)

        response, _, _ = self.post_workflow()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            "Collective negotiation strategy generation failed",
        )
        self.assertNotIn(secret_details, response.text)

    def test_database_session_closes_after_success_and_failed_requests(
        self,
    ) -> None:
        dependency_overrides = self.client.app.dependency_overrides
        previous_override = dependency_overrides[get_db]
        dependency_overrides[get_db] = get_db
        try:
            for failed_request in (False, True):
                with self.subTest(failed_request=failed_request):
                    database = Mock()
                    with patch(
                        "app.database.SessionLocal",
                        return_value=database,
                    ):
                        response, _, _ = self.post_workflow(
                            buyers=(
                                [make_buyer(1)] if failed_request else None
                            )
                        )

                    self.assertEqual(
                        response.status_code,
                        404 if failed_request else 200,
                    )
                    database.close.assert_called_once_with()
        finally:
            dependency_overrides[get_db] = previous_override

    def test_incompatible_group_returns_422(self) -> None:
        response, _, get_vehicles = self.post_workflow(
            buyers=[
                make_buyer(1),
                make_buyer(2, fuel_preference="Petrol"),
            ]
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("compatible group", response.json()["detail"])
        get_vehicles.assert_not_called()

    def test_one_match_among_candidates_skips_comparison(self) -> None:
        vehicles = [
            make_vehicle(7),
            make_vehicle(8, price="60000.00"),
        ]
        response, _, _ = self.post_workflow(vehicles=vehicles)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            payload["vehicle_comparison_status"],
            "not_available_insufficient_candidates",
        )
        self.assertIsNone(payload["vehicle_comparison"])
        self.comparison_agent.compare_vehicles.assert_not_called()

    def test_selected_ineligible_vehicle_is_never_auto_replaced(self) -> None:
        request = valid_request()
        request.update(
            comparison_vehicle_ids=[7, 8, 9],
            selected_vehicle_id=8,
        )
        vehicles = [
            make_vehicle(7),
            make_vehicle(8, fuel_type="Petrol"),
            make_vehicle(9, price="32000.00"),
        ]
        response, _, _ = self.post_workflow(request, vehicles=vehicles)

        self.assertEqual(response.status_code, 422)
        self.assertIn("selected_vehicle_id", response.json()["detail"])
        self.groq_client.generate_chat_completion.assert_not_called()

    def test_missing_quantities_are_rejected_before_service_calls(self) -> None:
        request = valid_request()
        request["simulation_assumptions"]["assumed_purchase_quantities"] = [
            {"buyer_id": 1, "quantity": 1},
            {"buyer_id": 3, "quantity": 1},
        ]
        response, get_buyers, _ = self.post_workflow(request)

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_not_called()

    def test_invalid_simulation_assumptions_are_rejected(self) -> None:
        request = valid_request()
        request["simulation_assumptions"]["assumed_discount_per_vehicle"] = "1.00"
        response, get_buyers, _ = self.post_workflow(request)

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_not_called()

    def test_explicit_fairness_policy_is_required(self) -> None:
        request = valid_request()
        del request["fairness_evaluation_method"]
        response, get_buyers, _ = self.post_workflow(request)

        self.assertEqual(response.status_code, 422)
        get_buyers.assert_not_called()

    def test_groq_failure_returns_502(self) -> None:
        secret_details = "private provider response and API key material"
        self.groq_client.generate_chat_completion.side_effect = GroqAPIError(
            secret_details
        )
        response, _, _ = self.post_workflow()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            "Collective negotiation strategy generation failed",
        )
        self.assertNotIn(secret_details, response.text)


if __name__ == "__main__":
    unittest.main()
