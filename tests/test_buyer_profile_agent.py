import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

BACKEND_PATH = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_PATH not in sys.path:
    sys.path.insert(0, BACKEND_PATH)

from app.api.buyers import create_buyer_profile
from app.agents.buyer_profile_agent import (
    BuyerProfileAgent,
    BuyerProfileGenerationError,
)
from app.schemas.buyer import BuyerProfileResponse
from fastapi import HTTPException


def make_buyer(**changes: object) -> SimpleNamespace:
    values = {
        "id": 42,
        "name": "Alex Buyer",
        "budget_min": Decimal("25000.00"),
        "budget_max": Decimal("40000.00"),
        "vehicle_type": "SUV",
        "fuel_preference": "hybrid",
        "transmission": "automatic",
        "location": "Pune",
    }
    values.update(changes)
    return SimpleNamespace(**values)


def make_llm_response(buyer: SimpleNamespace, **changes: object) -> str:
    missing = [
        field
        for field in ("vehicle_type", "fuel_preference", "transmission", "location")
        if getattr(buyer, field) is None
        or (
            isinstance(getattr(buyer, field), str)
            and not getattr(buyer, field).strip()
        )
    ]
    response: dict[str, object] = {
        "profile_summary": (
            "The buyer is exploring a vehicle matching the stored details."
        ),
        "missing_information": missing,
        "clarifying_questions": [
            f"What would you prefer for {field.replace('_', ' ')}?"
            for field in missing
        ],
    }
    response.update(changes)
    return json.dumps(response)


class BuyerProfileAgentTests(unittest.TestCase):
    def generate(
        self,
        buyer: SimpleNamespace,
        response: str | None = None,
    ) -> tuple[BuyerProfileResponse, Mock]:
        client = Mock()
        client.generate_chat_completion.return_value = (
            response if response is not None else make_llm_response(buyer)
        )
        return BuyerProfileAgent(client).generate_profile(buyer), client

    def test_generates_profile_for_complete_buyer(self) -> None:
        buyer = make_buyer()

        profile, client = self.generate(buyer)

        self.assertEqual(profile.buyer_id, buyer.id)
        self.assertEqual(profile.buyer_name, buyer.name)
        self.assertEqual(profile.known_preferences["vehicle_type"], "SUV")
        self.assertEqual(profile.missing_information, [])
        self.assertEqual(profile.clarifying_questions, [])
        client.generate_chat_completion.assert_called_once()

    def test_identifies_missing_fuel_preference(self) -> None:
        buyer = make_buyer(fuel_preference="")

        profile, _ = self.generate(buyer)

        self.assertEqual(profile.missing_information, ["fuel_preference"])
        self.assertEqual(len(profile.clarifying_questions), 1)

    def test_identifies_missing_transmission_preference(self) -> None:
        buyer = make_buyer(transmission="  ")

        profile, _ = self.generate(buyer)

        self.assertEqual(profile.missing_information, ["transmission"])

    def test_identifies_missing_vehicle_type(self) -> None:
        buyer = make_buyer(vehicle_type=None)

        profile, _ = self.generate(buyer)

        self.assertEqual(profile.missing_information, ["vehicle_type"])

    def test_budget_values_are_preserved(self) -> None:
        buyer = make_buyer(
            budget_min=Decimal("25750.125"),
            budget_max=Decimal("40000.500"),
        )

        profile, _ = self.generate(buyer)

        self.assertEqual(profile.budget_min, buyer.budget_min)
        self.assertEqual(profile.budget_max, buyer.budget_max)

    def test_llm_cannot_overwrite_original_buyer_information(self) -> None:
        buyer = make_buyer()

        profile, _ = self.generate(buyer)

        self.assertEqual(
            (
                profile.buyer_id,
                profile.buyer_name,
                profile.budget_min,
                profile.budget_max,
                profile.vehicle_type,
                profile.fuel_preference,
                profile.transmission,
                profile.location,
            ),
            (
                buyer.id,
                buyer.name,
                buyer.budget_min,
                buyer.budget_max,
                buyer.vehicle_type,
                buyer.fuel_preference,
                buyer.transmission,
                buyer.location,
            ),
        )

    def test_invalid_json_and_unexpected_fields_raise_safe_errors(self) -> None:
        buyer = make_buyer()
        invalid_responses = (
            "not JSON",
            make_llm_response(buyer, unexpected="not allowed"),
        )

        for response in invalid_responses:
            with self.subTest(response=response):
                with self.assertRaises(BuyerProfileGenerationError):
                    self.generate(buyer, response)

    def test_default_groq_client_is_reused_between_agent_instances(self) -> None:
        buyer = make_buyer()
        response = make_llm_response(buyer)

        with patch(
            "app.agents.buyer_profile_agent._shared_groq_client",
            None,
        ):
            with patch(
                "app.agents.buyer_profile_agent.GroqClient"
            ) as groq_client_class:
                groq_client_class.return_value.generate_chat_completion.return_value = (
                    response
                )
                BuyerProfileAgent().generate_profile(buyer)
                BuyerProfileAgent().generate_profile(buyer)

        groq_client_class.assert_called_once_with()
        self.assertEqual(
            groq_client_class.return_value.generate_chat_completion.call_count,
            2,
        )

    def test_profile_endpoint_returns_404_for_missing_buyer(self) -> None:
        with patch(
            "app.api.buyers.buyer_service.get_buyer",
            return_value=None,
        ):
            with self.assertRaises(HTTPException) as error:
                create_buyer_profile(404, db=Mock())

        self.assertEqual(error.exception.status_code, 404)
        self.assertEqual(error.exception.detail, "Buyer not found")


if __name__ == "__main__":
    unittest.main()
