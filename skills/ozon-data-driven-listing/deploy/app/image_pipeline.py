"""图片优化 + 公网托管管线（Ozon 跨境上架工作台）。

Ozon 只接受「公网可下载的 http(s) 直链」作为主图，且主图建议正方形、短边 ≥ 1024px。
本模块负责两件事：

1) ``optimize_image`` / ``optimize_many`` —— 把卖家上传的、尺寸不规整、可能带背景的手机图，
   处理成符合 Ozon 规范的正方形 JPEG（铺白底去透明、等比缩放、LANCZOS 重采样）。
2) ``host_image`` / ``host_many`` —— 把优化后的图片字节 POST 到公网实例的 ``/api/upload``，
   拿回可下载的公网直链（Ozon 否则会拒收本地路径）。

Pillow 是**可选依赖**：导入本模块时若 ``from PIL import Image`` 失败，模块仍然可以导入，
此时 ``optimize_image`` 直接原样返回输入字节并在元信息里标注 ``optimized=False``，不会崩溃。
"""

from __future__ import annotations

import json
import os
import uuid
import urllib.request
from typing import Any, Callable, Optional

try:  # Pillow 可选：缺它时整条优化链路退化为「原样透传」
    from PIL import Image

    _PILLOW_AVAILABLE = True
except Exception:  # noqa: BLE001 - 任何导入失败都视为不可用
    Image = None  # type: ignore[assignment]
    _PILLOW_AVAILABLE = False


def is_pillow_available() -> bool:
    """返回当前运行时是否可用 Pillow。"""
    return _PILLOW_AVAILABLE


def public_host() -> Optional[str]:
    """返回公网托管基址，读 ``PUBLIC_IMAGE_HOST`` 环境变量（如 https://xxx.app.workbuddy.host）。

    未设置时返回 ``None``。
    """
    value = os.getenv("PUBLIC_IMAGE_HOST", "").strip()
    return value or None


# --------------------------------------------------------------------------- #
# 优化
# --------------------------------------------------------------------------- #

# 优化不变式（docstring 同时声明，测试据此断言）：
#   1. 读入图片字节 -> 若有透明通道，先与白底合成 -> 转 RGB。
#   2. 以高质量重采样（Image.LANCZOS）等比缩放，**使图片长边恰好等于 ``size``**
#      （即整张图完整放入 ``size × size`` 画布）。因此：
#        - 原图长边 < size（小图）会被放大，从而满足 Ozon「短边 ≥ 1024」的门槛；
#        - 原图长边 ≥ size 时只会缩小、**绝不放大**，避免糊图。
#   3. 居中贴到 ``size × size`` 的纯白正方形画布上。
#   4. 输出恒为 ``size × size`` 的正方形 JPEG（quality=92、optimize=True、progressive=True）。
#   即：输出永远是 size×size 正方形，原图短边 ≥ size 时不会比原图更大。


