import type {
  FairnessEvaluationMethod,
  WorkflowRequest,
} from "../api/types";

export type DiscountMode = "rate" | "fixed";

export interface WorkflowFormState {
  buyerIds: number[];
  comparisonVehicleIds: number[];
  selectedVehicleId: number | null;
  quantities: Record<number, string>;
  currency: string;
  currencyDecimalPlaces: string;
  discountMode: DiscountMode;
  discountValue: string;
  fairnessMethod: FairnessEvaluationMethod;
}

export interface WorkflowValidation {
  request: WorkflowRequest | null;
  error: string | null;
}

const DECIMAL_PATTERN = /^\d+(?:\.\d+)?$/;

function normalizedDecimal(value: string): string {
  const trimmed = value.trim();
  if (!DECIMAL_PATTERN.test(trimmed)) {
    return trimmed;
  }
  const [whole, fraction] = trimmed.split(".");
  const normalizedWhole = whole.replace(/^0+(?=\d)/, "");
  const normalizedFraction = fraction?.replace(/0+$/, "");
  return normalizedFraction
    ? `${normalizedWhole}.${normalizedFraction}`
    : normalizedWhole;
}

function decimalScale(value: string): number {
  return normalizedDecimal(value).split(".")[1]?.length ?? 0;
}

export function compareNonNegativeDecimals(left: string, right: string): -1 | 0 | 1 {
  const [leftWhole, leftFraction = ""] = normalizedDecimal(left).split(".");
  const [rightWhole, rightFraction = ""] = normalizedDecimal(right).split(".");
  if (leftWhole.length !== rightWhole.length) {
    return leftWhole.length > rightWhole.length ? 1 : -1;
  }
  if (leftWhole !== rightWhole) {
    return leftWhole > rightWhole ? 1 : -1;
  }
  const scale = Math.max(leftFraction.length, rightFraction.length);
  const leftPadded = leftFraction.padEnd(scale, "0");
  const rightPadded = rightFraction.padEnd(scale, "0");
  if (leftPadded === rightPadded) {
    return 0;
  }
  return leftPadded > rightPadded ? 1 : -1;
}

export function percentToRate(percent: string): string | null {
  const trimmed = percent.trim();
  if (!DECIMAL_PATTERN.test(trimmed)) {
    return null;
  }
  if (compareNonNegativeDecimals(trimmed, "100") > 0) {
    return null;
  }

  const [whole, fraction = ""] = trimmed.split(".");
  const digits = `${whole}${fraction}`.replace(/^0+(?=\d)/, "");
  const decimalPlaces = fraction.length + 2;
  const padded = digits.padStart(decimalPlaces + 1, "0");
  const rateWhole = padded.slice(0, -decimalPlaces).replace(/^0+(?=\d)/, "");
  const rateFraction = padded.slice(-decimalPlaces).replace(/0+$/, "");
  return rateFraction ? `${rateWhole}.${rateFraction}` : rateWhole;
}

function positiveInteger(value: string): number | null {
  if (!/^[1-9]\d*$/.test(value.trim())) {
    return null;
  }
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) ? parsed : null;
}

