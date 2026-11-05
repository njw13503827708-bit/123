import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.score_opportunity import score_candidate


BASE = {
    "market_demand": 80, "competition_opportunity": 70, "profit_space": 75,
    "growth_trend": 65, "content_opportunity": 80, "supply_chain": 75,
    "ad_feasibility": 60, "risk_control": 90
}


class ScoreTests(unittest.TestCase):
    def test_safe_high_score_is_recommended(self):
        result = score_candidate(BASE, 0.20, {}, 0.85)
        self.assertEqual(result["classification"], "recommend")
        self.assertEqual(result["score"], 75.5)

    def test_low_margin_is_eliminated(self):
        result = score_candidate(BASE, 0.14, {}, 0.85)
        self.assertEqual(result["classification"], "eliminate")
        self.assertIn("margin_below_15_percent", result["hard_exclusions"])

    def test_prohibited_product_is_eliminated_regardless_of_score(self):
        result = score_candidate(BASE, 0.30, {"battery_powered": True}, 0.95)
        self.assertEqual(result["classification"], "eliminate")

    def test_low_confidence_cannot_be_recommended(self):
        result = score_candidate(BASE, 0.30, {}, 0.49)
        self.assertEqual(result["classification"], "observe")

    def test_dimension_scores_and_weights_are_returned(self):
        result = score_candidate(BASE, 0.20, {}, 0.85)
        self.assertEqual(result["dimension_scores"], BASE)
        self.assertEqual(result["confidence"], 0.85)

    def test_missing_dimension_is_rejected(self):
        dimensions = dict(BASE)
        del dimensions["risk_control"]
        with self.assertRaises(ValueError):
            score_candidate(dimensions, 0.2, {}, 0.8)

    def test_extra_dimension_is_rejected(self):
        dimensions = dict(BASE, unexpected=50)
        with self.assertRaises(ValueError):
            score_candidate(dimensions, 0.2, {}, 0.8)

    def test_dimension_boundaries_are_valid(self):
        result = score_candidate({key: 0 for key in BASE}, 0.15, {}, 0.60)
        self.assertEqual(result["score"], 0.0)
        result = score_candidate({key: 100 for key in BASE}, 0.15, {}, 1.0)
        self.assertEqual(result["score"], 100.0)

    def test_invalid_dimension_values_are_rejected(self):
        for value in (-0.1, 100.1, math.nan, math.inf, -math.inf):
            dimensions = dict(BASE)
            dimensions["market_demand"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                score_candidate(dimensions, 0.2, {}, 0.8)

    def test_invalid_confidence_is_rejected(self):
        for value in (-0.01, 1.01, math.nan, math.inf, -math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                score_candidate(BASE, 0.2, {}, value)

    def test_invalid_margin_is_rejected(self):
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                score_candidate(BASE, value, {}, 0.8)

    def test_margin_boundary_is_not_excluded_at_fifteen_percent(self):
        result = score_candidate(BASE, 0.15, {}, 0.8)
        self.assertNotIn("margin_below_15_percent", result["hard_exclusions"])

    def test_true_exclusion_flags_are_deterministic(self):
        result = score_candidate(BASE, 0.2, {"ip_risk": True, "food": True}, 0.8)
        self.assertEqual(result["hard_exclusions"], ["food", "ip_risk"])

    def test_known_non_boolean_flag_is_rejected(self):
        with self.assertRaises(ValueError):
            score_candidate(BASE, 0.2, {"food": 1}, 0.8)

    def test_unknown_true_flag_is_rejected(self):
        with self.assertRaises(ValueError):
            score_candidate(BASE, 0.2, {"unknown_risk": True}, 0.8)

    def test_unknown_false_flag_is_ignored(self):
        result = score_candidate(BASE, 0.2, {"unknown_risk": False}, 0.8)
        self.assertEqual(result["hard_exclusions"], [])

    def test_score_boundary_classifications(self):
        recommend = score_candidate({key: 70 for key in BASE}, 0.2, {}, 0.6)
        self.assertEqual(recommend["classification"], "recommend")
        observe = score_candidate({key: 50 for key in BASE}, 0.2, {}, 0.6)
        self.assertEqual(observe["classification"], "observe")
        eliminate = score_candidate({key: 49.9 for key in BASE}, 0.2, {}, 0.6)
        self.assertEqual(eliminate["classification"], "eliminate")

    def test_score_just_below_recommend_threshold_is_not_recommended_after_rounding(self):
        result = score_candidate({key: 69.96 for key in BASE}, 0.2, {}, 0.8)
        self.assertEqual(result["score"], 70.0)
        self.assertEqual(result["classification"], "observe")

    def test_score_just_below_observe_threshold_is_eliminated_after_rounding(self):
        result = score_candidate({key: 49.96 for key in BASE}, 0.2, {}, 0.8)
        self.assertEqual(result["score"], 50.0)
        self.assertEqual(result["classification"], "eliminate")

    def test_extremely_large_numeric_inputs_raise_value_error(self):
        dimensions = dict(BASE)
        dimensions["market_demand"] = 10**400
        with self.assertRaises(ValueError):
            score_candidate(dimensions, 0.2, {}, 0.8)
        with self.assertRaises(ValueError):
            score_candidate(BASE, 10**400, {}, 0.8)
        with self.assertRaises(ValueError):
            score_candidate(BASE, 0.2, {}, 10**400)

    def test_cli_reads_json_and_prints_score(self):
        payload = {"dimensions": BASE, "conservative_margin_rate": 0.2,
                   "flags": {}, "confidence": 0.85}
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "candidate.json"
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, "scripts/score_opportunity.py", str(input_path)],
                capture_output=True, text=True, check=True,
            )
        output = json.loads(completed.stdout)
        self.assertEqual(output["classification"], "recommend")

    def test_weights_and_margin_threshold_are_configurable(self):
        weights = {key: 0.0 for key in BASE}
        weights["market_demand"] = 1.0
        result = score_candidate(
            BASE, 0.20, {}, 0.85, weights=weights, margin_threshold=0.25
        )
        self.assertEqual(result["score"], 80.0)
        self.assertEqual(result["classification"], "eliminate")
        self.assertEqual(result["effective_config"]["weights"], weights)
        self.assertEqual(result["effective_config"]["margin_threshold"], 0.25)

    def test_invalid_score_configuration_is_rejected(self):
        bad_weights = dict((key, 0.2) for key in BASE)
        with self.assertRaises(ValueError):
            score_candidate(BASE, 0.2, {}, 0.8, weights=bad_weights)
        with self.assertRaises(ValueError):
            score_candidate(BASE, 0.2, {}, 0.8, margin_threshold=1.1)


if __name__ == "__main__":
    unittest.main()