def optimize_image(
    data: bytes,
    *,
    size: int = 1200,
    quality: int = 92,
    background: tuple[int, int, int] = (255, 255, 255),
) -> tuple[bytes, dict]:
    """优化单张图片，返回 ``(优化后的字节, 元信息 dict)``。

    元信息至少包含：``optimized`` / ``width`` / ``height`` / ``original_width`` /
    ``original_height`` / ``format`` / ``note``。

    异常：
        - 输入为空 bytes -> ``ValueError``。
        - 输入不是有效图片（字节损坏）-> ``ValueError``（消息含「无法识别图片」）。
        - Pillow 不可用时：不抛异常，原样返回 ``data``，元信息 ``optimized=False``。
    """
    if not _PILLOW_AVAILABLE or Image is None:
        return data, {
            "optimized": False,
            "width": None,
            "height": None,
            "original_width": None,
            "original_height": None,
            "format": None,
            "note": "未安装 Pillow，已跳过优化",
        }

    if not data:
        raise ValueError("图片字节为空，无法优化")

    try:
        img = Image.open(__import__("io").BytesIO(data))
        img.load()  # 触发实际解码，损坏字节在此抛出
        orig_w, orig_h = img.size
        fmt = (img.format or "JPEG").upper()
    except Exception as exc:  # noqa: BLE001 - Pillow 各种解码错误统一视为无法识别
        raise ValueError(f"无法识别图片：{exc}") from exc

    # 透明通道 -> 先铺白底合成；随后统一转 RGB
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        base = Image.new("RGB", img.size, background)
        if img.mode == "P":
            img = img.convert("RGBA")
        base.paste(img, mask=img.split()[-1])
        img = base
    else:
        img = img.convert("RGB")

    w, h = img.size
    if w <= 0 or h <= 0:
        raise ValueError("无法识别图片：尺寸为空")

    # 等比缩放，使长边 == size（小图放大以满足 Ozon 短边门槛，大图只缩小不放大）
    scale = size / max(w, h)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    img = img.resize((new_w, new_h), Image.LANCZOS)

    # 居中贴到 size×size 白底正方形画布
    canvas = Image.new("RGB", (size, size), background)
    offset = ((size - new_w) // 2, (size - new_h) // 2)
    canvas.paste(img, offset)

    buffer = __import__("io").BytesIO()
    canvas.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
    out = buffer.getvalue()

    return out, {
        "optimized": True,
        "width": size,
        "height": size,
        "original_width": orig_w,
        "original_height": orig_h,
        "format": "JPEG",
        "note": f"已缩放到 {size}x{size} 正方形 JPEG（quality={quality}）",
    }


def optimize_many(images: list[bytes], **kwargs: Any) -> list[tuple[bytes, dict]]:
    """批量优化，返回与输入等长的 ``(字节, 元信息)`` 列表。"""
    return [optimize_image(img, **kwargs) for img in images]


# --------------------------------------------------------------------------- #
# 公网托管
# --------------------------------------------------------------------------- #

# 与 app/server.py 中 ``_parse_multipart`` 对称：手写 multipart/form-data body，
# 字段名固定为 ``file``，接口返回 {"url": "/uploads/xxx.jpg", ...}，最终 URL = host + url。

_USER_AGENT = "OzonWorkbench/1.0"
_UPLOAD_PATH = "/api/upload"


def _build_multipart(data: bytes, filename: str, content_type: str, boundary: str) -> bytes:
    """构造与 server._parse_multipart 兼容的 multipart/form-data 请求体。"""
    preamble = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    # 末尾一个 CRLF 会被服务端解析时剥掉，正好保留原始文件字节
    return preamble + data + b"\r\n--" + boundary.encode("ascii") + b"--\r\n"


def host_image(
    data: bytes,
    *,
    filename: str = "image.jpg",
    host: Optional[str] = None,
    timeout: int = 30,
    transport: Optional[Callable[[Any, int], Any]] = None,
) -> str:
    """把单张图片 POST 到 ``{host}/api/upload``，返回公网绝对 URL（host + 返回的 url）。

    - ``host`` 为 None 时取 ``public_host()``；仍为空则抛
      ``RuntimeError("未配置 PUBLIC_IMAGE_HOST，无法托管图片")``。
    - ``transport`` 可注入（签名 ``transport(request, timeout)``）以便离线测试。
    - 响应不是 JSON 或缺少 ``url`` 字段 -> ``RuntimeError``。
    """
    host = host or public_host()
    if not host:
        raise RuntimeError("未配置 PUBLIC_IMAGE_HOST，无法托管图片")
    host = host.rstrip("/")
    url = host + _UPLOAD_PATH

    boundary = uuid.uuid4().hex
    content_type = f"multipart/form-data; boundary={boundary}"
    body = _build_multipart(data, filename, "image/jpeg", boundary)

    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", content_type)
    request.add_header("User-Agent", _USER_AGENT)

    try:
        if transport is not None:
            response = transport(request, timeout)
        else:
            response = urllib.request.urlopen(request, timeout=timeout)
        raw = response.read()
    except Exception as exc:  # noqa: BLE001 - 网络/传输层任意错误都归为托管失败
        raise RuntimeError(f"图片托管请求失败：{exc}") from exc

    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        raise RuntimeError("图片托管接口未返回有效 JSON")

    if not isinstance(payload, dict) or "url" not in payload:
        raise RuntimeError("图片托管接口返回缺少 url 字段")

    return host + str(payload["url"])


def host_many(
    images: list[bytes],
    *,
    host: Optional[str] = None,
    **kwargs: Any,
) -> list[str]:
    """批量托管，返回与输入等长的公网 URL 列表。任一失败即抛 RuntimeError。"""
    return [host_image(img, host=host, **kwargs) for img in images]
