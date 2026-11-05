"""把云 LLM 产出的 7 模块俄语文案，转成可直接粘贴到出图工具的 3:4 生图提示词。

用法::

    python scripts/build_image_prompts.py copy.json -o 生图提示词.md
    python scripts/build_image_prompts.py copy.json --role "核心卖点" --role "使用场景"

``copy.json`` 就是云 LLM 输出的那份 JSON（title_ru / tags / short_description /
full_description / infographic_titles / key_benefits / specs）。

第 1 张固定是**纯白底、禁止任何文字**的主图 —— Ozon 主图不允许出现文字，
带俄语大标题的信息图只能当附加图。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.copy_prompt import build_image_prompts  # noqa: E402


def to_markdown(prompts: list[dict[str, str]], title: str = "") -> str:
    lines = ["# OZON 3:4 生图提示词（逐张复制，每张只出 1 张成品图）", ""]
    if title:
        lines += [f"商品：{title}", ""]
    lines += [
        "> 第 1 张是主图：纯白底、禁止任何文字（Ozon 主图硬规）。",
        "> 其余是附加图：俄语大标题在画面上方，卖点副标题靠边排布，不遮挡商品主体。",
        "> 出图后回传，再走 `scripts/finalize_ozon_images.py --crop-bottom 0.045 --aspect 3:4` 裁水印补边框。",
        "",
    ]
    for item in prompts:
        kind = "主图（纯白底·无文字）" if item["kind"] == "main" else "附加图"
        lines += [f"## 第 {item['index']} 张 · {item['role']} · {kind}", "", "```text", item["prompt"], "```", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 OZON 3:4 生图提示词")
    parser.add_argument("copy_json", help="云 LLM 输出的 7 模块 JSON 文件")
    parser.add_argument("-o", "--output", help="输出 markdown 路径；省略则打印到标准输出")
    parser.add_argument("--role", action="append", dest="roles",
                        help='图片角色，可重复；用「角色=大标题」同时指定画面大标题，例如 --role "安装 4 步=УСТАНОВКА В 4 ШАГА"')
    parser.add_argument("--ratio", default="3:4", help="画面比例，默认 3:4")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.copy_json).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("copy json 必须是对象")

    roles = []
    for raw in args.roles or []:
        name, _, heading = raw.partition("=")
        roles.append({"role": name.strip(), "heading": heading.strip()})

    prompts = build_image_prompts(
        data,
        specs=data.get("specs") if isinstance(data.get("specs"), list) else None,
        roles=roles or None,
        ratio=args.ratio,
    )
    text = to_markdown(prompts, str(data.get("title_ru") or ""))
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"已写入 {args.output}（{len(prompts)} 张）")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
