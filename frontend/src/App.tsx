import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  createBuyer,
  getBuyers,
  getVehicles,
  matchVehicles,
  runCollectiveWorkflow,
} from "./api/client";
import type {
  Buyer,
  BuyerCreate,
  Vehicle,
  VehicleMatchResponse,
  WorkflowResponse,
} from "./api/types";
import { AssumptionsSection } from "./components/AssumptionsSection";
import { BuyerSection } from "./components/BuyerSection";
import { VehicleSection } from "./components/VehicleSection";
import { WorkflowResults } from "./components/WorkflowResults";
import {
  buildWorkflowRequest,
  type WorkflowFormState,
} from "./lib/validation";

const INITIAL_FORM: WorkflowFormState = {
  buyerIds: [],
  comparisonVehicleIds: [],
  selectedVehicleId: null,
  quantities: {},
  currency: "INR",
  currencyDecimalPlaces: "2",
  discountMode: "rate",
  discountValue: "5",
  fairnessMethod: "equal_allocation",
};

function messageFrom(error: unknown): string {
  return error instanceof ApiError
    ? error.message
    : error instanceof Error
      ? error.message
      : "The request could not be completed.";
}

export default function App() {
  const [buyers, setBuyers] = useState<Buyer[]>([]);
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [directoryLoading, setDirectoryLoading] = useState(true);
  const [directoryError, setDirectoryError] = useState<string | null>(null);
  const [form, setForm] = useState<WorkflowFormState>(INITIAL_FORM);
  const [buyerSelectionError, setBuyerSelectionError] = useState<string | null>(null);
  const [matching, setMatching] = useState<VehicleMatchResponse | null>(null);
  const [matchingLoading, setMatchingLoading] = useState(false);
  const [matchingError, setMatchingError] = useState<string | null>(null);
  const [workflowError, setWorkflowError] = useState<string | null>(null);
  const [workflowValidationError, setWorkflowValidationError] = useState<string | null>(null);
  const [workflowLoading, setWorkflowLoading] = useState(false);
  const [workflowResult, setWorkflowResult] = useState<WorkflowResponse | null>(null);

  const loadDirectory = useCallback(async () => {
    setDirectoryLoading(true);
    setDirectoryError(null);
    try {
      const [buyerRecords, vehicleRecords] = await Promise.all([
        getBuyers(),
        getVehicles(),
      ]);
      setBuyers(buyerRecords);
      setVehicles(vehicleRecords);
    } catch (error) {
      setDirectoryError(messageFrom(error));
    } finally {
      setDirectoryLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDirectory();
  }, [loadDirectory]);

  const buyerById = useMemo(
    () => new Map(buyers.map((buyer) => [buyer.id, buyer])),
    [buyers],
  );
  const buyerNames = useMemo(
    () => new Map(buyers.map((buyer) => [buyer.id, buyer.name])),
    [buyers],
  );
  const selectedBuyerNames = form.buyerIds.flatMap((id) => {
    const buyer = buyerById.get(id);
    return buyer ? [{ id, name: buyer.name }] : [];
  });
  const canRun = form.buyerIds.length >= 2
    && form.buyerIds.length <= 5
    && form.comparisonVehicleIds.length > 0
    && form.selectedVehicleId !== null
    && form.comparisonVehicleIds.includes(form.selectedVehicleId);

  function invalidateWorkflowResult() {
    setWorkflowResult(null);
    setWorkflowError(null);
  }

  function handleSelectBuyer(buyerId: number, selected: boolean) {
    const nextBuyerIds = selected
      ? [...form.buyerIds, buyerId]
      : form.buyerIds.filter((id) => id !== buyerId);

    if (selected && form.buyerIds.length >= 5) {
      setBuyerSelectionError("A workflow can include at most five buyers.");
      return;
    }

    setBuyerSelectionError(null);
    setMatching(null);
    setMatchingError(null);
    invalidateWorkflowResult();
    setForm((current) => ({
      ...current,
      buyerIds: nextBuyerIds,
      comparisonVehicleIds: [],
      selectedVehicleId: null,
      quantities: Object.fromEntries(
        nextBuyerIds.map((id) => [id, current.quantities[id] ?? ""]),
      ),
    }));
  }

  async function handleCreateBuyer(buyer: BuyerCreate) {
    const created = await createBuyer(buyer);
    setBuyers((current) => [...current, created]);
  }

  async function handleMatch() {
    if (form.buyerIds.length < 2) {
      setMatchingError("Select at least two buyers before matching vehicles.");
      return;
    }
    setMatchingLoading(true);
    setMatchingError(null);
    setMatching(null);
    setWorkflowValidationError(null);
    invalidateWorkflowResult();
    setForm((current) => ({
      ...current,
      comparisonVehicleIds: [],
      selectedVehicleId: null,
    }));
    try {
      const result = await matchVehicles(form.buyerIds);
      setMatching(result);
      setForm((current) => ({
        ...current,
        comparisonVehicleIds: result.matches.map((vehicle) => vehicle.vehicle_id),
        selectedVehicleId: null,
      }));
    } catch (error) {
      setMatchingError(messageFrom(error));
    } finally {
      setMatchingLoading(false);
    }
  }

  function handleSelectVehicle(vehicleId: number) {
    setWorkflowValidationError(null);
    invalidateWorkflowResult();
    setForm((current) => ({ ...current, selectedVehicleId: vehicleId }));
  }

  function handleFormChange(nextForm: WorkflowFormState) {
    setWorkflowValidationError(null);
    invalidateWorkflowResult();
    setForm(nextForm);
  }

  async function handleRunWorkflow() {
    const selectedVehiclePrice = matching?.matches.find(
      (vehicle) => vehicle.vehicle_id === form.selectedVehicleId,
    )?.ex_showroom_price;
    const validation = buildWorkflowRequest(form, selectedVehiclePrice);
    if (!validation.request) {
      setWorkflowValidationError(validation.error ?? "Check the workflow inputs.");
      return;
    }

    setWorkflowLoading(true);
    setWorkflowError(null);
    setWorkflowValidationError(null);
    setWorkflowResult(null);
    try {
      const result = await runCollectiveWorkflow(validation.request);
      setWorkflowResult(result);
      window.setTimeout(
        () => document.getElementById("results")?.scrollIntoView?.({ behavior: "smooth" }),
        0,
      );
    } catch (error) {
      setWorkflowError(messageFrom(error));
    } finally {
      setWorkflowLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="Suplicit AI home">
          <span className="brand-mark" aria-hidden="true">S</span>
          <span>suplicit<span className="brand-ai">.ai</span></span>
        </a>
        <nav className="top-navigation" aria-label="Main navigation">
          <a href="#buyers">Buyers</a>
          <a href="#vehicles">Vehicles</a>
          <a href="#assumptions">Research workflow</a>
        </nav>
        <div className="api-status">
          <span className={`status-dot${directoryError ? " status-dot-error" : ""}`} />
          <span>{directoryLoading ? "Connecting" : directoryError ? "API unavailable" : "API connected"}</span>
        </div>
      </header>

      <main id="top">
        <section className="hero">
          <div className="hero-copy">
            <p className="eyebrow">COLLECTIVE VEHICLE PURCHASING · RESEARCH WORKSPACE</p>
            <h1>Better questions.<br /><span>Clearer group decisions.</span></h1>
            <p className="hero-description">
              Explore buyer compatibility, compare eligible vehicles and evaluate
              hypothetical benefit allocations — with assumptions and limitations in view.
            </p>
            <a className="button button-primary hero-action" href="#buyers">
              Start a group analysis <span aria-hidden="true">↓</span>
            </a>
          </div>
          <div className="hero-aside" aria-label="Research guardrails">
            <span className="aside-index">RESEARCH GUARDRAILS</span>
            <div className="guardrail">
              <span className="guardrail-number">01</span>
              <span>No automatic vehicle selection</span>
            </div>
            <div className="guardrail">
              <span className="guardrail-number">02</span>
              <span>Hypothetical savings only</span>
            </div>
            <div className="guardrail">
              <span className="guardrail-number">03</span>
              <span>Unknowns stay visible</span>
            </div>
          </div>
        </section>

        <section className="dashboard-strip" aria-label="Database record counts">
          <div>
            <span className="strip-label">BUYER RECORDS</span>
            <strong>{directoryLoading ? "—" : directoryError ? "Unavailable" : buyers.length}</strong>
          </div>
          <div>
            <span className="strip-label">VEHICLE RECORDS</span>
            <strong>{directoryLoading ? "—" : directoryError ? "Unavailable" : vehicles.length}</strong>
          </div>
          <div>
            <span className="strip-label">WORKFLOW</span>
            <strong>Buyer → Vehicle → Evaluation</strong>
          </div>
          <div>
            <span className="strip-label">DATA POLICY</span>
            <strong>Live records · No demo data</strong>
          </div>
        </section>

        {directoryError && (
          <div className="page-alert" role="alert">
            <div>
              <strong>Could not load directory records.</strong>
              <p>{directoryError}</p>
            </div>
            <button className="button button-secondary" type="button" onClick={() => void loadDirectory()}>
              Try again
            </button>
          </div>
        )}

        <div className="workflow-layout">
          <aside className="workflow-rail" aria-label="Workflow steps">
            <a href="#buyers" className="rail-item"><span>01</span> Buyers</a>
            <a href="#vehicles" className="rail-item"><span>02</span> Vehicle</a>
            <a href="#assumptions" className="rail-item"><span>03</span> Assumptions</a>
            <span className="rail-caption">Your selection is not submitted until you run the workflow.</span>
          </aside>

          <div className="workflow-content">
            <BuyerSection
              buyers={buyers}
              selectedBuyerIds={form.buyerIds}
              loading={directoryLoading}
              submitting={false}
              onSelect={handleSelectBuyer}
              onCreate={handleCreateBuyer}
            />
            {buyerSelectionError && <p className="inline-error" role="alert">{buyerSelectionError}</p>}

            <VehicleSection
              vehicles={vehicles}
              selectedBuyerCount={form.buyerIds.length}
              matching={matching}
              selectedVehicleId={form.selectedVehicleId}
              loading={matchingLoading}
              error={matchingError}
              onMatch={() => void handleMatch()}
              onSelectVehicle={handleSelectVehicle}
            />

            <AssumptionsSection
              form={form}
              selectedBuyerNames={selectedBuyerNames}
              canRun={canRun}
              running={workflowLoading}
              error={workflowValidationError}
              onChange={handleFormChange}
              onRun={() => void handleRunWorkflow()}
            />
          </div>
        </div>

        {workflowError && !workflowResult && (
          <div className="page-alert page-alert-error" role="alert">
            <div>
              <strong>Workflow could not be completed.</strong>
              <p>{workflowError}</p>
              <small>No automatic retry was made. Review inputs before submitting again.</small>
            </div>
          </div>
        )}

        {workflowResult && <WorkflowResults result={workflowResult} buyerNames={buyerNames} />}
      </main>

      <footer className="page-footer">
        <span>suplicit.ai</span>
        <span>Collective purchase research · Not a dealer offer or financial advice</span>
      </footer>
    </div>
  );
}
