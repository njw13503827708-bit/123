"""Tests for the direct image + title upload flow and the listing builder."""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app import listing_builder
from app.server import build_server

STUB_DRAFT = {
    "ok": True,
    "import_item": {
        "offer_id": "OZ-TEST-01",
        "name": "Ящик для хранения 30 л",
        "price": 1299.0,
        "currency_code": "CNY",
        "vat": "0",
        "description_category_id": 17027937,
        "type_id": 97369,
        "images": ["https://cdn.example/a.jpg"],
        "attributes": [{"id": 85, "values": [{"value": "Нет бренда"}]}],
    },
    "draft": {"titles": ["Ящик для хранения 30 л"], "bullets": [], "description": "d",
              "keyword_map": [], "compliance_review": [], "attributes_missing": []},
    "diagnostics": [],
}


class HttpUploadFlowTests(unittest.TestCase):
    """HTTP-level tests. The heavy pipeline is stubbed so these stay offline."""

    @classmethod
    def setUpClass(cls):
        cls.server = build_server(port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _post(self, path: str, body: bytes | str, content_type: str = "application/json"):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        if isinstance(body, str):
            body = body.encode("utf-8")
        connection.request("POST", path, body=body, headers={"Content-Type": content_type})
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            data = {"raw": raw.decode("utf-8", "replace")}
        return response.status, data

    def _multipart_body(self, filename: str, data: bytes):
        boundary = "----WebKitFormBoundaryTest"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")
        return body, f"multipart/form-data; boundary={boundary}"

    def test_upload_image_returns_local_url(self):
        body, content_type = self._multipart_body("test.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
        status, data = self._post("/api/upload", body, content_type)
        self.assertEqual(status, 200)
        self.assertTrue(data["url"].startswith("/uploads/"))
        self.assertEqual(data["name"], "test.png")

    def test_upload_rejects_missing_file_field(self):
        body, content_type = self._multipart_body("", b"")
        status, data = self._post("/api/upload", body, content_type)
        self.assertEqual(status, 400)
        self.assertIn("file", data.get("error", "").lower())

    def test_generate_from_title_returns_import_item(self):
        with patch.object(listing_builder, "build_listing", return_value=STUB_DRAFT) as builder:
            status, data = self._post(
                "/api/generate-from-title",
                json.dumps({"title": "加厚不锈钢收纳箱 30L", "price": 1299}),
            )
        self.assertEqual(status, 200)
        self.assertEqual(data["import_item"]["description_category_id"], 17027937)
        self.assertEqual(builder.call_args.kwargs["price"], 1299.0)

    def test_generate_from_title_requires_title(self):
        status, data = self._post("/api/generate-from-title", json.dumps({"images": []}))
        self.assertEqual(status, 400)
        self.assertIn("title", data.get("error", "").lower())

    def test_generate_from_title_rejects_bad_price(self):
        status, data = self._post(
            "/api/generate-from-title", json.dumps({"title": "收纳箱", "price": -5})
        )
        self.assertEqual(status, 400)
        self.assertIn("price", data.get("error", "").lower())


class ListingBuilderTests(unittest.TestCase):
    """Unit tests for the builder, with every collaborator stubbed."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self._tmp.name)
        (self.upload_dir / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

    def tearDown(self):
        self._tmp.cleanup()

    def _build(self, **overrides):
        patches = {
            "translate_zh_to_ru": "Ящик для хранения вещей из нержавеющей стали 30 л",
        }
        with patch.object(listing_builder.translator, "translate_zh_to_ru",
                          return_value=patches["translate_zh_to_ru"]), \
             patch.object(listing_builder.translator, "detect_language", return_value="ru"), \
             patch.object(listing_builder.category_resolver, "load_cached_tree", return_value=[{"x": 1}]), \
             patch.object(listing_builder.category_resolver, "resolve_category", return_value={
                 "matched": True,
                 "best": {"description_category_id": 17027937, "type_id": 97369,
                          "type_name": "Ящик для хранения",
                          "path": "Дом и сад/Хранение вещей/Ящик для хранения", "score": 0.8},
                 "candidates": [],
             }), \
             patch.object(listing_builder.category_resolver, "required_attributes",
                          return_value=[
                              {"id": 85, "name": "Бренд", "type": "String", "is_required": True},
                              {"id": 9048, "name": "Название модели", "type": "String", "is_required": True},
                              {"id": 8229, "name": "Тип", "type": "String", "is_required": True},
                              {"id": 4191, "name": "Аннотация", "type": "String"},
                              {"id": 23171, "name": "Теги", "type": "String"},
                              {"id": 11254, "name": "Rich-контент JSON", "type": "String"},
                          ]), \
             patch.object(listing_builder.category_resolver, "attribute_values",
                          return_value=[{"value": "Ящик для хранения"}]), \
             patch.object(listing_builder.image_pipeline, "is_pillow_available", return_value=False), \
             patch.object(listing_builder.image_pipeline, "optimize_image",
                          return_value=(b"optimised", {"optimized": False, "width": None, "height": None})), \
             patch.object(listing_builder.image_pipeline, "host_image",
                          return_value="https://cdn.example/a.jpg"), \
             patch.object(listing_builder.ozon_client, "sample_category_from_account", return_value={}):
            return listing_builder.build_listing(
                title_zh="加厚不锈钢收纳箱 30L",
                image_urls=overrides.get("images", ["/uploads/photo.jpg"]),
                upload_dir=self.upload_dir,
                price=1299,
                public_host="https://cdn.example",
            )

    def test_uses_resolved_category_not_account_template(self):
        result = self._build()
        item = result["import_item"]
        self.assertEqual(item["description_category_id"], 17027937)
        self.assertEqual(item["type_id"], 97369)

    def test_fills_required_and_valuable_optional_attributes(self):
        item = self._build()["import_item"]
        ids = {a["id"] for a in item["attributes"]}
        self.assertTrue({85, 9048, 8229, 4191, 23171, 11254}.issubset(ids))

    def test_offer_id_is_ascii(self):
        offer_id = self._build()["import_item"]["offer_id"]
        self.assertTrue(offer_id.isascii())
        self.assertTrue(offer_id)

    def test_name_is_russian_not_chinese(self):
        name = self._build()["import_item"]["name"]
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in name))

    def test_images_are_hosted_publicly(self):
        item = self._build()["import_item"]
        self.assertTrue(all(url.startswith("https://") for url in item["images"]))

    def test_missing_local_file_is_reported(self):
        result = self._build(images=["/uploads/does-not-exist.jpg"])
        self.assertTrue(any("找不到图片" in line for line in result["diagnostics"]))

    def test_placeholder_dimensions_are_flagged(self):
        result = self._build()
        self.assertTrue(any("占位默认值" in line for line in result["diagnostics"]))

    def test_hashtags_are_generated(self):
        draft = self._build()["draft"]
        self.assertTrue(draft["hashtags"].startswith("#"))

    def test_rich_content_is_valid_json(self):
        item = self._build()["import_item"]
        rich = next(a for a in item["attributes"] if a["id"] == 11254)
        payload = json.loads(rich["values"][0]["value"])
        self.assertEqual(payload["version"], 0.3)
        self.assertTrue(payload["content"])

    def test_rich_content_uses_official_widget_layout(self):
        """Ozon discards rich content that uses a ``params`` wrapper or a bare
        string body — product 6357082021 failed exactly this way."""
        item = self._build()["import_item"]
        rich = next(a for a in item["attributes"] if a["id"] == 11254)
        payload = json.loads(rich["values"][0]["value"])

        for widget in payload["content"]:
            self.assertNotIn("params", widget, "widget 字段必须直接挂在 widget 上")

        text_widget = payload["content"][0]
        self.assertEqual(text_widget["widgetName"], "raTextBlock")
        self.assertIsInstance(text_widget["text"]["content"], list)
        self.assertTrue(all(isinstance(l, str) for l in text_widget["text"]["content"]))
        self.assertIn("size", text_widget["text"])
        self.assertIn("color", text_widget["text"])

        showcases = [w for w in payload["content"] if w["widgetName"] == "raShowcase"]
        self.assertTrue(showcases)
        block = showcases[0]["blocks"][0]
        self.assertTrue(block["img"]["src"].startswith("https://"))
        self.assertIn("srcMobile", block["img"])
        self.assertIn("widthMobile", block["img"])

    def test_hashtags_drop_russian_stopwords_and_units(self):
        tags = self._build()["draft"]["hashtags"].split()
        self.assertTrue(tags)
        for noise in ("#для", "#из", "#с", "#и", "#л", "#30"):
            self.assertNotIn(noise, tags)


if __name__ == "__main__":
    unittest.main()
