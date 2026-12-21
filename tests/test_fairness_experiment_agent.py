import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from pydantic import ValidationError

from backend.app.agents.fairness_experiment_agent import (
    FairnessExperimentAgent,
    FairnessExperimentError,
)
from backend.app.schemas.fairness_experiment import FairnessExperimentRequest


def make_buyer(
    buyer_id: int,
    *,
    vehicle_type: str = "SUV",
    budget_max: str = "1000",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=buyer_id,
        name=f"Buyer {buyer_id}",
        budget_min=Decimal("10"),
        budget_max=Decimal(budget_max),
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


def make_scenario(
    scenario_id: str,
    buyer_ids: tuple[int, ...] | list[int],
    *,
    quantities: dict[int, int] | None = None,
    rate: str | None = "0.10",
    fixed_discount: str | None = None,
    currency: str = "INR",
    currency_decimal_places: int = 2,
) -> dict:
    quantities = (
        {buyer_id: 1 for buyer_id in buyer_ids}
        if quantities is None
        else quantities
    )
    return {
        "scenario_id": scenario_id,
        "buyer_ids": list(buyer_ids),
        "assumptions": {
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


def make_request(
    scenarios: list[dict],
    *,
    vehicle_id: int = 7,
) -> FairnessExperimentRequest:
    return FairnessExperimentRequest.model_validate(
        {"vehicle_id": vehicle_id, "scenarios": scenarios}
    )


class FairnessExperimentAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = FairnessExperimentAgent()
        self.buyers = [make_buyer(buyer_id) for buyer_id in range(1, 6)]
        self.vehicle = make_vehicle()

    def run_experiment(
        self,
        scenarios: list[dict],
        *,
        buyers: list[SimpleNamespace] | None = None,
        vehicle: SimpleNamespace | None = None,
    ):
        return self.agent.run_experiment(
            buyers=self.buyers if buyers is None else buyers,
            vehicle=self.vehicle if vehicle is None else vehicle,
            request=make_request(scenarios),
        )

    def test_multiple_scenarios_are_sorted_and_independent(self) -> None:
        alpha = make_scenario(
            "alpha",
            (1, 2),
            quantities={1: 1, 2: 3},
            fixed_discount="10",
            rate=None,
        )
        zeta = make_scenario(
            "zeta",
            (2, 3),
            quantities={2: 1, 3: 1},
            rate="0.05",
        )

        result = self.run_experiment([zeta, alpha])
        reordered = self.run_experiment(
            [
                make_scenario(
                    "alpha",
                    (2, 1),
                    quantities={2: 3, 1: 1},
                    fixed_discount="10",
                    rate=None,
                ),
                make_scenario(
                    "zeta",
                    (3, 2),
                    quantities={3: 1, 2: 1},
                    rate="0.05",
                ),
            ],
            buyers=list(reversed(self.buyers)),
        )

        self.assertEqual(result.methodology_version, "fairness-simulation-v1")
        self.assertEqual(
            result.scenario_relationship,
            "independent_alternatives_not_additive",
        )
        self.assertEqual(
            [item.scenario_id for item in result.scenario_results],
            ["alpha", "zeta"],
        )
        self.assertEqual(
            result.model_dump(mode="json"),
            reordered.model_dump(mode="json"),
        )
        alpha_result = result.scenario_results[0].simulation
        self.assertEqual(
            [
                item.benefit
                for item in alpha_result.equal_allocation.per_buyer
            ],
            [Decimal("20.00"), Decimal("20.00")],
        )
        self.assertEqual(
            [
                item.benefit
                for item in alpha_result.proportional_allocation.per_buyer
            ],
            [Decimal("10.00"), Decimal("30.00")],
        )
        self.assertEqual(
            alpha_result.equal_allocation.total_hypothetical_group_discount,
            Decimal("40.00"),
        )
        self.assertEqual(
            alpha_result.proportional_allocation.benefit_spread,
            Decimal("20.00"),
        )
        self.assertFalse(hasattr(result, "total_benefit"))
        self.assertFalse(hasattr(result, "fairness_score"))

    def test_normalized_assumptions_and_each_simulation_are_returned(self) -> None:
        request = make_scenario(
            "reordered-ids",
            (2, 1),
            quantities={2: 4, 1: 1},
            rate="0.05",
        )

        result = self.run_experiment(
            [request, make_scenario("second", (3, 4))]
        )
        first = result.scenario_results[0]

        self.assertEqual(first.buyer_ids, [1, 2])
        self.assertEqual(
            [item.buyer_id for item in first.normalized_assumptions.assumed_purchase_quantities],
            [1, 2],
        )
        self.assertEqual(
            first.normalized_assumptions,
            first.simulation.assumptions,
        )
        self.assertEqual(
            first.simulation.individual_baseline.total_hypothetical_group_discount,
            Decimal("0.00"),
        )
        self.assertEqual(
            first.simulation.equal_allocation.label,
            "hypothetical_simulation_not_a_dealer_offer",
        )
        self.assertEqual(
            first.simulation.proportional_allocation.label,
            "hypothetical_simulation_not_a_dealer_offer",
        )
        self.assertTrue(first.simulation.limitations)

    def test_half_up_and_largest_remainder_ties_are_preserved(self) -> None:
        scenarios = [
            make_scenario(
                "rounding",
                (3, 1, 2),
                quantities={3: 1, 1: 1, 2: 1},
                rate="0.00005",
            ),
            make_scenario(
                "second",
                (4, 5),
                rate="0",
            ),
        ]

        result = self.run_experiment(scenarios)
        simulation = result.scenario_results[0].simulation
        equal = simulation.equal_allocation
        proportional = simulation.proportional_allocation

        self.assertEqual(equal.total_hypothetical_group_discount, Decimal("0.02"))
        self.assertEqual(
            [item.benefit for item in equal.per_buyer],
            [Decimal("0.01"), Decimal("0.01"), Decimal("0.00")],
        )
        self.assertEqual(
            [item.benefit for item in proportional.per_buyer],
            [Decimal("0.01"), Decimal("0.01"), Decimal("0.00")],
        )
        self.assertEqual(equal.worst_off_buyer_ids, [3])
        self.assertEqual(equal.minimum_benefit, Decimal("0.00"))
        self.assertEqual(equal.maximum_benefit, Decimal("0.01"))
        self.assertEqual(equal.benefit_spread, Decimal("0.01"))
        self.assertEqual(
            sum(item.benefit for item in equal.per_buyer),
            equal.total_hypothetical_group_discount,
        )
        self.assertEqual(
            sum(item.benefit for item in proportional.per_buyer),
            proportional.total_hypothetical_group_discount,
        )

    def test_zero_and_maximum_discount_assumptions_are_supported(self) -> None:
        result = self.run_experiment(
            [
                make_scenario("maximum-rate", (1, 2), rate="1"),
                make_scenario(
                    "maximum-fixed",
                    (1, 2),
                    rate=None,
                    fixed_discount="100",
                ),
                make_scenario(
                    "zero-fixed",
                    (3, 4),
                    rate=None,
                    fixed_discount="0",
                ),
            ]
        )

        maximum = result.scenario_results[0].simulation.equal_allocation
        maximum_fixed = result.scenario_results[1].simulation.equal_allocation
        zero = result.scenario_results[2].simulation.equal_allocation
        self.assertEqual(
            maximum.total_hypothetical_group_discount,
            Decimal("200.00"),
        )
        self.assertEqual(
            maximum_fixed.total_hypothetical_group_discount,
            Decimal("200.00"),
        )
        self.assertEqual(
            zero.total_hypothetical_group_discount,
            Decimal("0.00"),
        )

    def test_fixed_discount_above_vehicle_price_is_rejected(self) -> None:
        with self.assertRaisesRegex(FairnessExperimentError, "too-large"):
            self.run_experiment(
                [
                    make_scenario(
                        "too-large",
                        (1, 2),
                        rate=None,
                        fixed_discount="100.01",
                    ),
                    make_scenario("other", (3, 4)),
                ]
            )

    def test_group_size_boundaries_two_and_five_are_accepted(self) -> None:
        result = self.run_experiment(
            [
                make_scenario("two", (1, 2)),
                make_scenario("five", (1, 2, 3, 4, 5)),
            ]
        )

        self.assertEqual(
            [item.simulation.buyer_group.member_count for item in result.scenario_results],
            [5, 2],
        )

    def test_duplicate_invalid_ids_and_group_size_violations_are_rejected(self) -> None:
        invalid_scenarios = [
            [
                make_scenario("duplicate", (1, 2)),
                make_scenario("DUPLICATE", (2, 3)),
            ],
            [
                make_scenario("bad id", (1, 2)),
                make_scenario("second", (2, 3)),
            ],
            [
                make_scenario("duplicate-buyers", (1, 1)),
                make_scenario("second", (2, 3)),
            ],
            [
                make_scenario("nonpositive", (0, 2)),
                make_scenario("second", (2, 3)),
            ],
            [
                make_scenario("one-member", (1,)),
                make_scenario("second", (2, 3)),
            ],
            [
                make_scenario("six-members", (1, 2, 3, 4, 5, 6)),
                make_scenario("second", (2, 3)),
            ],
        ]
        for scenarios in invalid_scenarios:
            with self.subTest(scenarios=scenarios), self.assertRaises(
                ValidationError
            ):
                make_request(scenarios)

        with self.assertRaises(ValidationError):
            make_request([make_scenario("only-one", (1, 2))])

    def test_missing_duplicate_and_extra_quantities_are_rejected(self) -> None:
        scenarios = [
            make_scenario(
                "missing",
                (1, 2),
                quantities={1: 1},
            ),
            make_scenario(
                "duplicate",
                (1, 2),
                quantities={1: 1, 2: 1},
            ),
            make_scenario(
                "extra",
                (1, 2),
                quantities={1: 1, 2: 1, 3: 1},
            ),
        ]
        scenarios[1]["assumptions"]["assumed_purchase_quantities"] = [
            {"buyer_id": 1, "quantity": 1},
            {"buyer_id": 1, "quantity": 2},
        ]

        for scenario in scenarios:
            with self.subTest(scenario=scenario), self.assertRaises(
                ValidationError
            ):
                make_request(
                    [
                        scenario,
                        make_scenario("other", (3, 4)),
                    ]
                )

    def test_discount_assumptions_must_be_exactly_one_and_comparable(self) -> None:
        both = make_scenario(
            "both",
            (1, 2),
            rate="0.1",
            fixed_discount="5",
        )
        neither = make_scenario(
            "neither",
            (1, 2),
            rate=None,
            fixed_discount=None,
        )
        with self.assertRaises(ValidationError):
            make_request([both, make_scenario("other", (2, 3))])
        with self.assertRaises(ValidationError):
            make_request([neither, make_scenario("other", (2, 3))])

        different_currency = make_scenario("usd", (1, 2), currency="USD")
        with self.assertRaises(ValidationError):
            make_request(
                [
                    make_scenario("inr", (1, 2)),
                    different_currency,
                ]
            )
        different_precision = make_scenario(
            "precision",
            (1, 2),
            currency_decimal_places=0,
        )
        with self.assertRaises(ValidationError):
            make_request(
                [
                    make_scenario("standard", (1, 2)),
                    different_precision,
                ]
            )

    def test_missing_records_and_invalid_scenarios_fail_the_whole_batch(self) -> None:
        missing_buyer_scenarios = [
            make_scenario("a-valid", (1, 2)),
            make_scenario("z-missing", (1, 9)),
        ]
        with self.assertRaisesRegex(
            FairnessExperimentError,
            "z-missing",
        ):
            self.run_experiment(missing_buyer_scenarios)

        incompatible_scenarios = [
            make_scenario("a-valid", (1, 2)),
            make_scenario("z-incompatible", (1, 4)),
        ]
        buyers = [
            make_buyer(1),
            make_buyer(2),
            make_buyer(3),
            make_buyer(4, vehicle_type="Sedan"),
            make_buyer(5),
        ]
        with self.assertRaisesRegex(
            FairnessExperimentError,
            "z-incompatible",
        ):
            self.run_experiment(incompatible_scenarios, buyers=buyers)

        with self.assertRaisesRegex(
            FairnessExperimentError,
            "a-ineligible",
        ):
            self.run_experiment(
                [
                    make_scenario("a-ineligible", (1, 2)),
                    make_scenario("z-valid", (3, 4)),
                ],
                vehicle=make_vehicle(price="1001.00"),
            )

    def test_experiment_does_not_mutate_input_records_or_request(self) -> None:
        scenarios = [
            make_scenario(
                "zeta",
                (2, 1),
                quantities={2: 3, 1: 1},
            ),
            make_scenario("alpha", (3, 4)),
        ]
        request = make_request(scenarios)
        buyers = list(reversed(self.buyers))
        before = deepcopy((request, buyers, self.vehicle))

        self.agent.run_experiment(buyers, self.vehicle, request)

        self.assertEqual((request, buyers, self.vehicle), before)


if __name__ == "__main__":
    unittest.main()
