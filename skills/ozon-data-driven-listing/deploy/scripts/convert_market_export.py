"""Convert an exported Ozon product workbook into Market Scan imports."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd


COLUMNS = {
    "candidate_id": "商品ID",
    "candidate": "商品名称",
    "source": "商品链接",
    "category_url": "类目链接",
    "image_url": "商品图片",
    "brand": "品牌",
    "sale_price_rub": "销售价格（卢布）",
    "lowest_price_rub": "最低价（卢布）",
    "original_price_rub": "原价（卢布）",
    "reseller_count": "跟卖人数",
    "reseller_lowest_price_rub": "跟卖最低价",
    "delivery_estimate": "预计送达时间",
    "rating": "商品评分",
    "review_count": "评价次数",
}


def value(record: pd.Series, column: str):
    item = record.get(column)
    return None if pd.isna(item) else item


def convert(input_path: Path) -> list[dict]:
    frame = pd.read_excel(input_path, sheet_name=0)
    missing = [source for source in COLUMNS.values() if source not in frame.columns]
    if missing:
        raise ValueError("missing source columns: " + ", ".join(missing))

    records = []
    for _, row in frame.iterrows():
        product_url = value(row, COLUMNS["source"])
        product_id = value(row, COLUMNS["candidate_id"])
        if not product_url or not product_id:
            continue
        item = {field: value(row, source) for field, source in COLUMNS.items()}
        item["candidate_id"] = str(item["candidate_id"])
        item.update({
            "market": "RU",
            "kind": "observed",
            "truth_label": "事实",
            "source_file": input_path.name,
            "collected_at": None,
            "confidence": None,
            "compliance_status": "needs_manual_review",
            "missing_fields": [
                "collected_at",
                "procurement and logistics costs",
                "product facts",
                "certification and intellectual-property review",
            ],
        })
        records.append(item)
    return records


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    records = convert(args.input)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "ozon_market_scan_from_china.json"
    csv_path = args.output_dir / "ozon_market_scan_from_china.csv"
    json_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    pd.DataFrame(records).to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(json.dumps({"records": len(records), "json": str(json_path), "csv": str(csv_path)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
