import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from app.ozon_client import (
    OzonConfigurationError,
    OzonError,
    base_url,
    build_import_payload,
    channel_status,
    credentials,
    import_status,
    list_products,
    publish,
    validate_items,
)

ITEM = {
    "offer_id": "SKU-1",
    "name": "Пластиковый контейнер 30 л",
    "price": 899,
    "currency_code": "RUB",
    "vat": "0",
    "description_category_id": 17028729,
    "type_id": 92619,
    "images": ["https://cdn.example/main.png"],
}


def transport_recorder(response, captured):
    def send(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data)
        return _FakeResponse(response)

    return send


def header(captured, name):
    """Field-name lookup that ignores casing, as HTTP requires."""
    for key, value in captured["headers"].items():
        if key.lower() == name.lower():
            return value
    return None


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ConfigurationTests(unittest.TestCase):
    def test_missing_credentials_raise(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(OzonConfigurationError, "OZON_CLIENT_ID"):
                credentials()

    def test_partial_credentials_raise(self):
        with patch.dict("os.environ", {"OZON_CLIENT_ID": "1"}, clear=True):
            with self.assertRaises(OzonConfigurationError):
                credentials()

    def test_status_never_exposes_credentials(self):
        env = {"OZON_CLIENT_ID": "cid-secret", "OZON_API_KEY": "key-secret"}
        with patch.dict("os.environ", env, clear=True):
            dumped = json.dumps(channel_status(), ensure_ascii=False)
            configured = channel_status()["configured"]
        self.assertNotIn("cid-secret", dumped)
        self.assertNotIn("key-secret", dumped)
        self.assertTrue(configured)

    def test_base_url_can_be_overridden(self):
        with patch.dict("os.environ", {"OZON_API_BASE": "https://gateway.local/"}, clear=True):
            self.assertEqual(base_url(), "https://gateway.local")


class ValidationTests(unittest.TestCase):
    def test_empty_items_are_rejected(self):
        self.assertTrue(validate_items([]))

    def test_missing_required_field_is_reported(self):
        broken = {k: v for k, v in ITEM.items() if k != "vat"}
        self.assertTrue(any("vat" in item for item in validate_items([broken])))

    def test_non_positive_price_is_rejected(self):
        self.assertTrue(validate_items([{**ITEM, "price": 0}]))

    def test_missing_category_is_rejected(self):
        self.assertTrue(any("description_category_id" in item for item in validate_items([{k: v for k, v in ITEM.items() if k != "description_category_id"}])))

    def test_missing_type_is_rejected(self):
        self.assertTrue(any("type_id" in item for item in validate_items([{k: v for k, v in ITEM.items() if k != "type_id"}])))

    def test_non_http_images_are_rejected(self):
        self.assertTrue(any("images" in item for item in validate_items([{**ITEM, "images": ["/uploads/local.jpg"]}])))

    def test_valid_item_passes(self):
        self.assertEqual(validate_items([ITEM]), [])

    def test_price_is_converted_to_string_in_payload(self):
        payload = build_import_payload([ITEM])
        self.assertEqual(payload["items"][0]["price"], "899")


class PublishGateTests(unittest.TestCase):
    def test_preview_does_not_touch_the_network(self):
        captured = {}
        env = {"OZON_CLIENT_ID": "cid", "OZON_API_KEY": "key"}
        with patch.dict("os.environ", env, clear=True):
            result = publish([ITEM], transport=transport_recorder({}, captured))
        self.assertFalse(result["submitted"])
        self.assertTrue(result["requires_approval"])
        self.assertEqual(captured, {})

    def test_preview_shows_exact_changes(self):
        with patch.dict("os.environ", {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            result = publish([ITEM])
        self.assertEqual(result["item_count"], 1)
        self.assertEqual(result["changes"][0]["offer_id"], "SKU-1")
        self.assertEqual(result["payload"], build_import_payload([ITEM]))

    def test_confirm_submits_and_returns_task_id(self):
        captured = {}
        env = {"OZON_CLIENT_ID": "cid", "OZON_API_KEY": "key"}
        with patch.dict("os.environ", env, clear=True):
            result = publish(
                [ITEM], confirm=True,
                transport=transport_recorder({"result": {"task_id": 4242}}, captured),
            )
        self.assertTrue(result["submitted"])
        self.assertEqual(result["task_id"], 4242)
        self.assertTrue(captured["url"].endswith("/v3/product/import"))
        self.assertEqual(header(captured, "Client-Id"), "cid")
        self.assertEqual(header(captured, "Api-Key"), "key")

    def test_headers_keep_documented_casing(self):
        captured = {}
        env = {"OZON_CLIENT_ID": "cid", "OZON_API_KEY": "key"}
        with patch.dict("os.environ", env, clear=True):
            publish([ITEM], confirm=True, transport=transport_recorder({"result": {}}, captured))
        self.assertIn("Client-Id", captured["headers"])
        self.assertIn("Api-Key", captured["headers"])
        self.assertIn("Content-Type", captured["headers"])

    def test_credentials_stay_in_headers_not_body(self):
        captured = {}
        env = {"OZON_CLIENT_ID": "cid", "OZON_API_KEY": "key"}
        with patch.dict("os.environ", env, clear=True):
            publish([ITEM], confirm=True, transport=transport_recorder({"result": {}}, captured))
        self.assertNotIn("key", json.dumps(captured["body"], ensure_ascii=False))

    def test_invalid_items_block_even_with_confirm(self):
        with patch.dict("os.environ", {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            with self.assertRaises(OzonError):
                publish([{**ITEM, "offer_id": ""}], confirm=True)


class ReadOnlyCallTests(unittest.TestCase):
    def test_import_status_validates_task_id(self):
        with patch.dict("os.environ", {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            with self.assertRaisesRegex(OzonError, "task_id"):
                import_status(0)

    def test_import_status_calls_expected_endpoint(self):
        captured = {}
        with patch.dict("os.environ", {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            import_status(7, transport=transport_recorder({"result": {}}, captured))
        self.assertTrue(captured["url"].endswith("/v1/product/import/info"))
        self.assertEqual(captured["body"]["task_id"], 7)

    def test_list_products_bounds_limit(self):
        with patch.dict("os.environ", {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            with self.assertRaisesRegex(OzonError, "limit"):
                list_products(limit=5000)


class ErrorHandlingTests(unittest.TestCase):
    def test_http_error_is_wrapped(self):
        def boom(request, timeout):
            raise HTTPError(request.full_url, 403, "Forbidden", {}, None)

        with patch.dict("os.environ", {"OZON_CLIENT_ID": "c", "OZON_API_KEY": "k"}, clear=True):
            with self.assertRaisesRegex(OzonError, "HTTP 403"):
                publish([ITEM], confirm=True, transport=boom)


if __name__ == "__main__":
    unittest.main()
