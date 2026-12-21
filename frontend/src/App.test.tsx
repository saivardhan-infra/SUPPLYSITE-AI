import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import {
  createBuyer,
  getBuyers,
  getVehicles,
  matchVehicles,
  runCollectiveWorkflow,
} from "./api/client";
import type {
  Buyer,
  FairnessEvaluationMethod,
  MethodReport,
  Vehicle,
  VehicleMatchResponse,
  WorkflowResponse,
} from "./api/types";

vi.mock("./api/client", () => ({
  createBuyer: vi.fn(),
  getBuyers: vi.fn(),
  getVehicles: vi.fn(),
  matchVehicles: vi.fn(),
  runCollectiveWorkflow: vi.fn(),
}));

const buyers: Buyer[] = [
  {
    id: 3,
    name: "Asha",
    budget_min: "1000000.00",
    budget_max: "1400000.00",
    vehicle_type: "SUV",
    fuel_preference: "Petrol",
    transmission: "Manual",
    location: "Pune",
    created_at: "2026-01-01T00:00:00Z",
  },
  {
    id: 4,
    name: "Nikhil",
    budget_min: "1100000.00",
    budget_max: "1500000.00",
    vehicle_type: "SUV",
    fuel_preference: "Petrol",
    transmission: "Manual",
    location: "Pune",
    created_at: "2026-01-01T00:00:00Z",
  },
];

const vehicles: Vehicle[] = [
  {
    id: 7,
    manufacturer: "Hyundai",
    model: "Creta",
    variant: "E",
    model_year: 2025,
    ex_showroom_price: "1200000.00",
    price_city: "Pune",
    vehicle_type: "SUV",
    fuel_type: "Petrol",
    transmission: "Manual",
    claimed_mileage: null,
    mileage_unit: null,
    safety_rating: null,
    safety_rating_max: null,
    safety_rating_system: null,
    source_name: "Test vehicle catalog",
    source_url: "https://example.invalid/vehicle",
    last_verified_at: null,
    created_at: "2026-01-01T00:00:00Z",
  },
];

const matchResponse: VehicleMatchResponse = {
  matches: [{
    vehicle_id: 7,
    manufacturer: "Hyundai",
    model: "Creta",
    variant: "E",
    model_year: 2025,
    ex_showroom_price: "1200000.00",
    price_basis: "ex_showroom",
    match_score: 100,
    matching_reasons: ["Recorded preferences match"],
    unknown_information: ["Variant equipment is unverified"],
  }],
};

function makeMethod(scenario: FairnessEvaluationMethod): MethodReport {
  return {
    scenario,
    label: "hypothetical_simulation_not_a_dealer_offer",
    total_benefit: "120000.00",
    average_benefit: "60000.00",
    minimum_benefit: "50000.00",
    maximum_benefit: "70000.00",
    benefit_spread: "20000.00",
    worst_off_buyer_ids: [3],
    per_buyer_benefits: [
      {
        buyer_id: 3,
        assumed_purchase_quantity: 1,
        individual_baseline_spend: "1200000.00",
        benefit: "50000.00",
        difference_from_individual_baseline: "0.00",
      },
      {
        buyer_id: 4,
        assumed_purchase_quantity: 2,
        individual_baseline_spend: "2400000.00",
        benefit: "70000.00",
        difference_from_individual_baseline: "0.00",
      },
    ],
    total_difference_from_individual_baseline: "0.00",
    equality_metric: "absolute_allocation_spread",
    equality_explanation: "Benefits are hypothetical and use this allocation method.",
    rounding_policy: "Rounded to two decimal places.",
  };
}

