import { describe, expect, it } from "vitest";
import {
  buildWorkflowRequest,
  compareNonNegativeDecimals,
  percentToRate,
  type WorkflowFormState,
} from "./validation";

const VALID_FORM: WorkflowFormState = {
  buyerIds: [3, 4, 5],
  comparisonVehicleIds: [7, 8],
  selectedVehicleId: 7,
  quantities: { 3: "1", 4: "2", 5: "3" },
  currency: "INR",
  currencyDecimalPlaces: "2",
  discountMode: "rate",
  discountValue: "5",
  fairnessMethod: "equal_allocation",
};

describe("workflow input validation", () => {
  it.each([
    ["0", "0"],
    ["2.5", "0.025"],
    ["5", "0.05"],
    ["7.5", "0.075"],
    ["100", "1"],
  ])("converts %s percent to an exact decimal rate", (input, expected) => {
    expect(percentToRate(input)).toBe(expected);
  });

  it("rejects rates over one hundred percent without floating-point rounding", () => {
    expect(percentToRate("100.0000000001")).toBeNull();
  });

  it("compares large decimal amounts without converting money to floating point", () => {
    expect(
      compareNonNegativeDecimals("999999999999999999999.99", "1000000000000000000000"),
    ).toBe(-1);
  });

  it("builds the exact request with quantities for precisely the selected buyers", () => {
    const result = buildWorkflowRequest(VALID_FORM);

    expect(result.error).toBeNull();
    expect(result.request).toEqual({
      buyer_ids: [3, 4, 5],
      min_group_size: 2,
      max_group_size: 5,
      comparison_vehicle_ids: [7, 8],
      selected_vehicle_id: 7,
      comparison_criteria: ["ex_showroom_price", "mileage", "safety"],
      comparison_sort_by: "pareto",
      simulation_assumptions: {
        currency: "INR",
        currency_decimal_places: 2,
        assumed_purchase_quantities: [
          { buyer_id: 3, quantity: 1 },
          { buyer_id: 4, quantity: 2 },
          { buyer_id: 5, quantity: 3 },
        ],
        assumed_discount_rate: "0.05",
        assumed_discount_per_vehicle: null,
      },
      fairness_evaluation_method: "equal_allocation",
    });
  });

  it("allows a zero-rate assumption without turning it into a missing value", () => {
    const result = buildWorkflowRequest({ ...VALID_FORM, discountValue: "0" });
    expect(result.request?.simulation_assumptions.assumed_discount_rate).toBe("0");
  });

  it("rejects quantities that do not exactly cover the selected buyer IDs", () => {
    const result = buildWorkflowRequest({
      ...VALID_FORM,
      quantities: { 3: "1", 4: "2" },
    });
    expect(result.request).toBeNull();
    expect(result.error).toMatch(/every selected buyer/i);
  });

  it("requires explicit selection of an eligible vehicle", () => {
    const result = buildWorkflowRequest({
      ...VALID_FORM,
      selectedVehicleId: null,
    });
    expect(result.request).toBeNull();
    expect(result.error).toMatch(/explicitly select/i);
  });

  it("rejects simultaneous or malformed discount inputs through the single active mode", () => {
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      discountValue: "100.01",
    }).request).toBeNull();
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      discountMode: "fixed",
      discountValue: "-1",
    }).request).toBeNull();
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      discountMode: "fixed",
      discountValue: "25000.00",
    }, "1200000.00").request?.simulation_assumptions).toMatchObject({
      assumed_discount_rate: null,
      assumed_discount_per_vehicle: "25000.00",
    });
  });

  it("validates currency precision, group size, and selected candidate membership", () => {
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      currencyDecimalPlaces: "7",
    }).request).toBeNull();
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      buyerIds: [3],
    }).request).toBeNull();
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      selectedVehicleId: 9,
    }).request).toBeNull();
  });

  it("rejects fixed discounts above the vehicle price or beyond currency precision", () => {
    const fixedDiscountForm = {
      ...VALID_FORM,
      discountMode: "fixed" as const,
      discountValue: "1200000.01",
    };
    expect(buildWorkflowRequest(fixedDiscountForm, "1200000.00").error).toMatch(
      /cannot exceed/i,
    );
    expect(buildWorkflowRequest({
      ...fixedDiscountForm,
      discountValue: "100.001",
    }, "1200000.00").error).toMatch(/currency precision/i);
    expect(buildWorkflowRequest({
      ...VALID_FORM,
      currencyDecimalPlaces: "0",
    }, "1200000.50").error).toMatch(/cannot represent/i);
  });
});
