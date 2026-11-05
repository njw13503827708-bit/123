import json
import unittest
from unittest.mock import patch

from app.model_providers import (
    ConfigurationError,
    PROVIDERS,
    build_image_request,
    build_text_request,
    extract_image,
    extract_text,
    post_json,
    provider_status,
    resolve_provider,
    task_routing,
)


class RoutingTests(unittest.TestCase):
    def test_copywriting_defaults_to_openai_when_key_present(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-test"}, clear=True):
            self.assertEqual(resolve_provider("copywriting").key, "openai")

    def test_simple_task_prefers_free_provider(self):
        env = {"OPENAI_API_KEY": "sk-test", "SILICONFLOW_API_KEY": "sf-test"}
        with patch.dict("os.environ", env, clear=True):
            self.assertEqual(resolve_provider("simple").key, "siliconflow")

    def test_simple_task_falls_through_free_providers(self):
        with patch.dict("os.environ", {"ZHIPU_API_KEY": "z"}, clear=True):
            self.assertEqual(resolve_provider("simple").key, "zhipu")

    def test_local_runtime_is_never_auto_selected(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-test"}, clear=True):
            self.assertNotEqual(resolve_provider("simple").key, "ollama")

    def test_local_runtime_can_be_chosen_explicitly(self):
        with patch.dict("os.environ", {"PROVIDER_SIMPLE": "ollama"}, clear=True):
            self.assertEqual(resolve_provider("simple").key, "ollama")

    def test_missing_key_names_the_expected_variable(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ConfigurationError, "OPENAI_API_KEY"):
                resolve_provider("copywriting")

    def test_unknown_override_is_rejected(self):
        with patch.dict("os.environ", {"PROVIDER_SIMPLE": "nope"}, clear=True):
            with self.assertRaisesRegex(ConfigurationError, "unknown provider"):
                resolve_provider("simple")

    def test_unknown_task_is_rejected(self):
        with self.assertRaisesRegex(ConfigurationError, "unknown task"):
            resolve_provider("telepathy")

    def test_base_url_can_be_overridden(self):
        with patch.dict("os.environ", {"OPENAI_BASE_URL": "https://gateway.local/v1/"}, clear=True):
            self.assertEqual(PROVIDERS["openai"].host(), "gateway.local")

    def test_model_override_is_honoured(self):
        with patch.dict("os.environ", {"SILICONFLOW_MODEL": "Qwen/Qwen2.5-14B-Instruct"}, clear=True):
            self.assertEqual(PROVIDERS["siliconflow"].model(), "Qwen/Qwen2.5-14B-Instruct")


class RequestBuildingTests(unittest.TestCase):
    def test_responses_style_uses_input(self):
        url, body = build_text_request(PROVIDERS["openai"], "hello")
        self.assertTrue(url.endswith("/responses"))
        self.assertEqual(body["input"], "hello")
        self.assertNotIn("messages", body)

    def test_responses_style_puts_images_in_content_parts(self):
        _, body = build_text_request(PROVIDERS["openai"], "hello", images=["data:image/png;base64,AAA"])
        content = body["input"][0]["content"]
        self.assertEqual(content[0]["type"], "input_text")
        self.assertEqual(content[1]["image_url"], "data:image/png;base64,AAA")

    def test_chat_style_uses_messages_and_json_mode(self):
        url, body = build_text_request(PROVIDERS["siliconflow"], "hello")
        self.assertTrue(url.endswith("/chat/completions"))
        self.assertEqual(body["messages"][0]["content"], "hello")
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_chat_style_can_disable_json_mode(self):
        _, body = build_text_request(PROVIDERS["siliconflow"], "hello", json_mode=False)
        self.assertNotIn("response_format", body)

    def test_chat_style_wraps_images_as_image_url_parts(self):
        _, body = build_text_request(PROVIDERS["zhipu"], "hi", images=["data:image/jpeg;base64,BBB"])
        content = body["messages"][0]["content"]
        self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64,BBB")

    def test_image_request_requires_image_capability(self):
        with self.assertRaisesRegex(ConfigurationError, "不支持图片生成"):
            build_image_request(PROVIDERS["siliconflow"], "prompt", [])

    def test_image_request_uses_generation_tool(self):
        _, body = build_image_request(PROVIDERS["openai"], "prompt", ["data:image/png;base64,AAA"])
        self.assertEqual(body["tools"][0]["type"], "image_generation")


class ResponseParsingTests(unittest.TestCase):
    def test_extract_text_from_responses(self):
        response = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}]}
        self.assertEqual(extract_text(PROVIDERS["openai"], response), "ok")

    def test_extract_text_from_chat_completions(self):
        response = {"choices": [{"message": {"content": "ok"}}]}
        self.assertEqual(extract_text(PROVIDERS["zhipu"], response), "ok")

    def test_missing_text_raises(self):
        with self.assertRaises(RuntimeError):
            extract_text(PROVIDERS["openai"], {"output": []})

    def test_extract_image(self):
        response = {"output": [{"type": "image_generation_call", "result": "QUJD"}]}
        self.assertEqual(extract_image(response), "data:image/png;base64,QUJD")

    def test_missing_image_raises(self):
        with self.assertRaises(RuntimeError):
            extract_image({"output": []})


class SecurityTests(unittest.TestCase):
    def test_status_never_exposes_keys(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-never-return-this"}, clear=True):
            dumped = json.dumps(provider_status(), ensure_ascii=False)
            self.assertNotIn("sk-never-return-this", dumped)

    def test_routing_never_exposes_keys(self):
        with patch.dict("os.environ", {"ZHIPU_API_KEY": "secret-z"}, clear=True):
            self.assertNotIn("secret-z", json.dumps(task_routing(), ensure_ascii=False))

    def test_post_json_sends_key_only_as_header(self):
        captured = {}

        def transport(request, timeout):
            captured["headers"] = dict(request.header_items())
            captured["body"] = json.loads(request.data)
            raise RuntimeError("stop")

        with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-hdr"}, clear=True):
            with self.assertRaises(RuntimeError):
                post_json("https://example.test", {"a": 1}, PROVIDERS["openai"], transport)
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-hdr")
        self.assertNotIn("sk-hdr", json.dumps(captured["body"]))

    def test_keyless_provider_sends_no_auth_header(self):
        captured = {}

        def transport(request, timeout):
            captured["headers"] = dict(request.header_items())
            raise RuntimeError("stop")

        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(RuntimeError):
                post_json("https://example.test", {"a": 1}, PROVIDERS["ollama"], transport)
        self.assertNotIn("Authorization", captured["headers"])


if __name__ == "__main__":
    unittest.main()
