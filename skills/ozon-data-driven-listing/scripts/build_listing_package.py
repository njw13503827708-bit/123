"""Build an import-ready Ozon listing package from a confirmed draft.

The package is a preview artifact: nothing is uploaded here. Column headers
follow the common Ozon import fields, but the current official template in the
seller dashboard is authoritative and must be matched before upload.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import struct
import zipfile
from pathlib import Path
from typing import Any


class PackageError(ValueError):
    pass

# Common Ozon import fields. Verify against the current official template.
OZON_COLUMNS = [
    "Артикул",
    "Название товара",
    "Цена, руб.",
    "НДС, %",
    "Бренд",
    "Ссылка на главное фото",
    "Ссылки на дополнительные фото",
    "Описание",
    "Rich-контент JSON",
    "Ключевые слова",
]

MIN_IMAGE_EDGE = 1024
REQUIRED_FOR_EXPORT = ("article", "name", "price_rub", "brand")

# Advertising-law sensitive words in RU. Presence does not prove a violation,
# it only means evidence or rephrasing is required before publishing.
CLAIM_PATTERNS = [
    (r"\bлучш\w*", "绝对化用语（лучший）需有证据支撑"),
    (r"\b№\s*1\b", "绝对化用语（№1）需有证据支撑"),
    (r"\b100\s*%", "绝对化或全额承诺需有证据支撑"),
    (r"\bлечит\w*|\bизлечи\w*|\bпрофилактик\w*", "医疗或疗效宣称需资质与证据"),
    (r"\bгарант\w*", "保证性表述需明确范围与条件"),
]
CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")
WORD_PATTERN = re.compile(r"[\w\u0400-\u04FF]+", re.UNICODE)


def image_size(path: Path) -> tuple[int, int] | None:
    """Read PNG or JPEG pixel dimensions from the file header. No dependencies."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                if len(head) < 24:
                    return None
                width, height = struct.unpack(">II", head[16:24])
                return (int(width), int(height)) if width and height else None
            if head[:2] == b"\xff\xd8":
                handle.seek(2)
                while True:
                    marker = handle.read(2)
                    if len(marker) < 2:
                        return None
                    if marker[0] != 0xFF:
                        return None
                    code = marker[1]
                    if code in (0xD8, 0x01) or 0xD0 <= code <= 0xD7:
                        continue
                    length_bytes = handle.read(2)
                    if len(length_bytes) < 2:
                        return None
                    length = struct.unpack(">H", length_bytes)[0]
                    if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                        payload = handle.read(5)
                        if len(payload) < 5:
                            return None
                        height, width = struct.unpack(">HH", payload[1:5])
                        return (int(width), int(height)) if width and height else None
                    handle.seek(length - 2, 1)
    except OSError:
        return None
    return None


def qa_copy(draft: dict[str, Any], *, brands_to_avoid: list[str] | None = None) -> list[dict[str, str]]:
    """Deterministic copy checks. Findings are review items, never auto-rewrites."""
    findings: list[dict[str, str]] = []
    titles = draft.get("titles") or []
    bullets = draft.get("bullets") or []
    description = draft.get("description") or ""
    blocks = {"title": " ".join(str(item) for item in titles), "bullets": " ".join(str(item) for item in bullets),
              "description": str(description)}

    if not titles:
        findings.append({"level": "high", "field": "titles", "issue": "缺少标题", "action": "生成或填写至少一个标题"})
    for title in titles:
        text = str(title)
        if len(text) < 20:
            findings.append({"level": "medium", "field": "titles", "issue": f"标题过短（{len(text)} 字符）", "action": "补充核心属性与用途"})
        if len(text) > 250:
            findings.append({"level": "medium", "field": "titles", "issue": f"标题过长（{len(text)} 字符）", "action": "精简到 Ozon 建议长度"})

    for field, text in blocks.items():
        if CJK_PATTERN.search(text):
            findings.append({"level": "high", "field": field, "issue": "残留中文字符", "action": "替换为俄语表述"})
        for pattern, reason in CLAIM_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                findings.append({"level": "medium", "field": field, "issue": reason, "action": "补充证据或改写"})
        for brand in brands_to_avoid or []:
            if brand and brand.lower() in text.lower():
                findings.append({"level": "high", "field": field, "issue": f"出现竞品品牌：{brand}", "action": "移除该品牌词"})

    words = WORD_PATTERN.findall(blocks["title"].lower())
    for word in set(words):
        if len(word) >= 4 and words.count(word) >= 3:
            findings.append({"level": "medium", "field": "titles", "issue": f"疑似堆词：{word}", "action": "降低重复频次"})
    return findings


