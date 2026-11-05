"""类目自动匹配：把俄语商品名匹配到 Ozon 的 ``description_category_id`` + ``type_id``。

设计要点：
- 所有网络请求都复用 ``app.ozon_client.call``，本模块不重写任何 HTTP 逻辑。
- 类目匹配（``resolve_category``）是**纯本地计算**，只在 ``fetch_tree`` /
  ``required_attributes`` / ``attribute_values`` 才联网。
- 树节点分两类：
  * 父节点：带 ``category_name`` 与 ``description_category_id``，``children`` 嵌套子树；
  * 叶子节点：代表一个可选的 type，带 ``type_name`` 与 ``type_id``，
    其 ``description_category_id`` 从父链继承。
"""
from __future__ import annotations

import json
import os
from typing import Any

from app import ozon_client

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

_TREE_METHOD = "/v1/description-category/tree"
_ATTR_METHOD = "/v1/description-category/attribute"
_VALUES_METHOD = "/v1/description-category/attribute/values"

DEFAULT_CACHE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".category_tree_cache.json"
)

# 俄语停用词：介词 / 连接词 / 代词 / 数词等对类目判断无帮助的词。
_RU_STOPWORDS = {
    # 介词 / 连接词
    "а", "б", "бы", "в", "во", "да", "для", "до", "же", "за", "и", "из", "изо",
    "или", "им", "к", "ко", "ли", "на", "не", "ни", "но", "о", "об", "обо",
    "от", "по", "под", "при", "про", "с", "со", "то", "у", "уж", "уже", "чтоб",
    "что", "чтобы", "эта", "это", "эти",
    # 代词 / 助词
    "я", "мы", "вы", "он", "она", "они", "ты", "свой", "мой", "наш", "ваш",
    "его", "ее", "их", "этот", "тот", "самый", "весь", "все",
    # 常见数词（让 “1 шт” 之类不影响匹配）
    "один", "два", "три", "четыре", "пять",
    # 单位 / 量词单独再列一份，双重保险
    "шт",
}

# 单位 / 量词：尺寸、容量、重量、数量。对“属于哪个类目”没有判别力。
_RU_UNITS = {
    "см", "мм", "м", "л", "кг", "г", "мл", "шт", "уп", "пара", "компл",
    "набор", "шт.", "л.", "г.", "мл.", "см.", "мм.", "кг.", "уп.",
}

# type_name 命中权重 vs 父链命中权重。
_TYPE_WEIGHT = 1.0
_PARENT_WEIGHT = 0.5


# ---------------------------------------------------------------------------
# 文本归一化
# ---------------------------------------------------------------------------

def normalize(text: str) -> list[str]:
    """把一段俄文转成可比对的词元列表。

    - 转小写；
    - 非字母数字字符视为分隔符；
    - 丢弃纯数字（30）、含数字的尺寸/型号噪声（42x60）；
    - 丢弃俄语停用词与单位（для, с, в, на, см, л, кг ...）。
    """
    if not text:
        return []
    tokens: list[str] = []
    buf: list[str] = []
    for ch in str(text).lower():
        if ch.isalnum():
            buf.append(ch)
        elif buf:
            tokens.append("".join(buf))
            buf = []
    if buf:
        tokens.append("".join(buf))

    out: list[str] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.isdigit():
            continue
        if any(c.isdigit() for c in tok):  # 42x60, 100мл 之类的噪声
            continue
        if tok in _RU_STOPWORDS or tok in _RU_UNITS:
            continue
        out.append(tok)
    return out


def _unwrap(resp: Any) -> Any:
    """Ozon 多数接口把数据放在 ``result`` 字段里；少数直接返回数组。"""
    if isinstance(resp, dict) and "result" in resp:
        return resp["result"]
    return resp


# ---------------------------------------------------------------------------
# 联网接口
# ---------------------------------------------------------------------------

def fetch_tree(*, language: str = "RU", transport=None) -> list[dict]:
    """拉取完整类目树（约 8000 节点，联网较慢，约 10+ 秒）。"""
    resp = ozon_client.call(_TREE_METHOD, {"language": language}, transport)
    tree = _unwrap(resp)
    return tree if isinstance(tree, list) else []


def required_attributes(
    description_category_id: int,
    type_id: int,
    *,
    language: str = "RU",
    transport=None,
    only_required: bool = True,
) -> list[dict]:
    """读取某类目(type)的全部属性，默认只返回 ``is_required=True`` 的必填项。

    ``only_required=False`` 时返回全部属性（含可选属性），方便上层取属性字典值。
    """
    payload = {
        "description_category_id": description_category_id,
        "type_id": type_id,
        "language": language,
    }
    resp = ozon_client.call(_ATTR_METHOD, payload, transport)
    attrs = _unwrap(resp)
    if not isinstance(attrs, list):
        return []
    if only_required:
        attrs = [a for a in attrs if a.get("is_required")]
    return attrs


def attribute_values(
    description_category_id: int,
    type_id: int,
    attribute_id: int,
    *,
    language: str = "RU",
    transport=None,
    limit: int = 5000,
) -> list[dict]:
    """读取某个属性的可选字典值（如 8229 Тип 的取值）。"""
    payload = {
        "description_category_id": description_category_id,
        "type_id": type_id,
        "attribute_id": attribute_id,
        "language": language,
        "limit": limit,
    }
    resp = ozon_client.call(_VALUES_METHOD, payload, transport)
    vals = _unwrap(resp)
    return vals if isinstance(vals, list) else []


# ---------------------------------------------------------------------------
# 磁盘缓存
# ---------------------------------------------------------------------------

