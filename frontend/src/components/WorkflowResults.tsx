import type {
  FairnessEvaluationMethod,
  FairnessSimulation,
  MethodReport,
  WorkflowResponse,
} from "../api/types";

interface WorkflowResultsProps {
  result: WorkflowResponse;
  buyerNames: Map<number, string>;
}

const METHOD_LABELS: Record<FairnessEvaluationMethod, string> = {
  individual_baseline: "Individual baseline",
  equal_allocation: "Equal allocation",
  quantity_proportional_allocation: "Quantity-proportional allocation",
};

function amount(value: string | null, currency: string): string {
  return value === null ? "Not available" : `${currency} ${value}`;
}

function rateAsPercent(rate: string): string {
  const [whole, fraction = ""] = rate.split(".");
  const digits = `${whole}${fraction}`.replace(/^0+(?=\d)/, "");
  const shift = 2 - fraction.length;
  if (shift >= 0) {
    return `${digits}${"0".repeat(shift)}`.replace(/^0+(?=\d)/, "");
  }
  const decimalIndex = digits.length + shift;
  const value = decimalIndex <= 0
    ? `0.${"0".repeat(-decimalIndex)}${digits}`
    : `${digits.slice(0, decimalIndex)}.${digits.slice(decimalIndex)}`;
  return value.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
}

function buyerLabel(buyerId: number, names: Map<number, string>): string {
  const name = names.get(buyerId);
  return name ? `${name} · #${buyerId}` : `Buyer #${buyerId}`;
}

function compatibilityDescription(
  details: {
    matching: Array<{ normalized_value: string }>;
    differing: Array<{ normalized_value: string }>;
    unknown_buyer_ids: number[];
  },
  buyerNames: Map<number, string>,
): string {
  const parts: string[] = [];
  if (details.matching.length > 0) {
    parts.push(`Matching: ${details.matching.map((item) => item.normalized_value).join(", ")}`);
  }
  if (details.differing.length > 0) {
    parts.push(`Differing: ${details.differing.map((item) => item.normalized_value).join(", ")}`);
  }
  if (details.unknown_buyer_ids.length > 0) {
    parts.push(
      `Unknown for ${details.unknown_buyer_ids.map((id) => buyerLabel(id, buyerNames)).join(", ")}`,
    );
  }
  return parts.length > 0 ? parts.join(" · ") : "No additional compatibility detail returned.";
}

