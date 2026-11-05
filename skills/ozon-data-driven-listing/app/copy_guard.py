"""俄语文案的硬性红线：清洗、长度校验、标签规范化。

来源是卖家给定的《OZON 俄语跨境商品文案专家提示词》。这一层是**服务端兜底**：
即使上游文案由大模型生成，落库前也必须再过一遍这里的红线，否则违规内容会
直接进 Ozon 审核队列。

三类规则：

1. 商业供货/营销信息清零（发货、物流、价格、促销、库存、销量、售后、货源…）。
   这些词出现在文案里属于平台明令禁止，必须删除而不是改写话术。
2. IP 名称替换为通用词 ``мультяшный принт``，规避俄区版权风险。
3. 字符红线：俄语标题 <= 130 字符；标签必须是 ``#`` 开头、单词间用 ``_``、
   单条 <= 25 字符且不含空格/顿号/斜杠。

所有函数都是纯函数，不依赖网络与第三方库，方便单测。
"""

from __future__ import annotations

import re

TITLE_LIMIT = 130
TAG_LIMIT = 25
MAX_TAGS = 15

# 通用替代词：卡通 IP 一律降级为「动漫印花」。
IP_REPLACEMENT = "мультяшный принт"

# 商业供货 / 营销类词，命中即整句删除。
FORBIDDEN_ZH = (
    "发货地", "发货时效", "发货时间", "揽收", "物流", "运费", "包邮", "快递",
    "定制", "贴牌", "来图定做", "来图定制", "工厂", "货源", "批发市场", "批发",
    "1688", "拿货", "起订量", "阶梯价", "阶梯价格", "标价", "价格", "优惠券",
    "满减", "首单", "分期", "银行优惠", "库存", "清仓", "促销", "活动价",
    "复购率", "销量", "好评率", "回头率", "店铺年限", "无理由", "退货包运费",
    "晚发赔付", "代发", "分销", "铺货", "比价", "包退", "包换", "厂家直销",
)

# 俄语侧的对应表达（词根匹配，避免格变化漏网）。
# 刻意避开容易误伤的短词根：``склад`` 会命中「складной 折叠」、
# ``цен`` 会命中「центр 中心」、``почт`` 会命中「почти 几乎」，
# 这些是正常商品属性，误删整句比漏删更伤文案。
FORBIDDEN_RU_STEMS = (
    "доставк", "отправк", "пересылк", "почтовая", "почтой", "почты",
    "курьер", "самовывоз", "бесплатн", "скидк", "акци", "распродаж",
    "промо", "купон", "бонус", "оплат", "стоимост", "тамож", "поставщик",
    "оптов", "партия", "партии", "на складе", "со склада", "склад продавца",
    "продаж", "рейтинг", "отзыв", "возврат", "обмен товара", "сервисное",
    "фабрик", "производств", "пошив", "под заказ", "мин. заказ", "розниц",
    "цена", "цены", "цену", "цене", "ценой", "прайс", "недорого",
)

