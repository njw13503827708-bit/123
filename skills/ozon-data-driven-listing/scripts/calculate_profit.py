"""Standalone Ozon listing profit calculator."""

import json
import math
import sys
from typing import Any


_RATE_FIELDS = (
    "commission_rate",
    "ad_rate",
    "return_loss_rate",
    "currency_buffer_rate",
)
_FIXED_FIELDS = ("procurement", "first_mile", "last_mile")


def calculate_profit(
    sale_price: float,
    procurement: float,
    first_mile: float,
    last_mile: float,
    commission_rate: float,
    ad_rate: float,
    return_loss_rate: float,
    currency_buffer_rate: float,
) -> dict[str, float]:
    """Calculate revenue, costs, net profit, and net margin for one offer."""
    all_inputs = (sale_price, procurement, first_mile, last_mile,
                  commission_rate, ad_rate, return_loss_rate, currency_buffer_rate)
    if any(not math.isfinite(value) for value in all_inputs):
        raise ValueError("inputs must be finite")
    if sale_price <= 0:
        raise ValueError("sale_price must be positive")
    fixed_costs = {
        "procurement": procurement,
        "first_mile": first_mile,
        "last_mile": last_mile,
    }
    if any(value < 0 for value in fixed_costs.values()):
        raise ValueError("fixed costs must be non-negative")
    rates = {
        "commission_rate": commission_rate,
        "ad_rate": ad_rate,
        "return_loss_rate": return_loss_rate,
        "currency_buffer_rate": currency_buffer_rate,
    }
    if any(rate < 0 or rate > 1 for rate in rates.values()):
        raise ValueError("rates must be between 0 and 1")

    commission = sale_price * commission_rate
    advertising = sale_price * ad_rate
    return_loss = sale_price * return_loss_rate
    currency_buffer = sale_price * currency_buffer_rate
    net_profit = sale_price - sum(fixed_costs.values()) - commission - advertising - return_loss - currency_buffer
    result = {
        "revenue": sale_price,
        "procurement": procurement,
        "first_mile": first_mile,
        "last_mile": last_mile,
        "commission": commission,
        "advertising": advertising,
        "return_loss": return_loss,
        "currency_buffer": currency_buffer,
        "net_profit": net_profit,
        "net_margin_rate": net_profit / sale_price,
    }
    rounded = {key: float(round(value, 2)) for key, value in result.items()}
    rounded["decision_margin_rate"] = float(net_profit / sale_price)
    return rounded


def calculate_scenarios(base: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Calculate conservative, base, and optimistic versions of an offer."""
    required = ("sale_price", *_FIXED_FIELDS, *_RATE_FIELDS)
    missing = [field for field in required if field not in base]
    if missing:
        raise ValueError(f"missing input fields: {', '.join(missing)}")

    def adjusted(price_factor: float, rate_factor: float, shipping_factor: float) -> dict[str, float]:
        return calculate_profit(
            sale_price=base["sale_price"] * price_factor,
            procurement=base["procurement"],
            first_mile=base["first_mile"] * shipping_factor,
            last_mile=base["last_mile"] * shipping_factor,
            commission_rate=base["commission_rate"] * rate_factor,
            ad_rate=base["ad_rate"] * rate_factor,
            return_loss_rate=base["return_loss_rate"] * rate_factor,
            currency_buffer_rate=base["currency_buffer_rate"] * rate_factor,
        )

    return {
        "conservative": adjusted(0.95, 1.20, 1.10),
        "base": adjusted(1.0, 1.0, 1.0),
        "optimistic": adjusted(1.05, 0.90, 0.95),
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        raise SystemExit("usage: calculate_profit.py INPUT_JSON")
    with open(args[0], encoding="utf-8") as input_file:
        base = json.load(input_file)
    print(json.dumps(calculate_scenarios(base), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    main()
