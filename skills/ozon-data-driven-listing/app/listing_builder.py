"""Compose a complete, publishable Ozon listing from a Chinese title + images.

This is the integration layer that turns the seller's raw input (a Chinese
title and phone photos) into everything /v3/product/import needs:

* Russian name / annotation (attribute 4191) / hashtags (23171)
* the correct category, resolved from the Ozon category tree
* every required attribute of that category, filled or reported as unresolved
* Rich-content JSON (attribute 11254)
* several optimised square JPEGs hosted on a public URL Ozon can download
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app import category_resolver, copy_guard, image_pipeline, ozon_client, translator

BRAND_ATTR = 85
TYPE_ATTR = 8229
MODEL_ATTR = 9048
ANNOTATION_ATTR = 4191
HASHTAG_ATTR = 23171
RICH_CONTENT_ATTR = 11254
COLOR_ATTR = 10096

DEFAULT_BRAND = "Нет бренда"
MAX_NAME = 500

# Optional attributes that carry real selling value, so we fill them whenever
# the category exposes them (Ozon marks all of these as optional).
VALUABLE_OPTIONAL = (ANNOTATION_ATTR, HASHTAG_ATTR, RICH_CONTENT_ATTR, COLOR_ATTR)

# Rich-content widget ids, exactly as Ozon names them in its widget guide.
_TEXT_WIDGET = "raTextBlock"
_IMAGE_WIDGET = "raShowcase"
_SHOWCASE_TYPE = "billboard"
_TEXT_SIZE = "size2"
_TEXT_COLOR = "color1"
_IMG_W = 1200
_IMG_H = 1200

# Required attributes we know how to populate without an LLM.
_ATTR_SOURCES = {
    BRAND_ATTR: "brand",
    MODEL_ATTR: "model",
    TYPE_ATTR: "type",
    ANNOTATION_ATTR: "annotation",
    HASHTAG_ATTR: "hashtags",
    RICH_CONTENT_ATTR: "rich_content",
}


def _entry(attr_id: int, value: str | int | float, name: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"id": attr_id, "values": [{"value": value}]}
    if name:
        item["name"] = name
    return item


def _model_code(title_ru: str) -> str:
    """A stable ASCII model identifier derived from the title.

    Ozon's offer_id is safest as ASCII, and Cyrillic slugging collapses to
    digits, so a content hash is used instead.
    """
    digits = re.sub(r"\D", "", title_ru)[:8]
    digest = hashlib.sha1(title_ru.encode("utf-8")).hexdigest()[:6].upper()
    return f"OZ-{digest}-{digits or '01'}"


def _offer_id(title_ru: str) -> str:
    digits = re.sub(r"\D", "", title_ru)[:6]
    digest = hashlib.sha1(title_ru.encode("utf-8")).hexdigest()[:10].upper()
    return f"OZ-{digest}-{digits or '01'}"[:50]


def _clean_name(title_ru: str, extras: list[str] | None = None) -> str:
    parts = [title_ru.strip()]
    for extra in extras or []:
        if extra and extra.lower() not in title_ru.lower():
            parts.append(extra.strip())
    return ", ".join(p for p in parts if p)[:MAX_NAME]


def _hashtags(title_ru: str, type_name: str, category_path: str) -> str:
    """俄语标签。复用类目匹配的分词，把虚词和单位滤掉。

    之前直接按正则切词，结果生成了 ``#для`` / ``#с`` 这种毫无意义的标签
    （买家不会搜介词）。``category_resolver.normalize`` 已经维护了一份
    俄语停用词 + 单位表，这里直接用同一份，避免两处口径不一致。
    """
    seen: list[str] = []
    for token in category_resolver.normalize(f"{title_ru} {type_name} {category_path}"):
        if len(token) >= 3 and token not in seen:
            seen.append(token)
    return " ".join(f"#{w}" for w in seen[:12])


def _annotation(
    title_ru: str,
    short_description: str,
    full_description: str,
    bullets: list[str],
    facts_line: str,
) -> str:
    """Ozon 属性 4191「Аннотация」。

    固定顺序：标题 -> 简介 -> 完整详情 -> 卖点兜底 -> 品牌型号。
    有 LLM 完整详情时不再重复堆卖点，避免正文冗余。
    """
    parts: list[str] = [title_ru]
    if short_description:
        parts.append(short_description)
    if full_description:
        parts.append(full_description)
    elif bullets:
        parts.append("\n".join(f"• {b}" for b in bullets))
    parts.append(facts_line)
    return "\n\n".join(p for p in parts if p and p.strip()).strip()


def _rich_content(title_ru: str, bullets: list[str], image_urls: list[str]) -> str:
    """Ozon Rich-content JSON，小工具(widget)格式，``version: 0.3``。

    字段布局严格照 Ozon 官方小工具说明写，**没有** ``params`` 包装层：

    * 文本 -> ``{"widgetName": "raTextBlock",
                 "text": {"size": ..., "color": ..., "content": [...]}}``
    * 图片 -> ``{"widgetName": "raShowcase", "type": "billboard",
                 "blocks": [{"img": {"src","srcMobile","width","height",
                                     "widthMobile","heightMobile"},
                             "title": str, "text": {"content": [...]}}]}``

    两个易错点：``text.content`` 必须是**字符串数组**而不是字符串；
    小工具的字段直接挂在 widget 对象上。之前用 ``raText`` + ``params`` 包装 +
    字符串 content + ``fontSize``，Ozon 直接判为「不符合模板」并丢弃
    （线上商品 6357082021 报的 ``erased_attribute_value`` 就是这个）。
    """
    text_lines = [line for line in [title_ru, *bullets] if line and line.strip()]
    content: list[dict[str, Any]] = [
        {
            "widgetName": _TEXT_WIDGET,
            "text": {
                "size": _TEXT_SIZE,
                "color": _TEXT_COLOR,
                "content": text_lines,
            },
        }
    ]
    for index, url in enumerate(image_urls[:8], start=1):
        content.append({
            "widgetName": _IMAGE_WIDGET,
            "type": _SHOWCASE_TYPE,
            "blocks": [
                {
                    "img": {
                        "src": url,
                        "srcMobile": url,
                        "width": _IMG_W,
                        "height": _IMG_H,
                        "widthMobile": _IMG_W // 2,
                        "heightMobile": _IMG_H // 2,
                    },
                    "title": title_ru[:120],
                    "text": {"content": [f"Фото товара {index}"]},
                }
            ],
        })
    return json.dumps({"content": content, "version": 0.3}, ensure_ascii=False)


def _fill_attributes(
    schemas: list[dict[str, Any]],
    *,
    required_ids: set[int],
    title_ru: str,
    type_name: str,
    category_path: str,
    brand: str,
    image_urls: list[str],
    bullets: list[str],
    annotation: str,
    hashtags: str,
    description_category_id: int,
    type_id: int,
    transport=None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Fill what we can, and report honestly what we cannot."""
    values: dict[int, Any] = {
        BRAND_ATTR: brand,
        MODEL_ATTR: _model_code(title_ru),
        TYPE_ATTR: type_name,
        ANNOTATION_ATTR: annotation,
        HASHTAG_ATTR: hashtags,
        RICH_CONTENT_ATTR: _rich_content(title_ru, bullets, image_urls),
    }

    filled: list[dict[str, Any]] = []
    unresolved: list[dict[str, str]] = []
    for schema in schemas:
        attr_id = schema.get("id")
        if not isinstance(attr_id, int):
            continue
        if attr_id in values and str(values[attr_id]).strip():
            filled.append(_entry(attr_id, values[attr_id], schema.get("name")))
            continue
        # Try the Ozon dictionary first; a typed-required value must come from it.
        options: list[dict[str, Any]] = []
        try:
            options = category_resolver.attribute_values(
                description_category_id, type_id, attr_id, transport=transport
            )
        except Exception:
            options = []
        if options:
            filled.append(_entry(attr_id, options[0].get("value"), schema.get("name")))
            continue
        if attr_id in required_ids:
            unresolved.append({
                "id": str(attr_id),
                "name": str(schema.get("name") or f"attribute {attr_id}"),
                "type": str(schema.get("type") or ""),
                "reason": "无法自动推断，需要你补充",
            })
    return filled, unresolved


