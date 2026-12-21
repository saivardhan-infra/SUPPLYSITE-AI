export type DecimalString = string;

export interface Buyer {
  id: number;
  name: string;
  budget_min: DecimalString;
  budget_max: DecimalString;
  vehicle_type: string;
  fuel_preference: string;
  transmission: string;
  location: string;
  created_at: string;
}

export interface BuyerCreate {
  name: string;
  budget_min: DecimalString;
  budget_max: DecimalString;
  vehicle_type: string;
  fuel_preference: string;
  transmission: string;
  location: string;
}

export interface Vehicle {
  id: number;
  manufacturer: string;
  model: string;
  variant: string | null;
  model_year: number;
  ex_showroom_price: DecimalString;
  price_city: string;
  vehicle_type: string;
  fuel_type: string;
  transmission: string;
  claimed_mileage: DecimalString | null;
  mileage_unit: string | null;
  safety_rating: DecimalString | null;
  safety_rating_max: DecimalString | null;
  safety_rating_system: string | null;
  source_name: string;
  source_url: string;
  last_verified_at: string | null;
  created_at: string;
}

export interface VehicleMatch {
  vehicle_id: number;
  manufacturer: string;
  model: string;
  variant: string | null;
  model_year: number;
  ex_showroom_price: DecimalString;
  price_basis: "ex_showroom";
  match_score: number;
  matching_reasons: string[];
  unknown_information: string[];
}

export interface VehicleMatchResponse {
  matches: VehicleMatch[];
}

export interface CompatibilityValueGroup {
  normalized_value: string;
  buyer_ids: number[];
  original_values: string[];
}

export interface CompatibilityDetails {
  matching: CompatibilityValueGroup[];
  differing: CompatibilityValueGroup[];
  observed_values: CompatibilityValueGroup[];
  unknown_buyer_ids: number[];
}

export interface BuyerGroup {
  group_id: string;
  buyer_ids: number[];
  member_count: number;
  common_budget_min: DecimalString;
  common_budget_max: DecimalString;
  preference_compatibility: {
    vehicle_type: CompatibilityDetails;
    fuel_preference: CompatibilityDetails;
    transmission: CompatibilityDetails;
  };
  location_compatibility: CompatibilityDetails;
  explanation: string;
  unresolved_unknowns: string[];
}

export interface VehicleComparisonCriterionResult {
  criterion: "ex_showroom_price" | "mileage" | "safety" | "model_year";
  status: "available" | "missing" | "incomparable" | "not_requested";
  value: DecimalString | number | null;
  unit: string | null;
  explanation: string;
}

export interface VehicleComparisonItem {
  vehicle_id: number;
  manufacturer: string;
  model: string;
  variant: string | null;
  model_year: number;
  ex_showroom_price: DecimalString;
  price_city: string;
  eligibility: "eligible" | "ineligible" | "unverified";
  eligibility_reasons: string[];
  criterion_results: VehicleComparisonCriterionResult[];
  pareto_optimal: boolean;
}

export interface VehicleComparisonResponse {
  comparisons: VehicleComparisonItem[];
  pareto_optimal_vehicle_ids: number[];
  methodology: string;
}

export type FairnessEvaluationMethod =
  | "individual_baseline"
  | "equal_allocation"
  | "quantity_proportional_allocation";

export interface PurchaseQuantity {
  buyer_id: number;
  quantity: number;
}

export interface SimulationAssumptions {
  currency: string;
  currency_decimal_places: number;
  assumed_purchase_quantities: PurchaseQuantity[];
  assumed_discount_rate: DecimalString | null;
  assumed_discount_per_vehicle: DecimalString | null;
}

export interface WorkflowRequest {
  buyer_ids: number[];
  min_group_size: number;
  max_group_size: number;
  comparison_vehicle_ids: number[];
  selected_vehicle_id: number;
  comparison_criteria: Array<
    "ex_showroom_price" | "mileage" | "safety" | "model_year"
  >;
  comparison_sort_by: "pareto" | "vehicle_id";
  simulation_assumptions: SimulationAssumptions;
  fairness_evaluation_method: FairnessEvaluationMethod;
}

