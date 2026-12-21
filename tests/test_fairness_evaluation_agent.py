import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from pydantic import ValidationError

from backend.app.agents.fairness_evaluation_agent import (
    FairnessEvaluationAgent,
    FairnessEvaluationError,
)
from backend.app.schemas.fairness import (
    FairnessBenefitAllocationSet,
)


def make_buyer(
    buyer_id: int,
    *,
    budget_min: str = "10000",
    budget_max: str = "50000",
    vehicle_type: str | None = "SUV",
    fuel_preference: str | None = "Hybrid",
    transmission: str | None = "Automatic",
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
    price: str = "25000",
    vehicle_type: str | None = "SUV",
    fuel_type: str | None = "Hybrid",
    transmission: str | None = "Automatic",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=7,
        manufacturer="Example Motors",
        model="Example",
        variant="Premium",
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type=vehicle_type,
        fuel_type=fuel_type,
        transmission=transmission,
        source_name="Example source",
        source_url="https://example.test/vehicle",
    )


def make_benefits(
    entries: list[tuple[int, str]],
    *,
    currencies: list[str] | None = None,
    bases: list[str] | None = None,
) -> FairnessBenefitAllocationSet:
    currencies = currencies or ["INR"] * len(entries)
    bases = bases or ["total savings"] * len(entries)
    return FairnessBenefitAllocationSet.model_validate(
        {
            "allocations": [
                {
                    "buyer_id": buyer_id,
                    "amount": amount,
                    "currency": currency,
                    "benefit_basis": basis,
                }
                for (buyer_id, amount), currency, basis in zip(
                    entries,
                    currencies,
                    bases,
                    strict=True,
                )
            ]
        }
    )


class FairnessEvaluationAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = FairnessEvaluationAgent()
        self.buyers = [make_buyer(1), make_buyer(2, budget_max="40000")]
        self.vehicle = make_vehicle()

    def evaluate(self, **kwargs):
        return self.agent.evaluate(
            buyers=kwargs.pop("buyers", self.buyers),
            vehicle=kwargs.pop("vehicle", self.vehicle),
            buyer_ids=kwargs.pop("buyer_ids", [1, 2]),
            **kwargs,
        )

    def test_computes_decimal_ex_showroom_budget_ratios(self) -> None:
        result = self.evaluate()

        self.assertEqual(
            [item.ex_showroom_budget_ratio for item in result.budget_burden],
            [Decimal("0.5"), Decimal("0.625")],
        )
        self.assertTrue(
            all(item.status == "available" for item in result.budget_burden)
        )
        self.assertTrue(
            all(
                "currency is unverified" in item.explanation
                and "on-road affordability is unknown" in item.explanation
                for item in result.budget_burden
            )
        )
        self.assertEqual(result.vehicle.price_basis, "ex_showroom")

    def test_missing_and_invalid_budget_values_are_reported_safely(self) -> None:
        self.assertEqual(
            self.agent._budget_indicator(
                SimpleNamespace(id=1, budget_max=None),
                Decimal("25000"),
            ).status,
            "missing",
        )
        self.assertEqual(
            self.agent._budget_indicator(
                SimpleNamespace(id=1, budget_max=Decimal("NaN")),
                Decimal("25000"),
            ).status,
            "invalid",
        )

    def test_preference_results_include_satisfied_mismatch_and_unknown(self) -> None:
        buyers = [
            make_buyer(
                1,
                vehicle_type="  sUv ",
                fuel_preference="Plug-in Hybrid",
            ),
            make_buyer(
                2,
                fuel_preference="Plug-in Hybrid",
                transmission=None,
            ),
        ]
        vehicle = make_vehicle(
            vehicle_type="Sedan",
            fuel_type="plug-in   Hybrid",
            transmission="Automatic",
        )
        result = self.evaluate(buyers=buyers, vehicle=vehicle)

        first = result.preference_satisfaction[0]
        self.assertEqual(
            [criterion.status for criterion in first.criteria],
            ["mismatch", "satisfied", "satisfied"],
        )
        second = result.preference_satisfaction[1]
        self.assertEqual(
            [criterion.status for criterion in second.criteria],
            ["mismatch", "satisfied", "unknown"],
        )

    def test_equal_allocations_have_zero_spread_and_tied_worst_off(self) -> None:
        result = self.evaluate(
            hypothetical_benefit_allocations=make_benefits(
                [(2, "125.00"), (1, "125.00")]
            )
        )
        evaluation = result.benefit_allocation

        self.assertEqual(evaluation.status, "available")
        self.assertEqual(evaluation.minimum, Decimal("125.00"))
        self.assertEqual(evaluation.maximum, Decimal("125.00"))
        self.assertEqual(evaluation.spread, Decimal("0.00"))
        self.assertEqual(evaluation.worst_off_buyer_ids, [1, 2])
        self.assertEqual(
            evaluation.provenance,
            "caller_provided_hypothetical_unverified",
        )

    def test_unequal_allocations_identify_lowest_benefit_without_a_score(self) -> None:
        result = self.evaluate(
            hypothetical_benefit_allocations=make_benefits(
                [(1, "100"), (2, "250")]
            )
        )
        evaluation = result.benefit_allocation

        self.assertEqual(evaluation.minimum, Decimal("100"))
        self.assertEqual(evaluation.maximum, Decimal("250"))
        self.assertEqual(evaluation.spread, Decimal("150"))
        self.assertEqual(evaluation.worst_off_buyer_ids, [1])
        self.assertFalse(hasattr(result, "fairness_score"))

    def test_missing_and_incomplete_allocations_do_not_calculate_equality(self) -> None:
        absent = self.evaluate().benefit_allocation
        self.assertEqual(absent.status, "not_provided")
        self.assertIsNone(absent.worst_off_buyer_ids)
        self.assertIsNone(absent.spread)

        incomplete = self.evaluate(
            hypothetical_benefit_allocations=make_benefits([(1, "10")])
        ).benefit_allocation
        self.assertEqual(incomplete.status, "incomplete")
        self.assertEqual(incomplete.missing_buyer_ids, [2])
        self.assertIsNone(incomplete.worst_off_buyer_ids)
        self.assertIsNone(incomplete.minimum)
        self.assertEqual(
            [item.status for item in incomplete.member_allocations],
            ["provided", "missing"],
        )

    def test_duplicate_allocations_and_mixed_currency_or_basis_reject(self) -> None:
        invalid_sets = (
            {
                "allocations": [
                    {
                        "buyer_id": 1,
                        "amount": "5",
                        "currency": "INR",
                        "benefit_basis": "total",
                    },
                    {
                        "buyer_id": 1,
                        "amount": "6",
                        "currency": "INR",
                        "benefit_basis": "total",
                    },
                ]
            },
            {
                "allocations": [
                    {
                        "buyer_id": 1,
                        "amount": "5",
                        "currency": "INR",
                        "benefit_basis": "total",
                    },
                    {
                        "buyer_id": 2,
                        "amount": "6",
                        "currency": "USD",
                        "benefit_basis": "total",
                    },
                ]
            },
            {
                "allocations": [
                    {
                        "buyer_id": 1,
                        "amount": "5",
                        "currency": "INR",
                        "benefit_basis": "total",
                    },
                    {
                        "buyer_id": 2,
                        "amount": "6",
                        "currency": "INR",
                        "benefit_basis": "per unit",
                    },
                ]
            },
        )
        for data in invalid_sets:
            with self.subTest(data=data), self.assertRaises(ValidationError):
                FairnessBenefitAllocationSet.model_validate(data)

    def test_non_member_benefit_allocation_is_rejected(self) -> None:
        with self.assertRaisesRegex(FairnessEvaluationError, "group members"):
            self.evaluate(
                hypothetical_benefit_allocations=make_benefits([(3, "5")])
            )

    def test_results_are_deterministic_and_inputs_are_unchanged(self) -> None:
        buyers = [make_buyer(2), make_buyer(1)]
        benefits = make_benefits([(2, "10"), (1, "20")])
        before = deepcopy((buyers, self.vehicle, benefits))

        first = self.agent.evaluate(
            buyers,
            self.vehicle,
            [2, 1],
            benefits,
        ).model_dump(mode="json")
        second = self.agent.evaluate(
            list(reversed(buyers)),
            self.vehicle,
            [1, 2],
            benefits,
        ).model_dump(mode="json")

        self.assertEqual(first, second)
        self.assertEqual((buyers, self.vehicle, benefits), before)

    def test_incompatible_group_is_rejected_without_dropping_members(self) -> None:
        buyers = [make_buyer(1), make_buyer(2, vehicle_type="Sedan")]

        with self.assertRaisesRegex(FairnessEvaluationError, "exactly one"):
            self.evaluate(buyers=buyers)

    def test_no_benefits_or_aggregate_fairness_score_are_fabricated(self) -> None:
        result = self.evaluate()

        self.assertIsNone(result.benefit_allocation.minimum)
        self.assertIsNone(result.benefit_allocation.maximum)
        self.assertIsNone(result.benefit_allocation.spread)
        self.assertIsNone(result.benefit_allocation.worst_off_buyer_ids)
        self.assertFalse(hasattr(result, "score"))
        self.assertIn(
            "Dealer discounts and actual dealer offers are not recorded.",
            result.missing_information,
        )
        self.assertIn(
            "Purchase commitments are not recorded.",
            result.missing_information,
        )


if __name__ == "__main__":
    unittest.main()