export function buildWorkflowRequest(
  form: WorkflowFormState,
  selectedVehiclePrice?: string,
): WorkflowValidation {
  if (form.buyerIds.length < 2 || form.buyerIds.length > 5) {
    return {
      request: null,
      error: "Select between two and five buyers.",
    };
  }
  if (form.comparisonVehicleIds.length < 1) {
    return {
      request: null,
      error: "Choose at least one eligible vehicle candidate.",
    };
  }
  if (
    form.selectedVehicleId === null ||
    !form.comparisonVehicleIds.includes(form.selectedVehicleId)
  ) {
    return {
      request: null,
      error: "Explicitly select an eligible vehicle before running the workflow.",
    };
  }
  if (!/^[A-Z]{3}$/.test(form.currency.trim())) {
    return { request: null, error: "Enter a three-letter currency code." };
  }
  const decimalPlaces = positiveInteger(form.currencyDecimalPlaces);
  if (decimalPlaces === null && form.currencyDecimalPlaces.trim() !== "0") {
    return { request: null, error: "Currency precision must be between zero and six." };
  }
  const precision = decimalPlaces ?? 0;
  if (precision > 6) {
    return { request: null, error: "Currency precision must be between zero and six." };
  }
  if (
    selectedVehiclePrice !== undefined
    && DECIMAL_PATTERN.test(selectedVehiclePrice)
    && decimalScale(selectedVehiclePrice) > precision
  ) {
    return {
      request: null,
      error: "Currency precision cannot represent the selected vehicle's ex-showroom price.",
    };
  }

  const quantityKeys = Object.keys(form.quantities)
    .filter((buyerId) => form.quantities[Number(buyerId)].trim() !== "")
    .map(Number);
  const selectedIds = [...form.buyerIds].sort((a, b) => a - b);
  const enteredIds = [...quantityKeys].sort((a, b) => a - b);
  if (
    selectedIds.length !== enteredIds.length ||
    selectedIds.some((buyerId, index) => buyerId !== enteredIds[index])
  ) {
    return {
      request: null,
      error: "Enter a purchase quantity for every selected buyer and no others.",
    };
  }

  const quantities = form.buyerIds.map((buyerId) => ({
    buyer_id: buyerId,
    quantity: positiveInteger(form.quantities[buyerId]),
  }));
  if (quantities.some((item) => item.quantity === null)) {
    return {
      request: null,
      error: "Each assumed purchase quantity must be a positive whole number.",
    };
  }

  let assumedDiscountRate: string | null = null;
  let assumedDiscountPerVehicle: string | null = null;
  if (form.discountMode === "rate") {
    assumedDiscountRate = percentToRate(form.discountValue);
    if (assumedDiscountRate === null) {
      return {
        request: null,
        error: "Enter a hypothetical discount rate from zero to one hundred percent.",
      };
    }
  } else {
    const discount = form.discountValue.trim();
    if (!discount || !DECIMAL_PATTERN.test(discount)) {
      return {
        request: null,
        error: "Enter a non-negative per-vehicle discount amount.",
      };
    }
    if (decimalScale(discount) > precision) {
      return {
        request: null,
        error: "Currency precision cannot represent the per-vehicle discount.",
      };
    }
    if (!selectedVehiclePrice || !DECIMAL_PATTERN.test(selectedVehiclePrice)) {
      return {
        request: null,
        error: "The selected vehicle price is unavailable for discount validation.",
      };
    }
    if (compareNonNegativeDecimals(discount, selectedVehiclePrice) > 0) {
      return {
        request: null,
        error: "The fixed discount cannot exceed the selected vehicle's ex-showroom price.",
      };
    }
    assumedDiscountPerVehicle = discount;
  }

  return {
    error: null,
    request: {
      buyer_ids: [...form.buyerIds],
      min_group_size: 2,
      max_group_size: 5,
      comparison_vehicle_ids: [...form.comparisonVehicleIds],
      selected_vehicle_id: form.selectedVehicleId,
      comparison_criteria: ["ex_showroom_price", "mileage", "safety"],
      comparison_sort_by: "pareto",
      simulation_assumptions: {
        currency: form.currency.trim(),
        currency_decimal_places: precision,
        assumed_purchase_quantities: quantities.map((item) => {
          if (item.quantity === null) {
            throw new Error("Quantity validation invariant failed.");
          }
          return { buyer_id: item.buyer_id, quantity: item.quantity };
        }),
        assumed_discount_rate: assumedDiscountRate,
        assumed_discount_per_vehicle: assumedDiscountPerVehicle,
      },
      fairness_evaluation_method: form.fairnessMethod,
    },
  };
}