def check_images(images: list[dict[str, Any]]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    if not images:
        return [{"level": "high", "field": "images", "issue": "没有图片", "action": "至少提供一张主图"}]
    if not any(item.get("role") == "main" for item in images):
        findings.append({"level": "high", "field": "images", "issue": "未指定主图", "action": "指定一张主图"})
    if len(images) < 3:
        findings.append({"level": "low", "field": "images", "issue": f"仅 {len(images)} 张图", "action": "建议补充到 3 张以上"})

    for item in images:
        label = str(item.get("role") or item.get("path") or "未命名")
        path_value = item.get("path")
        if path_value:
            path = Path(str(path_value))
            if not path.exists():
                findings.append({"level": "high", "field": label, "issue": "图片文件不存在", "action": "检查路径"})
                continue
            size = image_size(path)
            if size is None:
                findings.append({"level": "high", "field": label, "issue": "无法识别 PNG 或 JPEG 图片", "action": "更换可读取的图片文件"})
            else:
                width, height = size
                if min(width, height) < MIN_IMAGE_EDGE:
                    findings.append({
                        "level": "medium", "field": label,
                        "issue": f"短边 {min(width, height)}px 低于 {MIN_IMAGE_EDGE}px",
                        "action": "提供更高分辨率原图",
                    })
                if abs(width / height - 3 / 4) > 0.005:
                    findings.append({"level": "low", "field": label, "issue": f"非 3:4（{width}x{height}）", "action": "本套商品图建议输出 3:4"})
        if item.get("has_watermark") or item.get("has_competitor_logo"):
            findings.append({"level": "high", "field": label, "issue": "含水印或竞品标识", "action": "替换为原创图"})
    return findings


def build_package(payload: dict[str, Any]) -> dict[str, Any]:
    """Assemble the import rows plus every unresolved review item."""
    if not isinstance(payload, dict):
        raise PackageError("payload must be an object")

    draft = payload.get("draft") or {}
    if not isinstance(draft, dict):
        raise PackageError("draft must be an object")
    product = payload.get("product") or {}
    if not isinstance(product, dict):
        raise PackageError("product must be an object")

    missing = [field for field in REQUIRED_FOR_EXPORT if not str(product.get(field) or "").strip()]
    price = product.get("price_rub")
    if price is not None:
        if isinstance(price, bool) or not isinstance(price, (int, float)):
            raise PackageError("price_rub must be a number")
        if price <= 0:
            raise PackageError("price_rub must be positive")

    images = payload.get("images") or []
    if not isinstance(images, list):
        raise PackageError("images must be an array")

    main = next((str(item.get("path") or "") for item in images if item.get("role") == "main"), "")
    extra = ";".join(str(item.get("path") or "") for item in images if item.get("role") != "main" and item.get("path"))
    titles = draft.get("titles") or []
    keywords = draft.get("keyword_map") or []

    row = {
        "Артикул": str(product.get("article") or ""),
        "Название товара": str(titles[0] if titles else product.get("name") or ""),
        "Цена, руб.": price,
        "НДС, %": product.get("vat_percent", "Не облагается"),
        "Бренд": str(product.get("brand") or ""),
        "Ссылка на главное фото": main,
        "Ссылки на дополнительные фото": extra,
        "Описание": str(draft.get("description") or ""),
        "Rich-контент JSON": json.dumps(draft.get("rich_content") or [], ensure_ascii=False),
        "Ключевые слова": ", ".join(
            str(item.get("term", "")) for item in keywords if isinstance(item, dict)
        ) if isinstance(keywords, list) else "",
    }

    copy_findings = qa_copy(draft, brands_to_avoid=payload.get("brands_to_avoid") or [])
    image_findings = check_images(images)
    all_findings = copy_findings + image_findings
    blocking = [item for item in all_findings if item["level"] == "high"]

    return {
        "mode": "打造链接",
        "columns": list(OZON_COLUMNS),
        "rows": [row],
        "findings": all_findings,
        "missing_required": missing,
        "blocking_count": len(blocking),
        "ready_to_review": not missing and not blocking,
        "requires_approval": True,
        "note": "这是待确认的导入草案，未上传；列名需与卖家后台当前官方模板核对",
    }


def _escape(value: Any) -> str:
    text = "" if value is None else str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _column_letter(index: int) -> str:
    letters = ""
    while index >= 0:
        letters = chr(65 + index % 26) + letters
        index = index // 26 - 1
    return letters


def write_xlsx(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> Path:
    """Write a single-sheet XLSX using only the standard library."""
    header_cells = "".join(
        f'<c r="{_column_letter(i)}1" t="inlineStr"><is><t>{_escape(name)}</t></is></c>'
        for i, name in enumerate(columns)
    )
    body_rows = []
    for r_index, row in enumerate(rows, start=2):
        cells = "".join(
            f'<c r="{_column_letter(c_index)}{r_index}" t="inlineStr"><is><t>{_escape(row.get(name))}</t></is></c>'
            for c_index, name in enumerate(columns)
        )
        body_rows.append(f'<row r="{r_index}">{cells}</row>')

    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData><row r=\"1\">{header_cells}</row>{''.join(body_rows)}</sheetData></worksheet>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Listings" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


def write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in columns})
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build an import-ready Ozon listing package")
    parser.add_argument("input", help="path to the package payload JSON")
    parser.add_argument("--out-dir", default="output", help="directory for the generated files")
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    package = build_package(payload)
    out_dir = Path(args.out_dir)
    name = str((payload.get("product") or {}).get("article") or "listing")
    write_xlsx(out_dir / f"{name}-ozon-import.xlsx", package["columns"], package["rows"])
    write_csv(out_dir / f"{name}-ozon-import.csv", package["columns"], package["rows"])
    print(json.dumps(package, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
