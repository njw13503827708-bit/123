"""Local, loopback-only web server for the Ozon workbench."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
import sys

mimetypes.add_type("image/webp", ".webp")

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
STATIC = Path(__file__).resolve().parent / "static"
UPLOAD_DIR = ROOT / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT))

from calculate_profit import calculate_scenarios  # noqa: E402
from score_opportunity import score_candidate  # noqa: E402
from validate_evidence import validate_document  # noqa: E402

from app.model_providers import (  # noqa: E402
    ConfigurationError,
    PROVIDERS,
    SIMPLE_TASKS,
    build_image_request,
    build_text_request,
    extract_image,
    extract_text,
    generate_text,
    post_json,
    provider_status,
    resolve_provider,
    task_routing,
)
from app import fallback_generator  # noqa: E402
from app import copy_prompt  # noqa: E402
from app import listing_builder  # noqa: E402
from app import ozon_client  # noqa: E402
from scripts.build_listing_package import build_package  # noqa: E402
from scripts.diagnose_listing import diagnose  # noqa: E402
from scripts.scan_market import scan_market  # noqa: E402


MAX_BODY = 10 * 1024 * 1024
MAX_UPLOAD = 20 * 1024 * 1024
MARKETS = {"RU", "KZ", "BY", "KG"}
FALLBACK_IMAGE = "https://via.placeholder.com/1024x1024.png?text=Product+Image"

# Public host that serves /uploads/<name> so Ozon can download the images.
# Override with PUBLIC_IMAGE_HOST when the deployment changes.
DEFAULT_PUBLIC_HOST = "https://ozon-listing-workbench-87226.app.workbuddy.host"


def _safe_filename(name: str) -> str:
    """Sanitize an uploaded file name while keeping the extension."""
    name = os.path.basename(name.replace("\\", "/"))
    stem = Path(name).stem
    suffix = Path(name).suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        suffix = ".bin"
    clean = "".join(c for c in stem if c.isalnum() or c in "._-").strip(".") or "upload"
    return f"{clean}-{secrets.token_hex(4)}{suffix}"


def _parse_multipart(body: bytes, content_type: str) -> dict[str, tuple[str | None, bytes]]:
    """Minimal RFC-7578 multipart/form-data parser using only stdlib."""
    parts: dict[str, tuple[str | None, bytes]] = {}
    if "boundary=" not in content_type:
        return parts
    boundary = content_type.split("boundary=", 1)[1].split(";", 1)[0].strip('"')
    delimiter = ("--" + boundary).encode()
    raw_segments = body.split(delimiter)
    for segment in raw_segments[1:]:
        segment = segment.lstrip(b"\r\n")
        if segment == b"--\r\n" or not segment:
            continue
        try:
            head, data = segment.split(b"\r\n\r\n", 1)
        except ValueError:
            continue
        headers = head.decode("utf-8", "replace").split("\r\n")
        disposition = next((h for h in headers if h.lower().startswith("content-disposition:")), "")
        name = None
        filename = None
        for token in disposition.split(";"):
            token = token.strip()
            if token.startswith("name="):
                name = token[5:].strip('"')
            elif token.startswith("filename="):
                filename = token[9:].strip('"')
        if name is not None:
            if data.endswith(b"\r\n"):
                data = data[:-2]
            parts[name] = (filename, data)
    return parts


def _upload_file(part: tuple[str | None, bytes]) -> dict[str, Any]:
    filename, data = part
    if not filename:
        raise ValueError("file part missing filename")
    if not data:
        raise ValueError("empty file")
    if len(data) > MAX_UPLOAD:
        raise ValueError("file exceeds 20 MiB")
    safe = _safe_filename(filename)
    path = UPLOAD_DIR / safe
    path.write_bytes(data)
    return {"url": f"/uploads/{safe}", "name": filename, "size": len(data)}


def _public_image_urls(urls: list[str]) -> list[str]:
    """Ozon can only download public http(s) URLs; local uploads are for preview."""
    public = [url for url in urls if url.startswith(("http://", "https://")) and not url.startswith("http://127.") and not url.startswith("https://127.")]
    return public if public else [FALLBACK_IMAGE]


def _sample_account_defaults() -> dict[str, Any]:
    """Best-effort defaults from the seller's own account."""
    try:
        return ozon_client.sample_category_from_account()
    except Exception:
        return {}


