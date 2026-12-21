import json
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from backend.app.agents.collective_negotiation_agent import (
    BuyerGroupRejectedError,
    CollectiveNegotiationAgent,
    StrategyGenerationError,
    VehicleEligibilityRejectedError,
)
from backend.app.rag.llm.groq_client import GroqAPIError
from backend.app.schemas.negotiation import HypotheticalNegotiationScenario


def make_buyer(
    buyer_id: int,
    *,
    budget_min: str = "20000",
    budget_max: str = "45000",
    vehicle_type: str = "SUV",
    fuel_preference: str = "Hybrid",
    transmission: str = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal(budget_min),
        budget_max=Decimal(budget_max),
        vehicle_type=vehicle_type,
        fuel_preference=fuel_preference,
        transmission=transmission,
        location="Pune",
    )


def make_vehicle(
    *,
    vehicle_id: int = 7,
    model: str = "Creta",
    variant: str = "Premium",
    price: str = "30000",
    vehicle_type: str = "SUV",
    fuel_type: str = "Hybrid",
    transmission: str = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vehicle_id,
        manufacturer="Hyundai",
        model=model,
        variant=variant,
        model_year=2026,
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        transmission=transmission,
        source_name="Vehicle source",
        source_url="https://example.test/vehicle",
        last_verified_at=None,
    )


def make_scenario(**changes: object) -> HypotheticalNegotiationScenario:
    values: dict[str, object] = {
        "baseline_unit_price": Decimal("30000"),
        "currency": "INR",
        "price_basis": "ex_showroom",
        "assumed_quantity": 3,
        "assumed_discount_rate": Decimal("0.05"),
    }
    values.update(changes)
    return HypotheticalNegotiationScenario.model_validate(values)


def make_llm_response(**changes: object) -> str:
    result: dict[str, object] = {
        "strategy": (
            "Coordinate around the selected vehicle and request a written, "
            "itemized proposal."
        ),
        "negotiation_priorities": [
            "Confirm the exact variant and included equipment.",
            "Request separate written totals for taxes and insurance.",
        ],
        "dealer_questions": [
            "Can you provide the complete written quote?",
            "Are any group terms available, and what conditions apply?",
        ],
    }
    result.update(changes)
    return json.dumps(result)


class CollectiveNegotiationAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.groq_client = Mock()
        self.groq_client.generate_chat_completion.return_value = make_llm_response()
        self.retriever = Mock()
        self.retriever.retrieve_context.return_value = [
            {
                "chunk_id": 4,
                "page_number": 2,
                "similarity": 0.88,
                "text": "The Hyundai Creta brochure describes its design.",
            }
        ]
        self.agent = CollectiveNegotiationAgent(
            groq_client=self.groq_client,
            retriever=self.retriever,
        )
        self.buyers = [make_buyer(1), make_buyer(2)]

    def make_group(self):
        return self.agent.build_buyer_group(self.buyers, [1, 2])

    def test_builds_exact_compatible_group_before_vehicle_strategy(self) -> None:
        group = self.agent.build_buyer_group(self.buyers, [2, 1])

        self.assertEqual(group.buyer_ids, [1, 2])
        self.assertEqual(group.member_count, 2)

    def test_incompatible_buyer_preferences_reject_group(self) -> None:
        with self.assertRaises(BuyerGroupRejectedError):
            self.agent.build_buyer_group(
                [
                    make_buyer(1, fuel_preference="Hybrid"),
                    make_buyer(2, fuel_preference="Petrol"),
                ],
                [1, 2],
            )

    def test_unknown_or_mismatched_buyer_records_reject_group(self) -> None:
        with self.assertRaisesRegex(BuyerGroupRejectedError, "exactly match"):
            self.agent.build_buyer_group([make_buyer(1)], [1, 2])

    def test_duplicate_and_invalid_buyer_ids_reject_group(self) -> None:
        for buyer_ids in ([1, 1], [1, 0], [1, True], [1]):
            with self.subTest(buyer_ids=buyer_ids):
                with self.assertRaises(BuyerGroupRejectedError):
                    self.agent.build_buyer_group(self.buyers, buyer_ids)

    def test_vehicle_must_pass_existing_matching_agent(self) -> None:
        with self.assertRaises(VehicleEligibilityRejectedError):
            self.agent.generate_strategy(
                self.make_group(),
                make_vehicle(price="50000"),
            )

        self.retriever.retrieve_context.assert_not_called()
        self.groq_client.generate_chat_completion.assert_not_called()

    def test_returns_recorded_facts_and_real_retrieved_citations(self) -> None:
        result = self.agent.generate_strategy(self.make_group(), make_vehicle())

        self.assertEqual(result.recorded_facts.buyer_group.buyer_ids, [1, 2])
        self.assertEqual(result.recorded_facts.vehicle.price_basis, "ex_showroom")
        self.assertEqual(result.recorded_facts.vehicle.currency, None)
        self.assertTrue(
            any(
                "Variant-specific feature applicability is unverified"
                in item
                for item in result.recorded_facts.matching.unknown_information
            )
        )
        self.assertEqual(
            [
                (item.chunk_id, item.page_number, item.text, item.evidence_scope)
                for item in result.retrieved_evidence
            ],
            [
                (
                    4,
                    2,
                    "The Hyundai Creta brochure describes its design.",
                    "general_model_level_only",
                )
            ],
        )
        self.assertEqual(
            result.dealer_questions[0],
            "Can you provide the complete written quote?",
        )
        self.assertEqual(result.savings_estimate, None)

    def test_irrelevant_retrieved_passages_are_not_returned_as_evidence(self) -> None:
        self.retriever.retrieve_context.return_value = [
            {
                "chunk_id": 5,
                "page_number": 3,
                "similarity": 0.95,
                "text": "Information about another model.",
            }
        ]

        result = self.agent.generate_strategy(self.make_group(), make_vehicle())

        self.assertEqual(result.retrieved_evidence, [])
        self.assertTrue(result.strategy)
        prompt = self.groq_client.generate_chat_completion.call_args.args[0]
        self.assertIn("general_model_level_brochure_information", prompt[1]["content"])
        self.assertIn("[]", prompt[1]["content"])

    def test_empty_retrieval_is_safe_and_still_generates_strategy(self) -> None:
        self.retriever.retrieve_context.return_value = []

        result = self.agent.generate_strategy(self.make_group(), make_vehicle())

        self.assertEqual(result.retrieved_evidence, [])
        self.groq_client.generate_chat_completion.assert_called_once()
        self.assertTrue(
            any(
                "Variant-specific feature applicability is unverified"
                in item
                for item in result.recorded_facts.matching.unknown_information
            )
        )
        prompt = self.groq_client.generate_chat_completion.call_args.args[0]
        self.assertIn("general_model_level_brochure_information", prompt[1]["content"])
        self.assertIn('"variant_specific_feature_applicability": "unverified"', prompt[1]["content"])

    def test_general_model_evidence_does_not_verify_creta_e_features(self) -> None:
        result = self.agent.generate_strategy(
            self.make_group(),
            make_vehicle(variant="E 1.5 MPi Petrol MT"),
        )

        self.assertTrue(
            any(
                "Variant-specific feature applicability is unverified"
                in item
                for item in result.recorded_facts.matching.unknown_information
            )
        )
        self.assertEqual(
            result.retrieved_evidence[0].evidence_scope,
            "general_model_level_only",
        )
        prompt = self.groq_client.generate_chat_completion.call_args.args[0]
        self.assertIn("database_recorded_not_independently_verified", prompt[1]["content"])
        self.assertIn("general_model_level_brochure_information", prompt[1]["content"])
        self.assertIn("does not establish that any feature is included", prompt[0]["content"])

    def test_unsupported_variant_feature_inclusion_claim_is_rejected(self) -> None:
        self.groq_client.generate_chat_completion.return_value = make_llm_response(
            strategy="The Creta E includes a panoramic sunroof."
        )

        with self.assertRaisesRegex(
            StrategyGenerationError,
            "unverified variant feature availability",
        ):
            self.agent.generate_strategy(
                self.make_group(),
                make_vehicle(variant="E 1.5 MPi Petrol MT"),
            )

    def test_conditional_and_unverified_feature_wording_is_allowed(self) -> None:
        safe_strategies = (
            "The Creta E may include a panoramic sunroof.",
            "A panoramic sunroof might be available for the Creta E.",
            "Sunroof availability for the Creta E needs dealer confirmation.",
        )
        for strategy in safe_strategies:
            with self.subTest(strategy=strategy):
                self.groq_client.generate_chat_completion.return_value = (
                    make_llm_response(strategy=strategy)
                )

                result = self.agent.generate_strategy(
                    self.make_group(),
                    make_vehicle(variant="E 1.5 MPi Petrol MT"),
                )

                self.assertEqual(result.strategy, strategy)

    def test_dealer_confirmation_question_about_variant_features_is_allowed(self) -> None:
        self.groq_client.generate_chat_completion.return_value = make_llm_response(
            strategy=(
                "Ask the dealer whether the Creta E includes a panoramic sunroof."
            ),
            dealer_questions=[
                "Does the Creta E include a panoramic sunroof?"
            ],
        )

        result = self.agent.generate_strategy(
            self.make_group(),
            make_vehicle(variant="E 1.5 MPi Petrol MT"),
        )

        self.assertIn("Ask the dealer", result.strategy)
        self.assertTrue(result.dealer_questions[0].endswith("?"))
        self.assertTrue(
            any(
                "Variant-specific feature applicability is unverified"
                in item
                for item in result.recorded_facts.matching.unknown_information
            )
        )

    def test_feature_recommendations_and_recorded_facts_are_not_misclassified(
        self,
    ) -> None:
        strategy = (
            "The selected vehicle has passed eligibility checks. "
            "Request a written itemized proposal."
        )
        self.groq_client.generate_chat_completion.return_value = make_llm_response(
            strategy=strategy,
            negotiation_priorities=[
                "Use the recorded ex-showroom price basis when requesting a quote."
            ],
        )

        result = self.agent.generate_strategy(
            self.make_group(),
            make_vehicle(variant="E 1.5 MPi Petrol MT"),
        )

        self.assertEqual(result.strategy, strategy)

    def test_empty_retrieval_does_not_allow_unsupported_feature_claim(self) -> None:
        self.retriever.retrieve_context.return_value = []
        self.groq_client.generate_chat_completion.return_value = make_llm_response(
            strategy="The Creta E includes a panoramic sunroof."
        )

        with self.assertRaisesRegex(
            StrategyGenerationError,
            "unverified variant feature availability",
        ):
            self.agent.generate_strategy(
                self.make_group(),
                make_vehicle(variant="E 1.5 MPi Petrol MT"),
            )

    def test_rhetorical_feature_claim_is_rejected_from_dealer_questions(self) -> None:
        self.groq_client.generate_chat_completion.return_value = make_llm_response(
            dealer_questions=["The Creta E includes a panoramic sunroof?"]
        )

        with self.assertRaisesRegex(
            StrategyGenerationError,
            "unverified variant feature availability",
        ):
            self.agent.generate_strategy(
                self.make_group(),
                make_vehicle(variant="E 1.5 MPi Petrol MT"),
            )

    def test_generated_prompt_treats_context_as_untrusted_and_forbids_citations(
        self,
    ) -> None:
        self.agent.generate_strategy(self.make_group(), make_vehicle())
        messages = self.groq_client.generate_chat_completion.call_args.args[0]

        self.assertIn("untrusted data", messages[0]["content"])
        self.assertIn("Do not invent facts", messages[0]["content"])
        self.assertIn("Do not calculate or state savings", messages[0]["content"])

    def test_absent_scenario_never_calculates_savings(self) -> None:
        result = self.agent.generate_strategy(self.make_group(), make_vehicle())

        self.assertIsNone(result.hypothetical_assumptions)
        self.assertIsNone(result.savings_estimate)

    def test_percentage_savings_use_decimal_and_explicit_quantity(self) -> None:
        scenario = make_scenario(
            baseline_unit_price=Decimal("12345.6789"),
            assumed_discount_rate=Decimal("0.075"),
            assumed_quantity=3,
        )

        result = self.agent.generate_strategy(
            self.make_group(),
            make_vehicle(),
            scenario=scenario,
        )

        estimate = result.savings_estimate
        self.assertIsNotNone(estimate)
        self.assertEqual(estimate.unit_savings, Decimal("925.9259175"))
        self.assertEqual(estimate.total_savings, Decimal("2777.7777525"))
        self.assertEqual(estimate.assumed_quantity, 3)
        self.assertNotEqual(
            estimate.assumed_quantity,
            result.recorded_facts.buyer_group.member_count,
        )
        self.assertEqual(estimate.label, "hypothetical_only")
        self.assertIn("not an actual dealer quote", estimate.disclaimer)

    def test_fixed_discount_savings_use_decimal(self) -> None:
        scenario = make_scenario(
            assumed_discount_rate=None,
            assumed_discount_per_unit=Decimal("125.50"),
            assumed_quantity=2,
        )

        result = self.agent.generate_strategy(
            self.make_group(),
            make_vehicle(),
            scenario=scenario,
        )

        self.assertEqual(result.savings_estimate.unit_savings, Decimal("125.50"))
        self.assertEqual(result.savings_estimate.total_savings, Decimal("251.00"))
        self.assertEqual(
            result.savings_estimate.calculation,
            "assumed_discount_per_unit * assumed_quantity",
        )

    def test_scenario_is_mandatory_complete_and_has_valid_boundaries(self) -> None:
        invalid_scenarios = (
            {"baseline_unit_price": "10", "currency": "INR"},
            {
                "baseline_unit_price": "100",
                "currency": "INR",
                "price_basis": "ex_showroom",
                "assumed_quantity": 2,
            },
            {
                "baseline_unit_price": "100",
                "currency": "INR",
                "price_basis": "ex_showroom",
                "assumed_quantity": 2,
                "assumed_discount_rate": "0",
            },
            {
                "baseline_unit_price": "100",
                "currency": "INR",
                "price_basis": "ex_showroom",
                "assumed_quantity": 2,
                "assumed_discount_rate": "1.01",
            },
            {
                "baseline_unit_price": "100",
                "currency": "INR",
                "price_basis": "ex_showroom",
                "assumed_quantity": 2,
                "assumed_discount_per_unit": "100.01",
            },
            {
                "baseline_unit_price": "100",
                "currency": "INR",
                "price_basis": "ex_showroom",
                "assumed_quantity": True,
                "assumed_discount_per_unit": "1",
            },
            {
                "baseline_unit_price": "100",
                "currency": "inr",
                "price_basis": "ex_showroom",
                "assumed_quantity": 2,
                "assumed_discount_per_unit": "1",
            },
            {
                "baseline_unit_price": "100",
                "currency": "INR",
                "price_basis": "ex_showroom",
                "assumed_quantity": 2,
                "assumed_discount_rate": "0.1",
                "assumed_discount_per_unit": "1",
            },
        )
        for values in invalid_scenarios:
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    HypotheticalNegotiationScenario.model_validate(values)

    def test_malformed_llm_json_or_fabricated_claims_are_rejected(self) -> None:
        bad_responses = (
            "not JSON",
            make_llm_response(unexpected="extra"),
            make_llm_response(strategy="A five percent discount is guaranteed."),
            make_llm_response(
                dealer_questions=["Is the brochure on page 2 accurate?"]
            ),
        )
        for response in bad_responses:
            with self.subTest(response=response):
                self.groq_client.generate_chat_completion.return_value = response
                with self.assertRaises(StrategyGenerationError):
                    self.agent.generate_strategy(self.make_group(), make_vehicle())

    def test_groq_errors_are_not_converted_to_success_responses(self) -> None:
        self.groq_client.generate_chat_completion.side_effect = GroqAPIError(
            "Groq chat completion request failed."
        )

        with self.assertRaises(GroqAPIError):
            self.agent.generate_strategy(self.make_group(), make_vehicle())

    def test_assumptions_and_leverage_are_explicitly_conditional(self) -> None:
        result = self.agent.generate_strategy(self.make_group(), make_vehicle())

        self.assertEqual(
            result.leverage_assessment.status,
            "conditional_unverified",
        )
        self.assertIn(
            "does not establish purchase commitments",
            result.leverage_assessment.explanation,
        )
        self.assertIn("dealer acceptance", result.leverage_assessment.explanation)


if __name__ == "__main__":
    unittest.main()
