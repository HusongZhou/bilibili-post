#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""原视频封面 → B 站 16:10 封面。两种做法：

1. 翻译原封面（优先）：原封面上有外文大标题时，把标题擦掉，在原位置用同样的排版写上中文。
   构图、人物、logo 全部保留，只换字。

    python bili_cover.py "<视频文件夹>" --translate "别再说|一步步思考"
    python bili_cover.py "<视频文件夹>" --translate "别再说|一步步思考" --text-box 0.08,0.585,0.93,0.95

   `|` 分行，行数一般和原标题一致。--text-box 是原标题所在区域（相对原图的比例 x0,y0,x1,y1），
   不给就自动找：原图里最大号的那几行浅色字。先看 bili/封面/_mask.png 确认擦对了地方。

2. 面板盖字（备用）：原封面没有标题、标题是复杂花字擦不干净，或者要另起钩子时用。
   一侧压一块深色面板，写中文钩子。

    python bili_cover.py "<视频文件夹>" --hooks "它被低估了|不是爽剧" --label "《足球教练》" --panel left

产出: <视频文件夹>/bili/封面/<文案>.jpg
"""

import argparse
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

W, H = 1920, 1200
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
PANEL_COLOR = (11, 22, 38)
TEXT_COLOR = (255, 255, 255)
LABEL_COLOR = (236, 196, 92)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]


def pick_font_path():
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return p
    sys.exit("找不到中文字体，用 --font 指定一个 .ttf/.ttc")


def find_cover(path):
    p = Path(path).expanduser()
    if p.is_file():
        return p
    if not p.is_dir():
        sys.exit(f"找不到路径: {p}")
    imgs = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMG_EXT]
    if not imgs:
        sys.exit(f"{p.name}: 文件夹里没有封面图")
    # 优先取和视频同名的
    videos = [f.stem for f in p.iterdir() if f.suffix.lower() in {".mp4", ".mkv", ".webm"}]
    for stem in videos:
        for f in imgs:
            if f.stem == stem:
                return f
    return sorted(imgs, key=lambda f: -f.stat().st_size)[0]


def safe_name(text):
    return re.sub(r'[\\/:*?"<>|｜]', "", text)[:24] or "cover"


# ---------------------------------------------------------------- 翻译原封面

def _need_cv():
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        sys.exit("翻译模式需要 opencv-python 和 numpy：pip install opencv-python numpy")


def parse_color(s):
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def text_pixels(a, color, tol):
    """和目标颜色接近的像素（默认白色：亮且不饱和）。"""
    import cv2
    import numpy as np
    if color == (255, 255, 255):
        hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
        return ((hsv[..., 2] >= 255 - tol) & (hsv[..., 1] <= 40)).astype(np.uint8) * 255
    d = np.linalg.norm(a.astype(np.int16) - np.array(color, dtype=np.int16), axis=2)
    return (d <= tol * 2).astype(np.uint8) * 255


def auto_text_box(pix):
    """找原图里的大标题：一串高度相近、形状像字母的连通块，取外接框。

    标题字母一个个分开、尺寸接近、数量多；幻灯片、白底面板、细线也是浅色，
    但要么太宽、要么太细、要么孤零零一块，靠「同高的伙伴有几个」把它们排除。
    """
    import cv2
    h, w = pix.shape
    n, _, stats, _ = cv2.connectedComponentsWithStats(pix, 8)
    comps = [s for s in stats[1:]
             if s[3] >= h * 0.05 and 0.15 <= s[2] / float(s[3]) <= 1.6
             and 0.12 <= s[4] / float(s[2] * s[3]) <= 0.85]
    if not comps:
        return None

    def peers(s):
        return [o for o in comps if 0.7 <= o[3] / float(s[3]) <= 1.3]

    ref = max(comps, key=lambda s: (len(peers(s)), s[3]))
    big = peers(ref)
    if len(big) < 3:
        return None
    x0 = min(s[0] for s in big); y0 = min(s[1] for s in big)
    x1 = max(s[0] + s[2] for s in big); y1 = max(s[1] + s[3] for s in big)
    px, py = (x1 - x0) * 0.02, (y1 - y0) * 0.06
    return (max(0, x0 - px) / w, max(0, y0 - py) / h, min(w, x1 + px) / w, min(h, y1 + py) / h)


def erase_text(a, box, color, tol, grow):
    """擦掉 box 里的字：选出字的像素，膨胀到盖住描边和投影，再修补、柔化。"""
    import cv2
    import numpy as np
    h, w = a.shape[:2]
    bx = (int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))
    pix = text_pixels(a, color, tol)
    mask = np.zeros_like(pix)
    mask[bx[1]:bx[3], bx[0]:bx[2]] = pix[bx[1]:bx[3], bx[0]:bx[2]]
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    # 膨胀量跟字号走：投影大约有字高的几十分之一宽
    it = grow if grow else max(4, int((bx[3] - bx[1]) * 0.035))
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=it)
    clean = cv2.inpaint(cv2.cvtColor(a, cv2.COLOR_RGB2BGR), mask, 9, cv2.INPAINT_TELEA)
    clean = cv2.cvtColor(clean, cv2.COLOR_BGR2RGB)
    # 大面积修补会留下涂抹痕，只在被擦的区域里再糊一层
    soft = cv2.GaussianBlur(clean, (0, 0), 25)
    fm = cv2.GaussianBlur(mask, (0, 0), 8).astype(np.float32)[..., None] / 255
    clean = (clean * (1 - fm) + soft * fm).astype(np.uint8)
    return clean, mask, bx


def scrim(a, bx):
    """在字的那一侧加一层渐变暗角，压住残留痕迹，也让白字更醒目。"""
    import numpy as np
    h = a.shape[0]
    bh = bx[3] - bx[1]
    ys = np.arange(h, dtype=np.float32)
    if (bx[1] + bx[3]) / 2 >= h / 2:  # 字在下半部：从底往上暗
        start = bx[1] - bh * 0.35
        t = np.clip((ys - start) / max(1, h - start), 0, 1)
    else:  # 字在上半部：从顶往下暗
        end = bx[3] + bh * 0.35
        t = np.clip((end - ys) / max(1, end), 0, 1)
    alpha = (0.72 * t * t * (3 - 2 * t))[:, None, None]
    return (a * (1 - alpha)).astype(np.uint8)


def draw_lines(img, lines, bx, font_path, color, align):
    """在原标题的框里按原样排版：每行等高、统一字号、居中（或左/右对齐），加柔和投影。"""
    d = ImageDraw.Draw(img)
    bw, bh = bx[2] - bx[0], bx[3] - bx[1]
    line_h = bh / len(lines)
    size = int(line_h * 0.95)
    while size > 30:
        f = ImageFont.truetype(font_path, size)
        boxes = [d.textbbox((0, 0), t, font=f) for t in lines]
        if all(r - l <= bw and b - tp <= line_h * 0.92 for l, tp, r, b in boxes):
            break
        size -= 4
    f = ImageFont.truetype(font_path, size)
    shadow = Image.new("L", img.size, 0)
    sd = ImageDraw.Draw(shadow)
    pos = []
    for i, t in enumerate(lines):
        l, tp, r, b = d.textbbox((0, 0), t, font=f)
        if align == "left":
            x = bx[0] - l
        elif align == "right":
            x = bx[2] - r
        else:
            x = bx[0] + bw / 2 - (r - l) / 2 - l
        y = bx[1] + line_h * (i + 0.5) - (b - tp) / 2 - tp
        pos.append(((x, y), t))
        sd.text((x, y + size * 0.035), t, font=f, fill=200)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(6, size // 13)))
    img = Image.composite(Image.new("RGB", img.size, (0, 0, 0)), img, shadow)
    d = ImageDraw.Draw(img)
    for p, t in pos:
        d.text(p, t, font=f, fill=color)
    return img, size


def to_16x10_extend(img):
    """16:9 → 16:10 不裁边：把上沿或下沿最素的一条（幕布、暗角）竖向拉长补够高度。
    比裁两侧好：原封面的 logo、人物都在。"""
    import numpy as np
    img = img.resize((W, round(img.height * W / img.width)), Image.LANCZOS)
    h = img.height
    if h >= H:  # 比 16:10 还高，居中裁
        top = (h - H) // 2
        return img.crop((0, top, W, top + H)), "crop"
    need = H - h
    band = max(8, round(h * 0.05))
    g = np.array(img.convert("L"), dtype=np.float32)
    e_top = float(np.abs(np.diff(g[:band], axis=0)).mean())
    e_bot = float(np.abs(np.diff(g[-band:], axis=0)).mean())
    out = Image.new("RGB", (W, H))
    if e_bot <= e_top:
        out.paste(img.crop((0, 0, W, h - band)), (0, 0))
        out.paste(img.crop((0, h - band, W, h)).resize((W, band + need), Image.LANCZOS), (0, h - band))
        return out, "bottom"
    out.paste(img.crop((0, 0, W, band)).resize((W, band + need), Image.LANCZOS), (0, 0))
    out.paste(img.crop((0, band, W, h)), (0, band + need))
    return out, "top"


def translate_cover(src_img, lines, box, color, tol, grow, align, font_path, out_dir, tag):
    _need_cv()
    import cv2
    import numpy as np
    img = src_img.convert("RGB")
    img = img.resize((W, round(img.height * W / img.width)), Image.LANCZOS)  # 先放大再擦，边缘更细
    a = np.array(img)
    if box is None:
        box = auto_text_box(text_pixels(a, color, tol))
        if box is None:
            sys.exit("没找到原封面上的大字，用 --text-box x0,y0,x1,y1 手动指定（相对原图的比例）")
        print("自动找到原标题区域 --text-box " + ",".join(f"{v:.3f}" for v in box))
    clean, mask, bx = erase_text(a, box, color, tol, grow)
    cv2.imwrite(str(out_dir / "_mask.png"), mask)
    clean = scrim(clean, bx)
    out, size = draw_lines(Image.fromarray(clean), lines, bx, font_path, color, align)
    out, how = to_16x10_extend(out)
    dst = out_dir / f"{safe_name(tag)}.jpg"
    out.save(dst, quality=94, subsampling=0)
    print(f"字号 {size}，补高方式 {how}")
    print(dst)


# ---------------------------------------------------------------- 面板盖字（备用）

def to_canvas(img, anchor="center"):
    """等比铺满 1920x1200，多余部分裁掉。"""
    scale = max(W / img.width, H / img.height)
    big = img.resize((max(W, int(round(img.width * scale))), max(H, int(round(img.height * scale)))), Image.LANCZOS)
    if anchor == "left":
        left = 0
    elif anchor == "right":
        left = big.width - W
    else:
        left = (big.width - W) // 2
    top = (big.height - H) // 2
    return big.crop((left, top, left + W, top + H)).convert("RGB")


def text_mass(canvas):
    """比较左右两侧的硬边缘密度，边缘更密的一侧通常压着原封面的外文标题。"""
    small = canvas.convert("L").resize((240, 150), Image.LANCZOS)
    edges = small.filter(ImageFilter.FIND_EDGES)
    zones = {"left": (0, 0, 96, 150), "right": (144, 0, 240, 150)}
    scores = {k: ImageStat.Stat(edges.crop(b)).mean[0] for k, b in zones.items()}
    return max(scores, key=scores.get), scores


def panel_geometry(side):
    """返回 (实色区宽或高, 渐变结束位置)，单位像素。"""
    if side in ("left", "right"):
        return int(W * 0.40), int(W * 0.62)
    return int(H * 0.34), int(H * 0.50)


def panel_mask(side):
    """整色面板的不透明度：先全不透明，再平滑过渡到透明。"""
    solid, fade_end = panel_geometry(side)
    mask = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(mask)
    if side in ("left", "right"):
        for x in range(solid, fade_end):
            t = (x - solid) / max(1, fade_end - solid)
            a = int(255 * (1 - t * t * (3 - 2 * t)))
            px = x if side == "left" else W - 1 - x
            draw.line([(px, 0), (px, H)], fill=a)
        if side == "left":
            draw.rectangle([0, 0, solid, H], fill=255)
        else:
            draw.rectangle([W - solid, 0, W, H], fill=255)
    else:
        span = max(1, fade_end - solid)
        if side == "bottom":
            draw.rectangle([0, H - solid, W, H], fill=255)
            for y in range(H - fade_end, H - solid):
                t = (y - (H - fade_end)) / span
                draw.line([(0, y), (W, y)], fill=int(255 * (t * t * (3 - 2 * t))))
        else:
            draw.rectangle([0, 0, W, solid], fill=255)
            for y in range(solid, fade_end):
                t = (y - solid) / span
                draw.line([(0, y), (W, y)], fill=int(255 * (1 - t * t * (3 - 2 * t))))
    return mask


def fit_font(draw, text, max_width, start, font_path):
    size = start
    while size > 36:
        f = ImageFont.truetype(font_path, size)
        if draw.textlength(text, font=f) <= max_width:
            return f
        size -= 4
    return ImageFont.truetype(font_path, 36)


def render(canvas, hook, label, side, font_path):
    overlay = Image.new("RGB", (W, H), PANEL_COLOR)
    canvas = Image.composite(overlay, canvas, panel_mask(side))
    draw = ImageDraw.Draw(canvas)

    solid, _ = panel_geometry(side)
    margin = int(W * 0.06)
    if side in ("left", "right"):
        max_w = int(W * 0.54) - margin
        x = margin if side == "left" else W - margin - max_w
    else:
        max_w = W - margin * 2
        x = margin

    f_hook = fit_font(draw, hook, max_w, 190, font_path)
    f_label = fit_font(draw, label, max_w, 58, font_path) if label else None

    hook_h = f_hook.size + 14
    gap = 42
    block = hook_h + (gap + f_label.size if f_label else 0)

    if side in ("left", "right"):
        top = (H - block) // 2
    elif side == "bottom":
        top = H - solid + max(0, (solid - block) // 2)
    else:
        top = max(0, (solid - block) // 2)

    bar_x = x - 44
    draw.rectangle([bar_x, top + 6, bar_x + 7, top + block - 6], fill=LABEL_COLOR)

    draw.text((x + 3, top + 5), hook, font=f_hook, fill=(0, 0, 0, 130))
    draw.text((x, top), hook, font=f_hook, fill=TEXT_COLOR)
    if f_label:
        draw.text((x, top + hook_h + gap), label, font=f_label, fill=LABEL_COLOR)
    return canvas


def main():
    ap = argparse.ArgumentParser(description="原视频封面 → B 站 16:10 封面")
    ap.add_argument("path", help="视频文件夹，或直接指定封面图")
    g = ap.add_argument_group("翻译原封面（优先）")
    g.add_argument("--translate", action="append", default=[],
                   help='中文标题，| 分行，例如 "别再说|一步步思考"；可重复出多版')
    g.add_argument("--text-box", default="", help="原标题区域 x0,y0,x1,y1（相对原图的比例），不给就自动找")
    g.add_argument("--text-color", default="ffffff", help="原标题颜色（十六进制），默认白色；新字也用这个颜色")
    g.add_argument("--tol", type=int, default=20, help="选字像素的颜色容差，擦不干净就调大")
    g.add_argument("--grow", type=int, default=0, help="选区外扩多少像素（盖住描边和投影），默认按字号自动")
    g.add_argument("--align", default="center", choices=["center", "left", "right"], help="和原标题的对齐方式一致")
    g2 = ap.add_argument_group("面板盖字（备用）")
    g2.add_argument("--hook", action="append", default=[], help="封面文案，可重复")
    g2.add_argument("--hooks", help="一次多个，用 | 分隔")
    g2.add_argument("--label", default="", help="下面的小字，通常是《剧名》")
    g2.add_argument("--panel", default="left", choices=["auto", "left", "right", "top", "bottom"])
    g2.add_argument("--anchor", default="auto", choices=["auto", "center", "left", "right"], help="裁切时保留哪一侧")
    ap.add_argument("--font", default="", help="中文字体路径")
    ap.add_argument("--out", default="", help="输出目录，默认 <视频文件夹>/bili/封面")
    args = ap.parse_args()

    src = find_cover(args.path)
    font_path = args.font or pick_font_path()
    src_img = Image.open(src)
    out_dir = Path(args.out) if args.out else (src.parent / "bili" / "封面")
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.translate:
        box = tuple(float(v) for v in args.text_box.split(",")) if args.text_box else None
        color = parse_color(args.text_color)
        for t in args.translate:
            lines = [x.strip() for x in t.split("|") if x.strip()]
            translate_cover(src_img, lines, box, color, args.tol, args.grow, args.align,
                            font_path, out_dir, "".join(lines))
        return

    hooks = list(args.hook)
    if args.hooks:
        hooks += [h.strip() for h in args.hooks.split("|") if h.strip()]
    if not hooks:
        sys.exit('给 --translate "中文标题"（翻译原封面），或 --hook "钩子"（面板盖字）')

    side = args.panel
    if side == "auto":
        side, scores = text_mass(to_canvas(src_img, "center"))
        print("边缘密度 " + " ".join(f"{k}={v:.1f}" for k, v in scores.items()) + f" -> 面板放 {side}")
    else:
        print(f"面板放 {side}")

    anchor = args.anchor
    if anchor == "auto":
        anchor = {"left": "right", "right": "left"}.get(side, "center")
    canvas = to_canvas(src_img, anchor)

    for hook in hooks:
        img = render(canvas.copy(), hook, args.label, side, font_path)
        dst = out_dir / f"{safe_name(hook)}.jpg"
        img.save(dst, quality=94, subsampling=0)
        print(dst)


if __name__ == "__main__":
    main()
