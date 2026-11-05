"""把 AI 生成的商品图处理成可直接上架 Ozon 的成品图。

做三件事，顺序不能反：

1. **裁掉底部水印带。** 生图模型会在右下角加平台水印（"AI生成 / WORKBUDDY"），
   Ozon 禁止图片带水印、logo、二维码。生成时已在提示词里要求底部留空，
   所以直接裁掉底部一条即可，不会切到正文。
2. **补齐目标宽高比。** Ozon 主图建议 3:4 竖图（服装鞋履配饰类固定 3:4）。
   生图给的是 2:3，裁完水印后更窄。这里用**边缘像素复制**把左右补到目标比例——
   不裁商品、不拉伸商品，只延展背景。
3. **归一尺寸并存 JPEG。**

用法：

    python scripts/finalize_ozon_images.py <目录> --crop-bottom 0.045 --aspect 3:4 --size 1600
    python scripts/finalize_ozon_images.py <目录> --rename rename.json --aspect 3:4

``--rename`` 指向一个 JSON 文件，形如 ``{"原文件名.png": "01-glavnoe.jpg"}``。
成品写到 ``<目录>/final/``。不给 ``--aspect`` 时退回正方形白底（``optimize_image``）。
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import image_pipeline  # noqa: E402

SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def _crop_bottom(img, fraction: float):
    """裁掉底部 ``fraction`` 比例的高度。fraction<=0 表示不裁。"""
    if fraction <= 0:
        return img, 0
    width, height = img.size
    cut = int(round(height * fraction))
    if cut <= 0 or cut >= height:
        return img, 0
    return img.crop((0, 0, width, height - cut)), cut


def _stretch_strip(img, box, new_width: int, new_height: int):
    """把 1 像素宽的边缘条拉伸成补边，用于延续背景渐变。"""
    return img.crop(box).resize((new_width, new_height))


def fit_aspect(img, ratio_w: int, ratio_h: int):
    """用边缘像素复制把画面补到目标宽高比，返回 (图, 补了多少像素)。

    只从背景侧延展，商品本体不裁、不缩、不拉伸。
    """
    from PIL import Image

    width, height = img.size
    target = ratio_w / ratio_h
    current = width / height
    if abs(current - target) < 0.004:
        return img, 0

    if current < target:
        new_w = int(round(height * target))
        total = new_w - width
        left = total // 2
        right = total - left
        canvas = Image.new(img.mode, (new_w, height))
        if left > 0:
            canvas.paste(_stretch_strip(img, (0, 0, 1, height), left, height), (0, 0))
        canvas.paste(img, (left, 0))
        if right > 0:
            canvas.paste(_stretch_strip(img, (width - 1, 0, width, height), right, height),
                         (new_w - right, 0))
        return canvas, total

    new_h = int(round(width / target))
    total = new_h - height
    top = total // 2
    bottom = total - top
    canvas = Image.new(img.mode, (width, new_h))
    if top > 0:
        canvas.paste(_stretch_strip(img, (0, 0, width, 1), width, top), (0, 0))
    canvas.paste(img, (0, top))
    if bottom > 0:
        canvas.paste(_stretch_strip(img, (0, height - 1, width, height), width, bottom),
                     (0, new_h - bottom))
    return canvas, total


def finalize(source: Path, target: Path, *, crop_bottom: float, aspect, size: int,
             quality: int) -> dict:
    from PIL import Image

    img = Image.open(source)
    img.load()
    before = img.size
    img, cut = _crop_bottom(img, crop_bottom)
    img = img.convert("RGB")

    padded = 0
    if aspect:
        img, padded = fit_aspect(img, aspect[0], aspect[1])

    # 归一：长边缩到 size，另一条边按比例跟着走（保持比例，不裁不压）
    width, height = img.size
    scale = size / max(width, height)
    out_w = max(1, round(width * scale))
    out_h = max(1, round(height * scale))
    img = img.resize((out_w, out_h), Image.LANCZOS)

    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
    data = buffer.getvalue()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)

    return {
        "source": source.name,
        "output": target.name,
        "cropped_px": cut,
        "padded_px": padded,
        "size_before": f"{before[0]}x{before[1]}",
        "size_after": f"{out_w}x{out_h}",
        "ratio_after": round(out_w / out_h, 3),
        "bytes": len(data),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="裁水印 + 补比例 + 归一 Ozon 图片规格")
    parser.add_argument("directory", help="存放生成图的目录")
    parser.add_argument("--crop-bottom", type=float, default=0.045,
                        help="裁掉底部高度比例，默认 0.045；填 0 不裁")
    parser.add_argument("--aspect", default="", help="目标宽高比，如 3:4；留空=正方形白底")
    parser.add_argument("--size", type=int, default=1600, help="输出长边，默认 1600")
    parser.add_argument("--quality", type=int, default=92, help="JPEG 质量，默认 92")
    parser.add_argument("--rename", help="可选：JSON 映射 {原文件名: 成品名}")
    args = parser.parse_args(argv)

    directory = Path(args.directory)
    if not directory.is_dir():
        print(f"目录不存在：{directory}")
        return 2

    aspect = None
    if args.aspect:
        ratio_w, ratio_h = (int(part) for part in args.aspect.split(":"))
        aspect = (ratio_w, ratio_h)

    rename: dict[str, str] = {}
    if args.rename:
        rename = json.loads(Path(args.rename).read_text(encoding="utf-8"))

    out_dir = directory / "final"
    out_dir.mkdir(exist_ok=True)

    sources = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES)
    if not sources:
        print("目录里没有图片")
        return 1

    report = []
    for src in sources:
        name = rename.get(src.name, f"{src.stem}.jpg")
        report.append(finalize(src, out_dir / name, crop_bottom=args.crop_bottom,
                               aspect=aspect, size=args.size, quality=args.quality))

    (out_dir / "_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for row in report:
        print(f"{row['source']}  ->  {row['output']}  {row['size_before']} "
              f"-{row['cropped_px']}px +{row['padded_px']}px -> {row['size_after']} "
              f"(ratio {row['ratio_after']}) {row['bytes']}B")
    print(f"\n成品目录：{out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