export interface SimulationBuyerBenefit {
  buyer_id: number;
  assumed_purchase_quantity: number;
  individual_baseline_spend: DecimalString;
  benefit: DecimalString;
  difference_from_individual_baseline: DecimalString;
}

export interface SimulationMethodResult {
  scenario:
    | "individual_baseline"
    | "equal_allocation"
    | "quantity_proportional_allocation";
  label: "hypothetical_simulation_not_a_dealer_offer";
  total_hypothetical_group_discount: DecimalString;
  average_benefit: DecimalString;
  minimum_benefit: DecimalString;
  maximum_benefit: DecimalString;
  benefit_spread: DecimalString;
  equality_metric: "absolute_allocation_spread";
  equality_explanation: string;
  worst_off_buyer_ids: number[];
  per_buyer: SimulationBuyerBenefit[];
  total_difference_from_individual_baseline: DecimalString;
  per_buyer_difference_from_individual_baseline: SimulationBuyerBenefit[];
  rounding_policy: string;
}

export interface FairnessSimulation {
  buyer_group: BuyerGroup;
  vehicle: {
    vehicle_id: number;
    manufacturer: string;
    model: string;
    variant: string | null;
    ex_showroom_price: DecimalString;
    price_basis: "ex_showroom";
    price_city: string;
    currency: null;
    vehicle_type: string | null;
    fuel_type: string | null;
    transmission: string | null;
    source_name: string;
    source_url: string;
  };
  eligibility: {
    status: "eligible";
    matching_reasons: string[];
    unknown_information: string[];
  };
  assumptions: SimulationAssumptions;
  currency_status: "caller_assumed_unverified";
  individual_baseline: SimulationMethodResult;
  equal_allocation: SimulationMethodResult;
  proportional_allocation: SimulationMethodResult;
  methodology: string;
  limitations: string[];
}

export interface FairnessEvaluation {
  buyer_group: BuyerGroup;
  vehicle: FairnessSimulation["vehicle"];
  budget_burden: Array<{
    buyer_id: number;
    buyer_budget_max: DecimalString | null;
    ex_showroom_budget_ratio: DecimalString | null;
    status: "available" | "missing" | "invalid";
    explanation: string;
  }>;
  preference_satisfaction: Array<{
    buyer_id: number;
    criteria: Array<{
      criterion: "vehicle_type" | "fuel_preference" | "transmission";
      buyer_value: string | null;
      vehicle_value: string | null;
      status: "satisfied" | "mismatch" | "unknown";
      explanation: string;
    }>;
  }>;
  benefit_allocation: {
    status: "not_provided" | "incomplete" | "available";
    provenance: "caller_provided_hypothetical_unverified" | null;
    currency: string | null;
    benefit_basis: string | null;
    member_allocations: Array<{
      buyer_id: number;
      amount: DecimalString | null;
      status: "provided" | "missing";
    }>;
    minimum: DecimalString | null;
    maximum: DecimalString | null;
    spread: DecimalString | null;
    worst_off_buyer_ids: number[] | null;
    missing_buyer_ids: number[];
    explanation: string;
  };
  missing_information: string[];
  methodology: string;
}

