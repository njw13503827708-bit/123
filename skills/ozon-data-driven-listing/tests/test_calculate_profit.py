import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.calculate_profit import calculate_profit, calculate_scenarios
from scripts.score_opportunity import score_candidate


class ProfitTests(unittest.TestCase):
    def test_profit_includes_every_required_cost(self):
        result = calculate_profit(1000, 200, 50, 100, 0.15, 0.10, 0.05, 0.03)
        self.assertEqual(result["net_profit"], 320.0)
        self.assertEqual(result["net_margin_rate"], 0.32)

    def test_scenarios_are_ordered_by_margin(self):
        base = {
            "sale_price": 1000, "procurement": 200, "first_mile": 50,
            "last_mile": 100, "commission_rate": 0.15, "ad_rate": 0.10,
            "return_loss_rate": 0.05, "currency_buffer_rate": 0.03
        }
        result = calculate_scenarios(base)
        self.assertLess(result["conservative"]["net_margin_rate"], result["base"]["net_margin_rate"])
        self.assertLess(result["base"]["net_margin_rate"], result["optimistic"]["net_margin_rate"])

    def test_invalid_rates_are_rejected(self):
        with self.assertRaises(ValueError):
            calculate_profit(1000, 200, 50, 100, 1.2, 0.10, 0.05, 0.03)

    def test_non_positive_sale_price_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_profit(0, 200, 50, 100, 0.15, 0.10, 0.05, 0.03)

    def test_negative_fixed_cost_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_profit(1000, -1, 50, 100, 0.15, 0.10, 0.05, 0.03)

    def test_non_finite_inputs_are_rejected(self):
        valid = (1000, 200, 50, 100, 0.15, 0.10, 0.05, 0.03)
        for index in range(len(valid)):
            for value in (math.nan, math.inf, -math.inf):
                values = list(valid)
                values[index] = value
                with self.subTest(index=index, value=value):
                    with self.assertRaises(ValueError):
                        calculate_profit(*values)

    def test_result_values_are_floats_for_integer_inputs(self):
        result = calculate_profit(1000, 200, 50, 100, 0, 0, 0, 0)
        self.assertTrue(all(isinstance(value, float) for value in result.values()))

    def test_result_components_are_rounded(self):
        result = calculate_profit(99.999, 1.111, 2.222, 3.333, 0.1234, 0.0123, 0.0045, 0.0067)
        self.assertEqual(result["revenue"], 100.0)
        self.assertEqual(result["commission"], 12.34)
        self.assertEqual(result["net_margin_rate"], 0.79)

    def test_scenario_adjustments_are_applied(self):
        base = {
            "sale_price": 1000, "procurement": 200, "first_mile": 50,
            "last_mile": 100, "commission_rate": 0.15, "ad_rate": 0.10,
            "return_loss_rate": 0.05, "currency_buffer_rate": 0.03
        }
        result = calculate_scenarios(base)
        self.assertEqual(result["conservative"]["revenue"], 950.0)
        self.assertEqual(result["conservative"]["procurement"], 200.0)
        self.assertEqual(result["conservative"]["first_mile"], 55.0)
        self.assertEqual(result["conservative"]["last_mile"], 110.0)
        self.assertEqual(result["conservative"]["commission"], 171.0)
        self.assertEqual(result["conservative"]["advertising"], 114.0)
        self.assertEqual(result["conservative"]["return_loss"], 57.0)
        self.assertEqual(result["conservative"]["currency_buffer"], 34.2)
        self.assertEqual(result["base"]["revenue"], 1000.0)
        self.assertEqual(result["optimistic"]["revenue"], 1050.0)
        self.assertEqual(result["optimistic"]["procurement"], 200.0)
        self.assertEqual(result["optimistic"]["first_mile"], 47.5)
        self.assertEqual(result["optimistic"]["last_mile"], 95.0)
        self.assertEqual(result["optimistic"]["commission"], 141.75)
        self.assertEqual(result["optimistic"]["advertising"], 94.5)
        self.assertEqual(result["optimistic"]["return_loss"], 47.25)
        self.assertEqual(result["optimistic"]["currency_buffer"], 28.35)

    def test_cli_reads_json_and_prints_scenarios(self):
        base = {
            "sale_price": 1000, "procurement": 200, "first_mile": 50,
            "last_mile": 100, "commission_rate": 0.15, "ad_rate": 0.10,
            "return_loss_rate": 0.05, "currency_buffer_rate": 0.03
        }
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "base.json"
            input_path.write_text(json.dumps(base), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, "scripts/calculate_profit.py", str(input_path)],
                capture_output=True, text=True, check=True,
            )
        output = json.loads(completed.stdout)
        self.assertEqual(set(output), {"conservative", "base", "optimistic"})

    def test_unrounded_margin_drives_selection_gate(self):
        scenarios = calculate_scenarios({
            "sale_price": 1000, "procurement": 523.45, "first_mile": 0,
            "last_mile": 0, "commission_rate": 0.25, "ad_rate": 0,
            "return_loss_rate": 0, "currency_buffer_rate": 0,
        })
        conservative = scenarios["conservative"]
        self.assertEqual(conservative["net_margin_rate"], 0.15)
        self.assertLess(conservative["decision_margin_rate"], 0.15)
        dimensions = {
            "market_demand": 80, "competition_opportunity": 80,
            "profit_space": 80, "growth_trend": 80,
            "content_opportunity": 80, "supply_chain": 80,
            "ad_feasibility": 80, "risk_control": 80,
        }
        result = score_candidate(
            dimensions, conservative["decision_margin_rate"], {}, 0.8
        )
        self.assertEqual(result["classification"], "eliminate")


if __name__ == "__main__":
    unittest.main()