def openai_config() -> dict[str, Any]:
    """Channel status for the UI. Never exposes any key itself."""
    return {
        "openai_configured": PROVIDERS["openai"].is_configured(),
        "openai_host": PROVIDERS["openai"].host(),
        "proxy_configured": bool(os.getenv("OPENAI_PROXY", "").strip()),
        "providers": provider_status(),
        "routing": task_routing(),
        "simple_tasks": list(SIMPLE_TASKS),
        "ozon": ozon_client.channel_status(),
    }


def analyze_candidate(payload: dict[str, Any]) -> dict[str, Any]:
    """Run the existing evidence, profit, and score rules in order."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    for section in ("evidence", "profit", "score"):
        if not isinstance(payload.get(section), dict):
            raise ValueError(f"{section} must be an object")

    evidence_errors = validate_document(payload["evidence"])
    if evidence_errors:
        raise ValueError("evidence invalid: " + "; ".join(evidence_errors))

    profit = calculate_scenarios(payload["profit"])
    score_input = payload["score"]
    margin = profit["conservative"]["decision_margin_rate"]
    score = score_candidate(
        score_input.get("dimensions"),
        margin,
        score_input.get("flags", {}),
        score_input.get("confidence"),
        weights=score_input.get("weights"),
        margin_threshold=score_input.get("margin_threshold", 0.15),
    )
    score["conservative_margin_rate"] = margin
    return {"evidence": {"valid": True, "errors": []}, "profit": profit, "score": score}


def _validate_generation(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    market = payload.get("market")
    facts = payload.get("facts")
    if market not in MARKETS:
        raise ValueError("market must be RU, KZ, BY, or KG")
    if not isinstance(facts, dict) or not facts:
        raise ValueError("confirmed facts are required")
    return market, facts


def generate_listing(payload: dict[str, Any], transport=None) -> dict[str, Any]:
    market, facts = _validate_generation(payload)
    keywords = payload.get("keywords", [])
    if not isinstance(keywords, list):
        raise ValueError("keywords must be an array")
    prompt = (
        f"为 Ozon {market} 市场生成俄语商品链接草案。只使用以下已确认事实："
        f"{json.dumps(facts, ensure_ascii=False)}。关键词证据：{json.dumps(keywords, ensure_ascii=False)}。"
        "输出 JSON 对象，包含 titles 数组、attributes_missing 数组、bullets 数组、description、"
        "rich_content 数组、keyword_map 数组、compliance_review 数组。"
        "所有结论标注事实、计算或推测；无证据内容标为待确认。自然埋词，禁止堆词、竞品品牌和虚假宣称。"
    )
    provider = resolve_provider("copywriting")
    url, body = build_text_request(provider, prompt)
    response = post_json(url, body, provider, transport)
    try:
        result = json.loads(extract_text(provider, response))
    except json.JSONDecodeError:
        raise RuntimeError(f"{provider.label} 返回的文案不是有效 JSON") from None
    if not isinstance(result, dict):
        raise RuntimeError(f"{provider.label} 返回的文案格式无效")
    result["generation"] = {"provider": provider.key, "model": provider.model(), "task": "copywriting"}
    return result


def generate_image(payload: dict[str, Any], transport=None) -> dict[str, str]:
    market, facts = _validate_generation(payload)
    direction = payload.get("direction")
    role = payload.get("role")
    images = payload.get("images", [])
    if direction not in {"稳健转化版", "视觉冲击版"}:
        raise ValueError("direction is invalid")
    if not isinstance(role, str) or not role.strip():
        raise ValueError("image role is required")
    if not isinstance(images, list) or not images:
        raise ValueError("at least one reference image is required")
    if any(not isinstance(image, str) or not image.startswith((
        "data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,"
    )) for image in images):
        raise ValueError("images must be PNG, JPEG, or WebP data URLs")
    prompt = (
        f"为 Ozon {market} 商品制作{direction}的第 {role} 张图。已确认产品事实："
        f"{json.dumps(facts, ensure_ascii=False)}。参考图只用于识别实物与视觉逻辑；"
        "不得复制竞品像素、商标、水印、包装、模特、受保护角色或设计。"
        "保持商品形状、数量、颜色、组件和配件忠实，只表达一个核心信息，不添加无证据宣称。"
    )
    provider = resolve_provider("image")
    url, body = build_image_request(provider, prompt, images)
    response = post_json(url, body, provider, transport)
    return {"image": extract_image(response)}


def run_simple_task(payload: dict[str, Any], transport=None) -> dict[str, Any]:
    """Route lightweight work to a free provider by default."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    task = payload.get("task")
    if task not in SIMPLE_TASKS:
        raise ValueError("task must be one of: " + ", ".join(SIMPLE_TASKS))
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt is required")
    images = payload.get("images")
    if images is not None and not isinstance(images, list):
        raise ValueError("images must be an array")
    result = generate_text("simple", prompt, images=images, transport=transport)
    return {"task": task, **result}


