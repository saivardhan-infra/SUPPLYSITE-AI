# Suplicit AI Research Results and Comparative Analysis v1

> All reported discounts and benefits are hypothetical model outputs, not dealer offers or realized savings. Synthetic and live results are distinct evidence sources and are not pooled.

## Methodology and provenance

- Methodology: `fairness-simulation-v1`.
- Individual baseline applies zero group discount. Equal allocation divides the modeled group benefit equally; quantity-proportional allocation follows the assumed vehicle quantities.
- Monetary values are retained as decimal strings and checked with exact `Decimal` arithmetic for totals, averages, ranges, spreads, baseline spends, and per-buyer differences.
- Synthetic input: `tests/fixtures/fairness_experiment_dataset_v1.json` (`synthetic_test_data_not_real_buyers_or_dealer_offers`). Its report is built in memory; no existing synthetic report or chart is rewritten.
- Day 20 input: `reports/live_fairness_experiments/07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c/report.json`; snapshot `07f5fb861d4ae2d2a7cf58e6e4939e7512cdb9436984799f15a4efc839d00d9c`.
- Day 22 input: `reports/live_fairness_discount_sensitivity/591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e/report.json`; snapshot `591e79d5bea82d30e53e9c833c2f5abb885e80406b4cdcb976784b8014087c7e`.
- Live inputs are labeled PostgreSQL database snapshots. No database was accessed while building this report.

## Synthetic mechanics results

These constructed examples test simulation behavior; they are not empirical observations. The vehicle and buyer records in this fixture are synthetic.

| Scenario | Assumption | Quantities (buyer:vehicles) | Total (equal / proportional) | Equal benefits by buyer | Proportional benefits by buyer | Proportional spread; worst-off |
|---|---|---|---:|---|---|---|
| equal-quantities-rate-discount | Rate 10% | 1:1, 2:1 | INR 2.00 / INR 2.00 | 1: INR 1.00; 2: INR 1.00 | 1: INR 1.00; 2: INR 1.00 | INR 0.00; 1, 2 |
| maximum-per-vehicle-discount | Fixed INR 10.00 per vehicle | 1:1, 2:2, 3:3 | INR 60.00 / INR 60.00 | 1: INR 20.00; 2: INR 20.00; 3: INR 20.00 | 1: INR 10.00; 2: INR 20.00; 3: INR 30.00 | INR 20.00; 1 |
| round-half-up-largest-remainder-tie | Rate 0.05% | 1:1, 2:1, 3:1 | INR 0.02 / INR 0.02 | 1: INR 0.01; 2: INR 0.01; 3: INR 0.00 | 1: INR 0.01; 2: INR 0.01; 3: INR 0.00 | INR 0.01; 3 |
| unequal-quantities-fixed-discount | Fixed INR 1.00 per vehicle | 1:1, 2:2, 3:3 | INR 6.00 / INR 6.00 | 1: INR 2.00; 2: INR 2.00; 3: INR 2.00 | 1: INR 1.00; 2: INR 2.00; 3: INR 3.00 | INR 2.00; 1 |
| zero-discount | Rate 0% | 1:1, 2:3 | INR 0.00 / INR 0.00 | 1: INR 0.00; 2: INR 0.00 | 1: INR 0.00; 2: INR 0.00 | INR 0.00; 1, 2 |

The tiny-rate scenario also demonstrates that minor-unit rounding can prevent exact equality: its equal-allocation buyer benefits are 1: INR 0.01; 2: INR 0.01; 3: INR 0.00.

## Live Day 20: single 5% scenario

Vehicle 7 has a reported ex-showroom price of INR 1,095,700.00. Buyer IDs are 3, 4, 5, with assumed quantities 3:1, 4:2, and 5:3. Currency is INR, caller-assumed and unverified.

| Method | Total benefit | Average | Minimum | Maximum | Spread | Worst-off buyer IDs | Per-buyer benefits |
|---|---:|---:|---:|---:|---:|---|---|
| individual baseline | INR 0.00 | INR 0.00 | INR 0.00 | INR 0.00 | INR 0.00 | 3, 4, 5 | 3: INR 0.00; 4: INR 0.00; 5: INR 0.00 |
| equal allocation | INR 328,710.00 | INR 109,570.00 | INR 109,570.00 | INR 109,570.00 | INR 0.00 | 3, 4, 5 | 3: INR 109,570.00; 4: INR 109,570.00; 5: INR 109,570.00 |
| quantity proportional allocation | INR 328,710.00 | INR 109,570.00 | INR 54,785.00 | INR 164,355.00 | INR 109,570.00 | 3 | 3: INR 54,785.00; 4: INR 109,570.00; 5: INR 164,355.00 |

