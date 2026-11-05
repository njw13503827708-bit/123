"""把卖家给定的两份专家提示词固化成可复用、可测试的提示词构造器。

* 《OZON 俄语跨境商品文案专家提示词》 -> :func:`build_copy_prompt`
  产出固定 7 模块的俄语文案，返回严格 JSON，便于前端把结果直接交回后端组装。
* 《生成图专家提示词》 -> :func:`build_image_prompts`
  按图片角色产出可直接粘贴到出图工具的 3:4 生图提示词。

提示词放在服务端而不是浏览器，是为了让"规范"只有一份来源：改这里，
前端和离线脚本同时生效，也方便单测锁定 7 模块顺序与字符红线。
"""

from __future__ import annotations

import json
from typing import Any

from app import copy_guard

TITLE_LIMIT = copy_guard.TITLE_LIMIT
TAG_LIMIT = copy_guard.TAG_LIMIT

# 固定 7 模块，顺序不可调换、不可合并缺项。
MODULES = (
    "title_ru",
    "tags",
    "short_description",
    "full_description",
    "infographic_titles",
    "key_benefits",
    "specs",
)

MODULE_LABELS = {
    "title_ru": "Товарный заголовок",
    "tags": "Теги",
    "short_description": "Краткое описание",
    "full_description": "Полное описание",
    "infographic_titles": "Заголовки для инфографики",
    "key_benefits": "Ключевые преимущества",
    "specs": "Таблица технических параметров",
}

SYSTEM_PROMPT = f"""你是专属 OZON 俄语跨境商品文案专家。所有产出严格适配俄罗斯 OZON 平台上架规范，\
全程中俄双语逻辑对齐，不出现中式俄语、机翻语病，使用俄罗斯本土箱包 / 五金 / 户外 / 童装行业通用词汇。

【硬性内容禁令·全品类永久禁止写入文案】
绝对禁止：发货地、发货时效、揽收速度、物流运费、包邮、定制、贴牌、来图定做、工厂、货源、批发市场、\
1688、拿货、批发、起订量、阶梯价格、任何标价、优惠券、满减、首单优惠、分期、银行优惠、库存数量、\
清仓倒计时、促销活动、复购率、销量、好评率、回头率、店铺年限、售后（7天无理由、退货包运费、晚发赔付）、\
代发、分销铺货、比价等一切商业供货营销信息。文案只保留商品本身的物理属性。

【IP 侵权禁令】迪士尼、漫威、三丽鸥等所有卡通专有 IP 名称全部删除，统一替换为通用词 мультяшный принт。

【无多余品牌营销】禁止反复强调品牌，仅参数栏可填写货号、品牌名，正文不堆砌品牌。

【字符强制约束·红线，必须逐条自检】
- 俄语商品标题总字符数 <= {TITLE_LIMIT}，逐字核验。
- 标签必须 # 开头，单词之间用下划线 _，禁止空格、顿号、斜杠；单条标签整体 <= {TAG_LIMIT} 字符。
- 简介精简不冗余；详情分段通顺、无重复。
- 单位统一：см（厘米）、л（升）、г / кг（克 / 千克），不混用中文单位。

【翻译 & 词汇行业标准】
面料：尼龙=нейлон；牛津布=ткань Оксфорд；涤纶 / 聚酯纤维=полиэстер；软皮=мягкая кожа；纺织品=текстильная ткань。
背负：弧形肩带=изогнутые лямки；气垫背带=амортизационные лямки；护脊 / 减负=ортопедический / разгрузка нагрузки。
户外战术：迷彩=камуфляж；骑行=велосипед；徒步=пеший поход。
童装年龄：幼儿园=детский сад；小班=младшая группа；中班=средняя группа；小学 1-6 классы。
适配人群中性词统一：Универсальный (мальчики, девочки / мужчины, женщины)。

【兜底要求】
客户提供的中文原始信息里，只要属于「商品实物属性」全部保留并转俄语；只要属于「商家售卖、物流、优惠、\
工厂、售后」全部清零删除。原图中的尺寸、重量、配色、面料必须 100% 如实录入，绝不编造参数；\
页面没有标注的重量 / 尺寸 / 容量，一律写「Не указан」，禁止瞎编。
俄语拒绝生硬机翻长句，拆成短句，符合俄罗斯普通人网购阅读习惯。
禁止夹带任何中文混入俄语正文。

【输出的 7 大模块·固定顺序、不可调换、不可缺项】
1. Товарный заголовок  -> 字段 title_ru
2. Теги                 -> 字段 tags（字符串数组，每条 #_ 格式）
3. Краткое описание     -> 字段 short_description
4. Полное описание      -> 字段 full_description（通顺长文，可用 \\n 分段）
5. Заголовки для инфографики -> 字段 infographic_titles（3-5 条俄语短句标题，供主图排版）
6. Ключевые преимущества     -> 字段 key_benefits（3-6 条短句俄语卖点，可带数字与单位）
7. Таблица технических параметров -> 字段 specs（对象数组，仅两列 parameter / value）

【输出格式·必须严格遵守】
只输出一个 JSON 对象，不要 Markdown 代码块，不要任何解释性文字、前言或后记。\
JSON 必须能被 JSON.parse 直接解析。所有俄语正文里不得出现中文字符。
结构如下（值为示例，请按真实商品替换）：
{{
  "title_ru": "俄语商品标题（<= {TITLE_LIMIT} 字符）",
  "tags": ["#тег_один", "#тег_два"],
  "short_description": "俄语简介",
  "full_description": "俄语完整详情",
  "infographic_titles": ["俄语短句标题 1", "俄语短句标题 2"],
  "key_benefits": ["俄语卖点 1", "俄语卖点 2", "俄语卖点 3"],
  "specs": [{{"parameter": "Материал", "value": "нейлон"}}, {{"parameter": "Вес", "value": "Не указан"}}]
}}"""

