import type { FairnessEvaluationMethod } from "../api/types";
import type { WorkflowFormState } from "../lib/validation";

interface AssumptionsSectionProps {
  form: WorkflowFormState;
  selectedBuyerNames: Array<{ id: number; name: string }>;
  canRun: boolean;
  running: boolean;
  error: string | null;
  onChange: (form: WorkflowFormState) => void;
  onRun: () => void;
}

const METHODS: Array<{ value: FairnessEvaluationMethod; label: string }> = [
  { value: "individual_baseline", label: "Individual baseline" },
  { value: "equal_allocation", label: "Equal allocation" },
  { value: "quantity_proportional_allocation", label: "Quantity-proportional allocation" },
];

export function AssumptionsSection({
  form,
  selectedBuyerNames,
  canRun,
  running,
  error,
  onChange,
  onRun,
}: AssumptionsSectionProps) {
  function update<K extends keyof WorkflowFormState>(
    key: K,
    value: WorkflowFormState[K],
  ) {
    onChange({ ...form, [key]: value });
  }

  return (
    <section className="panel" id="assumptions" aria-labelledby="assumptions-heading">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">03 / HYPOTHETICAL SCENARIO</p>
          <h2 id="assumptions-heading">Configure the analysis</h2>
          <p className="panel-description">
            These values are caller-provided assumptions, not commitments or dealer offers.
          </p>
        </div>
      </div>

      <div className="form-grid assumptions-grid">
        <div className="quantity-list">
          <h3>Assumed purchase quantity</h3>
          {selectedBuyerNames.length === 0 ? (
            <p className="muted-copy">Select buyers to enter quantities.</p>
          ) : (
            selectedBuyerNames.map((buyer) => (
              <label className="quantity-row" key={buyer.id}>
                <span>{buyer.name} <small>#{buyer.id}</small></span>
                <input
                  type="number"
                  min="1"
                  step="1"
                  value={form.quantities[buyer.id] ?? ""}
                  onChange={(event) =>
                    update("quantities", {
                      ...form.quantities,
                      [buyer.id]: event.target.value,
                    })
                  }
                  aria-label={`Assumed quantity for ${buyer.name}`}
                />
              </label>
            ))
          )}
        </div>

        <label className="field">
          <span>Currency code</span>
          <input
            value={form.currency}
            maxLength={3}
            onChange={(event) => update("currency", event.target.value.toUpperCase())}
            autoCapitalize="characters"
            aria-describedby="currency-disclosure"
          />
          <small id="currency-disclosure">Caller-assumed and unverified.</small>
        </label>
        <label className="field">
          <span>Currency decimal precision</span>
          <input
            type="number"
            min="0"
            max="6"
            step="1"
            value={form.currencyDecimalPlaces}
            onChange={(event) => update("currencyDecimalPlaces", event.target.value)}
          />
        </label>

        <fieldset className="discount-fieldset">
          <legend>Hypothetical discount assumption</legend>
          <div className="segmented-control">
            <label>
              <input
                type="radio"
                name="discount-mode"
                checked={form.discountMode === "rate"}
                onChange={() => update("discountMode", "rate")}
              />
              <span>Rate (%)</span>
            </label>
            <label>
              <input
                type="radio"
                name="discount-mode"
                checked={form.discountMode === "fixed"}
                onChange={() => update("discountMode", "fixed")}
              />
              <span>Fixed / vehicle</span>
            </label>
          </div>
          <label className="field">
            <span>{form.discountMode === "rate" ? "Discount rate (%)" : "Discount per vehicle"}</span>
            <input
              type="text"
              inputMode="decimal"
              value={form.discountValue}
              onChange={(event) => update("discountValue", event.target.value)}
            />
          </label>
          <p className="small-disclosure">
            A 5% default is only an editable hypothetical scenario. It is not a dealer offer or realized saving.
          </p>
        </fieldset>

        <label className="field">
          <span>Fairness evaluation method</span>
          <select
            value={form.fairnessMethod}
            onChange={(event) =>
              update("fairnessMethod", event.target.value as FairnessEvaluationMethod)
            }
          >
            {METHODS.map((method) => (
              <option value={method.value} key={method.value}>{method.label}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="form-footer">
        <p className="small-disclosure">
          Ex-showroom price only. On-road charges, actual dealer terms and feature availability are not verified here.
        </p>
        {error && <p className="inline-error" role="alert">{error}</p>}
        <button
          className="button button-primary run-button"
          type="button"
          onClick={onRun}
          disabled={!canRun || running}
        >
          {running ? "Running workflow…" : "Run collective purchase analysis"}
        </button>
      </div>
    </section>
  );
}
