"""Deterministic listing draft generator used when no AI provider is configured.

This is a demo/fallback path: it produces a structurally valid Ozon listing from
a Chinese product title and an optional image URL. The output is clearly marked
as fallback so the user knows real copywriting still needs an AI provider.
"""

from __future__ import annotations

import re
from typing import Any


def _transliterate(title: str) -> str:
    """Produce a Latin-slug from Chinese/title for a draft offer_id."""
    safe = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]+", "-", title).strip("-")[:40]
    if not safe:
        safe = "sku"
    return safe.lower()


def _extract_category_hint(title: str) -> str:
    lowered = title.lower()
    if any(k in lowered for k in ("包", "袋", "箱", "收纳")):
        return "Сумки и чемоданы"
    if any(k in lowered for k in ("鞋", "靴", "拖", "袜")):
        return "Обувь"
    if any(k in lowered for k in ("衣", "服", "裤", "裙", "衫", "外套")):
        return "Одежда"
    if any(k in lowered for k in (" electronics", "电子", "线", "充电", "耳机", "phone")):
        return "Электроника"
    return "Товары для дома"


def generate_fallback(title: str, image_url: str | None = None, price: float | None = None) -> dict[str, Any]:
    """Return a valid listing shape from a Chinese title alone.

    The text is intentionally simple and flagged as fallback. It is only meant
    to let the rest of the pipeline (package build, Ozon preview) run without
    an AI key; production listings should come from a real model.
    """
    offer_id = _transliterate(title) or "draft-sku"
    category = _extract_category_hint(title)
    rub = int(price) if isinstance(price, (int, float)) and price > 0 else 999
    images = [image_url] if image_url else []
    return {
        "titles": [title[:120], f"{title[:80]} — {category}"],
        "attributes_missing": [
            {"name": "Бренд", "note": "需要确认品牌（无品牌可填 'Нет бренда'）"},
            {"name": "Цвет", "note": "需要确认颜色"},
            {"name": "Размер", "note": "需要确认尺寸或规格"},
        ],
        "bullets": [
            f"Товар: {title}",
            "Материал и комплектацию уточняйте перед публикацией.",
            "Подходит для повседневного использования.",
            "Доставка из Китая; сроки см. в карточке продавца.",
        ],
        "description": f"{title}\n\n"
                       "[示例文案 / fallback] 此描述由占位生成器产生，未经过 AI 改写。"
                       "正式上架前请替换为俄语营销文案，并删除中文备注。",
        "rich_content": [
            {"type": "text", "content": f"{title} — {category}"},
            {"type": "media", "content": image_url or ""},
        ],
        "keyword_map": [
            {"keyword": title[:30], "source": "title"},
            {"keyword": category, "source": "fallback"},
        ],
        "compliance_review": [
            {"field": "description", "issue": "包含中文，必须替换为俄语", "level": "high"},
            {"field": "images", "issue": "Ozon 要求图片为公开可访问 URL；本地路径无法被平台下载", "level": "high"},
        ],
        "draft_offer_id": offer_id,
        "draft_category": category,
        "draft_price": rub,
        "draft_images": images,
        "generation": {"provider": "fallback", "model": "rule-based", "task": "copywriting", "note": "未配置 AI 模型，返回占位文案"},
    }
