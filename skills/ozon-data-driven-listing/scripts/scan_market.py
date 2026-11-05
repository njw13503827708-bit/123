"""Normalise, de-duplicate and compliance-screen Ozon market scan rows.

Pure standard library: the workbook converter needs pandas, but scan rows
arrive from the UI as JSON or CSV, so no third-party dependency is required
here. Nothing is fetched from Ozon; rows are always user-supplied exports.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from typing import Any


class ScanError(ValueError):
    pass

MARKETS = {"RU", "KZ", "BY", "KG"}
KINDS = {"observed", "calculated", "inferred"}

# Category keywords that must not be auto-approved. Flagging is not a legal
# determination; it only forces human review before any recommendation.
RESTRICTED_KEYWORDS = (
    "knife", "нож", "weapon", "оруж", "vape", "вейп", "tobacco", "табак",
    "alcohol", "алкогол", "medicine", "лекарств", "supplement", "бад",
    "certificate required", "сертификат",
)

TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2})?")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _key(record: dict[str, Any]) -> str:
    """Identity for de-duplication: explicit id first, then the source link."""
    candidate_id = _text(record.get("candidate_id"))
    if candidate_id:
        return "id:" + candidate_id.lower()
    source = _text(record.get("source"))
    if source:
        return "url:" + source.lower()
    return "name:" + _text(record.get("candidate")).lower()


def _freshness(record: dict[str, Any]) -> tuple[int, str]:
    """Sort key for keeping the newest observation. Missing time sorts last."""
    collected = _text(record.get("collected_at"))
    if not collected:
        return (0, "")
    return (1, collected)


def screen_record(record: dict[str, Any], *, brands_to_avoid: list[str] | None = None) -> dict[str, Any]:
    """Attach compliance flags and gap notes to one row. Never decides for the user."""
    blob = " ".join(_text(record.get(field)) for field in ("candidate", "brand", "category", "source")).lower()
    flags: list[str] = []
    for keyword in RESTRICTED_KEYWORDS:
        if keyword in blob:
            flags.append(f"受限关键词：{keyword}")
    for brand in brands_to_avoid or []:
        if brand and brand.lower() in blob:
            flags.append(f"竞品品牌：{brand}")

    gaps: list[str] = []
    if not _text(record.get("collected_at")):
        gaps.append("collected_at")
    if not _text(record.get("source")):
        gaps.append("source")
    if record.get("confidence") is None:
        gaps.append("confidence")

    return {
        **record,
        "compliance_flags": flags,
        "missing_fields": gaps,
        "needs_manual_review": bool(flags),
        "truth_label": {
            "observed": "事实",
            "calculated": "计算",
            "inferred": "推测",
        }.get(_text(record.get("kind")), "事实"),
    }


def scan_market(payload: dict[str, Any]) -> dict[str, Any]:
    """De-duplicate, screen and summarise a batch of scan rows."""
    if not isinstance(payload, dict):
        raise ScanError("payload must be an object")

    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ScanError("rows must be an array")
    if not rows:
        raise ScanError("rows 不能为空")

    market = _text(payload.get("market")) or "RU"
    if market not in MARKETS:
        raise ScanError("market must be RU, KZ, BY, or KG")

    brands = payload.get("brands_to_avoid") or []
    if not isinstance(brands, list):
        raise ScanError("brands_to_avoid must be an array")

    seen: dict[str, dict[str, Any]] = {}
    duplicates: list[dict[str, str]] = []
    for raw in rows:
        if not isinstance(raw, dict):
            raise ScanError("each row must be an object")
        record = dict(raw)
        record["market"] = _text(record.get("market")) or market
        kind = _text(record.get("kind")) or "observed"
        if kind not in KINDS:
            raise ScanError("kind must be observed, calculated, or inferred")
        record["kind"] = kind
        identity = _key(record)
        if identity in seen:
            duplicates.append({"key": identity, "kept": _text(seen[identity].get("candidate"))})
            if _freshness(record) > _freshness(seen[identity]):
                seen[identity] = record
            continue
        seen[identity] = record

    screened = [screen_record(record, brands_to_avoid=brands) for record in seen.values()]
    screened.sort(key=lambda item: (_freshness(item)[0], _text(item.get("candidate"))), reverse=True)

    review = [item for item in screened if item["needs_manual_review"]]
    missing_time = [item for item in screened if "collected_at" in item["missing_fields"]]
    stale = [item for item in screened if not TIMESTAMP_PATTERN.match(_text(item.get("collected_at")))]

    return {
        "mode": "市场扫描",
        "market": market,
        "records": screened,
        "counts": {
            "input": len(rows),
            "unique": len(screened),
            "duplicates_removed": len(duplicates),
            "needs_manual_review": len(review),
            "missing_collected_at": len(missing_time),
            "unparseable_timestamp": len(stale),
        },
        "duplicates": duplicates,
        "caveats": [
            "数据来源为用户自行导出的文件，本报告未访问 Ozon 页面",
            "合规标记只用于触发人工复核，不构成法律判定",
            "去重依据为 candidate_id 或来源链接，同名不同链接不会合并",
        ],
        "requires_approval": True,
    }


def rows_from_csv(path: str) -> list[dict[str, Any]]:
    """Parse a comma-separated export. Quoted commas are handled by the csv module."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def main() -> int:
    parser = argparse.ArgumentParser(description="Screen an Ozon market scan export")
    parser.add_argument("input", help="path to a scan JSON or CSV file")
    parser.add_argument("--market", default="RU")
    args = parser.parse_args()

    path = args.input
    if path.lower().endswith(".csv"):
        rows = rows_from_csv(path)
    else:
        rows = json.loads(open(path, encoding="utf-8").read())
        if isinstance(rows, dict):
            rows = rows.get("rows", [])

    try:
        print(json.dumps(scan_market({"rows": rows, "market": args.market}), ensure_ascii=False, indent=2))
    except ScanError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