export interface NegotiationResponse {
  recorded_facts: {
    buyer_group: BuyerGroup;
    vehicle: {
      vehicle_id: number;
      manufacturer: string;
      model: string;
      variant: string | null;
      model_year: number;
      ex_showroom_price: DecimalString;
      price_basis: "ex_showroom";
      price_city: string;
      currency: null;
      source_name: string;
      source_url: string;
      last_verified_at: string | null;
    };
    matching: {
      matching_reasons: string[];
      unknown_information: string[];
    };
  };
  retrieved_evidence: Array<{
    chunk_id: number | string;
    page_number: number;
    similarity: number;
    text: string;
    evidence_scope: "general_model_level_only";
  }>;
  hypothetical_assumptions: {
    baseline_unit_price: DecimalString;
    currency: string;
    price_basis: string;
    assumed_quantity: number;
    assumed_discount_rate: DecimalString | null;
    assumed_discount_per_unit: DecimalString | null;
  } | null;
  strategy: string;
  negotiation_priorities: string[];
  dealer_questions: string[];
  leverage_assessment: {
    status: "conditional_unverified";
    explanation: string;
  };
  savings_estimate: {
    label: "hypothetical_only";
    calculation: string;
    baseline_unit_price: DecimalString;
    unit_savings: DecimalString;
    total_savings: DecimalString;
    assumed_quantity: number;
    currency: string;
    price_basis: string;
    disclaimer: string;
  } | null;
}

export interface MethodReport {
  scenario: SimulationMethodResult["scenario"];
  label: "hypothetical_simulation_not_a_dealer_offer";
  total_benefit: DecimalString;
  average_benefit: DecimalString;
  minimum_benefit: DecimalString;
  maximum_benefit: DecimalString;
  benefit_spread: DecimalString;
  worst_off_buyer_ids: number[];
  per_buyer_benefits: Array<{
    buyer_id: number;
    assumed_purchase_quantity: number;
    individual_baseline_spend: DecimalString;
    benefit: DecimalString;
    difference_from_individual_baseline: DecimalString;
  }>;
  total_difference_from_individual_baseline: DecimalString;
  equality_metric: "absolute_allocation_spread";
  equality_explanation: string;
  rounding_policy: string;
}

export interface ResearchReport {
  report_version: "fairness-experiment-report-v1";
  dataset: {
    version: string;
    label: string;
    description: string;
  };
  methodology_version: string;
  scenario_relationship: "independent_alternatives_not_additive";
  vehicle: {
    vehicle_id: number;
    manufacturer: string;
    model: string;
    variant: string | null;
    ex_showroom_price: DecimalString;
    price_basis: "ex_showroom";
    price_city: string;
    currency: null;
    vehicle_type: string | null;
    fuel_type: string | null;
    transmission: string | null;
    source_name: string;
    source_url: string;
    last_verified_at: string | null;
  };
  methodology: string;
  limitations: string[];
  scenarios: Array<{
    scenario_id: string;
    buyer_ids: number[];
    group_size: number;
    currency: string;
    currency_status: "caller_assumed_unverified";
    currency_decimal_places: number;
    discount_assumption: {
      assumed_discount_rate: DecimalString | null;
      assumed_discount_per_vehicle: DecimalString | null;
      label: "hypothetical_not_a_dealer_offer";
    };
    purchase_quantities: PurchaseQuantity[];
    methods: Record<FairnessEvaluationMethod, MethodReport>;
    methodology: string;
    limitations: string[];
  }>;
  fairness_evaluation_method: FairnessEvaluationMethod;
  fairness_evaluation: FairnessEvaluation;
  provenance: {
    buyer_records: "database_sourced";
    vehicle_record: "database_sourced";
    currency_discount_and_purchase_quantity_assumptions:
      "caller_supplied_hypothetical";
  };
}

export interface WorkflowResponse {
  buyer_group: BuyerGroup;
  vehicle_matching: VehicleMatchResponse;
  vehicle_comparison: VehicleComparisonResponse | null;
  vehicle_comparison_status:
    | "available"
    | "not_available_insufficient_candidates";
  selected_vehicle_id: number;
  negotiation_strategy: NegotiationResponse;
  fairness_simulation: FairnessSimulation;
  fairness_evaluation: FairnessEvaluation;
  fairness_evaluation_method: FairnessEvaluationMethod;
  fairness_evaluation_allocation_source: "fairness_simulation";
  research_report: ResearchReport;
}