# 出图角色：默认「1 张白底主图（Ozon 主图禁文字）+ 若干带俄语文案的附加图」。
DEFAULT_IMAGE_ROLES = ("主图（纯白底·无文字）", "核心卖点", "使用场景", "尺寸规格", "材质细节", "包装内容物")

_IMAGE_BASE = (
    "你是专业的 OZON 跨境电商主图设计与图生图制作专家。基于我上传的商品原图，"
    "生成一张符合 OZON 平台展示风格的 {ratio} 商品图。只生成 1 张成品图，不要多方案。\n"
    "【商品主体绝对不能改变】严格完整保留原图中的商品主体：外形、结构、比例、尺寸、颜色、材质不变；"
    "正面/侧面/细节特征、按钮、接口、纹理不变；商品 logo、图案、文字、标签、参数信息不变；"
    "不得变形、拉伸、压缩、旋转过度；不得重新设计或替换商品。商品是画面第一视觉中心，"
    "所有场景、文字、光影都只能服务于商品展示，不能遮挡商品主体。\n"
    "【构图】主体居中规整，商品占画面主要区域；背景使用与商品功能匹配的真实使用场景，"
    "画面干净、商业感强，避免杂乱、低质感和廉价感。\n"
    "【视觉风格】写实产品商业摄影风格，柔和干净的光影，高清 2K 画质，背景与商品自然融合，"
    "主体边缘清晰，反光、阴影、透视合理，整体色调干净、明亮、有品质感，符合俄罗斯电商展示习惯，"
    "不要过度炫技或复杂艺术化效果。\n"
    "【禁止】改变商品主体、变形、生成多余物品、背景杂乱、文字模糊、俄语错误、乱码、水印、二维码、"
    "无关品牌标识、人物手部或身体遮挡商品、场景压过商品主体、过度装饰、低清晰度、商品不完整。\n"
    "【重要】不要添加任何水印、签名或平台角标；画面底部保留约 4% 的纯净背景，便于后期裁切。"
)


def build_copy_prompt(title_zh: str, facts: Any = None, keywords: Any = None) -> dict[str, str]:
    """构造云 LLM 的 system / user 提示词。"""
    parts = [f"中文商品标题（唯一必须依据）：{title_zh}"]
    if facts:
        parts.append("已确认的商品事实（如实使用，缺失的不要编造）：" + json.dumps(facts, ensure_ascii=False))
    if keywords:
        parts.append("可用关键词证据（自然埋词，禁止堆词）：" + json.dumps(keywords, ensure_ascii=False))
    parts.append(
        f"请输出上述 7 大模块的 JSON：{', '.join(MODULES)}。"
        f"标题必须 <= {TITLE_LIMIT} 字符，每条标签必须 #_ 格式且 <= {TAG_LIMIT} 字符，"
        "重量/尺寸/容量未知一律写「Не указан」。只输出 JSON。"
    )
    return {"system": SYSTEM_PROMPT, "user": "\n\n".join(parts), "modules": list(MODULES)}


