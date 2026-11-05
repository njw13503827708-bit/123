# Opportunity selection model

## Deterministic score

`score_opportunity.py` accepts exactly eight normalized dimensions. Every value
must be a finite number from 0 through 100, and the `dimensions` object must
contain exactly these keys.

| Dimension | Weight |
|---|---:|
| `market_demand` | 0.20 |
| `competition_opportunity` | 0.15 |
| `profit_space` | 0.20 |
| `growth_trend` | 0.10 |
| `content_opportunity` | 0.10 |
| `supply_chain` | 0.10 |
| `ad_feasibility` | 0.05 |
| `risk_control` | 0.10 |

The raw score is the weighted sum before rounding. The reported `score` is the
raw score rounded to one decimal place, but all classification thresholds use
the unrounded raw score. Therefore, a displayed `70.0` can still be `observe`
when its raw score is below 70.

- `recommend`: no hard exclusion, raw score at least 70, and confidence at
  least 0.60.
- `observe`: no hard exclusion and either raw score at least 50 or confidence
  below 0.60.
- `eliminate`: any hard exclusion, or neither `recommend` nor `observe`.

The conservative margin is a hard gate: a value below 0.15 adds
`margin_below_15_percent` and eliminates the candidate. The hard-exclusion
flags are `food`, `medicine`, `liquid`, `powder`, `battery_powered`, `ip_risk`,
`mandatory_certification`, `certification_unknown`, and `cost_inputs_missing`.
Any one set to `true` eliminates the candidate. Confidence must be a finite
number from 0 through 1. The Task 4 sample score is **75.5**, not 76.0.

The caller may provide validated `weights` and `margin_threshold` overrides;
otherwise the table above and 0.15 apply. Record the returned
`effective_config` with every result. Use the calculator's unrounded
`decision_margin_rate` for the gate; `net_margin_rate` is display-only.

## Profit inputs and scenarios

`calculate_profit.py` requires all of these finite numeric fields:

```json
{
  "sale_price": 1000,
  "procurement": 250,
  "first_mile": 50,
  "last_mile": 100,
  "commission_rate": 0.15,
  "ad_rate": 0.08,
  "return_loss_rate": 0.03,
  "currency_buffer_rate": 0.02
}
```

`sale_price` must be greater than zero. `procurement`, `first_mile`, and
`last_mile` must be non-negative. The four rate fields must each be between 0
and 1 inclusive. These are the required cost components: procurement, first
mile, last mile, platform commission, advertising, return loss, and currency
buffer. Missing or unusable inputs must set `cost_inputs_missing: true` and
prevent recommendation. Weight and dimensions must also be verified when
they drive logistics charges; if either is missing and the charge cannot be
audited, set `cost_inputs_missing: true` rather than accepting a supplied total.

The calculator applies these adjustments exactly:

| Scenario | Sale price | First/last mile | Each rate |
|---|---:|---:|---:|
| Conservative | x0.95 | x1.10 | x1.20 |
| Base | x1.00 | x1.00 | x1.00 |
| Optimistic | x1.05 | x0.95 | x0.90 |

Procurement is unchanged in all scenarios. The script reports revenue, each
cost component, net profit, and net margin, rounded to two decimal places.

## Script input contracts

`validate_evidence.py` receives one evidence document. Its required operational
contract is a JSON object with `market` (`RU`, `KZ`, `BY`, or `KG`), ISO
date-time `collected_at`, `evidence` array, and `conclusions` array. Each
evidence item needs `id`, `grade` (`A`, `B`, or `C`), `kind` (`observed`,
`calculated`, or `inferred`), and an ISO date-time `collected_at`; observed
items also require a nonempty `source`. Each conclusion's `evidence_ids` must
refer to existing evidence. A `strength: "hard"` conclusion requires evidence
and cannot rely solely on inferred evidence. Candidate records also include a
`candidate_id` for traceability.

`calculate_profit.py` receives the eight-field object shown above, not an
entire evidence fixture.

`score_opportunity.py` receives this object:

```json
{
  "dimensions": {
    "market_demand": 80,
    "competition_opportunity": 70,
    "profit_space": 75,
    "growth_trend": 65,
    "content_opportunity": 80,
    "supply_chain": 75,
    "ad_feasibility": 60,
    "risk_control": 90
  },
  "conservative_margin_rate": 0.2,
  "flags": {
    "food": false,
    "medicine": false,
    "liquid": false,
    "powder": false,
    "battery_powered": false,
    "ip_risk": false,
    "mandatory_certification": false,
    "certification_unknown": false,
    "cost_inputs_missing": false
  },
  "confidence": 0.85
}
```

Known flags must be boolean. Omitted known flags behave as false; an unknown
flag may be false but an unknown true flag is rejected. The fixture keeps all
nine known flags explicit for auditability.

## Decision record

For every `recommend`, `observe`, or `eliminate` output, include the score,
confidence, hard exclusions, evidence for and against the result, and the
conservative/base/optimistic profit scenarios. Compare RU, KZ, BY, and KG on
price, currency, logistics promise, terminology, and compliance evidence; do
not treat Russia's result as a substitute for the other markets.

Suggested test orders are deliberately small and only proposed after a
recommendation: cap the quantity by available cash, MOQ, supplier lead time,
storage capacity, and expected validation demand; start with a quantity that
can test price, content, and advertising assumptions; then expand only after
fresh profitability, return, conversion, and compliance evidence remains
acceptable. `observe` items require the named evidence gap to be resolved;
`eliminate` items are not test ordered.