function MethodCard({
  result,
  currency,
  buyerNames,
}: {
  result: MethodReport;
  currency: string;
  buyerNames: Map<number, string>;
}) {
  return (
    <article className="method-card">
      <div className="method-title-row">
        <h4>{METHOD_LABELS[result.scenario]}</h4>
        <span className="status-pill">Hypothetical</span>
      </div>
      <dl className="metric-list">
        <div><dt>Total benefit</dt><dd>{amount(result.total_benefit, currency)}</dd></div>
        <div><dt>Average per buyer</dt><dd>{amount(result.average_benefit, currency)}</dd></div>
        <div><dt>Minimum</dt><dd>{amount(result.minimum_benefit, currency)}</dd></div>
        <div><dt>Maximum</dt><dd>{amount(result.maximum_benefit, currency)}</dd></div>
        <div><dt>Spread</dt><dd>{amount(result.benefit_spread, currency)}</dd></div>
      </dl>
      <p className="worst-off">
        <span>Worst-off buyer{result.worst_off_buyer_ids.length === 1 ? "" : "s"}</span>
        <strong>
          {result.worst_off_buyer_ids.length > 0
            ? result.worst_off_buyer_ids.map((id) => buyerLabel(id, buyerNames)).join(", ")
            : "Not identified"}
        </strong>
      </p>
      <div className="allocation-table-wrap">
        <table className="allocation-table">
          <thead>
            <tr><th>Buyer</th><th>Qty.</th><th>Benefit</th><th>Vs. baseline</th></tr>
          </thead>
          <tbody>
            {result.per_buyer_benefits.map((buyer) => (
              <tr key={buyer.buyer_id}>
                <th scope="row">{buyerLabel(buyer.buyer_id, buyerNames)}</th>
                <td>{buyer.assumed_purchase_quantity}</td>
                <td>{amount(buyer.benefit, currency)}</td>
                <td>{amount(buyer.difference_from_individual_baseline, currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="method-note">
        {result.equality_explanation} Rounding: {result.rounding_policy}
      </p>
    </article>
  );
}

function SimulationResults({
  simulation,
  buyerNames,
}: {
  simulation: FairnessSimulation;
  buyerNames: Map<number, string>;
}) {
  const methods: MethodReport[] = [
    {
      scenario: simulation.individual_baseline.scenario,
      label: simulation.individual_baseline.label,
      total_benefit: simulation.individual_baseline.total_hypothetical_group_discount,
      average_benefit: simulation.individual_baseline.average_benefit,
      minimum_benefit: simulation.individual_baseline.minimum_benefit,
      maximum_benefit: simulation.individual_baseline.maximum_benefit,
      benefit_spread: simulation.individual_baseline.benefit_spread,
      worst_off_buyer_ids: simulation.individual_baseline.worst_off_buyer_ids,
      per_buyer_benefits: simulation.individual_baseline.per_buyer,
      total_difference_from_individual_baseline:
        simulation.individual_baseline.total_difference_from_individual_baseline,
      equality_metric: simulation.individual_baseline.equality_metric,
      equality_explanation: simulation.individual_baseline.equality_explanation,
      rounding_policy: simulation.individual_baseline.rounding_policy,
    },
    {
      scenario: simulation.equal_allocation.scenario,
      label: simulation.equal_allocation.label,
      total_benefit: simulation.equal_allocation.total_hypothetical_group_discount,
      average_benefit: simulation.equal_allocation.average_benefit,
      minimum_benefit: simulation.equal_allocation.minimum_benefit,
      maximum_benefit: simulation.equal_allocation.maximum_benefit,
      benefit_spread: simulation.equal_allocation.benefit_spread,
      worst_off_buyer_ids: simulation.equal_allocation.worst_off_buyer_ids,
      per_buyer_benefits: simulation.equal_allocation.per_buyer,
      total_difference_from_individual_baseline:
        simulation.equal_allocation.total_difference_from_individual_baseline,
      equality_metric: simulation.equal_allocation.equality_metric,
      equality_explanation: simulation.equal_allocation.equality_explanation,
      rounding_policy: simulation.equal_allocation.rounding_policy,
    },
    {
      scenario: simulation.proportional_allocation.scenario,
      label: simulation.proportional_allocation.label,
      total_benefit: simulation.proportional_allocation.total_hypothetical_group_discount,
      average_benefit: simulation.proportional_allocation.average_benefit,
      minimum_benefit: simulation.proportional_allocation.minimum_benefit,
      maximum_benefit: simulation.proportional_allocation.maximum_benefit,
      benefit_spread: simulation.proportional_allocation.benefit_spread,
      worst_off_buyer_ids: simulation.proportional_allocation.worst_off_buyer_ids,
      per_buyer_benefits: simulation.proportional_allocation.per_buyer,
      total_difference_from_individual_baseline:
        simulation.proportional_allocation.total_difference_from_individual_baseline,
      equality_metric: simulation.proportional_allocation.equality_metric,
      equality_explanation: simulation.proportional_allocation.equality_explanation,
      rounding_policy: simulation.proportional_allocation.rounding_policy,
    },
  ];

  return (
    <div className="method-grid">
      {methods.map((method) => (
        <MethodCard
          key={method.scenario}
          result={method}
          currency={simulation.assumptions.currency}
          buyerNames={buyerNames}
        />
      ))}
    </div>
  );
}

export function WorkflowResults({ result, buyerNames }: WorkflowResultsProps) {
  const selectedMatch = result.vehicle_matching.matches.find(
    (vehicle) => vehicle.vehicle_id === result.selected_vehicle_id,
  );
  const selectedVehicle = result.fairness_simulation.vehicle;
  const lastVerifiedAt = result.research_report.vehicle.last_verified_at;
  const evaluation = result.fairness_evaluation;
  const evaluationAllocation = evaluation.benefit_allocation;
  const reportScenario = result.research_report.scenarios.find(
    (scenario) => scenario.buyer_ids.length === result.buyer_group.buyer_ids.length,
  );
  const reportMethods = reportScenario?.methods;
  const discountAssumption = reportScenario?.discount_assumption;
  const variant = selectedVehicle.variant ? ` ${selectedVehicle.variant}` : "";

  return (
    <section className="results-section" id="results" aria-labelledby="results-heading">
      <div className="results-header">
        <div>
          <p className="eyebrow">WORKFLOW OUTPUT</p>
          <h2 id="results-heading">Collective purchase research</h2>
          <p>Results are based on the returned records and the assumptions shown below.</p>
        </div>
        <span className="status-pill status-pill-success">Completed</span>
      </div>

      <div className="disclosure-banner" role="note">
        <strong>Research scenario — not a purchase offer</strong>
        <ul>
          <li>Discounts and benefits are hypothetical; they are not dealer offers or realized savings.</li>
          <li>Currency ({result.fairness_simulation.assumptions.currency}) is caller-assumed and unverified.</li>
          <li>Prices use the ex-showroom basis only, not on-road totals.</li>
          <li>Quantities are assumptions, not commitments. Fairness metrics do not prove one policy universally fairer.</li>
        </ul>
      </div>

      <div className="results-overview-grid">
        <article className="result-summary-card">
          <p className="eyebrow">BUYER GROUP</p>
          <h3>{result.buyer_group.member_count} participants</h3>
          <p>{result.buyer_group.buyer_ids.map((id) => buyerLabel(id, buyerNames)).join(" · ")}</p>
          <p className="summary-note">{result.buyer_group.explanation}</p>
          <div className="compatibility-list" aria-label="Recorded buyer compatibility">
            {([
              ["Vehicle type", result.buyer_group.preference_compatibility.vehicle_type],
              ["Fuel preference", result.buyer_group.preference_compatibility.fuel_preference],
              ["Transmission", result.buyer_group.preference_compatibility.transmission],
              ["Location", result.buyer_group.location_compatibility],
            ] as const).map(([label, details]) => (
              <div key={label}>
                <span>{label}</span>
                <strong>{compatibilityDescription(details, buyerNames)}</strong>
              </div>
            ))}
          </div>
          {result.buyer_group.unresolved_unknowns.length > 0 && (
            <ul className="compact-list">
              {result.buyer_group.unresolved_unknowns.map((item) => <li key={item}>{item}</li>)}
            </ul>
          )}
        </article>
        <article className="result-summary-card">
          <p className="eyebrow">SELECTED VEHICLE</p>
          <h3>{selectedVehicle.manufacturer} {selectedVehicle.model}{variant}</h3>
          <p>{selectedVehicle.ex_showroom_price} · {selectedVehicle.price_basis}</p>
          <p className="summary-note">
            Vehicle ID {selectedVehicle.vehicle_id}
            {lastVerifiedAt
              ? ` · Last verified ${lastVerifiedAt}`
              : " · Verification timestamp not provided"}
          </p>
          <p className="summary-note">Source: {selectedVehicle.source_name}</p>
        </article>
        <article className="result-summary-card">
          <p className="eyebrow">VEHICLE COMPARISON</p>
          <h3>
            {result.vehicle_comparison_status === "available"
              ? "Comparison available"
              : "Insufficient candidates"}
          </h3>
          <p>
            {result.vehicle_comparison
              ? `${result.vehicle_comparison.comparisons.length} candidate records compared`
              : "Pairwise comparison was not available for fewer than two eligible candidates."}
          </p>
          {selectedMatch && (
            <p className="summary-note">
              Selected candidate match indicator: {selectedMatch.match_score}
              {" "} (not an overall quality score)
            </p>
          )}
        </article>
      </div>

      {reportScenario && discountAssumption && (
        <section className="result-block assumptions-summary" aria-labelledby="assumptions-used-title">
          <div className="block-heading">
            <div>
              <p className="eyebrow">CALLER-SUPPLIED INPUTS</p>
              <h3 id="assumptions-used-title">Assumptions used in this run</h3>
            </div>
            <span className="status-pill">Not verified or committed</span>
          </div>
          <div className="assumptions-used-grid">
            <div>
              <span>Discount assumption</span>
              <strong>
                {discountAssumption.assumed_discount_rate !== null
                  ? `${rateAsPercent(discountAssumption.assumed_discount_rate)}%`
                  : discountAssumption.assumed_discount_per_vehicle !== null
                    ? `${result.fairness_simulation.assumptions.currency} ${discountAssumption.assumed_discount_per_vehicle} per vehicle`
                    : "None provided"}
              </strong>
              <small>Hypothetical only · not a dealer offer</small>
            </div>
            <div>
              <span>Currency and precision</span>
              <strong>{reportScenario.currency} · {reportScenario.currency_decimal_places} decimal places</strong>
              <small>Caller-assumed and unverified</small>
            </div>
            <div className="assumed-quantities">
              <span>Purchase quantities</span>
              <strong>
                {reportScenario.purchase_quantities
                  .map((item) => `${buyerLabel(item.buyer_id, buyerNames)}: ${item.quantity}`)
                  .join(" · ")}
              </strong>
              <small>Assumptions, not purchase commitments</small>
            </div>
          </div>
        </section>
      )}

      {result.vehicle_comparison && (
        <section className="result-block" aria-labelledby="comparison-title">
          <h3 id="comparison-title">Vehicle comparison details</h3>
          <p className="muted-copy">{result.vehicle_comparison.methodology}</p>
          <div className="allocation-table-wrap">
            <table className="allocation-table">
              <thead>
                <tr><th>Vehicle</th><th>Eligibility</th><th>Ex-showroom</th><th>Pareto optimal</th></tr>
              </thead>
              <tbody>
                {result.vehicle_comparison.comparisons.map((vehicle) => (
                  <tr key={vehicle.vehicle_id}>
                    <th scope="row">
                      {vehicle.manufacturer} {vehicle.model}{vehicle.variant ? ` ${vehicle.variant}` : ""}
                      <small className="table-subline">ID {vehicle.vehicle_id}</small>
                    </th>
                    <td>{vehicle.eligibility}</td>
                    <td>{vehicle.ex_showroom_price}</td>
                    <td>{vehicle.pareto_optimal ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="result-block" aria-labelledby="negotiation-title">
        <div className="block-heading">
          <div>
            <p className="eyebrow">NEGOTIATION PREPARATION</p>
            <h3 id="negotiation-title">Strategy and evidence</h3>
          </div>
          <span className="status-pill">Conditional / unverified leverage</span>
        </div>
        <p className="strategy-copy">{result.negotiation_strategy.strategy}</p>
        <p className="summary-note">
          {result.negotiation_strategy.leverage_assessment.explanation}
        </p>
        <div className="two-column-content">
          <div>
            <h4>Negotiation priorities</h4>
            {result.negotiation_strategy.negotiation_priorities.length === 0 ? (
              <p className="muted-copy">No priorities returned.</p>
            ) : (
              <ol className="content-list">
                {result.negotiation_strategy.negotiation_priorities.map((item, index) => (
                  <li key={`${index}-${item}`}>{item}</li>
                ))}
              </ol>
            )}
          </div>
          <div>
            <h4>Questions for the dealer</h4>
            {result.negotiation_strategy.dealer_questions.length === 0 ? (
              <p className="muted-copy">No questions returned.</p>
            ) : (
              <ul className="content-list">
                {result.negotiation_strategy.dealer_questions.map((item, index) => (
                  <li key={`${index}-${item}`}>{item}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
        <div className="variant-warning">
          <strong>Variant applicability is unverified.</strong>
          General model-level brochure evidence does not establish that a feature is included in this selected variant.
          Confirm variant equipment directly with the dealer.
        </div>
        <h4>Retrieved brochure evidence</h4>
        {result.negotiation_strategy.retrieved_evidence.length === 0 ? (
          <p className="muted-copy">No RAG evidence was returned. No brochure facts are inferred from its absence.</p>
        ) : (
          <div className="evidence-list">
            {result.negotiation_strategy.retrieved_evidence.map((evidence) => (
              <article className="evidence-card" key={`${evidence.chunk_id}-${evidence.page_number}`}>
                <div className="evidence-meta">
                  <span>Page {evidence.page_number}</span>
                  <span>Chunk {evidence.chunk_id}</span>
                  <span>{evidence.evidence_scope.replaceAll("_", " ")}</span>
                </div>
                <p>{evidence.text}</p>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="result-block" aria-labelledby="fairness-title">
        <div className="block-heading">
          <div>
            <p className="eyebrow">FAIRNESS SIMULATION</p>
            <h3 id="fairness-title">Compare allocation methods</h3>
          </div>
          <span className="status-pill">Selected evaluation: {METHOD_LABELS[result.fairness_evaluation_method]}</span>
        </div>
        <p className="muted-copy">
          All amounts below are returned hypothetical values in {result.fairness_simulation.assumptions.currency}.
          Allocation methods are alternatives, not additive. Results are not evidence of universal fairness.
        </p>
        {reportMethods ? (
          <div className="method-grid">
            {(Object.keys(reportMethods) as FairnessEvaluationMethod[]).map((method) => (
              <MethodCard
                key={method}
                result={reportMethods[method]}
                currency={result.fairness_simulation.assumptions.currency}
                buyerNames={buyerNames}
              />
            ))}
          </div>
        ) : (
          <SimulationResults
            simulation={result.fairness_simulation}
            buyerNames={buyerNames}
          />
        )}
        <div className="evaluation-panel">
          <div>
            <p className="eyebrow">SELECTED FAIRNESS EVALUATION</p>
            <h4>{METHOD_LABELS[result.fairness_evaluation_method]}</h4>
            <p>{evaluation.methodology}</p>
          </div>
          <div className="evaluation-allocation">
            <span>Allocation status: {evaluationAllocation.status}</span>
            <strong>
              Spread: {amount(evaluationAllocation.spread, evaluationAllocation.currency ?? result.fairness_simulation.assumptions.currency)}
            </strong>
            <span>
              Worst-off: {evaluationAllocation.worst_off_buyer_ids?.length
                ? evaluationAllocation.worst_off_buyer_ids.map((id) => buyerLabel(id, buyerNames)).join(", ")
                : "Not available"}
            </span>
          </div>
          <div className="allocation-table-wrap">
            <table className="allocation-table">
              <thead><tr><th>Buyer</th><th>Benefit</th></tr></thead>
              <tbody>
                {evaluationAllocation.member_allocations.map((allocation) => (
                  <tr key={allocation.buyer_id}>
                    <th scope="row">{buyerLabel(allocation.buyer_id, buyerNames)}</th>
                    <td>{amount(allocation.amount, evaluationAllocation.currency ?? result.fairness_simulation.assumptions.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="evaluation-details">
            <div>
              <h4>Budget burden</h4>
              {evaluation.budget_burden.length === 0 ? (
                <p className="muted-copy">No budget-burden values returned.</p>
              ) : (
                <ul className="content-list">
                  {evaluation.budget_burden.map((item) => (
                    <li key={item.buyer_id}>
                      {buyerLabel(item.buyer_id, buyerNames)}: {item.ex_showroom_budget_ratio ?? "Not available"}
                      {" "}({item.status}) — {item.explanation}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div>
              <h4>Preference checks</h4>
              {evaluation.preference_satisfaction.length === 0 ? (
                <p className="muted-copy">No preference checks returned.</p>
              ) : (
                <ul className="content-list">
                  {evaluation.preference_satisfaction.flatMap((item) =>
                    item.criteria.map((criterion, index) => (
                      <li key={`${item.buyer_id}-${criterion.criterion}-${index}`}>
                        {buyerLabel(item.buyer_id, buyerNames)} · {criterion.criterion}: {criterion.status}
                        {" "}— {criterion.explanation}
                      </li>
                    )),
                  )}
                </ul>
              )}
            </div>
          </div>
          {evaluation.missing_information.length > 0 && (
            <p className="small-disclosure">
              Missing information: {evaluation.missing_information.join(" · ")}
            </p>
          )}
        </div>
      </section>

      <section className="result-block report-block" aria-labelledby="report-title">
        <div className="block-heading">
          <div>
            <p className="eyebrow">RESEARCH REPORT</p>
            <h3 id="report-title">Methodology and provenance</h3>
          </div>
          <span className="status-pill">{result.research_report.report_version}</span>
        </div>
        <p>{result.research_report.methodology}</p>
        <dl className="provenance-grid">
          <div><dt>Buyer records</dt><dd>{result.research_report.provenance.buyer_records}</dd></div>
          <div><dt>Vehicle record</dt><dd>{result.research_report.provenance.vehicle_record}</dd></div>
          <div><dt>Assumptions</dt><dd>{result.research_report.provenance.currency_discount_and_purchase_quantity_assumptions.replaceAll("_", " ")}</dd></div>
          <div><dt>Currency status</dt><dd>{result.fairness_simulation.currency_status.replaceAll("_", " ")}</dd></div>
        </dl>
        <h4>Limitations</h4>
        <ul className="content-list">
          {result.research_report.limitations.map((limitation, index) => (
            <li key={`${index}-${limitation}`}>{limitation}</li>
          ))}
          {result.fairness_simulation.limitations.map((limitation, index) => (
            <li key={`simulation-${index}-${limitation}`}>{limitation}</li>
          ))}
        </ul>
      </section>
    </section>
  );
}
