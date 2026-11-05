"""从供应商原图做 Ozon 合规「主图」。

Ozon 主图的硬性要求（据多来源核对，2026-09 状态）：

- 背景必须是**纯白 RGB(255,255,255)**，不能是浅灰；
- **不能有任何文字**，包括俄语标题、促销标签、水印、logo、二维码；
- 正方形 1:1，长宽边不低于 1000px（建议 2000px 以上）；
- 商品主体占画面 60% 以上。

所以主图只能从原图裁，不能用带俄语标题的生图——那些图只能当附加图。
本脚本做三件事：裁掉底部中文横幅 → 把近白背景推到纯白 → 归一成正方形 JPEG。

用法：

    python scripts/make_ozon_main_image.py 原图.jpg 输出.jpg --crop-bottom 0.137
"""
from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import image_pipeline  # noqa: E402


def whiten_background(img, *, threshold: int = 238, neutral_tolerance: int = 16, feather: int = 1):
    """把「接近中性色且足够亮」的像素推成纯白。

    不能用简单的亮度阈值：商品上也有高光。所以同时要求两点——
    通道差很小（中性灰/白），且最亮通道超过 ``threshold``。
    ``feather`` 给蒙版做轻微模糊，避免出现硬边。
    """
    from PIL import Image, ImageChops, ImageFilter

    img = img.convert("RGB")
    red, green, blue = img.split()

    brightest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    darkest = ImageChops.darker(ImageChops.darker(red, green), blue)
    saturation = ImageChops.subtract(brightest, darkest)

    neutral = saturation.point(lambda v: 255 if v < neutral_tolerance else 0)
    bright = brightest.point(lambda v: 255 if v >= threshold else 0)
    mask = ImageChops.multiply(neutral, bright)
    if feather > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(feather))

    return Image.composite(Image.new("RGB", img.size, (255, 255, 255)), img, mask)


def build(source: Path, target: Path, *, crop_bottom: float, threshold: int,
          size: int, quality: int) -> dict:
    from PIL import Image

    img = Image.open(source)
    img.load()
    width, height = img.size

    cut = int(round(height * crop_bottom)) if crop_bottom > 0 else 0
    if cut:
        img = img.crop((0, 0, width, height - cut))

    img = whiten_background(img, threshold=threshold)

    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    data, meta = image_pipeline.optimize_image(buffer.getvalue(), size=size, quality=quality)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {
        "source": source.name,
        "output": target.name,
        "cropped_px": cut,
        "size_after": f"{meta.get('width')}x{meta.get('height')}",
        "bytes": len(data),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 Ozon 合规主图（裁横幅 + 纯白背景）")
    parser.add_argument("source", help="供应商原图")
    parser.add_argument("target", help="输出 JPG 路径")
    parser.add_argument("--crop-bottom", type=float, default=0.0,
                        help="裁掉底部高度比例，用于去掉原图的中文横幅")
    parser.add_argument("--threshold", type=int, default=238,
                        help="背景纯白的亮度下限，默认 238；原图底色偏灰时调低")
    parser.add_argument("--size", type=int, default=1200, help="输出正方形边长，默认 1200")
    parser.add_argument("--quality", type=int, default=92, help="JPEG 质量，默认 92")
    args = parser.parse_args(argv)

    report = build(Path(args.source), Path(args.target),
                   crop_bottom=args.crop_bottom, threshold=args.threshold,
                   size=args.size, quality=args.quality)
    print(f"{report['source']} -{report['cropped_px']}px -> {report['output']} "
          f"{report['size_after']} {report['bytes']}B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
