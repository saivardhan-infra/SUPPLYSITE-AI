import { useState, type FormEvent } from "react";
import type { Buyer, BuyerCreate } from "../api/types";
import { compareNonNegativeDecimals } from "../lib/validation";

interface BuyerSectionProps {
  buyers: Buyer[];
  selectedBuyerIds: number[];
  loading: boolean;
  submitting: boolean;
  onSelect: (buyerId: number, selected: boolean) => void;
  onCreate: (buyer: BuyerCreate) => Promise<void>;
}

const EMPTY_BUYER: BuyerCreate = {
  name: "",
  budget_min: "",
  budget_max: "",
  vehicle_type: "",
  fuel_preference: "",
  transmission: "",
  location: "",
};

function isValidBudgetRange(minimum: string, maximum: string): boolean {
  if (!/^\d+(?:\.\d+)?$/.test(minimum) || !/^\d+(?:\.\d+)?$/.test(maximum)) {
    return false;
  }
  return compareNonNegativeDecimals(minimum, "0") > 0
    && compareNonNegativeDecimals(maximum, minimum) >= 0;
}

export function BuyerSection({
  buyers,
  selectedBuyerIds,
  loading,
  submitting,
  onSelect,
  onCreate,
}: BuyerSectionProps) {
  const [form, setForm] = useState<BuyerCreate>(EMPTY_BUYER);
  const [formError, setFormError] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);

  function updateField(field: keyof BuyerCreate, value: string) {
    setForm((current) => ({ ...current, [field]: value }));
    setFormError(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const requiredValues = Object.values(form).map((value) => value.trim());
    if (requiredValues.some((value) => value.length === 0)) {
      setFormError("Complete every buyer field before saving.");
      return;
    }
    if (!isValidBudgetRange(form.budget_min, form.budget_max)) {
      setFormError("Enter positive budgets with minimum no greater than maximum.");
      return;
    }

    try {
      await onCreate({
        ...form,
        name: form.name.trim(),
        budget_min: form.budget_min.trim(),
        budget_max: form.budget_max.trim(),
        vehicle_type: form.vehicle_type.trim(),
        fuel_preference: form.fuel_preference.trim(),
        transmission: form.transmission.trim(),
        location: form.location.trim(),
      });
      setForm(EMPTY_BUYER);
      setFormError(null);
      setFormOpen(false);
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "The buyer could not be saved.");
    }
  }

  return (
    <section className="panel" id="buyers" aria-labelledby="buyers-heading">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">01 / PARTICIPANTS</p>
          <h2 id="buyers-heading">Buyer group</h2>
          <p className="panel-description">
            Select 2–5 existing buyer records or add a new one.
          </p>
        </div>
        <span className="count-badge">
          {selectedBuyerIds.length} selected
        </span>
      </div>

      {loading ? (
        <div className="loading-inline" role="status">Loading buyer records…</div>
      ) : buyers.length === 0 ? (
        <div className="empty-state">
          <strong>No buyer records found.</strong>
          <span>Add a buyer to begin. No sample records are shown.</span>
        </div>
      ) : (
        <div className="buyer-list">
          {buyers.map((buyer) => {
            const checked = selectedBuyerIds.includes(buyer.id);
            return (
              <label className={`buyer-card${checked ? " is-selected" : ""}`} key={buyer.id}>
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(event) => onSelect(buyer.id, event.target.checked)}
                  aria-label={`Select ${buyer.name}, buyer ${buyer.id}`}
                />
                <span className="buyer-card-main">
                  <span className="buyer-name">{buyer.name}</span>
                  <span className="buyer-location">{buyer.location}</span>
                </span>
                <span className="buyer-details">
                  <span>Budget</span>
                  <strong>{buyer.budget_min}–{buyer.budget_max}</strong>
                </span>
                <span className="buyer-preferences">
                  {buyer.vehicle_type} · {buyer.fuel_preference} · {buyer.transmission}
                </span>
              </label>
            );
          })}
        </div>
      )}

      <button
        className="text-button"
        type="button"
        aria-expanded={formOpen}
        onClick={() => setFormOpen((open) => !open)}
      >
        {formOpen ? "− Close buyer form" : "+ Register a buyer"}
      </button>

      {formOpen && (
        <form className="form-grid buyer-form" onSubmit={(event) => void submit(event)}>
          <Field label="Buyer name" value={form.name} onChange={(value) => updateField("name", value)} required />
          <Field label="Location" value={form.location} onChange={(value) => updateField("location", value)} required />
          <Field label="Minimum budget" value={form.budget_min} onChange={(value) => updateField("budget_min", value)} inputMode="decimal" required />
          <Field label="Maximum budget" value={form.budget_max} onChange={(value) => updateField("budget_max", value)} inputMode="decimal" required />
          <Field label="Vehicle type preference" value={form.vehicle_type} onChange={(value) => updateField("vehicle_type", value)} required />
          <Field label="Fuel preference" value={form.fuel_preference} onChange={(value) => updateField("fuel_preference", value)} required />
          <Field label="Transmission preference" value={form.transmission} onChange={(value) => updateField("transmission", value)} required />
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <div className="form-actions">
            <button className="button button-primary" type="submit" disabled={submitting}>
              {submitting ? "Saving…" : "Save buyer"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

interface FieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  inputMode?: "text" | "decimal";
}

function Field({ label, value, onChange, required, inputMode = "text" }: FieldProps) {
  const id = `buyer-${label.toLowerCase().replaceAll(" ", "-")}`;
  return (
    <label className="field" htmlFor={id}>
      <span>{label}</span>
      <input
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        inputMode={inputMode}
        required={required}
      />
    </label>
  );
}
