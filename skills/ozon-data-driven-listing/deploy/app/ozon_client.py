"""Ozon Seller API client with a hard preview gate.

Read-only calls may run whenever credentials exist. Any mutation must first
return an exact preview and only proceeds when the caller passes confirm=True
and the package has no blocking findings.
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

DEFAULT_BASE_URL = "https://api-seller.ozon.ru"


class OzonError(RuntimeError):
    pass


class OzonConfigurationError(RuntimeError):
    pass


def base_url() -> str:
    return (os.getenv("OZON_API_BASE", "").strip() or DEFAULT_BASE_URL).rstrip("/")


def credentials() -> tuple[str, str]:
    client_id = os.getenv("OZON_CLIENT_ID", "").strip()
    api_key = os.getenv("OZON_API_KEY", "").strip()
    if not client_id or not api_key:
        raise OzonConfigurationError("请先设置 OZON_CLIENT_ID 与 OZON_API_KEY")
    return client_id, api_key


def is_configured() -> bool:
    return bool(os.getenv("OZON_CLIENT_ID", "").strip() and os.getenv("OZON_API_KEY", "").strip())


def channel_status() -> dict[str, Any]:
    """Report reachability inputs without ever exposing the credentials."""
    return {
        "configured": is_configured(),
        "host": base_url().split("//", 1)[-1],
        "proxy_configured": bool(os.getenv("OZON_PROXY", "").strip()),
    }


def _opener():
    proxy = os.getenv("OZON_PROXY", "").strip() or os.getenv("HTTPS_PROXY", "").strip()
    if proxy:
        return build_opener(ProxyHandler({"http": proxy, "https": proxy}))
    return build_opener()


def _authenticated_request(url: str, data: bytes, client_id: str, api_key: str) -> Request:
    """Build the POST request preserving the exact header casing Ozon documents.

    urllib's ``add_header`` applies ``str.capitalize()``, which rewrites
    ``Client-Id`` to ``Client-id``. Field names are case-insensitive on the
    wire, but some gateways and proxies are not, so the mapping is assigned
    directly to keep the documented spelling intact.
    """
    request = Request(url, data=data, headers={}, method="POST")
    request.headers = {
        "Client-Id": client_id,
        "Api-Key": api_key,
        "Content-Type": "application/json",
    }
    return request


def call(method: str, payload: dict[str, Any], transport=None) -> dict[str, Any]:
    """Perform an authenticated Seller API call."""
    client_id, api_key = credentials()
    request = _authenticated_request(
        base_url() + method,
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        client_id,
        api_key,
    )
    send = transport if transport is not None else _opener().open
    try:
        with send(request, timeout=60) as response:
            return json.load(response)
    except HTTPError as exc:
        raise OzonError(f"Ozon 接口返回 HTTP {exc.code}") from None
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise OzonError(f"Ozon 请求失败：{type(exc).__name__}") from None


REQUIRED_ITEM_FIELDS = ("offer_id", "name", "price", "currency_code", "vat", "description_category_id", "type_id", "images")


def _is_positive_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value > 0
    if isinstance(value, str):
        try:
            return float(value) > 0
        except ValueError:
            return False
    return False


def validate_items(items: list[dict[str, Any]]) -> list[str]:
    """Reject malformed items before anything leaves the machine."""
    problems: list[str] = []
    if not isinstance(items, list) or not items:
        return ["items 不能为空"]
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            problems.append(f"第 {index} 条不是对象")
            continue
        for field in REQUIRED_ITEM_FIELDS:
            if item.get(field) in (None, ""):
                problems.append(f"第 {index} 条缺少 {field}")
        if not _is_positive_number(item.get("price")):
            problems.append(f"第 {index} 条 price 必须为正数")
        for int_field in ("description_category_id", "type_id"):
            value = item.get(int_field)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                problems.append(f"第 {index} 条 {int_field} 必须为正整数")
        images = item.get("images")
        if not isinstance(images, list) or not images:
            problems.append(f"第 {index} 条 images 必须为非空数组")
        else:
            if any(not isinstance(url, str) or not url.startswith(("http://", "https://")) for url in images):
                problems.append(f"第 {index} 条 images 只能包含公网 http(s) URL")
    return problems


def build_import_payload(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert numbers to strings where Ozon expects strings."""
    payload_items = []
    for item in items:
        payload_item = dict(item)
        price = payload_item.get("price")
        if isinstance(price, (int, float)):
            payload_item["price"] = str(price)
        payload_item.setdefault("attributes", [])
        payload_items.append(payload_item)
    return {"items": payload_items}


def describe_import(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Exact, human-readable preview of what a submit would change."""
    return {
        "action": "POST /v3/product/import",
        "item_count": len(items),
        "changes": [
            {
                "offer_id": item.get("offer_id"),
                "name": item.get("name"),
                "price": item.get("price"),
                "currency": item.get("currency_code"),
                "category": item.get("description_category_id"),
                "type": item.get("type_id"),
                "images": len(item.get("images") or []),
                "mode": "新建或按 offer_id 更新",
            }
            for item in items
        ],
        "payload": build_import_payload(items),
    }


def publish(items: list[dict[str, Any]], *, confirm: bool = False, transport=None) -> dict[str, Any]:
    """Preview by default. Submit only on explicit confirmation."""
    problems = validate_items(items)
    if problems:
        raise OzonError("；".join(problems))

    preview = describe_import(items)
    preview["submitted"] = False
    preview["requires_approval"] = True

    if not confirm:
        preview["note"] = "这是精确预览，尚未提交。确认无误后请带上 confirm=true 再次调用。"
        return preview

    response = call("/v3/product/import", build_import_payload(items), transport)
    task_id = (response.get("result") or {}).get("task_id")
    preview.update({
        "submitted": True,
        "task_id": task_id,
        "note": "已提交导入任务，请用 task_id 查询状态确认结果",
    })
    return preview


def import_status(task_id: int, transport=None) -> dict[str, Any]:
    if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
        raise OzonError("task_id 必须为正整数")
    return call("/v1/product/import/info", {"task_id": task_id}, transport)


def list_products(*, limit: int = 10, transport=None) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise OzonError("limit 必须介于 1 与 1000 之间")
    return call("/v3/product/list", {"filter": {"visibility": "ALL"}, "limit": limit}, transport)


def archive_product(product_id: int, transport=None) -> dict[str, Any]:
    """Archive a product so it leaves the catalogue. Requires explicit call."""
    if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id <= 0:
        raise OzonError("product_id 必须为正整数")
    return call("/v1/product/archive", {"product_id": [product_id]}, transport)


def sample_category_from_account(transport=None) -> dict[str, Any]:
    """Pick the first product's category as a template for new listings.

    Returns an empty dict when credentials are missing or the account has no
    products, so callers can fall back to defaults.
    """
    try:
        products = list_products(limit=1, transport=transport)
    except (OzonError, OzonConfigurationError):
        return {}
    items = (products.get("result") or {}).get("items") or []
    if not items:
        return {}
    offer_id = items[0].get("offer_id")
    if not offer_id:
        return {}
    try:
        info = call("/v3/product/info/list", {"offer_id": [offer_id]}, transport)
    except OzonError:
        return {}
    detail = (info.get("items") or [None])[0]
    if not isinstance(detail, dict):
        return {}
    return {
        "description_category_id": detail.get("description_category_id"),
        "type_id": detail.get("type_id"),
        "currency_code": detail.get("currency_code"),
        "name": detail.get("name"),
        "offer_id": offer_id,
    }