def build_listing(
    *,
    title_zh: str,
    image_urls: list[str] | None = None,
    upload_dir: Path | str,
    price: float | None = None,
    brand: str | None = None,
    public_host: str | None = None,
    optimize: bool = True,
    copy: dict[str, Any] | None = None,
    transport=None,
) -> dict[str, Any]:
    """Turn a Chinese title plus uploaded photos into a complete import item.

    ``copy`` 是云 LLM 按卖家 7 模块规范产出的成品俄语文案（title_ru / tags /
    short_description / full_description / infographic_titles / key_benefits /
    specs）。给了就一律优先使用，并且**再过一遍** :mod:`app.copy_guard` 的
    红线清洗；没给才退回 MyMemory 机翻 + 模板兜底。
    """
    title_zh = (title_zh or "").strip()
    if not title_zh:
        raise ValueError("title is required")

    diagnostics: list[str] = []
    upload_dir = Path(upload_dir)
    llm_copy: dict[str, Any] = copy if isinstance(copy, dict) else {}

    # 1. Russian copy —— 优先用 LLM 成品文案，缺失才回退机翻
    title_ru = ""
    if llm_copy:
        title_ru, title_ok = copy_guard.enforce_title(str(llm_copy.get("title_ru") or ""))
        if title_ru and not title_ok:
            diagnostics.append(
                f"LLM 标题超过 {copy_guard.TITLE_LIMIT} 字符，已按词边界截断，请人工复核"
            )
    if not title_ru:
        title_ru = translator.translate_zh_to_ru(title_zh, transport=transport)
        if llm_copy:
            diagnostics.append("LLM 未返回可用俄语标题，已回退机翻")
    if translator.detect_language(title_ru) in ("zh",):
        diagnostics.append("翻译失败，标题仍为中文；请检查网络或稍后重试")

    # 2. Category
    tree = category_resolver.load_cached_tree()
    if not tree:
        try:
            tree = category_resolver.fetch_tree(transport=transport)
            category_resolver.save_cached_tree(tree)
        except Exception:
            tree = []
    match = category_resolver.resolve_category(title_ru, tree=tree, transport=transport)
    best = match.get("best") or {}
    fallback = {}
    if not best.get("description_category_id") or not best.get("type_id"):
        diagnostics.append("未能自动匹配类目，已回退到账号现有类目，请人工确认")
        fallback = ozon_client.sample_category_from_account(transport=transport) or {}
    description_category_id = best.get("description_category_id") or fallback.get("description_category_id") or 17028729
    type_id = best.get("type_id") or fallback.get("type_id") or 92619
    type_name = best.get("type_name") or fallback.get("name") or ""
    category_path = best.get("path") or ""
    category_score = float(best.get("score") or 0.0)
    if category_path and category_score < 0.5:
        diagnostics.append(
            f"类目匹配得分偏低（{category_score:.2f}），已选中最接近项，建议人工确认：{category_path}"
        )

    # 3. Images: optimise then host publicly
    hosted: list[str] = []
    image_meta: list[dict[str, Any]] = []
    if optimize and not image_pipeline.is_pillow_available():
        diagnostics.append("未安装 Pillow，图片未做优化")
    for url in image_urls or []:
        name = Path(str(url)).name
        path = upload_dir / name
        if not path.is_file():
            diagnostics.append(f"找不到图片文件，已跳过：{name}")
            continue
        raw = path.read_bytes()
        try:
            data, meta = image_pipeline.optimize_image(raw) if optimize else (raw, {"optimized": False})
        except ValueError as exc:
            diagnostics.append(f"图片无法识别，已跳过：{name}（{exc}）")
            continue
        image_meta.append({"source": name, **meta})
        try:
            hosted.append(image_pipeline.host_image(data, filename=f"{Path(name).stem}.jpg",
                                                   host=public_host, transport=transport))
        except Exception as exc:
            diagnostics.append(f"图片托管失败：{name}（{exc}）")
    if not hosted:
        diagnostics.append("没有可用的公网图片，Ozon 会拒绝该商品")
    if len(hosted) == 1:
        diagnostics.append("目前只有 1 张图，建议补充到 3 张以上以提高转化")

    # 4. Copy blocks —— LLM 文案优先，且一律过红线清洗
    resolved_brand = (brand or "").strip() or DEFAULT_BRAND
    bullets = copy_guard.sanitize_list(llm_copy.get("key_benefits"))
    info_titles = copy_guard.sanitize_list(llm_copy.get("infographic_titles"))
    short_description = copy_guard.sanitize(str(llm_copy.get("short_description") or ""))
    full_description = copy_guard.sanitize(str(llm_copy.get("full_description") or ""))
    specs_table = copy_guard.clean_specs(llm_copy.get("specs"))
    if not bullets:
        bullets = [
            f"Товар: {title_ru}",
            f"Категория: {type_name or category_path or 'товары для дома'}",
            "Внимание: перед покупкой уточните размер и комплектацию.",
        ]
    facts_line = f"Бренд: {resolved_brand}. Модель: {_model_code(title_ru)}."
    hashtags = copy_guard.tags_to_string(llm_copy.get("tags")) or _hashtags(
        title_ru, type_name, category_path
    )
    annotation = _annotation(title_ru, short_description, full_description, bullets, facts_line)
    rich_blocks = info_titles + bullets

    # 5. Attributes: every required one, plus the valuable optional ones
    try:
        all_attrs = category_resolver.required_attributes(
            description_category_id, type_id, only_required=False, transport=transport
        )
    except Exception as exc:
        all_attrs = []
        diagnostics.append(f"读取类目属性失败：{exc}")
    required_ids = {a.get("id") for a in all_attrs if a.get("is_required")}
    schemas = [a for a in all_attrs if a.get("is_required")]
    schemas += [a for a in all_attrs if not a.get("is_required") and a.get("id") in VALUABLE_OPTIONAL]
    if not schemas:
        # Fall back to the account template's category so we still produce specs.
        schemas = [
            {"id": TYPE_ATTR, "name": "Тип", "type": "String", "is_required": True},
            {"id": BRAND_ATTR, "name": "Бренд", "type": "String", "is_required": True},
            {"id": MODEL_ATTR, "name": "Название модели", "type": "String", "is_required": True},
            {"id": ANNOTATION_ATTR, "name": "Аннотация", "type": "String"},
            {"id": HASHTAG_ATTR, "name": "Теги", "type": "String"},
            {"id": RICH_CONTENT_ATTR, "name": "Rich-контент JSON", "type": "String"},
        ]
        required_ids = {TYPE_ATTR, BRAND_ATTR, MODEL_ATTR}
    attributes, unresolved = _fill_attributes(
        schemas,
        required_ids={i for i in required_ids if isinstance(i, int)},
        title_ru=title_ru,
        type_name=type_name,
        category_path=category_path,
        brand=resolved_brand,
        image_urls=hosted,
        bullets=rich_blocks,
        annotation=annotation,
        hashtags=hashtags,
        description_category_id=description_category_id,
        type_id=type_id,
        transport=transport,
    )
    for item in unresolved:
        diagnostics.append(f"必填属性待补：{item['name']}（{item['type']}）")

    # 6. Import item
    item = {
        "offer_id": _offer_id(title_ru),
        "name": _clean_name(title_ru, [type_name]),
        "price": float(price) if price else 999.0,
        "currency_code": (fallback.get("currency_code") or "").strip() or "CNY",
        "vat": "0",
        "description_category_id": description_category_id,
        "type_id": type_id,
        "images": hosted,
        "attributes": attributes,
        "weight": 1000,
        "weight_unit": "g",
        "width": 100,
        "height": 100,
        "depth": 100,
        "dimension_unit": "mm",
    }
    diagnostics.append("重量 1000g 与尺寸 100×100×100mm 是占位默认值，请按实物修改后再上架")

    used_llm = bool(llm_copy and str(llm_copy.get("title_ru") or "").strip())
    return {
        "ok": True,
        "import_item": item,
        "draft": {
            "title_zh": title_zh,
            "title_ru": title_ru,
            "title_length": len(title_ru),
            "title_limit": copy_guard.TITLE_LIMIT,
            "bullets": bullets,
            "annotation": annotation,
            "hashtags": hashtags,
            "tag_list": hashtags.split(),
            # LLM 7 模块的其余成品字段，直接给前端展示/下载
            "short_description": short_description,
            "full_description": full_description,
            "infographic_titles": info_titles,
            "specs": specs_table,
            "attributes_filled": [a.get("id") for a in attributes],
            "attributes_detail": [
                {
                    "id": a.get("id"),
                    "name": a.get("name"),
                    "value": (a.get("values") or [{}])[0].get("value"),
                }
                for a in attributes
            ],
            "attributes_unresolved": unresolved,
            # compatibility aliases so existing UI renderers keep working
            "titles": [item["name"]],
            "description": annotation,
            "keyword_map": [
                {"term": word.lstrip("#"), "source": "llm-tags" if used_llm else "title"}
                for word in hashtags.split()
            ],
            "compliance_review": [],
            "attributes_missing": unresolved,
            "category": {
                "description_category_id": description_category_id,
                "type_id": type_id,
                "type_name": type_name,
                "path": category_path,
                "score": category_score,
                "candidates": [
                    {"type_name": c.get("type_name"), "type_id": c.get("type_id"),
                     "description_category_id": c.get("description_category_id"),
                     "path": c.get("path"), "score": round(float(c.get("score") or 0), 3)}
                    for c in (match.get("candidates") or [])[:3]
                ],
            },
            "images": image_meta,
            "images_hosted": hosted,
            "generation": {
                "provider": "workbuddy-cloud-llm" if used_llm else "translation+ozon-api",
                "model": "云服务免密钥模型（前端调用）" if used_llm else "MyMemory + Ozon category tree",
                "task": "copywriting",
                "note": (
                    "标题/标签/简介/详情/信息图标题/卖点/参数表由云 LLM 按 OZON 7 模块规范生成，"
                    "已过红线清洗（长度、#_ 标签、供货与促销禁令、IP 名称）。"
                    if used_llm
                    else "未取得 LLM 文案，标题与文案由中文机翻 + 类目模板生成，建议人工润色"
                ),
            },
        },
        "diagnostics": diagnostics,
    }
