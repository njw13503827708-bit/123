# Data access and evidence provenance

## Evidence labels and grades

Every claim in a candidate record carries both an evidence grade and a claim
label. The label describes how the value was obtained; the grade describes how
directly it can be audited.

| Grade | Meaning | Permitted labels |
|---|---|---|
| A | Seller-owned, auditable first-party data from the Seller API, Performance API, backend reports, or verifiable order records. | `observed`, `calculated` |
| B | A value directly displayed on an Ozon or 1688 page, with the original link and collection time retained. | `observed`, `calculated` |
| C | A trend, interval, or judgement derived from signals such as rankings, reviews, or repeated observations. | `inferred` |

- `observed` means the source directly exposed the fact.
- `calculated` means a reproducible calculation from identified inputs.
- `inferred` means a reasoned estimate, never a direct observation. It cannot be
  the sole support for a hard conclusion.

Calculated outputs are graded from their auditable source inputs, not promoted
to C merely because arithmetic was applied: retain the lowest applicable A or B
grade of the material inputs and retain their identifiers. A result based on a
C-grade signal remains an inference; C-grade trends and intervals are
`inferred` only.

An evidence record must preserve its source, target market, collection
timestamp, freshness status, and field-completeness status. Freshness is
evaluated against the decision date and the business-defined refresh window;
stale records are retained and labelled stale rather than silently refreshed or
overwritten. Missing fields must be explicitly listed, lower confidence, and
trigger manual completion or elimination when they prevent a safe decision.

## Source boundaries

The Seller API is evidence about the seller's own catalogue, orders, inventory,
sales, and operating results. The Performance API is evidence about the
seller's own advertising, search terms, exposure, clicks, costs, and
conversions. Neither source is evidence of a competitor's private sales.

Public Ozon pages are separately attributed market evidence: they can support
observations about publicly displayed search results, listings, prices,
rankings, reviews, sellers, and delivery promises. They do not establish
competitor sales unless an explicit, directly displayed field says so. 1688
sourcing evidence must retain the page link, or a user-supplied record that
identifies the supplier and supplied source, for price, MOQ, specifications,
packaging, weight, and availability.

## Access and collection controls

- Use a logged-in browser only within the account and access granted by the
  user. Pause when login expires or a captcha appears; request user action and
  do not bypass access controls.
- Bound request volume, retries, and stopping conditions. Preserve a concise
  error summary and timestamp on failures; do not loop indefinitely or invent
  replacement data.
- Collect only fields necessary for the stated decision. Keep raw links and
  minimal provenance, and avoid unnecessary personal, account, or order data.
- For trend claims, retain at least two dated snapshots. A single snapshot can
  support initial screening, not a trend conclusion.
- When sources conflict, retain every conflicting value, source, and timestamp.
  Explain which value is used and why; do not collapse the disagreement or
  overwrite the original evidence.

## Credentials and changing rules

Read credentials only at runtime from these environment variables:

- `OZON_SELLER_CLIENT_ID`
- `OZON_SELLER_API_KEY`
- `OZON_PERFORMANCE_CLIENT_ID`
- `OZON_PERFORMANCE_CLIENT_SECRET`

Never print, persist, place in examples, or commit credential values. If a
credential is exposed in a chat, log, file, or repository, revoke and rotate it
before further use. At runtime, verify current Ozon and API rules from
authoritative Ozon sources; do not hardcode drift-prone endpoints, rate limits,
or access requirements in this skill.
