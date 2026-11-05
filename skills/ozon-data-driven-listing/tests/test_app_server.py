import json
import os
import subprocess
import threading
import unittest
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from app.server import ConfigurationError, analyze_candidate, generate_image, generate_listing


ROOT = Path(__file__).resolve().parents[1]


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        fixture = json.loads((ROOT / "tests/fixtures/valid_candidate.json").read_text(encoding="utf-8"))
        self.payload = {
            "evidence": fixture,
            "profit": fixture["profit_input"],
            "score": fixture["selection_input"],
        }

    def test_valid_candidate_runs_existing_analysis_chain(self):
        result = analyze_candidate(self.payload)
        self.assertTrue(result["evidence"]["valid"])
        self.assertEqual(set(result["profit"]), {"conservative", "base", "optimistic"})
        self.assertEqual(result["score"]["classification"], "recommend")
        self.assertEqual(
            result["score"]["conservative_margin_rate"],
            result["profit"]["conservative"]["decision_margin_rate"],
        )

    def test_hard_exclusion_cannot_be_recommended(self):
        self.payload["score"]["flags"]["liquid"] = True
        result = analyze_candidate(self.payload)
        self.assertEqual(result["score"]["classification"], "eliminate")
        self.assertIn("liquid", result["score"]["hard_exclusions"])

    def test_missing_section_is_rejected(self):
        del self.payload["profit"]
        with self.assertRaisesRegex(ValueError, "profit"):
            analyze_candidate(self.payload)

    def test_invalid_evidence_stops_analysis(self):
        self.payload["evidence"]["market"] = "US"
        with self.assertRaisesRegex(ValueError, "evidence"):
            analyze_candidate(self.payload)


class OpenAITests(unittest.TestCase):
    @staticmethod
    def transport(response, captured):
        def send(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            captured["body"] = json.loads(request.data)
            captured["timeout"] = timeout
            return BytesIO(json.dumps(response).encode("utf-8"))
        return send

    def test_missing_key_stops_generation_without_network(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ConfigurationError, "OPENAI_API_KEY"):
                generate_listing({"market": "RU", "facts": {"material": "PP"}, "keywords": []})

    def test_listing_request_contains_auditable_constraints(self):
        captured = {}
        response = {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": '{"titles":["Контейнер"]}'}
        ]}]}
        payload = {
            "market": "RU",
            "facts": {"material": "PP", "dimensions_cm": "30x20x15"},
            "keywords": [{"term": "контейнер", "source": "Ozon search", "collected_at": "2026-09-11T10:00:00+03:00"}],
        }
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-secret"}, clear=True):
            result = generate_listing(payload, self.transport(response, captured))
        self.assertEqual(result["titles"], ["Контейнер"])
        prompt = captured["body"]["input"]
        self.assertIn("RU", prompt)
        self.assertIn("事实", prompt)
        self.assertIn("推测", prompt)
        self.assertIn("контейнер", prompt)
        self.assertEqual(captured["url"], "https://api.openai.com/v1/responses")

    def test_image_request_uses_reference_data_url_and_originality_rules(self):
        captured = {}
        response = {"output": [{"type": "image_generation_call", "result": "aGVsbG8="}]}
        payload = {
            "market": "RU",
            "facts": {"material": "PP", "color": "white"},
            "direction": "稳健转化版",
            "role": "1 主图",
            "images": ["data:image/png;base64,aGVsbG8="],
        }
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-secret"}, clear=True):
            result = generate_image(payload, self.transport(response, captured))
        self.assertEqual(result, {"image": "data:image/png;base64,aGVsbG8="})
        content = captured["body"]["input"][0]["content"]
        self.assertEqual(content[1]["image_url"], payload["images"][0])
        self.assertIn("不得复制", content[0]["text"])
        self.assertIn("稳健转化版", content[0]["text"])

    def test_invalid_image_data_url_is_rejected_before_network(self):
        payload = {
            "market": "RU", "facts": {"material": "PP"}, "direction": "视觉冲击版",
            "role": "2 核心卖点", "images": ["https://example.com/image.png"],
        }
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-secret"}, clear=True):
            with self.assertRaisesRegex(ValueError, "data URL"):
                generate_image(payload)


class StaticAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.server import build_server
        cls.server = build_server(port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read().decode("utf-8")
        connection.close()
        return response.status, response.getheader("Content-Type"), body

    def test_root_serves_complete_operator_surface(self):
        status, content_type, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", content_type)
        for label in ("市场扫描", "深度选品", "打造链接", "链接诊断", "事实", "计算", "推测"):
            self.assertIn(label, body)
        self.assertIn('type="file"', body)
        self.assertNotIn("发布到 Ozon", body)

    def test_static_assets_are_served_with_explicit_types(self):
        self.assertEqual(self.get("/styles.css")[:2], (200, "text/css; charset=utf-8"))
        self.assertEqual(self.get("/app.js")[:2], (200, "text/javascript; charset=utf-8"))

    def test_arbitrary_and_traversal_paths_are_not_served(self):
        self.assertEqual(self.get("/../SKILL.md")[0], 404)
        self.assertEqual(self.get("/missing.txt")[0], 404)


class LaunchTests(unittest.TestCase):
    def test_health_reports_boolean_without_exposing_key(self):
        from app.server import build_server
        with patch.dict(os.environ, {"OPENAI_API_KEY": "never-return-this"}, clear=True):
            server = build_server(port=0)
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            connection = HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            body = response.read().decode("utf-8")
            connection.close()
            server.server_close()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "openai_configured": True})
        self.assertNotIn("never-return-this", body)

    def test_windows_launcher_can_find_python(self):
        result = subprocess.run(
            ["cmd", "/c", str(ROOT / "run_app.bat"), "--check"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Python ready", result.stdout)


if __name__ == "__main__":
    unittest.main()