# 卡通 / 影视 IP 名称（小写匹配）。
IP_NAMES = (
    "дисней", "disney", "марвел", "marvel", "санрио", "sanrio",
    "hello kitty", "халло китти", "хелло китти", "человек-паук", "spider-man",
    "spiderman", "бэтмен", "batman", "супермен", "superman", "покемон",
    "pokemon", "микки маус", "mickey", "майнкрафт", "minecraft", "лего", "lego",
    "холодное сердце", "frozen", "эльза", "барби-кукла", "том и джерри",
    "черепашки-ниндзя", "трансформер", "трансформеры", "gundam", "гандам",
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+|(?<=[。！？；])")
_TAG_STRIP = re.compile(r"[^0-9A-Za-zА-Яа-яЁё_]+")
_SPACES = re.compile(r"[ \t\u00a0]{2,}")


def _has_forbidden(sentence: str) -> bool:
    lowered_zh = sentence.lower()
    if any(word.lower() in lowered_zh for word in FORBIDDEN_ZH):
        return True
    lowered_ru = sentence.lower()
    return any(stem in lowered_ru for stem in FORBIDDEN_RU_STEMS)


def replace_ip(text: str) -> str:
    """把卡通 IP 名称替换为通用词。"""
    if not text:
        return text
    out = text
    lowered = out.lower()
    for name in IP_NAMES:
        if name in lowered:
            out = re.sub(re.escape(name), IP_REPLACEMENT, out, flags=re.IGNORECASE)
            lowered = out.lower()
    return out


def sanitize(text: str) -> str:
    """删除含禁令的句子、替换 IP 名称，并压掉多余空白。

    逐句处理而不是整段删除：一句违规不应让整篇文案归零。
    """
    if not text:
        return ""
    kept: list[str] = []
    for chunk in _SENTENCE_SPLIT.split(text):
        if not chunk or not chunk.strip():
            continue
        if _has_forbidden(chunk):
            continue
        kept.append(chunk.strip())
    merged = "\n".join(kept) if "\n" in text else " ".join(kept)
    merged = replace_ip(merged)
    merged = _SPACES.sub(" ", merged)
    return merged.strip()


def sanitize_list(items) -> list[str]:
    if not items:
        return []
    if isinstance(items, str):
        items = [items]
    out: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        clean = sanitize(item)
        if clean:
            out.append(clean)
    return out


def _truncate_at_word(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space >= limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:-")


def enforce_title(title: str, limit: int = TITLE_LIMIT) -> tuple[str, bool]:
    """返回 (合规标题, 是否在限制内)。超长按词边界截断。"""
    clean = sanitize((title or "").strip().replace("\n", " "))
    clean = _SPACES.sub(" ", clean)
    ok = len(clean) <= limit
    return _truncate_at_word(clean, limit), ok


def normalize_tags(tags, limit: int = TAG_LIMIT) -> list[str]:
    """把任意形态的标签整理成 ``#слово_слово``，并丢掉无效项。

    - 字符串输入：按空白/顿号/斜杠切分成多条标签（"#a #b" -> 两条）。
    - 列表输入：**每个元素就是一条标签**，元素内部的空格转成下划线
      （"#Geely Xingyuan" -> "#Geely_Xingyuan"），不能再拆成两条，
      否则品牌名会被切碎成两个无意义标签。
    """
    if not tags:
        return []
    if isinstance(tags, str):
        parts = re.split(r"[\s,，、;；/|]+", tags)
    else:
        parts = []
        for item in tags:
            if not isinstance(item, str):
                continue
            # 同一元素里出现多个 '#' 时说明模型把多条标签塞进了一个字符串。
            parts.extend(part for part in re.split(r"#", item) if part.strip())
    out: list[str] = []
    lowered: set[str] = set()
    for part in parts:
        body = (part or "").strip().lstrip("#").strip()
        if not body:
            continue
        body = _TAG_STRIP.sub("_", body).strip("_")
        if not body or body.isdigit():
            continue
        tag = "#" + body
        key = tag.lower()
        if len(tag) > limit or key in lowered:
            continue
        lowered.add(key)
        out.append(tag)
        if len(out) >= MAX_TAGS:
            break
    return out


def tags_to_string(tags) -> str:
    return " ".join(normalize_tags(tags))


def clean_specs(specs) -> list[dict[str, str]]:
    """参数表清洗：只保留两列，未知值统一 ``Не указан``。

    「未知」在俄语里会随名词的性变化（Не указан / Не указана / Не указано），
    这里统一收敛成表头对齐的中性写法，避免同一张表里三种写法混排。
    """
    out: list[dict[str, str]] = []
    if not specs:
        return out
    if isinstance(specs, dict):
        specs = [{"parameter": k, "value": v} for k, v in specs.items()]
    for row in specs:
        if not isinstance(row, dict):
            continue
        name = str(row.get("parameter") or row.get("name") or "").strip()
        value = str(row.get("value") or "").strip()
        if not name:
            continue
        if not value or value in {"-", "—", "?", "未知"} or value.lower().startswith("не указан"):
            value = "Не указан"
        name = sanitize(name)
        value = sanitize(value)
        if not name:
            continue
        out.append({"parameter": name, "value": value or "Не указан"})
    return out
