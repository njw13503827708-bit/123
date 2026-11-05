import json
import unittest

from scripts.diagnose_listing import DiagnosticsError, diagnose


BASE = {
    "market": "RU",
    "window": "2026-09-01/2026-09-07",
    "impressions": 5000,
    "clicks": 120,
    "cart_adds": 24,
    "orders": 6,
    "returns": 1,
    "ad_spend": 300,
    "ad_revenue": 900,
}


class DiagnosticsValidationTests(unittest.TestCase):
    def test_requires_at_least_one_metric(self):
        with self.assertRaisesRegex(DiagnosticsError, "至少提供"):
            diagnose({"market": "RU"})

    def test_unknown_market_is_rejected(self):
        with self.assertRaisesRegex(DiagnosticsError, "market must be"):
            diagnose({"market": "US", "clicks": 10})

    def test_non_numeric_metric_is_rejected(self):
        with self.assertRaisesRegex(DiagnosticsError, "must be a number"):
            diagnose({"clicks": "120"})

    def test_negative_metric_is_rejected(self):
        with self.assertRaisesRegex(DiagnosticsError, "not be negative"):
            diagnose({"clicks": -1})

    def test_boolean_is_not_accepted_as_number(self):
        with self.assertRaisesRegex(DiagnosticsError, "must be a number"):
            diagnose({"clicks": True})

    def test_orders_cannot_exceed_clicks(self):
        with self.assertRaisesRegex(DiagnosticsError, "orders must not exceed clicks"):
            diagnose({"clicks": 5, "orders": 10})

    def test_returns_cannot_exceed_orders(self):
        with self.assertRaisesRegex(DiagnosticsError, "returns must not exceed orders"):
            diagnose({"orders": 2, "returns": 5})

    def test_clicks_cannot_exceed_impressions(self):
        with self.assertRaisesRegex(DiagnosticsError, "clicks must not exceed impressions"):
            diagnose({"impressions": 10, "clicks": 50})

    def test_non_object_payload_is_rejected(self):
        with self.assertRaisesRegex(DiagnosticsError, "payload must be an object"):
            diagnose([])


class DiagnosticsCalculationTests(unittest.TestCase):
    def test_funnel_rates_are_derived_from_inputs(self):
        result = diagnose(BASE)
        metrics = result["metrics"]
        self.assertAlmostEqual(metrics["ctr"]["value"], 120 / 5000)
        self.assertAlmostEqual(metrics["cart_rate"]["value"], 24 / 120)
        self.assertAlmostEqual(metrics["click_to_order"]["value"], 6 / 120)
        self.assertAlmostEqual(metrics["return_rate"]["value"], 1 / 6, places=5)
        self.assertAlmostEqual(metrics["acos"]["value"], 300 / 900, places=5)
        self.assertAlmostEqual(metrics["cost_per_order"]["value"], 300 / 6)

    def test_every_metric_is_labelled_as_calculation(self):
        for name, metric in diagnose(BASE)["metrics"].items():
            if metric["value"] is not None:
                self.assertEqual(metric["label"], "计算", name)

    def test_missing_optional_metrics_stay_null_not_zero(self):
        result = diagnose({"impressions": 2000, "clicks": 50})
        self.assertIsNone(result["metrics"]["return_rate"]["value"])
        self.assertIsNone(result["metrics"]["cart_to_order"]["value"])
        self.assertIn("cart_adds", result["missing_fields"])

    def test_zero_denominator_does_not_raise(self):
        result = diagnose({"impressions": 0, "clicks": 0, "orders": 0})
        self.assertIsNone(result["metrics"]["ctr"]["value"])


class DiagnosticsSampleAndCausalityTests(unittest.TestCase):
    def test_small_sample_is_flagged_as_insufficient(self):
        result = diagnose({"impressions": 100, "clicks": 5, "orders": 1})
        self.assertEqual(result["metrics"]["impressions"]["sample"], "insufficient")
        self.assertEqual(result["metrics"]["clicks"]["sample"], "insufficient")
        self.assertTrue(any("样本量" in item for item in result["caveats"]))

    def test_low_sample_lowers_confidence(self):
        self.assertEqual(diagnose({"impressions": 100, "clicks": 5, "orders": 1})["confidence"], "低")

    def test_output_never_claims_causality(self):
        result = diagnose(BASE)
        joined = json.dumps(result, ensure_ascii=False)
        self.assertIn("不是因果结论", joined)
        self.assertTrue(all(item["label"] == "推测" for item in result["experiments"]))

    def test_experiments_declare_rollback_and_window(self):
        result = diagnose(BASE)
        self.assertTrue(result["experiments"])
        for item in result["experiments"]:
            self.assertTrue(item["rollback"])
            self.assertTrue(item["observation_window"])
            self.assertTrue(item["success_metric"])
            self.assertEqual(item["reversibility"], "可回滚")

    def test_any_change_requires_approval(self):
        self.assertTrue(diagnose(BASE)["requires_approval"])


class DiagnosticsSymptomTests(unittest.TestCase):
    def test_low_ctr_is_detected(self):
        result = diagnose({"impressions": 10000, "clicks": 20, "orders": 2})
        self.assertIn("low_ctr", [item["code"] for item in result["symptoms"]])

    def test_high_returns_are_detected(self):
        result = diagnose({"impressions": 10000, "clicks": 500, "orders": 100, "returns": 30})
        self.assertIn("high_returns", [item["code"] for item in result["symptoms"]])

    def test_healthy_funnel_produces_no_symptom(self):
        payload = {"impressions": 20000, "clicks": 600, "cart_adds": 90, "orders": 45, "returns": 1}
        result = diagnose(payload)
        self.assertEqual(result["symptoms"], [])
        self.assertEqual(result["experiments"], [])

    def test_thresholds_can_be_overridden(self):
        payload = dict(BASE, thresholds={"min_ctr": 0.5})
        self.assertIn("low_ctr", [item["code"] for item in diagnose(payload)["symptoms"]])

    def test_unknown_threshold_is_rejected(self):
        with self.assertRaisesRegex(DiagnosticsError, "unknown thresholds"):
            diagnose(dict(BASE, thresholds={"min_magic": 1}))

    def test_negative_threshold_is_rejected(self):
        with self.assertRaisesRegex(DiagnosticsError, "must not be negative"):
            diagnose(dict(BASE, thresholds={"min_ctr": -1}))


if __name__ == "__main__":
    unittest.main()
