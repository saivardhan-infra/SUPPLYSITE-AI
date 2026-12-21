import { afterEach, describe, expect, it, vi } from "vitest";
import {
  API_BASE_URL,
  ApiError,
  createBuyer,
  getBuyers,
  runCollectiveWorkflow,
} from "./client";
import type { WorkflowRequest } from "./types";

describe("API client", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("uses the configured default API URL to retrieve buyers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(getBuyers()).resolves.toEqual([]);
    expect(API_BASE_URL).toBe("http://127.0.0.1:8000");
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8000/buyers",
      { signal: undefined },
    );
  });

  it("registers buyers using the existing POST /buyers contract", async () => {
    const buyer = {
      id: 21,
      name: "Asha",
      budget_min: "1000000.00",
      budget_max: "1400000.00",
      vehicle_type: "SUV",
      fuel_preference: "Petrol",
      transmission: "Manual",
      location: "Pune",
      created_at: "2026-01-01T00:00:00Z",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(buyer), { status: 201 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(createBuyer({
      name: "Asha",
      budget_min: "1000000.00",
      budget_max: "1400000.00",
      vehicle_type: "SUV",
      fuel_preference: "Petrol",
      transmission: "Manual",
      location: "Pune",
    })).resolves.toEqual(buyer);

    expect(fetchMock).toHaveBeenCalledWith(
      `${API_BASE_URL}/buyers`,
      expect.objectContaining({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: "Asha",
          budget_min: "1000000.00",
          budget_max: "1400000.00",
          vehicle_type: "SUV",
          fuel_preference: "Petrol",
          transmission: "Manual",
          location: "Pune",
        }),
      }),
    );
  });

  it("sends the workflow request without adding undocumented fields", async () => {
    const request: WorkflowRequest = {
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
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ result: "accepted" }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await runCollectiveWorkflow(request);
    expect(fetchMock).toHaveBeenCalledWith(
      `${API_BASE_URL}/workflow/collective-purchase`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify(request),
      }),
    );
  });

  it("sanitizes server failures and does not expose response details", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "private token and prompt" }), {
        status: 502,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(getBuyers()).rejects.toMatchObject({
      status: 502,
      message: "The service could not complete this request. Please try again.",
    } satisfies Partial<ApiError>);
  });
});
