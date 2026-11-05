"""translator 模块的单元测试（全部不发真实网络请求）。

通过 ``transport`` 注入假响应来覆盖：空文本、俄语直通、中文翻译、超长分块、
各类失败回退、批量顺序、缓存命中。
"""

import io
import json
import unittest

from app.translator import (
    detect_language,
    is_configured,
    translate_many,
    translate_zh_to_ru,
    _cached_translate,
)


class _FakeResponse:
    """具备 .read() / .close() 的假响应，模拟 urllib 返回的响应对象。"""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def close(self):
        return None


class TranslatorTests(unittest.TestCase):
    def setUp(self):
        # 每个用例前清空缓存，避免跨用例命中导致 transport 调用次数断言失真。
        _cached_translate.cache_clear()

    # ---- 基本判定 ----
    def test_detect_language_chinese(self):
        self.assertEqual(detect_language("加厚不锈钢收纳箱"), "zh")

    def test_detect_language_russian(self):
        self.assertEqual(detect_language("Ящик для хранения"), "ru")

    def test_detect_language_latin(self):
        self.assertEqual(detect_language("Stainless box 30L"), "latin")

    def test_is_configured_always_true(self):
        self.assertTrue(is_configured())

    # ---- 1. 空文本：原样返回且不调用 transport ----
    def test_empty_text_returns_as_is(self):
        calls = []

        def transport(request, timeout):
            calls.append(request)
            raise AssertionError("不应调用 transport")

        for value in ("", "   ", "\t\n"):
            self.assertEqual(translate_zh_to_ru(value, transport=transport), value)
        self.assertEqual(calls, [])

    # ---- 2. 俄语输入：不调用 transport ----
    def test_russian_input_not_translated(self):
        calls = []

        def transport(request, timeout):
            calls.append(request)
            raise AssertionError("不应调用 transport")

        text = "Ящик для хранения из нержавеющей стали 30L"
        self.assertEqual(translate_zh_to_ru(text, transport=transport), text)
        self.assertEqual(calls, [])

    # ---- 3. 中文输入：调用 transport 且返回翻译 ----
    def test_chinese_input_translated(self):
        calls = []

        def transport(request, timeout):
            calls.append(request)
            return _FakeResponse({
                "responseData": {"translatedText": "Ящик для хранения 30L"},
                "responseStatus": 200,
            })

        result = translate_zh_to_ru("加厚不锈钢收纳箱 30L", transport=transport)
        self.assertEqual(result, "Ящик для хранения 30L")
        self.assertEqual(len(calls), 1)

    # ---- 4. 超长中文（>450 字符）：transport 被多次调用（分块） ----
    def test_long_text_is_chunked(self):
        calls = []

        def transport(request, timeout):
            calls.append(request)
            return _FakeResponse({
                "responseData": {"translatedText": "перевод"},
                "responseStatus": 200,
            })

        long_text = "中文商品标题示例 " * 120  # 约 8*120 = 960 字符，超 450
        translate_zh_to_ru(long_text, transport=transport)
        self.assertGreater(len(calls), 1)

    # ---- 5. HTTP 错误 / 超时：返回原文不抛异常 ----
    def test_http_error_returns_original(self):
        def transport(request, timeout):
            raise TimeoutError("模拟超时")

        text = "独特短语超时测试不抛异常"
        self.assertEqual(translate_zh_to_ru(text, transport=transport), text)

    def test_network_error_returns_original(self):
        import urllib.error

        def transport(request, timeout):
            raise urllib.error.URLError("模拟网络错误")

        text = "独特短语网络错误测试不抛异常"
        self.assertEqual(translate_zh_to_ru(text, transport=transport), text)

    # ---- 6. responseStatus 非 200：返回原文 ----
    def test_non_200_status_returns_original(self):
        calls = []

        def transport(request, timeout):
            calls.append(request)
            return _FakeResponse({
                "responseData": {"translatedText": "不应出现"},
                "responseStatus": 401,
            })

        text = "独特短语状态错误返回原文"
        self.assertEqual(translate_zh_to_ru(text, transport=transport), text)
        self.assertEqual(len(calls), 1)

    # ---- 6b. 占位文本（与原文相同且含中文）：返回原文 ----
    def test_placeholder_same_as_source_returns_original(self):
        def transport(request, timeout):
            return _FakeResponse({
                "responseData": {"translatedText": "独特短语占位返回原文"},
                "responseStatus": 200,
            })

        text = "独特短语占位返回原文"
        self.assertEqual(translate_zh_to_ru(text, transport=transport), text)

    # ---- 7. translate_many 保持顺序与长度一致 ----
    def test_translate_many_preserves_order_and_length(self):
        def transport(request, timeout):
            return _FakeResponse({
                "responseData": {"translatedText": "Р"},
                "responseStatus": 200,
            })

        inputs = ["标题一", "Ящик для хранения", "标题三", "Stainless box"]
        outputs = translate_many(inputs, transport=transport)
        self.assertEqual(len(outputs), len(inputs))
        # 俄/拉丁文本应原样保留，中文应被翻译。
        self.assertEqual(outputs[0], "Р")
        self.assertEqual(outputs[1], "Ящик для хранения")
        self.assertEqual(outputs[2], "Р")
        self.assertEqual(outputs[3], "Stainless box")

    # ---- 8. 缓存生效：同一文本调用两次，transport 只被调用一次 ----
    def test_cache_avoids_repeat_request(self):
        calls = []

        def transport(request, timeout):
            calls.append(request)
            return _FakeResponse({
                "responseData": {"translatedText": "Закешировано"},
                "responseStatus": 200,
            })

        text = "唯一用于缓存测试的短语不重复请求"
        first = translate_zh_to_ru(text, transport=transport)
        second = translate_zh_to_ru(text, transport=transport)
        self.assertEqual(first, "Закешировано")
        self.assertEqual(second, "Закешировано")
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