The individual baseline has zero group benefit. Equal and quantity-proportional allocation have the same total hypothetical benefit; their per-buyer benefits differ.

## Live Day 22: discount sensitivity

The table reports each rate separately. The rates are assumptions, not offers; equal and proportional totals are alternatives, not additive values.

| Assumed rate | Baseline total | Equal / proportional total | Average (both allocations) | Equal benefits by buyer | Proportional benefits (buyers 3 / 4 / 5) | Proportional min / max / spread | Proportional worst-off |
|---:|---:|---:|---:|---|---|---|---|
| 0% | INR 0.00 | INR 0.00 / INR 0.00 | INR 0.00 | INR 0.00 / INR 0.00 / INR 0.00 | INR 0.00 / INR 0.00 / INR 0.00 | INR 0.00 / INR 0.00 / INR 0.00 | 3, 4, 5 |
| 2.5% | INR 0.00 | INR 164,355.00 / INR 164,355.00 | INR 54,785.00 | INR 54,785.00 / INR 54,785.00 / INR 54,785.00 | INR 27,392.50 / INR 54,785.00 / INR 82,177.50 | INR 27,392.50 / INR 82,177.50 / INR 54,785.00 | 3 |
| 5% | INR 0.00 | INR 328,710.00 / INR 328,710.00 | INR 109,570.00 | INR 109,570.00 / INR 109,570.00 / INR 109,570.00 | INR 54,785.00 / INR 109,570.00 / INR 164,355.00 | INR 54,785.00 / INR 164,355.00 / INR 109,570.00 | 3 |
| 7.5% | INR 0.00 | INR 493,065.00 / INR 493,065.00 | INR 164,355.00 | INR 164,355.00 / INR 164,355.00 / INR 164,355.00 | INR 82,177.50 / INR 164,355.00 / INR 246,532.50 | INR 82,177.50 / INR 246,532.50 / INR 164,355.00 | 3 |

## Day 20 / Day 22 5% compatibility

Report-level compatibility: **true**. Day 22’s Day 20 reference hash matches Day 20’s snapshot hash, and the 5% assumptions and method metrics match. The Day 22 full snapshot hash differs because its hash includes the four-rate set. Raw database records are absent, so this report does not independently rehash those records.

## Interpretation

### Synthetic mechanics

- Synthetic scenarios demonstrate the simulator's allocation and rounding behavior only; they are not observations about buyers or dealers.
- With unequal quantities, equal allocation gives equal absolute benefits, while quantity-proportional allocation follows the assumed quantities.
- Currency rounding can make equal-allocation benefits differ by a minor unit in the tiny synthetic rounding case.

### Live snapshot

- Totals match at every tested rate. Per-buyer allocations differ at positive discount rates, while both methods give every buyer zero benefit at 0%.
- Equal allocation has zero absolute benefit spread in the live sensitivity report and ties all buyers as worst-off.
- At positive tested rates, quantity-proportional allocation follows quantities 1:2:3 and identifies buyer 3 as worst-off; at 0%, all buyers tie.
- The reported live totals increase with the assumed rate for this vehicle price and quantity set.

Equal allocation prioritizes equal absolute benefit; quantity-proportional allocation prioritizes the stated purchase-quantity ratio. The spread and worst-off IDs describe these modeled allocations, not a universal fairness ranking.

## Limitations

- Discount rates and fixed discounts are hypothetical assumptions, not dealer offers.
- No completed purchases or realized savings are represented.
- INR is caller-assumed and unverified.
- Vehicle pricing is ex-showroom only, not on-road pricing.
- Live results describe one database snapshot and three buyers only.
- No statistical significance or causal claims are supported.
- Synthetic results are mechanics tests, not empirical observations.

No statistical significance, causal effect, actual dealer discount, completed purchase, or realized savings is claimed.
