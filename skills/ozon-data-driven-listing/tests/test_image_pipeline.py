"""image_pipeline 的离线测试（全部不发真实网络请求）。

覆盖：优化规则（正方形/短边、放大小图、不放大大图、去透明、坏图报错、Pillow 缺失降级）
以及公网托管（transport 注入、非 JSON、未配置 host）。
"""

from __future__ import annotations

import io
import json
import os
import unittest
from unittest.mock import patch

from PIL import Image

from app import image_pipeline as ip


def _make_png(w: int, h: int, rgba: bool = False) -> bytes:
    """用 Pillow 动态生成测试图，避免引入外部文件。"""
    mode = "RGBA" if rgba else "RGB"
    color = (120, 200, 80, 128) if rgba else (120, 200, 80)
    img = Image.new(mode, (w, h), color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _make_jpeg(w: int, h: int) -> bytes:
    img = Image.new("RGB", (w, h), (30, 90, 200))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def _open(bytes_data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(bytes_data))


class OptimizeTests(unittest.TestCase):
    def test_output_is_jpeg_and_square(self):
        png = _make_png(800, 600)
        jpg = _make_jpeg(2000, 1200)
        for raw in (png, jpg):
            out, meta = ip.optimize_image(raw, size=64)
            self.assertEqual(out[:2], b"\xff\xd8", "输出应为 JPEG（魔数 ff d8）")
            img = _open(out)
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(img.size, (64, 64), "输出必须恒为 size×size 正方形")
            self.assertTrue(meta["optimized"])
            self.assertEqual(meta["width"], 64)
            self.assertEqual(meta["height"], 64)
            self.assertEqual(meta["format"], "JPEG")

    def test_small_image_is_upscaled_to_size(self):
        # 400x300 的原图在 size=1024 时长边被放大到 1024 -> 输出 1024x1024
        raw = _make_png(400, 300)
        out, meta = ip.optimize_image(raw, size=1024)
        self.assertEqual(_open(out).size, (1024, 1024))
        self.assertEqual((meta["width"], meta["height"]), (1024, 1024))
        # 原图长边只有 400，输出 1024 说明确实被放大了
        self.assertEqual(meta["original_width"], 400)
        self.assertEqual(meta["original_height"], 300)

    def test_large_image_never_upscaled(self):
        # 2000x1200 原图，size=64：长边被缩到 64（只缩小、不放大），输出恒 64x64
        raw = _make_jpeg(2000, 1200)
        out, meta = ip.optimize_image(raw, size=64)
        self.assertEqual(_open(out).size, (64, 64))
        # size 比原图小，必然只缩小不放大
        self.assertLessEqual(meta["width"], 2000)

    def test_empty_bytes_raises(self):
        with self.assertRaises(ValueError):
            ip.optimize_image(b"")

    def test_corrupt_bytes_raises(self):
        with self.assertRaisesRegex(ValueError, "无法识别图片"):
            ip.optimize_image(b"\x00\x01\x02not-an-image")

    def test_is_pillow_available_true(self):
        self.assertTrue(ip.is_pillow_available())

    def test_rgba_transparency_removed(self):
        raw = _make_png(300, 200, rgba=True)
        out, _ = ip.optimize_image(raw, size=64)
        img = _open(out)
        self.assertEqual(img.mode, "RGB", "透明 PNG 优化后应无 alpha 通道")
        self.assertNotIn("transparency", img.info)


class PillowUnavailableTests(unittest.TestCase):
    def test_fallback_returns_original(self):
        raw = b"\x89PNG-placeholder-bytes"
        with patch.object(ip, "is_pillow_available", return_value=False):
            with patch.object(ip, "_PILLOW_AVAILABLE", False):
                out, meta = ip.optimize_image(raw)
        self.assertIs(out, raw, "Pillow 不可用时必须原样返回")
        self.assertFalse(meta["optimized"])
        self.assertEqual(meta["width"], None)
        self.assertIn("未安装 Pillow", meta["note"])


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body


class HostImageTests(unittest.TestCase):
    def _fake_transport(self, captured: dict, payload: dict):
        def transport(request, timeout):
            captured["url"] = request.full_url
            headers = {k.lower(): v for k, v in request.header_items()}
            captured["content_type"] = headers.get("content-type")
            captured["user_agent"] = headers.get("user-agent")
            captured["data"] = request.data
            captured["timeout"] = timeout
            return FakeResponse(json.dumps(payload).encode("utf-8"))

        return transport

    def test_host_image_uses_transport_and_returns_url(self):
        raw = _make_jpeg(800, 600)
        captured: dict = {}
        transport = self._fake_transport(
            captured, {"url": "/uploads/abc.jpg", "name": "image.jpg", "size": len(raw)}
        )
        host = "https://example.com"
        result = ip.host_image(raw, filename="image.jpg", host=host, transport=transport)

        self.assertEqual(captured["url"], host + "/api/upload")
        self.assertTrue(
            captured["content_type"].startswith("multipart/form-data; boundary="),
            captured["content_type"],
        )
        self.assertEqual(captured["user_agent"], "OzonWorkbench/1.0")
        self.assertIn(b"file", captured["data"])
        self.assertIn(raw, captured["data"])
        self.assertEqual(result, host + "/uploads/abc.jpg")

    def test_host_image_no_host_raises(self):
        raw = _make_jpeg(100, 100)
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "未配置 PUBLIC_IMAGE_HOST"):
                ip.host_image(raw, host=None)

    def test_host_image_non_json_raises(self):
        raw = _make_jpeg(100, 100)
        captured: dict = {}

        def transport(request, timeout):
            captured["called"] = True
            return FakeResponse(b"not json at all")

        with self.assertRaises(RuntimeError):
            ip.host_image(raw, host="https://example.com", transport=transport)
        self.assertTrue(captured["called"])

    def test_host_image_missing_url_raises(self):
        raw = _make_jpeg(100, 100)

        def transport(request, timeout):
            return FakeResponse(json.dumps({"name": "x"}).encode("utf-8"))

        with self.assertRaises(RuntimeError):
            ip.host_image(raw, host="https://example.com", transport=transport)


if __name__ == "__main__":
    unittest.main()
