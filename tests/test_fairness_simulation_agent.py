import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from pydantic import ValidationError

from backend.app.agents.fairness_simulation_agent import (
    FairnessSimulationAgent,
    FairnessSimulationError,
)
from backend.app.schemas.fairness_simulation import FairnessSimulationRequest


def make_buyer(buyer_id: int, *, vehicle_type: str = "SUV") -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal("10"),
        budget_max=Decimal("1000"),
        vehicle_type=vehicle_type,
        fuel_preference="Hybrid",
        transmission="Automatic",
        location="Pune",
    )


def make_vehicle(
    *,
    price: str = "100.00",
    vehicle_type: str = "SUV",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=7,
        manufacturer="Example Motors",
        model="Example",
        variant="Premium",
        model_year=2025,
        ex_showroom_price=Decimal(price),
        price_city="Pune",
        vehicle_type=vehicle_type,
        fuel_type="Hybrid",
        transmission="Automatic",
        source_name="Example source",
        source_url="https://example.test/vehicle",
    )


def make_request(
    *,
    buyer_ids: tuple[int, ...] = (1, 2),
    quantities: dict[int, int] | None = None,
    price_vehicle_id: int = 7,
    currency: str = "INR",
    currency_decimal_places: int = 2,
    rate: str | None = "0.10",
    fixed_discount: str | None = None,
) -> FairnessSimulationRequest:
    quantities = quantities or {buyer_id: 1 for buyer_id in buyer_ids}
    return FairnessSimulationRequest.model_validate(
        {
            "buyer_ids": list(buyer_ids),
            "vehicle_id": price_vehicle_id,
            "scenario": {
                "currency": currency,
                "currency_decimal_places": currency_decimal_places,
                "assumed_purchase_quantities": [
                    {"buyer_id": buyer_id, "quantity": quantity}
                    for buyer_id, quantity in quantities.items()
                ],
                "assumed_discount_rate": rate,
                "assumed_discount_per_vehicle": fixed_discount,
            },
        }
    )


class FairnessSimulationAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = FairnessSimulationAgent()
        self.buyers = [make_buyer(1), make_buyer(2)]
        self.vehicle = make_vehicle()

    def simulate(self, request: FairnessSimulationRequest, **kwargs):
        return self.agent.simulate(
            buyers=kwargs.pop("buyers", self.buyers),
            vehicle=kwargs.pop("vehicle", self.vehicle),
            request=request,
        )

    def test_equal_and_unequal_quantities_return_both_allocation_rules(self) -> None:
        equal_quantities = self.simulate(
            make_request(fixed_discount="10", rate=None)
        )
        self.assertEqual(
            [
                item.benefit
                for item in equal_quantities.equal_allocation.per_buyer
            ],
            [Decimal("10.00"), Decimal("10.00")],
        )
        self.assertEqual(
            [
                item.benefit
                for item in equal_quantities.proportional_allocation.per_buyer
            ],
            [Decimal("10.00"), Decimal("10.00")],
        )

        unequal_quantities = self.simulate(
            make_request(
                quantities={1: 1, 2: 3},
                fixed_discount="10",
                rate=None,
            )
        )
        equal = unequal_quantities.equal_allocation
        proportional = unequal_quantities.proportional_allocation
        self.assertEqual(equal.total_hypothetical_group_discount, Decimal("40.00"))
        self.assertEqual(
            [item.benefit for item in equal.per_buyer],
            [Decimal("20.00"), Decimal("20.00")],
        )
        self.assertEqual(
            [item.benefit for item in proportional.per_buyer],
            [Decimal("10.00"), Decimal("30.00")],
        )
        self.assertEqual(equal.total_difference_from_individual_baseline, Decimal("40.00"))
        self.assertEqual(
            [item.benefit for item in unequal_quantities.individual_baseline.per_buyer],
            [Decimal("0.00"), Decimal("0.00")],
        )

    def test_percentage_discount_uses_decimal_arithmetic(self) -> None:
        result = self.simulate(make_request(rate="0.125"))

        self.assertEqual(
            result.equal_allocation.total_hypothetical_group_discount,
            Decimal("25.00"),
        )
        self.assertEqual(
            [item.benefit for item in result.equal_allocation.per_buyer],
            [Decimal("12.50"), Decimal("12.50")],
        )

    def test_zero_and_maximum_discounts_are_valid(self) -> None:
        zero = self.simulate(make_request(rate="0"))
        self.assertEqual(
            zero.equal_allocation.total_hypothetical_group_discount,
            Decimal("0.00"),
        )
        self.assertEqual(
            zero.equal_allocation.worst_off_buyer_ids,
            [1, 2],
        )

        maximum_fixed = self.simulate(
            make_request(fixed_discount="100.00", rate=None)
        )
        maximum_rate = self.simulate(make_request(rate="1"))
        for result in (maximum_fixed, maximum_rate):
            self.assertEqual(
                result.equal_allocation.total_hypothetical_group_discount,
                Decimal("200.00"),
            )
            self.assertEqual(
                [
                    item.benefit
                    for item in result.equal_allocation.per_buyer
                ],
                [Decimal("100.00"), Decimal("100.00")],
            )

    def test_invalid_rates_discount_bounds_and_missing_discount_are_rejected(self) -> None:
        for rate in ("-0.01", "1.01"):
            with self.subTest(rate=rate), self.assertRaises(ValidationError):
                make_request(rate=rate)

        with self.assertRaises(ValidationError):
            make_request(rate=None, fixed_discount="-1")
        with self.assertRaises(ValidationError):
            make_request(rate=None, fixed_discount=None)
        with self.assertRaises(ValidationError):
            make_request(rate="0.1", fixed_discount="1")

        with self.assertRaisesRegex(
            FairnessSimulationError,
            "ex-showroom price",
        ):
            self.simulate(
                make_request(fixed_discount="100.01", rate=None)
            )

    def test_missing_duplicate_and_incomplete_quantities_are_rejected(self) -> None:
        base = {
            "buyer_ids": [1, 2],
            "vehicle_id": 7,
            "scenario": {
                "currency": "INR",
                "currency_decimal_places": 2,
                "assumed_discount_rate": "0.1",
            },
        }
        cases = (
            {"assumed_purchase_quantities": []},
            {
                "assumed_purchase_quantities": [
                    {"buyer_id": 1, "quantity": 1},
                    {"buyer_id": 1, "quantity": 2},
                ]
            },
            {
                "assumed_purchase_quantities": [
                    {"buyer_id": 1, "quantity": 1}
                ]
            },
            {
                "assumed_purchase_quantities": [
                    {"buyer_id": 1, "quantity": 1},
                    {"buyer_id": 2, "quantity": 1},
                    {"buyer_id": 3, "quantity": 1},
                ]
            },
        )
        for quantity_data in cases:
            with self.subTest(quantity_data=quantity_data):
                request_data = deepcopy(base)
                request_data["scenario"].update(quantity_data)
                with self.assertRaises(ValidationError):
                    FairnessSimulationRequest.model_validate(request_data)

    def test_equal_allocation_largest_remainder_uses_buyer_id_tie_break(self) -> None:
        buyers = [make_buyer(2), make_buyer(1)]
        request = make_request(
            quantities={2: 1, 1: 1},
            rate="0.0005",
        )

        result = self.simulate(
            request,
            buyers=buyers,
            vehicle=make_vehicle(price="10.00"),
        )

        self.assertEqual(
            result.equal_allocation.total_hypothetical_group_discount,
            Decimal("0.01"),
        )
        self.assertEqual(
            [item.benefit for item in result.equal_allocation.per_buyer],
            [Decimal("0.01"), Decimal("0.00")],
        )
        self.assertEqual(result.equal_allocation.worst_off_buyer_ids, [2])
        self.assertEqual(
            sum(item.benefit for item in result.equal_allocation.per_buyer),
            result.equal_allocation.total_hypothetical_group_discount,
        )

    def test_proportional_largest_remainder_breaks_ties_by_buyer_id(self) -> None:
        buyers = [make_buyer(3), make_buyer(1), make_buyer(2)]
        request = make_request(
            buyer_ids=(3, 1, 2),
            quantities={3: 1, 1: 1, 2: 1},
            rate="0.00065",
        )

        result = self.simulate(
            request,
            buyers=buyers,
            vehicle=make_vehicle(price="10.00"),
        )
        proportional = result.proportional_allocation

        self.assertEqual(
            proportional.total_hypothetical_group_discount,
            Decimal("0.02"),
        )
        self.assertEqual(
            [item.benefit for item in proportional.per_buyer],
            [Decimal("0.01"), Decimal("0.01"), Decimal("0.00")],
        )
        self.assertEqual(proportional.worst_off_buyer_ids, [3])
        self.assertEqual(
            sum(item.benefit for item in proportional.per_buyer),
            proportional.total_hypothetical_group_discount,
        )

    def test_worst_off_ties_are_all_reported(self) -> None:
        result = self.simulate(
            make_request(fixed_discount="10", rate=None)
        )

        self.assertEqual(result.equal_allocation.worst_off_buyer_ids, [1, 2])
        self.assertEqual(
            result.equal_allocation.benefit_spread,
            Decimal("0.00"),
        )

    def test_incompatible_group_and_ineligible_vehicle_are_rejected(self) -> None:
        with self.assertRaisesRegex(FairnessSimulationError, "compatible group"):
            self.simulate(
                make_request(),
                buyers=[make_buyer(1), make_buyer(2, vehicle_type="Sedan")],
            )

        with self.assertRaisesRegex(FairnessSimulationError, "not eligible"):
            self.simulate(
                make_request(),
                vehicle=make_vehicle(price="1001.00"),
            )

    def test_currency_precision_must_represent_recorded_price(self) -> None:
        with self.assertRaisesRegex(FairnessSimulationError, "currency precision"):
            self.simulate(
                make_request(currency_decimal_places=0),
                vehicle=make_vehicle(price="100.50"),
            )

    def test_order_is_deterministic_inputs_immutable_and_no_score_is_returned(self) -> None:
        buyers = [make_buyer(2), make_buyer(1)]
        request = make_request(
            buyer_ids=(2, 1),
            quantities={2: 3, 1: 1},
            fixed_discount="10",
            rate=None,
        )
        before = deepcopy((buyers, self.vehicle, request))
        first = self.agent.simulate(buyers, self.vehicle, request).model_dump(
            mode="json"
        )
        reordered_request = make_request(
            buyer_ids=(1, 2),
            quantities={1: 1, 2: 3},
            fixed_discount="10",
            rate=None,
        )
        second = self.agent.simulate(
            list(reversed(buyers)),
            self.vehicle,
            reordered_request,
        ).model_dump(mode="json")

        self.assertEqual(first, second)
        self.assertEqual((buyers, self.vehicle, request), before)
        self.assertFalse(hasattr(self.agent.simulate(buyers, self.vehicle, request), "score"))
        self.assertEqual(
            first["equal_allocation"]["label"],
            "hypothetical_simulation_not_a_dealer_offer",
        )


if __name__ == "__main__":
    unittest.main()
