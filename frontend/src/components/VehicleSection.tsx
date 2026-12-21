import type { Vehicle, VehicleMatchResponse } from "../api/types";

interface VehicleSectionProps {
  vehicles: Vehicle[];
  selectedBuyerCount: number;
  matching: VehicleMatchResponse | null;
  selectedVehicleId: number | null;
  loading: boolean;
  error: string | null;
  onMatch: () => void;
  onSelectVehicle: (vehicleId: number) => void;
}

export function VehicleSection({
  vehicles,
  selectedBuyerCount,
  matching,
  selectedVehicleId,
  loading,
  error,
  onMatch,
  onSelectVehicle,
}: VehicleSectionProps) {
  const eligibleIds = new Set(matching?.matches.map((match) => match.vehicle_id) ?? []);
  const unmatched = matching
    ? vehicles.filter((vehicle) => !eligibleIds.has(vehicle.id))
    : [];

  return (
    <section className="panel" id="vehicles" aria-labelledby="vehicles-heading">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">02 / VEHICLE DISCOVERY</p>
          <h2 id="vehicles-heading">Find an eligible vehicle</h2>
          <p className="panel-description">
            Matching uses the selected buyers’ recorded constraints.
          </p>
        </div>
        <span className="count-badge">{vehicles.length} records</span>
      </div>

      <div className="section-action-row">
        <p className="muted-copy">
          Select a buyer group first, then request eligible candidates.
        </p>
        <button
          className="button button-secondary"
          type="button"
          onClick={onMatch}
          disabled={loading || selectedBuyerCount < 2}
        >
          {loading ? "Matching…" : "Match selected buyers"}
        </button>
      </div>
      {error && <p className="inline-error" role="alert">{error}</p>}

      {matching && matching.matches.length === 0 && (
        <div className="empty-state">
          <strong>No eligible vehicles were returned.</strong>
          <span>Review buyer preferences or available vehicle records. No vehicle will be selected automatically.</span>
        </div>
      )}
      {matching && matching.matches.length > 0 && (
        <div className="eligible-list" aria-label="Eligible vehicle candidates">
          {matching.matches.map((vehicle) => (
            <label
              className={`vehicle-card${selectedVehicleId === vehicle.vehicle_id ? " is-selected" : ""}`}
              key={vehicle.vehicle_id}
            >
              <input
                type="radio"
                name="selected-vehicle"
                checked={selectedVehicleId === vehicle.vehicle_id}
                onChange={() => onSelectVehicle(vehicle.vehicle_id)}
                aria-label={`Select ${vehicle.manufacturer} ${vehicle.model} ${vehicle.variant ?? ""}`}
              />
              <span className="vehicle-card-main">
                <span className="vehicle-title">
                  {vehicle.manufacturer} {vehicle.model}
                  {vehicle.variant ? ` ${vehicle.variant}` : ""}
                </span>
                <span className="vehicle-subtitle">
                  {vehicle.model_year} · Record #{vehicle.vehicle_id}
                </span>
              </span>
              <span className="vehicle-price">
                <strong>{vehicle.ex_showroom_price}</strong>
                <small>Ex-showroom · {vehicle.price_basis}</small>
              </span>
              <span className="match-score">
                <strong>{vehicle.match_score}</strong>
                <small>constraint match</small>
              </span>
              <span className="vehicle-facts">
                <span className="fact-label">Matching constraints</span>
                {vehicle.matching_reasons.length > 0
                  ? vehicle.matching_reasons.join(" · ")
                  : "No matching reasons returned"}
                {vehicle.unknown_information.length > 0 && (
                  <span className="unknown-copy">
                    Unknown: {vehicle.unknown_information.join(" · ")}
                  </span>
                )}
              </span>
            </label>
          ))}
        </div>
      )}

      {matching && unmatched.length > 0 && (
        <details className="rejected-details">
          <summary>
            {unmatched.length} vehicle record{unmatched.length === 1 ? "" : "s"} not returned as eligible
          </summary>
          <p>
            The match endpoint does not provide per-vehicle rejection reasons. These records are not presented as eligible.
          </p>
          <ul>
            {unmatched.map((vehicle) => (
              <li key={vehicle.id}>
                <strong>
                  {vehicle.manufacturer} {vehicle.model}{vehicle.variant ? ` ${vehicle.variant}` : ""}
                </strong>
                {" "}— ID {vehicle.id}; {vehicle.ex_showroom_price} ex-showroom
                {" "}· {vehicle.vehicle_type} · {vehicle.fuel_type} · {vehicle.transmission}
                <span className="unknown-copy">
                  {" "}Unavailable record fields: {[
                    vehicle.claimed_mileage === null ? "claimed mileage" : null,
                    vehicle.safety_rating === null ? "safety rating" : null,
                    vehicle.variant === null ? "variant" : null,
                  ].filter(Boolean).join(", ") || "none"}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="note-banner">
        A matching score is a constraint-match indicator, not an overall vehicle quality score.
        Only vehicles returned as eligible can be selected; the selection must be made explicitly.
      </div>
    </section>
  );
}
