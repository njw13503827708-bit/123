# Compliance filter

Run the compliance filter before profit calculation and opportunity scoring.
It has exactly these boolean flags:

| Flag | Set to `true` when | Required handling |
|---|---|---|
| `food` | The product is food or drink. | Reject from automatic recommendation. |
| `medicine` | The product is a medicine, medicinal product, or equivalent regulated health product. | Reject from automatic recommendation. |
| `liquid` | The product contains or is sold as a liquid. | Reject from automatic recommendation. |
| `powder` | The product contains or is sold as a powder. | Reject from automatic recommendation. |
| `battery_powered` | The product is battery-powered or includes a battery. | Reject from automatic recommendation. |
| `ip_risk` | There is suspected brand, character, image, packaging, trademark, copyright, or protected-design risk. | Reject and require manual review. |
| `mandatory_certification` | Current evidence shows that mandatory certification, licensing, or special qualification applies. | Reject from automatic recommendation and route to manual compliance review. |
| `certification_unknown` | It is uncertain whether certification or permission is required, valid, or applicable. | Set this flag to `true`; reject from automatic recommendation pending review. |
| `cost_inputs_missing` | Required price, procurement, logistics, fee, advertising, return-loss, currency-buffer, or logistics-driving weight/dimensions are missing or unusable. | Reject because the profit result is not reliable. |

Each flag must cite the supporting evidence (source, collection date, market,
and affected product fact) and state whether a reviewer must resolve it. A
rejection output lists every true flag, the evidence, the unresolved question,
and the next manual-review action. An apparently clear result should also name
the evidence checked and its freshness; a false flag is not a claim that no law
or risk exists outside the reviewed evidence.

Do not rewrite, conceal, or disguise a prohibited fact or claim to evade review.
Do not substitute wording, imagery, packaging descriptions, or product
classification to bypass a restriction. Where the evidence is incomplete or
conflicting, preserve it and send the item to review rather than forcing a
passing result.

Russia is the primary review market. Kazakhstan, Belarus, and Kyrgyzstan must
be reviewed separately: certification, labelling, import, advertising, and
consumer-information requirements can differ. Verify current requirements for
each destination with authoritative current sources before approving a listing.