function makeWorkflowResponse(): WorkflowResponse {
  const methods: Record<FairnessEvaluationMethod, MethodReport> = {
    individual_baseline: makeMethod("individual_baseline"),
    equal_allocation: makeMethod("equal_allocation"),
    quantity_proportional_allocation: makeMethod("quantity_proportional_allocation"),
  };
  const emptyCompatibility = {
    matching: [],
    differing: [],
    observed_values: [],
    unknown_buyer_ids: [],
  };
  const group = {
    group_id: "group-3-4",
    buyer_ids: [3, 4],
    member_count: 2,
    common_budget_min: "1100000.00",
    common_budget_max: "1400000.00",
    preference_compatibility: {
      vehicle_type: emptyCompatibility,
      fuel_preference: emptyCompatibility,
      transmission: emptyCompatibility,
    },
    location_compatibility: emptyCompatibility,
    explanation: "Two selected buyer records.",
    unresolved_unknowns: [],
  };
  return {
    buyer_group: group,
    vehicle_matching: matchResponse,
    vehicle_comparison: null,
    vehicle_comparison_status: "not_available_insufficient_candidates",
    selected_vehicle_id: 7,
    negotiation_strategy: {
      recorded_facts: {},
      retrieved_evidence: [],
      hypothetical_assumptions: null,
      strategy: "Ask the dealer to confirm applicable group pricing in writing.",
      negotiation_priorities: ["Request a written quote."],
      dealer_questions: ["Does the quoted price apply to the selected variant?"],
      leverage_assessment: {
        status: "conditional_unverified",
        explanation: "Group leverage depends on dealer confirmation.",
      },
      savings_estimate: null,
    },
    fairness_simulation: {
      buyer_group: group,
      vehicle: {
        vehicle_id: 7,
        manufacturer: "Hyundai",
        model: "Creta",
        variant: "E",
        ex_showroom_price: "1200000.00",
        price_basis: "ex_showroom",
        price_city: "Pune",
        currency: null,
        vehicle_type: "SUV",
        fuel_type: "Petrol",
        transmission: "Manual",
        source_name: "Test vehicle catalog",
        source_url: "https://example.invalid/vehicle",
      },
      eligibility: {
        status: "eligible",
        matching_reasons: ["Recorded preferences match"],
        unknown_information: ["Variant equipment is unverified"],
      },
      assumptions: {
        currency: "INR",
        currency_decimal_places: 2,
        assumed_purchase_quantities: [
          { buyer_id: 3, quantity: 1 },
          { buyer_id: 4, quantity: 2 },
        ],
        assumed_discount_rate: "0.05",
        assumed_discount_per_vehicle: null,
      },
      currency_status: "caller_assumed_unverified",
      individual_baseline: {},
      equal_allocation: {},
      proportional_allocation: {},
      methodology: "Hypothetical allocation comparison.",
      limitations: ["No dealer offer is represented."],
    },
    fairness_evaluation: {
      buyer_group: group,
      vehicle: {},
      budget_burden: [],
      preference_satisfaction: [],
      benefit_allocation: {
        status: "available",
        provenance: "caller_provided_hypothetical_unverified",
        currency: "INR",
        benefit_basis: "hypothetical_discount_benefit",
        member_allocations: [
          { buyer_id: 3, amount: "50000.00", status: "provided" },
          { buyer_id: 4, amount: "70000.00", status: "provided" },
        ],
        minimum: "50000.00",
        maximum: "70000.00",
        spread: "20000.00",
        worst_off_buyer_ids: [3],
        missing_buyer_ids: [],
        explanation: "Selected simulation allocation.",
      },
      missing_information: [],
      methodology: "Evaluation uses the selected simulation allocation.",
    },
    fairness_evaluation_method: "equal_allocation",
    fairness_evaluation_allocation_source: "fairness_simulation",
    research_report: {
      report_version: "fairness-experiment-report-v1",
      dataset: {
        version: "workflow",
        label: "live_workflow",
        description: "In-memory workflow report.",
      },
      methodology_version: "1",
      scenario_relationship: "independent_alternatives_not_additive",
      vehicle: {
        vehicle_id: 7,
        manufacturer: "Hyundai",
        model: "Creta",
        variant: "E",
        ex_showroom_price: "1200000.00",
        price_basis: "ex_showroom",
        price_city: "Pune",
        currency: null,
        vehicle_type: "SUV",
        fuel_type: "Petrol",
        transmission: "Manual",
        source_name: "Test vehicle catalog",
        source_url: "https://example.invalid/vehicle",
        last_verified_at: null,
      },
      methodology: "Compare hypothetical allocations for the selected buyer group.",
      limitations: ["Results are hypothetical."],
      scenarios: [{
        scenario_id: "workflow-3-4",
        buyer_ids: [3, 4],
        group_size: 2,
        currency: "INR",
        currency_status: "caller_assumed_unverified",
        currency_decimal_places: 2,
        discount_assumption: {
          assumed_discount_rate: "0.05",
          assumed_discount_per_vehicle: null,
          label: "hypothetical_not_a_dealer_offer",
        },
        purchase_quantities: [
          { buyer_id: 3, quantity: 1 },
          { buyer_id: 4, quantity: 2 },
        ],
        methods,
        methodology: "Hypothetical scenario.",
        limitations: ["Caller-assumed values."],
      }],
      fairness_evaluation_method: "equal_allocation",
      fairness_evaluation: {} as WorkflowResponse["fairness_evaluation"],
      provenance: {
        buyer_records: "database_sourced",
        vehicle_record: "database_sourced",
        currency_discount_and_purchase_quantity_assumptions: "caller_supplied_hypothetical",
      },
    },
  } as unknown as WorkflowResponse;
}