def copy_prompt_route(payload: dict[str, Any]) -> dict[str, Any]:
    """给前端云 LLM 用的 system / user 提示词。

    LLM 调用必须在浏览器里用云服务 SDK 发起（免密钥、由 Origin 校验），所以
    服务端只负责产出提示词，不代发模型请求。
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title is required")
    facts = payload.get("facts")
    if facts is not None and not isinstance(facts, (dict, list)):
        raise ValueError("facts must be an object or array")
    keywords = payload.get("keywords")
    if keywords is not None and not isinstance(keywords, list):
        raise ValueError("keywords must be an array")
    spec = copy_prompt.build_copy_prompt(title.strip(), facts, keywords)
    spec["ok"] = True
    return spec


def image_prompts_route(payload: dict[str, Any]) -> dict[str, Any]:
    """把成品文案拆成每张图的 3:4 生图提示词，供人工出图直接粘贴。"""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    copy = payload.get("copy")
    if not isinstance(copy, dict):
        raise ValueError("copy must be an object（先让云 LLM 生成文案）")
    roles = payload.get("roles")
    if roles is not None and not isinstance(roles, list):
        raise ValueError("roles must be an array")
    specs = payload.get("specs")
    prompts = copy_prompt.build_image_prompts(
        copy,
        specs=specs if isinstance(specs, list) else None,
        roles=[str(r) for r in roles] if roles else None,
        ratio=str(payload.get("ratio") or "3:4"),
    )
    return {"ok": True, "count": len(prompts), "prompts": prompts}


def generate_from_title(payload: dict[str, Any], transport=None) -> dict[str, Any]:
    """Build a complete listing (Russian copy, specs, images, rich content)."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title is required")
    images = payload.get("images") or []
    if not isinstance(images, list):
        raise ValueError("images must be an array")
    copy = payload.get("copy")
    if copy is not None and not isinstance(copy, dict):
        raise ValueError("copy must be an object")
    price = payload.get("price")
    if price is not None:
        try:
            price = float(price)
            if price <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("price must be a positive number")

    result = listing_builder.build_listing(
        title_zh=title,
        image_urls=[str(u) for u in images],
        upload_dir=UPLOAD_DIR,
        price=price,
        brand=payload.get("brand") if isinstance(payload.get("brand"), str) else None,
        public_host=os.getenv("PUBLIC_IMAGE_HOST", "").strip() or DEFAULT_PUBLIC_HOST,
        optimize=bool(payload.get("optimize", True)),
        copy=copy,
        transport=transport,
    )
    return result