def _spec_line(specs: list[dict[str, str]], limit: int = 8) -> str:
    """图上只标已知参数：把「Не указан」画到图上既没用又误导买家。"""
    known = [s for s in specs if s.get("value") and not s["value"].lower().startswith("не указан")]
    return "；".join(f"{s['parameter']}: {s['value']}" for s in known[:limit])


def build_image_prompts(
    copy: dict[str, Any],
    specs: list[dict[str, str]] | None = None,
    roles: list[str] | None = None,
    ratio: str = "3:4",
) -> list[dict[str, str]]:
    """按角色生成可直接粘贴使用的生图提示词。

    主图单独走「纯白底 + 无任何文字」，因为 Ozon 主图禁用文字；带俄语大标题的
    信息图只能作为附加图。是否主图**只看角色名**里有没有「主图」，这样调用方
    传自定义角色时不会被"第一张"这个位置误判。
    """
    copy = copy or {}
    title = copy_guard.enforce_title(str(copy.get("title_ru") or ""))[0]
    short = copy_guard.sanitize(str(copy.get("short_description") or ""))
    benefits = copy_guard.sanitize_list(copy.get("key_benefits"))[:4]
    info_titles = copy_guard.sanitize_list(copy.get("infographic_titles"))
    clean_specs = copy_guard.clean_specs(specs if specs is not None else copy.get("specs"))
    spec_line = _spec_line(clean_specs)

    role_list: list[tuple[str, str]] = []
    for item in roles or DEFAULT_IMAGE_ROLES:
        if isinstance(item, dict):
            role_list.append((str(item.get("role") or ""), str(item.get("heading") or "")))
        else:
            role_list.append((str(item), ""))

    out: list[dict[str, str]] = []
    for position, (role, heading_override) in enumerate(role_list, start=1):
        index = position
        is_main = "主图" in role or role.strip().lower().startswith("main")
        head = _IMAGE_BASE.format(ratio=ratio)
        if is_main:
            body = (
                "【本张图】Ozon 商品主图。纯白背景 RGB(255,255,255)，商品居中，"
                "主体占画面 60% 以上，构图规整、光影干净。\n"
                "【绝对禁止任何文字】主图不允许出现俄语标题、卖点、参数、促销标签、水印、logo、二维码，"
                "画面里只能有商品本身和纯净白底。\n"
                f"（仅供你理解商品，不要画进图里：{title}）"
            )
        else:
            # 大标题优先用调用方指定的信息图短句；没指定才从 LLM 的信息图标题里轮换。
            # 商品全称有 100 多个字符，直接当大标题在画面上排不下。
            heading = heading_override or (
                info_titles[(index - 2) % len(info_titles)] if info_titles
                else copy_guard.enforce_title(title, 48)[0]
            )
            sub = "\n".join(f"- {b}" for b in benefits) or f"- {short}"
            body = (
                f"【本张图】{role}（第 {index} 张，Ozon 附加图）。\n"
                f"【大标题·画面上方，醒目大号，必须逐字拼写正确、无乱码】{heading}\n"
                f"【商品全称·版面允许时放在大标题下方一行小字，不要喧宾夺主】{title}\n"
                f"【卖点副标题（俄语，最多 4 条，排布在画面四周靠边、不遮挡商品主体）】\n{sub}\n"
                + (f"【参数标注·只标已知项，以标签或参数卡片形式放在显眼位置，不遮挡主体】{spec_line}\n" if spec_line else "")
                + "【俄语必须为俄罗斯常用自然表达，禁止机翻感和乱码；文字排版规整，避免重叠、模糊】"
            )
        out.append({
            "index": str(index),
            "role": role,
            "kind": "main" if is_main else "detail",
            "prompt": f"{head}\n{body}",
            "title_ru": title,
            "specs_line": spec_line,
        })
    return out