describe("collective purchase dashboard", () => {
  beforeEach(() => {
    vi.mocked(getBuyers).mockResolvedValue(buyers);
    vi.mocked(getVehicles).mockResolvedValue(vehicles);
    vi.mocked(matchVehicles).mockResolvedValue(matchResponse);
    vi.mocked(createBuyer).mockImplementation(async (buyer) => ({
      ...buyer,
      id: 5,
      created_at: "2026-01-01T00:00:00Z",
    }));
    vi.mocked(runCollectiveWorkflow).mockResolvedValue(makeWorkflowResponse());
  });

  it("loads live directory counts and never auto-selects an eligible vehicle", async () => {
    render(<App />);

    expect(await screen.findByText("API connected")).toBeInTheDocument();
    expect(screen.getByText(/Live records · No demo data/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Asha, buyer 3" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Nikhil, buyer 4" }));
    fireEvent.click(screen.getByRole("button", { name: "Match selected buyers" }));

    const vehicleRadio = await screen.findByRole("radio", {
      name: "Select Hyundai Creta E",
    });
    expect(vehicleRadio).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Run collective purchase analysis" })).toBeDisabled();
    expect(screen.getByText(/not an overall vehicle quality score/i)).toBeInTheDocument();
  });

  it("validates quantities and submits only the explicit workflow request", async () => {
    render(<App />);
    await screen.findByText("API connected");

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Asha, buyer 3" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Nikhil, buyer 4" }));
    fireEvent.click(screen.getByRole("button", { name: "Match selected buyers" }));
    fireEvent.click(await screen.findByRole("radio", { name: "Select Hyundai Creta E" }));

    const runButton = screen.getByRole("button", { name: "Run collective purchase analysis" });
    expect(runButton).toBeEnabled();
    fireEvent.click(runButton);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Enter a purchase quantity for every selected buyer",
    );
    expect(runCollectiveWorkflow).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole("spinbutton", { name: "Assumed quantity for Asha" }), {
      target: { value: "1" },
    });
    fireEvent.change(screen.getByRole("spinbutton", { name: "Assumed quantity for Nikhil" }), {
      target: { value: "2" },
    });
    fireEvent.click(runButton);

    await waitFor(() => expect(runCollectiveWorkflow).toHaveBeenCalledTimes(1));
    expect(runCollectiveWorkflow).toHaveBeenCalledWith({
      buyer_ids: [3, 4],
      min_group_size: 2,
      max_group_size: 5,
      comparison_vehicle_ids: [7],
      selected_vehicle_id: 7,
      comparison_criteria: ["ex_showroom_price", "mileage", "safety"],
      comparison_sort_by: "pareto",
      simulation_assumptions: {
        currency: "INR",
        currency_decimal_places: 2,
        assumed_purchase_quantities: [
          { buyer_id: 3, quantity: 1 },
          { buyer_id: 4, quantity: 2 },
        ],
        assumed_discount_rate: "0.05",
        assumed_discount_per_vehicle: null,
      },
      fairness_evaluation_method: "equal_allocation",
    });

    expect(await screen.findByRole("heading", { name: "Collective purchase research" })).toBeInTheDocument();
    expect(screen.getByText(/not a purchase offer/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Recorded buyer compatibility")).toBeInTheDocument();
    expect(screen.getByText(/Variant applicability is unverified/i)).toBeInTheDocument();
    expect(screen.getAllByText("INR 50000.00").length).toBeGreaterThan(0);
    expect(screen.getByText(/Hypothetical only · not a dealer offer/i)).toBeInTheDocument();
    expect(screen.getAllByText(/caller-assumed and unverified/i).length).toBeGreaterThan(0);
  });

  it("validates buyer budget range before calling the create endpoint", async () => {
    render(<App />);
    await screen.findByText("API connected");
    fireEvent.click(screen.getByRole("button", { name: "+ Register a buyer" }));
    fireEvent.change(screen.getByLabelText("Buyer name"), { target: { value: "Mira" } });
    fireEvent.change(screen.getByLabelText("Location"), { target: { value: "Pune" } });
    fireEvent.change(screen.getByLabelText("Minimum budget"), { target: { value: "1500000" } });
    fireEvent.change(screen.getByLabelText("Maximum budget"), { target: { value: "1400000" } });
    fireEvent.change(screen.getByLabelText("Vehicle type preference"), { target: { value: "SUV" } });
    fireEvent.change(screen.getByLabelText("Fuel preference"), { target: { value: "Petrol" } });
    fireEvent.change(screen.getByLabelText("Transmission preference"), { target: { value: "Manual" } });
    fireEvent.click(screen.getByRole("button", { name: "Save buyer" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "minimum no greater than maximum",
    );
    expect(createBuyer).not.toHaveBeenCalled();
  });

  it("rejects a zero budget minimum because the API requires positive budgets", async () => {
    render(<App />);
    await screen.findByText("API connected");
    fireEvent.click(screen.getByRole("button", { name: "+ Register a buyer" }));
    fireEvent.change(screen.getByLabelText("Buyer name"), { target: { value: "Mira" } });
    fireEvent.change(screen.getByLabelText("Location"), { target: { value: "Pune" } });
    fireEvent.change(screen.getByLabelText("Minimum budget"), { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText("Maximum budget"), { target: { value: "1400000" } });
    fireEvent.change(screen.getByLabelText("Vehicle type preference"), { target: { value: "SUV" } });
    fireEvent.change(screen.getByLabelText("Fuel preference"), { target: { value: "Petrol" } });
    fireEvent.change(screen.getByLabelText("Transmission preference"), { target: { value: "Manual" } });
    fireEvent.click(screen.getByRole("button", { name: "Save buyer" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "positive budgets",
    );
    expect(createBuyer).not.toHaveBeenCalled();
  });
});
