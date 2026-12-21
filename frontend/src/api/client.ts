import type {
  Buyer,
  BuyerCreate,
  Vehicle,
  VehicleMatchResponse,
  WorkflowRequest,
  WorkflowResponse,
} from "./types";

const configuredApiUrl = import.meta.env.VITE_API_BASE_URL?.trim();
export const API_BASE_URL = (
  configuredApiUrl || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function validationDetail(detail: unknown): string | null {
  if (typeof detail === "string") {
    return detail;
  }
  if (!Array.isArray(detail)) {
    return null;
  }

  const messages = detail
    .map((item) => {
      if (typeof item !== "object" || item === null) {
        return null;
      }
      const error = item as { loc?: unknown; msg?: unknown };
      const location = Array.isArray(error.loc)
        ? error.loc.filter((part) => typeof part === "string").join(".")
        : "";
      const message = typeof error.msg === "string" ? error.msg : "";
      return location && message ? `${location}: ${message}` : message || null;
    })
    .filter((message): message is string => Boolean(message));

  return messages.length > 0 ? messages.join("; ") : null;
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init);
  } catch {
    throw new ApiError(
      0,
      "Could not reach the API. Check that the backend is running and the API URL/CORS settings are correct.",
    );
  }

  if (!response.ok) {
    if (response.status >= 500) {
      throw new ApiError(
        response.status,
        "The service could not complete this request. Please try again.",
      );
    }

    let detail: unknown;
    try {
      const payload: unknown = await response.json();
      if (typeof payload === "object" && payload !== null && "detail" in payload) {
        detail = payload.detail;
      }
    } catch {
      detail = null;
    }
    throw new ApiError(
      response.status,
      validationDetail(detail) ??
        `The request was rejected (HTTP ${response.status}).`,
    );
  }

  return (await response.json()) as T;
}

export function getBuyers(signal?: AbortSignal): Promise<Buyer[]> {
  return requestJson<Buyer[]>("/buyers", { signal });
}

export function createBuyer(
  buyer: BuyerCreate,
  signal?: AbortSignal,
): Promise<Buyer> {
  return requestJson<Buyer>("/buyers", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(buyer),
    signal,
  });
}

export function getVehicles(signal?: AbortSignal): Promise<Vehicle[]> {
  return requestJson<Vehicle[]>("/vehicles", { signal });
}

export function matchVehicles(
  buyerIds: number[],
  signal?: AbortSignal,
): Promise<VehicleMatchResponse> {
  return requestJson<VehicleMatchResponse>("/vehicles/match", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      buyer_ids: buyerIds,
      min_group_size: 2,
      max_group_size: 5,
    }),
    signal,
  });
}

export function runCollectiveWorkflow(
  workflow: WorkflowRequest,
  signal?: AbortSignal,
): Promise<WorkflowResponse> {
  return requestJson<WorkflowResponse>("/workflow/collective-purchase", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(workflow),
    signal,
  });
}
