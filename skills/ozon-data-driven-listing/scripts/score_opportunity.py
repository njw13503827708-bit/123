"""Score Ozon product opportunities with explicit safety exclusions."""

import json
import math
import sys
from typing import Any


WEIGHTS = {
    "market_demand": 0.20,
    "competition_opportunity": 0.15,
    "profit_space": 0.20,
    "growth_trend": 0.10,
    "content_opportunity": 0.10,
    "supply_chain": 0.10,
    "ad_feasibility": 0.05,
    "risk_control": 0.10,
}
HARD_EXCLUSION_FLAGS = (
    "food", "medicine", "liquid", "powder", "battery_powered", "ip_risk",
    "mandatory_certification", "certification_unknown", "cost_inputs_missing",
)


def _is_finite(value: int | float) -> bool:
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError):
        return False


def _validate_dimensions(dimensions: dict[str, float]) -> None:
    if not isinstance(dimensions, dict):
        raise ValueError("dimensions must be a dictionary")
    expected = set(WEIGHTS)
    actual = set(dimensions)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        details = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if extra:
            details.append("extra: " + ", ".join(extra))
        raise ValueError("dimension keys do not match: " + "; ".join(details))
    for name, value in dimensions.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"dimension {name} must be numeric")
        if not _is_finite(value) or not 0 <= value <= 100:
            raise ValueError(f"dimension {name} must be finite and between 0 and 100")


def score_candidate(
    dimensions: dict[str, float],
    conservative_margin_rate: float,
    flags: dict[str, bool],
    confidence: float,
    weights: dict[str, float] | None = None,
    margin_threshold: float = 0.15,
) -> dict[str, Any]:
    """Return weighted score, classification, and safety exclusions."""
    _validate_dimensions(dimensions)
    effective_weights = WEIGHTS if weights is None else weights
    _validate_dimensions(effective_weights)
    if not math.isclose(sum(effective_weights.values()), 1.0):
        raise ValueError("weights must sum to 1")
    for name, value in (("conservative_margin_rate", conservative_margin_rate),
                        ("confidence", confidence),
                        ("margin_threshold", margin_threshold)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not _is_finite(value):
            raise ValueError(f"{name} must be finite and numeric")
    if not 0 <= confidence <= 1:
        raise ValueError("confidence must be between 0 and 1")
    if not 0 <= margin_threshold <= 1:
        raise ValueError("margin_threshold must be between 0 and 1")
    if not isinstance(flags, dict):
        raise ValueError("flags must be a dictionary")
    for name, value in flags.items():
        if name not in HARD_EXCLUSION_FLAGS:
            if value is False:
                continue
            raise ValueError(f"unknown flag {name} cannot be true")
        if not isinstance(value, bool):
            raise ValueError(f"flag {name} must be boolean")

    raw_score = sum(dimensions[name] * weight for name, weight in effective_weights.items())
    score = round(raw_score, 1)
    hard_exclusions = [name for name in HARD_EXCLUSION_FLAGS if flags.get(name) is True]
    if conservative_margin_rate < margin_threshold:
        hard_exclusions.append("margin_below_15_percent")

    if hard_exclusions:
        classification = "eliminate"
    elif raw_score >= 70 and confidence >= 0.60:
        classification = "recommend"
    elif raw_score >= 50 or confidence < 0.60:
        classification = "observe"
    else:
        classification = "eliminate"
    return {
        "score": score,
        "classification": classification,
        "confidence": float(confidence),
        "hard_exclusions": hard_exclusions,
        "dimension_scores": {name: float(value) for name, value in dimensions.items()},
        "effective_config": {
            "weights": dict(effective_weights),
            "margin_threshold": float(margin_threshold),
        },
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        raise SystemExit("usage: score_opportunity.py INPUT_JSON")
    with open(args[0], encoding="utf-8") as input_file:
        payload = json.load(input_file)
    result = score_candidate(
        payload["dimensions"], payload["conservative_margin_rate"],
        payload["flags"], payload["confidence"],
        weights=payload.get("weights"),
        margin_threshold=payload.get("margin_threshold", 0.15),
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    main()