def publish_listing(payload: dict[str, Any], transport=None) -> dict[str, Any]:
    """Preview by default. Submit only with confirm=true and no blocking findings."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items 不能为空")

    gate = None
    package = payload.get("package")
    if package is not None:
        gate = build_package(package)
        if gate["blocking_count"]:
            blocking = [f"{item['field']}：{item['issue']}" for item in gate["findings"] if item["level"] == "high"]
            raise ValueError("上架包存在阻断项，未提交：" + "；".join(blocking))

    result = ozon_client.publish(items, confirm=bool(payload.get("confirm")), transport=transport)
    if gate is not None:
        result["package_gate"] = {
            "ready_to_review": gate["ready_to_review"],
            "blocking_count": gate["blocking_count"],
        }
    return result


def json_response(handler: BaseHTTPRequestHandler, status: int, body: Any) -> None:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(data)


class WorkbenchHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/api/health":
            json_response(self, 200, {"ok": True, "openai_configured": bool(os.getenv("OPENAI_API_KEY"))})
            return
        if self.path == "/api/config":
            json_response(self, 200, dict(ok=True, **openai_config()))
            return
        if self.path.startswith("/uploads/"):
            filename = self.path[len("/uploads/"):]
            if ".." in filename or not filename:
                json_response(self, 404, {"error": "not found"})
                return
            path = UPLOAD_DIR / filename
            if not path.is_file():
                json_response(self, 404, {"error": "not found"})
                return
            data = path.read_bytes()
            content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/cloud-llm.js": ("cloud-llm.js", "text/javascript; charset=utf-8"),
        }
        asset = assets.get(self.path)
        if asset:
            data = (STATIC / asset[0]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", asset[1])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        json_response(self, 404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path == "/api/upload":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_UPLOAD:
                    raise ValueError("upload must be between 1 byte and 20 MiB")
                body = self.rfile.read(length)
                content_type = self.headers.get("Content-Type", "")
                parts = _parse_multipart(body, content_type)
                file_part = parts.get("file")
                if not file_part:
                    raise ValueError("missing file field")
                json_response(self, 200, _upload_file(file_part))
            except (ValueError, TypeError, ConfigurationError) as exc:
                json_response(self, 400, {"error": str(exc)})
            return

        routes = {
            "/api/analyze": analyze_candidate,
            "/api/scan": scan_market,
            "/api/diagnose": diagnose,
            "/api/simple": run_simple_task,
            "/api/copy-prompt": copy_prompt_route,
            "/api/image-prompts": image_prompts_route,
            "/api/generate-listing": generate_listing,
            "/api/generate-from-title": generate_from_title,
            "/api/generate-image": generate_image,
            "/api/package": build_package,
            "/api/publish": publish_listing,
        }
        action = routes.get(self.path)
        if action is None:
            json_response(self, 404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY:
                raise ValueError("request body must be between 1 byte and 10 MiB")
            payload = json.loads(self.rfile.read(length))
            json_response(self, 200, action(payload))
        except (ValueError, TypeError, json.JSONDecodeError, ConfigurationError) as exc:
            json_response(self, 400, {"error": str(exc)})
        except RuntimeError as exc:
            json_response(self, 502, {"error": str(exc)})

    def log_message(self, format: str, *args: Any) -> None:
        return


def build_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), WorkbenchHandler)


def runtime_binding() -> tuple[str, int]:
    """Resolve host/port. A cloud runtime injects PORT and needs 0.0.0.0."""
    raw_port = os.getenv("PORT", "").strip()
    port = int(raw_port) if raw_port.isdigit() else 8765
    host = os.getenv("HOST", "").strip() or ("0.0.0.0" if raw_port else "127.0.0.1")
    return host, port


if __name__ == "__main__":
    host, port = runtime_binding()
    server = build_server(host, port)
    shown = "127.0.0.1" if host == "0.0.0.0" else host
    url = f"http://{shown}:{port}"
    print(f"Ozon 精铺工作台：{url}")
    if os.getenv("NO_BROWSER", "").strip() != "1":
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
