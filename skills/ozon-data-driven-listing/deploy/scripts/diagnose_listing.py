"""Diagnose a seller's own Ozon listing from their own metrics.

Only seller-side metrics are accepted. Outputs are ranked, reversible
experiments with explicit sample-size caveats, never causal claims.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any


MARKETS = {"RU", "KZ", "BY", "KG"}

# Minimum observations before a rate is allowed to carry a conclusion.
SAMPLE_FLOOR = {"impressions": 1000, "clicks": 100, "orders": 30}

# Conservative funnel thresholds. Override per category when evidence exists.
THRESHOLDS = {
    "min_impressions": 1000.0,
    "min_ctr": 0.01,
    "min_cart_rate": 0.08,
    "min_cart_to_order": 0.25,
    "max_return_rate": 0.10,
}


class DiagnosticsError(ValueError):
    pass


def _number(payload: dict[str, Any], key: str) -> float | None:
    value = payload.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DiagnosticsError(f"{key} must be a number")
    if value != value or value in (float("inf"), float("-inf")):
        raise DiagnosticsError(f"{key} must be finite")
    if value < 0:
        raise DiagnosticsError(f"{key} must not be negative")
    return float(value)


def _rate(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or not denominator:
        return None
    return numerator / denominator


def _sample_state(observed: float | None, floor: float) -> str:
    if observed is None:
        return "missing"
    if observed < floor:
        return "insufficient"
    return "adequate"


def _metric(value: float | None, *, basis: str, floor: float | None = None) -> dict[str, Any]:
    observed = None if value is None else round(value, 6)
    state = None if floor is None else _sample_state(value, floor)
    return {
        "value": observed,
        "label": "计算",
        "basis": basis,
        "sample": state,
    }


def _symptoms(metrics: dict[str, Any], thresholds: dict[str, float]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    impressions = metrics["impressions"]["value"]
    clicks = metrics["clicks"]["value"]
    orders = metrics["orders"]["value"]

    if impressions is not None and impressions < thresholds["min_impressions"]:
        found.append({
            "code": "low_impressions",
            "title": "曝光不足",
            "evidence": f"曝光 {int(impressions)} 低于参考阈值 {int(thresholds['min_impressions'])}",
            "hypothesis": "收录、类目、属性、关键词或可售库存问题；需核验搜索可见性与类目完整度",
        })
    ctr = metrics["ctr"]["value"]
    if ctr is not None and ctr < thresholds["min_ctr"]:
        found.append({
            "code": "low_ctr",
            "title": "有曝光无点击",
            "evidence": f"点击率 {ctr:.2%} 低于参考阈值 {thresholds['min_ctr']:.2%}",
            "hypothesis": "主图、标题、价格、配送承诺或定位缺乏吸引力",
        })
    cart_rate = metrics["cart_rate"]["value"]
    if cart_rate is not None and cart_rate < thresholds["min_cart_rate"]:
        found.append({
            "code": "low_cart_rate",
            "title": "有点击无加购",
            "evidence": f"加购率 {cart_rate:.2%} 低于参考阈值 {thresholds['min_cart_rate']:.2%}",
            "hypothesis": "价值主张、属性完整度、信任、内容或适配度不足",
        })
    cart_to_order = metrics["cart_to_order"]["value"]
    if cart_to_order is not None and cart_to_order < thresholds["min_cart_to_order"]:
        found.append({
            "code": "low_cart_to_order",
            "title": "有加购无订单",
            "evidence": f"加购转化 {cart_to_order:.2%} 低于参考阈值 {thresholds['min_cart_to_order']:.2%}",
            "hypothesis": "价格、促销、配送时效或结账摩擦",
        })
    return_rate = metrics["return_rate"]["value"]
    if return_rate is not None and return_rate > thresholds["max_return_rate"]:
        found.append({
            "code": "high_returns",
            "title": "退货偏高",
            "evidence": f"退货率 {return_rate:.2%} 高于参考阈值 {thresholds['max_return_rate']:.2%}",
            "hypothesis": "预期不符、质量、尺码、包装破损或内容误导",
        })
    if clicks is not None and orders == 0 and clicks >= SAMPLE_FLOOR["clicks"]:
        found.append({
            "code": "no_orders",
            "title": "有点击无成交",
            "evidence": f"点击 {int(clicks)} 且订单为 0",
            "hypothesis": "价格或配送竞争力、评价与信任、属性缺失、库存或可售状态",
        })
    return found


EXPERIMENTS = {
    "low_impressions": {
        "action": "核验并补全类目、属性与关键词，仅调整收录相关字段",
        "metric": "曝光量与搜索可见性",
        "effort": "低",
    },
    "low_ctr": {
        "action": "主图或标题单变量测试（一次只改一个变量）",
        "metric": "点击率 CTR",
        "effort": "中",
    },
    "low_cart_rate": {
        "action": "补充关键属性与卖点内容，核验规格与适配信息",
        "metric": "点击到加购转化率",
        "effort": "中",
    },
    "low_cart_to_order": {
        "action": "核验价格、促销与配送承诺，必要时做单变量价格测试",
        "metric": "加购到订单转化率",
        "effort": "高",
    },
    "high_returns": {
        "action": "复核退货原因与图片/描述一致性，修正误导性表述",
        "metric": "退货率",
        "effort": "中",
    },
    "no_orders": {
        "action": "核验价格竞争力、配送时效、评价与库存可售状态",
        "metric": "订单量与点击到订单转化率",
        "effort": "高",
    },
}


def _experiments(symptoms: list[dict[str, Any]], window: str | None) -> list[dict[str, Any]]:
    rows = []
    for index, symptom in enumerate(symptoms, start=1):
        template = EXPERIMENTS[symptom["code"]]
        rows.append({
            "priority": f"P{index}",
            "code": symptom["code"],
            "action": template["action"],
            "success_metric": template["metric"],
            "observation_window": window or "待填写（建议 7 天或累计 100 次点击以上）",
            "rollback": f"{template['metric']}下降即回滚至改动前版本",
            "confidence": "低",
            "effort": template["effort"],
            "reversibility": "可回滚",
            "label": "推测",
            "note": "相关性观察，不构成因果结论；一次只测试一个变量",
        })
    return rows


def diagnose(payload: dict[str, Any]) -> dict[str, Any]:
    """Turn seller-side metrics into caveated, reversible experiment drafts."""
    if not isinstance(payload, dict):
        raise DiagnosticsError("payload must be an object")

    market = payload.get("market", "RU")
    if market not in MARKETS:
        raise DiagnosticsError("market must be RU, KZ, BY, or KG")

    values = {key: _number(payload, key) for key in (
        "impressions", "clicks", "cart_adds", "orders", "returns", "ad_spend", "ad_revenue"
    )}
    if not any(value is not None for value in values.values()):
        raise DiagnosticsError("至少提供曝光、点击、加购、订单、退货或广告中的一项")

    if values["orders"] and values["clicks"] and values["orders"] > values["clicks"]:
        raise DiagnosticsError("orders must not exceed clicks")
    if values["cart_adds"] and values["clicks"] and values["cart_adds"] > values["clicks"]:
        raise DiagnosticsError("cart_adds must not exceed clicks")
    if values["returns"] and values["orders"] and values["returns"] > values["orders"]:
        raise DiagnosticsError("returns must not exceed orders")
    if values["impressions"] and values["clicks"] and values["clicks"] > values["impressions"]:
        raise DiagnosticsError("clicks must not exceed impressions")

    thresholds = dict(THRESHOLDS)
    overrides = payload.get("thresholds")
    if overrides is not None:
        if not isinstance(overrides, dict):
            raise DiagnosticsError("thresholds must be an object")
        unknown = set(overrides) - set(THRESHOLDS)
        if unknown:
            raise DiagnosticsError("unknown thresholds: " + ", ".join(sorted(unknown)))
        for key, value in overrides.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise DiagnosticsError(f"threshold {key} must be a number")
            if value < 0:
                raise DiagnosticsError(f"threshold {key} must not be negative")
            thresholds[key] = float(value)

    metrics = {
        "impressions": _metric(values["impressions"], basis="卖家后台", floor=SAMPLE_FLOOR["impressions"]),
        "clicks": _metric(values["clicks"], basis="卖家后台", floor=SAMPLE_FLOOR["clicks"]),
        "orders": _metric(values["orders"], basis="卖家后台", floor=SAMPLE_FLOOR["orders"]),
        "ctr": _metric(_rate(values["clicks"], values["impressions"]), basis="点击 / 曝光"),
        "cart_rate": _metric(_rate(values["cart_adds"], values["clicks"]), basis="加购 / 点击"),
        "cart_to_order": _metric(_rate(values["orders"], values["cart_adds"]), basis="订单 / 加购"),
        "click_to_order": _metric(_rate(values["orders"], values["clicks"]), basis="订单 / 点击"),
        "return_rate": _metric(_rate(values["returns"], values["orders"]), basis="退货 / 订单"),
        "acos": _metric(_rate(values["ad_spend"], values["ad_revenue"]), basis="广告花费 / 广告销售额"),
        "cost_per_order": _metric(_rate(values["ad_spend"], values["orders"]), basis="广告花费 / 订单"),
    }

    symptoms = _symptoms(metrics, thresholds)
    caveats = [
        "指标仅归因于卖家自身的商品与广告，不代表竞品私有数据",
        "窗口变化可能受促销、价格、库存、节假日、配送或广告投放变动影响，属混杂因素",
        "以下为待验证实验，不是因果结论",
    ]
    for key, floor in SAMPLE_FLOOR.items():
        if metrics[key]["sample"] == "insufficient":
            caveats.append(f"{key} 样本量 {int(metrics[key]['value'])} 低于 {floor}，相关结论不可靠")
    missing = [key for key, value in values.items() if value is None]
    if missing:
        caveats.append("缺失字段：" + "、".join(missing))

    insufficient = any(metrics[key]["sample"] == "insufficient" for key in SAMPLE_FLOOR)
    confidence = "低" if insufficient or not symptoms else "中"

    return {
        "mode": "链接诊断",
        "market": market,
        "window": payload.get("window"),
        "metrics": metrics,
        "symptoms": symptoms,
        "experiments": _experiments(symptoms, payload.get("window")),
        "caveats": caveats,
        "confidence": confidence,
        "missing_fields": missing,
        "requires_approval": True,
        "note": "任何改图、改标题、改价、改属性或投放动作，均需先提供精确预览并获得明确批准",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose an Ozon listing from seller-side metrics")
    parser.add_argument("input", nargs="?", help="path to a metrics JSON file, or - for stdin")
    args = parser.parse_args()
    raw = sys.stdin.read() if args.input in (None, "-") else open(args.input, encoding="utf-8").read()
    try:
        print(json.dumps(diagnose(json.loads(raw)), ensure_ascii=False, indent=2))
    except DiagnosticsError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