def load_cached_tree(path: str | None = None) -> list[dict]:
    """读取磁盘缓存的类目树；文件不存在或损坏时返回空列表（不抛异常）。"""
    target = path or DEFAULT_CACHE_PATH
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def save_cached_tree(tree: list[dict], path: str | None = None) -> str:
    """把类目树写入磁盘缓存，返回实际写出的路径。"""
    target = path or DEFAULT_CACHE_PATH
    parent = os.path.dirname(target)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(tree, fh, ensure_ascii=False, indent=2)
    return target


# ---------------------------------------------------------------------------
# 树扁平化 + 匹配（纯本地）
# ---------------------------------------------------------------------------

def _node_keywords(type_name: str, path_prefix: str) -> list[str]:
    """构造一个叶子的 ``score_keywords``：type_name 的词 + 父链各段词。"""
    type_tokens = normalize(type_name)
    parent_tokens = normalize(path_prefix.replace("/", " "))
    seen: list[str] = []
    for tok in type_tokens + parent_tokens:
        if tok not in seen:
            seen.append(tok)
    return seen


def flatten_tree(nodes: list[dict]) -> list[dict]:
    """把嵌套树压平成叶子列表，每项形如：
        {"description_category_id": int|None, "type_id": int|None,
         "type_name": str, "path": "父/父/子/类型名", "score_keywords": [str,...]}
    """
    result: list[dict] = []

    def walk(node_list, category_id, path_prefix):
        for node in node_list or []:
            if not isinstance(node, dict):
                continue
            cid = node.get("description_category_id", category_id)
            type_name = node.get("type_name")
            if type_name is not None:
                # 叶子：代表一个可选 type
                name = str(type_name)
                path = "/".join(p for p in (path_prefix, name) if p)
                result.append({
                    "description_category_id": cid if cid is not None else None,
                    "type_id": node.get("type_id"),
                    "type_name": name,
                    "path": path,
                    "score_keywords": _node_keywords(name, path_prefix),
                })
            else:
                # 父节点：继续往下递归，并传递 category_id 与路径前缀
                cat_name = str(node.get("category_name", ""))
                new_prefix = "/".join(p for p in (path_prefix, cat_name) if p)
                walk(node.get("children") or [], cid, new_prefix)

    walk(nodes, None, "")
    return result


def resolve_category(
    query: str,
    *,
    tree: list[dict] | None = None,
    language: str = "RU",
    transport=None,
    min_score: float = 0.34,
    top_k: int = 3,
) -> dict:
    """把俄语商品名匹配到最合适的类目(type)。

    返回 ``{"matched": bool, "candidates": [...], "best": dict|None, "query": query}``。
    记 ``hits = 命中type词*1.0 + 命中父链词*0.5``，则
    ``recall = hits / 查询词总数``，``precision = 命中type词数 / type词总数``，
    ``score = (recall + precision) / 2``，归一 0..1。
    两个视角取平均，长标题自带一堆修饰词时就不会把分数压得过低。
    仅返回 ``score > 0`` 的候选并降序排列；``best`` 分数 ``>= min_score`` 才算匹配成功。
    """
    if tree is None:
        tree = load_cached_tree()
    flat = flatten_tree(tree) if tree else []
    query_tokens = set(normalize(query or ""))

    if not query_tokens or not flat:
        return {"matched": False, "candidates": [], "best": None, "query": query}

    candidates: list[dict] = []
    for leaf in flat:
        type_tokens = normalize(leaf["type_name"])          # 词列表（用于计数/覆盖率）
        type_set = set(type_tokens)
        parent_part = leaf["path"].rsplit("/", 1)[0] if "/" in leaf["path"] else ""
        parent_tokens = set(normalize(parent_part.replace("/", " ")))

        type_hits = query_tokens & type_set
        # 父链命中排除已经在 type 里命中的词，避免重复计分
        parent_hits = (query_tokens & parent_tokens) - type_hits

        hits = len(type_hits) * _TYPE_WEIGHT + len(parent_hits) * _PARENT_WEIGHT
        # 两个视角看同一个命中数：
        #   recall    —— 这条叶子解释了多少「查询」
        #   precision —— 「查询」解释了多少这条叶子的名字
        # 取平均，避免长标题因为多带了几个修饰词就把分数稀释掉
        # （旧实现只算 recall，长标题会把满分压到 0.18，触发误报）。
        recall = hits / len(query_tokens)
        precision = len(type_hits) / len(type_set) if type_set else 0.0
        score = (recall + precision) / 2
        if score > 1.0:
            score = 1.0

        if score > 0:
            # 同分时用“名称被查询词覆盖率”做二次排序：
            # 覆盖率越高，说明这个 type 的名字越能被查询完整解释，越该优先；
            # 覆盖率相同则偏好更具体（词更多）的 type（如“подушка для шеи”优于裸“подушка”）。
            covered = len(type_set & query_tokens)
            coverage = covered / len(type_set) if type_set else 0.0
            candidates.append({
                "leaf": leaf,
                "score": round(score, 4),
                "_coverage": coverage,
                "_ntok": len(type_tokens),
            })

    # 分数降序；同分按覆盖率降序、词数降序，最后按 type_name 升序，保证可复现
    candidates.sort(
        key=lambda c: (-c["score"], -c["_coverage"], -c["_ntok"], c["leaf"]["type_name"])
    )
    candidates = candidates[:top_k]

    out: list[dict] = []
    for c in candidates:
        item = dict(c["leaf"])
        item["score"] = c["score"]
        out.append(item)

    best = out[0] if out else None
    matched = bool(best) and best["score"] >= min_score
    return {"matched": matched, "candidates": out, "best": best, "query": query}
