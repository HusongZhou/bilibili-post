#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""原视频封面 → B 站候选图、对比图和两种比例的上传图。

1. 翻译原封面（05）：原封面上有外文大标题时，把标题擦掉，在原位置用同样的排版写上中文。
   构图、人物、logo 全部保留，只换字。

    python bili_cover.py "<视频文件夹>" --translate "别再说|一步步思考"
    python bili_cover.py "<视频文件夹>" --translate "别再说|一步步思考" --text-box 0.08,0.585,0.93,0.95

   `|` 分行，行数一般和原标题一致。--text-box 是原标题所在区域（相对原图的比例 x0,y0,x1,y1），
   不给就自动找：原图里最大号的那几行浅色字。先看 bili/封面/_mask.png 确认擦对了地方。

2. 面板盖字（01–04）：一条原片支持的主标题加一行副标题。
   一侧压一块深色面板，写中文钩子。

    python bili_cover.py "<视频文件夹>" --hooks "它被低估了|不是爽剧" --label "《足球教练》" --panel left

投稿时用 --number 1 指定起始编号，01–05 齐备后用 --make-preview。
无标题的原图用 --use-original 生成 05。用户选定后用 --finalize 编号。
验收用 --check-package --stage candidate 或 --check-package --stage final。
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

W, H = 1920, 1200
MAX_CHAPTER_TITLE_LENGTH = 16
SECTIONS = ("封面", "标题", "创作声明", "分区", "标签", "简介", "章节文本", "置顶评论", "发布前检查")
PREVIEW = "五版封面对比.jpg"
UPLOAD_SIZES = {"首页推荐-4x3.jpg": (1600, 1200), "个人空间-16x9.jpg": (1920, 1080)}
PANEL_MARKER = b"bilibili-post:panel:v1:"
FINAL_MARKER = b"bilibili-post:final:v1:"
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


def local_links(markdown, bili_dir):
    """投稿包使用 [文字](<相对路径>)，无空格的路径也可省略尖括号。"""
    paths = []
    for angled, plain in re.findall(r"\]\(\s*(?:<([^>\n]+)>|([^\s)]+))\s*\)", markdown):
        target = angled or plain
        if "://" not in target and not target.startswith("#"):
            paths.append(Path(os.path.abspath(bili_dir / unquote(target))))
    return paths


def check_uploads(header, bili_dir):
    paths = [p for p in local_links(header, bili_dir) if p.suffix.lower() in (".mp4", ".srt")]
    if [p.suffix.lower() for p in paths] != [".mp4", ".srt", ".srt"]:
        sys.exit("投稿包开头须依次链接上传 MP4、简体中文字幕和英语字幕")
    video, chinese, english = paths
    stem = video.stem.removesuffix("_burned")
    ending = ".cut.srt" if stem.endswith("_cut") else ".srt"
    base = stem.removesuffix("_cut")
    expected = [base + track + ending for track in (".zh-Hans", ".en.cleaned")]
    actual = [chinese.name, english.name]
    if actual != expected:
        # 原片标题本身有 _cut 或 _burned 后缀时，按同名工作稿核对原片和烧录版。
        for original in {video.stem, stem}:
            names = [original + track for track in (".zh-Hans.srt", ".en.cleaned.srt")]
            if actual == names and any(p.is_file() for p in (
                video.parent / "review" / (original + ".en.bilingual.srt"),
                video.parent / (original + ".en.bilingual.srt"),
                video.parent / (original + ".en-orig.bilingual.srt"),
            )):
                break
        else:
            sys.exit(f"请为 {video.name} 依次链接 {expected[0]} 和 {expected[1]}")
    for p in paths:
        if p.parent != bili_dir.parent or not p.is_file() or not p.stat().st_size:
            sys.exit(f"请检查视频文件夹中的上传文件：{p}")


def check_chapters(section, bili_dir):
    chapter_file = bili_dir / "章节.txt"
    if section is None:
        if chapter_file.exists():
            sys.exit("已有章节.txt，投稿包缺少「章节文本」")
        return
    if chapter_file not in local_links(section, bili_dir) or not chapter_file.is_file():
        sys.exit("「章节文本」须链接同目录的章节.txt")
    saved = chapter_file.read_text(encoding="utf-8-sig").splitlines()
    lines = [s.strip() for s in section.splitlines() if re.match(r"^\s*\d+:", s)]
    if [s.strip() for s in saved if s.strip()] != lines:
        sys.exit(f"投稿包「章节文本」与 {chapter_file} 不一致")
    if not 2 <= len(lines) <= 10:
        sys.exit(f"B 站章节须有 2–10 章，实际为 {len(lines)} 章")
    previous = None
    too_long = []
    for index, line in enumerate(lines, 1):
        match = re.fullmatch(r"(\d{2}):([0-5]\d):([0-5]\d)\s+(.+)", line)
        if not match:
            sys.exit(f"第 {index} 章格式应为 HH:MM:SS 章节标题：{line}")
        h, m, s, title = match.groups()
        start = int(h) * 3600 + int(m) * 60 + int(s)
        if previous is None and start != 0:
            sys.exit("首章须从 00:00:00 开始")
        if previous is not None and start - previous < 5:
            sys.exit(f"第 {index} 章须比前一章晚至少 5 秒")
        previous = start
        if len(title) > MAX_CHAPTER_TITLE_LENGTH:
            too_long.append(f"第 {index} 章（{len(title)} 字）{title}")
    if too_long:
        sys.exit(f"章节名称超过 {MAX_CHAPTER_TITLE_LENGTH} 字，请同步改写两处章节\n" + "\n".join(too_long))


def check_jpeg(path, size=None):
    try:
        with Image.open(path) as img:
            if img.format != "JPEG" or (size and img.size != size):
                expected = f"{size[0]}×{size[1]} JPEG" if size else "JPEG"
                sys.exit(f"{path.name} 应为 {expected}，实际是 {img.size} {img.format}")
            img.load()
            return img.info.get("comment", b"")
    except OSError as exc:
        sys.exit(f"无法读取封面：{path}（{exc}）")


PREVIEW_MARKER = b"bilibili-post:preview:v1:"


def candidate_files(folder, *, with_digest=False):
    """生成对比图和交付验收共用同一组文件，避免对比图和链接指向不同版本。"""
    images = []
    fingerprints = {}
    for n in range(1, 6):
        matches = list(folder.glob(f"{n:02d}-?*.jpg"))
        if len(matches) != 1:
            sys.exit(f"{folder} 应有一张 {n:02d}-文案.jpg，实际 {len(matches)} 张")
        path = matches[0]
        check_jpeg(path)
        digest = hashlib.sha256(path.read_bytes()).digest()
        if digest in fingerprints:
            sys.exit(f"{fingerprints[digest]} 和 {path.name} 内容重复")
        fingerprints[digest] = path.name
        images.append(path)
    if with_digest:
        # 每项都是定长 SHA-256，按 01–05 的插入顺序计算，换位也会改变摘要。
        digest = hashlib.sha256(b"".join(fingerprints)).hexdigest().encode("ascii")
        return images, PREVIEW_MARKER + digest
    return images


def check_covers(section, folder, stage):
    links = [p for p in local_links(section, folder.parent) if p.suffix.lower() in IMG_EXT]
    drafts, signature = candidate_files(folder, with_digest=True)
    preview = folder / PREVIEW
    uploads = [folder / name for name in UPLOAD_SIZES]
    selected = re.search(r"已选(?:定)?\s*\[?(0[1-5])(?!\d)", section)
    has_final = bool(selected or any(p in links or p.exists() for p in uploads))
    if stage == "auto":
        stage = "final" if has_final else "candidate"
    expected = [preview, *drafts]
    if stage == "final":
        if not selected:
            sys.exit("定稿时在「封面」开头写明已选编号，如 已选 [01 版《文案》](<封面/01-文案.jpg>)。")
        chosen = drafts[int(selected[1]) - 1]
        line = section[selected.start():].splitlines()[0]
        # 先定位首个链接，避免选中记录指向外链时误用同一行的其他本地链接。
        first = re.search(r"\]\(\s*(?:<[^>\n]*>|[^\s)]*)\s*\)", line)
        if not first or local_links(first[0], folder.parent) != [chosen]:
            sys.exit(f"已选编号应链接到 {chosen.name}")
        expected = [chosen, *uploads, *expected]
    elif has_final:
        sys.exit("候选阶段不能包含已选版本或两张上传图，请核对阶段")
    if links != expected:
        order = " → ".join(p.name for p in expected)
        sys.exit(f"请核对「封面」链接，文件应直接放在 {folder}，顺序为 {order}")
    comment = check_jpeg(preview)
    if comment.startswith(PREVIEW_MARKER) and comment != signature:
        sys.exit("五版封面对比图与当前候选不一致，请重新运行 --make-preview")
    if stage == "final":
        chosen_mark = final_marker(chosen)
        for name, size in UPLOAD_SIZES.items():
            comment = check_jpeg(folder / name, size)
            if comment.startswith(FINAL_MARKER) and comment != chosen_mark:
                sys.exit(f"{name} 与已选的 {chosen.name} 不一致，请核对选图后重新排版")
    return stage


def check_package(video_dir, stage="auto"):
    """只读检查固定交付项。简介措辞和内容取舍由编辑判断。"""
    bili_dir = Path(video_dir).expanduser().resolve() / "bili"
    package = bili_dir / "投稿包.md"
    if not package.is_file():
        sys.exit(f"缺少投稿包：{package}")
    parts = re.split(r"^##[ \t]+(.+?)[ \t]*$", package.read_text(encoding="utf-8-sig"), flags=re.M)
    headings = parts[1::2]
    expected = [h for h in SECTIONS if h != "章节文本" or h in headings]
    if headings != expected:
        sys.exit("请核对二级栏目名称及顺序（章节文本可省略）：" + " → ".join(SECTIONS))
    sections = dict(zip(headings, parts[2::2]))
    for name, body in sections.items():
        if not body.strip():
            sys.exit(f"「{name}」内容为空")
    check_uploads(parts[0], bili_dir)
    check_chapters(sections.get("章节文本"), bili_dir)
    stage = check_covers(sections["封面"], bili_dir / "封面", stage)
    # 仅提示，防止把对话引用、原片中的时间或关键数据当成格式错误。
    intro = sections["简介"]
    body = intro.split("本视频转载自")[0]
    if re.search(r"\d{1,2}:\d{2}|往[前后]看|建议重点关注|数字值得留意|数据纠错", body):
        print("请复核简介，将导看指令和内部核查说明移出正文。", file=sys.stderr)
    if re.search(r"字幕由|由本频道|本号制作|字幕制作[：:]|翻译[：:]", intro):
        print("请核对简介和转载尾注，默认不加翻译或制作署名。", file=sys.stderr)
    print(f"已核验投稿包（{stage}）、上传文件、栏目、章节和封面：{package}")


def make_preview(video_dir):
    """按编号排列五张候选，最后一张居中，保留原图比例。"""
    folder = Path(video_dir) / "bili" / "封面"
    images, signature = candidate_files(folder, with_digest=True)
    width, height, gap = 560, 350, 20
    label = 52
    row = height + label + gap
    sheet = Image.new("RGB", (2 * width + 3 * gap, 3 * row + gap), PANEL_COLOR)
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(pick_font_path(), 30)
    for i, path in enumerate(images):
        x = gap + (i % 2) * (width + gap) if i < 4 else (sheet.width - width) // 2
        y = gap + (i // 2) * row
        draw.text((x, y), f"{i + 1:02d}", fill=LABEL_COLOR, font=font)
        with Image.open(path) as image:
            image.thumbnail((width, height), Image.LANCZOS)
            sheet.paste(image, (x + (width - image.width) // 2, y + label + (height - image.height) // 2))
    sheet.save(folder / PREVIEW, quality=94, subsampling=0, comment=signature)
    print(folder / PREVIEW)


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


def draw_lines(img, lines, bx, font_path, color, align, add_shadow=True):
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
    if add_shadow:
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


def translate_cover(src_img, lines, boxes, colors, tol, grow, align, font_path, out_dir, tag,
                    preserve_layout=False):
    _need_cv()
    import cv2
    import numpy as np
    img = src_img.convert("RGB")
    if not preserve_layout:
        img = img.resize((W, round(img.height * W / img.width)), Image.LANCZOS)
    a = np.array(img)
    if len(boxes) == 1 and boxes[0] is None:
        box = auto_text_box(text_pixels(a, colors[0], tol))
        if box is None:
            sys.exit("没找到原封面上的大字，用 --text-box x0,y0,x1,y1 手动指定（相对原图的比例）")
        print("自动找到原标题区域 --text-box " + ",".join(f"{v:.3f}" for v in box))
        boxes = [box]
    if len(boxes) not in (1, len(lines)) or len(colors) not in (1, len(boxes)):
        sys.exit("可以给整个标题一个区域，也可以每行各给一个区域和文字颜色")
    groups = [lines] if len(boxes) == 1 else [[line] for line in lines]
    if len(colors) == 1:
        colors = colors * len(boxes)
    mask = np.zeros(a.shape[:2], dtype=np.uint8)
    locations = []
    for box, color in zip(boxes, colors):
        a, local_mask, bx = erase_text(a, box, color, tol, grow)
        mask = cv2.bitwise_or(mask, local_mask)
        locations.append(bx)
        if not preserve_layout:
            a = scrim(a, bx)
    Image.fromarray(mask).save(out_dir / "_mask.png")
    out = Image.fromarray(a)
    sizes = []
    for group, bx, color in zip(groups, locations, colors):
        out, size = draw_lines(out, group, bx, font_path, color, align)
        sizes.append(size)
    if not preserve_layout:
        out, how = to_16x10_extend(out)
        print(f"补高方式 {how}")
    dst = out_dir / f"{safe_name(tag)}.jpg"
    out.save(dst, quality=94, subsampling=0)
    print(f"字号 {' / '.join(map(str, sizes))}")
    print(dst)


# ---------------------------------------------------------------- 账号渐变版

def to_canvas(img, anchor="center", size=(W, H)):
    """等比铺满画布，按指定方向保留主体。"""
    x = {"left": 0.0, "center": 0.5, "right": 1.0}[anchor]
    return ImageOps.fit(img.convert("RGB"), size, Image.LANCZOS, centering=(x, 0.5))


def text_mass(canvas):
    """比较左右两侧的硬边缘密度，边缘更密的一侧通常压着原封面的外文标题。"""
    small = canvas.convert("L").resize((240, 150), Image.LANCZOS)
    edges = small.filter(ImageFilter.FIND_EDGES)
    zones = {"left": (0, 0, 96, 150), "right": (144, 0, 240, 150)}
    scores = {k: ImageStat.Stat(edges.crop(b)).mean[0] for k, b in zones.items()}
    return max(scores, key=scores.get), scores


def panel_geometry(side, size):
    """返回 (实色区宽或高, 渐变结束位置)，单位像素。"""
    width, height = size
    if side in ("left", "right"):
        return int(width * 0.40), int(width * 0.62)
    return int(height * 0.34), int(height * 0.50)


def panel_mask(side, size):
    """整色面板的不透明度：先全不透明，再平滑过渡到透明。"""
    solid, fade_end = panel_geometry(side, size)
    horizontal = side in ("left", "right")
    length = size[0] if horizontal else size[1]
    ramp = [255] * solid
    for pos in range(solid, fade_end):
        t = (pos - solid) / (fade_end - solid)
        ramp.append(round(255 * (1 - t * t * (3 - 2 * t))))
    ramp.extend([0] * (length - fade_end))
    if side in ("right", "bottom"):
        ramp.reverse()
    mask = Image.frombytes("L", (length, 1) if horizontal else (1, length), bytes(ramp))
    return mask.resize(size, Image.NEAREST)


def fit_font(draw, text, max_width, start, font_path):
    size = start
    while size > 36:
        f = ImageFont.truetype(font_path, size)
        if draw.textlength(text, font=f) <= max_width:
            return f
        size -= 4
    font = ImageFont.truetype(font_path, 36)
    if draw.textlength(text, font=font) > max_width:
        sys.exit(f"文字过长，会超出安全边距，请精简：{text}")
    return font


def render(canvas, hook, label, side, font_path):
    width, height = canvas.size
    overlay = Image.new("RGB", canvas.size, PANEL_COLOR)
    canvas = Image.composite(overlay, canvas, panel_mask(side, canvas.size))
    draw = ImageDraw.Draw(canvas)

    solid, _ = panel_geometry(side, canvas.size)
    margin = int(width * 0.06)
    if side in ("left", "right"):
        # 4:3 画布两侧裁得更多，给向画面中间靠近的人物留出空间。
        text_edge = 0.46 if width / height < 1.5 else 0.54
        max_w = int(width * text_edge) - margin
        x = margin if side == "left" else width - margin - max_w
    else:
        max_w = width - margin * 2
        x = margin

    scale = min(width / W, height / H)
    f_hook = fit_font(draw, hook, max_w, round(190 * scale), font_path)
    f_label = fit_font(draw, label, max_w, round(58 * scale), font_path) if label else None

    hook_h = f_hook.size + 14
    gap = round(42 * scale)
    block = hook_h + (gap + f_label.size if f_label else 0)

    if side in ("left", "right"):
        top = (height - block) // 2
    elif side == "bottom":
        top = height - solid + max(0, (solid - block) // 2)
    else:
        top = max(0, (solid - block) // 2)

    bar_x = x - 44
    draw.rectangle([bar_x, top + 6, bar_x + 7, top + block - 6], fill=LABEL_COLOR)

    draw.text((x + 3, top + 5), hook, font=f_hook, fill=(0, 0, 0, 130))
    draw.text((x, top), hook, font=f_hook, fill=TEXT_COLOR)
    if f_label:
        draw.text((x, top + hook_h + gap), label, font=f_label, fill=LABEL_COLOR)
    return canvas


def final_marker(chosen):
    return FINAL_MARKER + hashlib.sha256(chosen.read_bytes()).hexdigest().encode("ascii")


def fit_whole_cover(image, size):
    """旧版或原构图封面没有分层信息。完整保留文字和人物，用虚化背景延展边缘。"""
    image = image.convert("RGB")
    foreground = ImageOps.contain(image, size, Image.LANCZOS)
    if foreground.size == size:
        return foreground
    bg = ImageOps.fit(image, size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(48))
    bg = Image.blend(bg, Image.new("RGB", size, PANEL_COLOR), 0.42)
    bg.paste(foreground, ((size[0] - foreground.width) // 2, (size[1] - foreground.height) // 2))
    return bg


def finalize(video_dir, number, font=None):
    """只排两张上传图，不改投稿包、候选或对比图。"""
    folder = video_dir / "bili" / "封面"
    chosen = candidate_files(folder)[number - 1]
    mark = final_marker(chosen)
    with Image.open(chosen) as img:
        comment = img.info.get("comment", b"")
        selected = img.convert("RGB")
    source = None
    if comment.startswith(PANEL_MARKER):
        # 只在视频目录内按内容匹配原封面，不从 JPEG 元数据读取文件路径。
        recipe = json.loads(comment[len(PANEL_MARKER):])
        for path in video_dir.iterdir():
            if path.is_file() and path.suffix.lower() in IMG_EXT:
                if hashlib.sha256(path.read_bytes()).hexdigest() == recipe["source"]:
                    with Image.open(path) as img:
                        source = img.convert("RGB")
                    break
    outputs = {}
    if source is None:
        print("沿用整张候选图，等比延展背景。请目检边缘和小图可读性。")
    else:
        font = font or pick_font_path()
        print(f"从原图重新排版：{recipe['hook']} / {recipe['label']}")
    for name, size in UPLOAD_SIZES.items():
        if source is None:
            outputs[name] = fit_whole_cover(selected, size)
        else:
            canvas = to_canvas(source, recipe["anchor"], size)
            outputs[name] = render(canvas, recipe["hook"], recipe["label"], recipe["side"], font)
    for name, image in outputs.items():
        image.save(folder / name, quality=94, subsampling=0, comment=mark)
        print(folder / name)


def main():
    ap = argparse.ArgumentParser(description="生成 B 站候选封面、两比例定稿或验收投稿包")
    ap.add_argument("path", help="视频文件夹，或直接指定封面图")
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--check-package", action="store_true", help="只读核验投稿包和交付文件")
    action.add_argument("--make-preview", action="store_true", help="按 01–05 生成五版封面对比.jpg")
    action.add_argument("--use-original", action="store_true", help="原封面无标题时，保留原图作为 05 版")
    action.add_argument("--finalize", type=int, choices=range(1, 6), help="用户选定编号后排两张上传图")
    ap.add_argument("--stage", choices=["candidate", "final"], help="验收阶段，省略时自动识别")
    ap.add_argument("--number", type=int, choices=range(1, 6), help="生成候选图的起始编号")
    g = ap.add_argument_group("翻译原封面（05）")
    g.add_argument("--translate", action="append", default=[],
                   help='中文标题，| 分行，例如 "别再说|一步步思考"；可重复出多版')
    g.add_argument("--text-box", action="append", default=[], help="原标题区域 x0,y0,x1,y1，可逐行指定")
    g.add_argument("--text-color", action="append", default=[], help="原标题和新字的十六进制颜色，可逐行指定")
    g.add_argument("--preserve-layout", action="store_true", help="翻译时保留原尺寸和原画面布局")
    g.add_argument("--tol", type=int, default=20, help="选字像素的颜色容差，擦不干净就调大")
    g.add_argument("--grow", type=int, default=0, help="选区外扩多少像素（盖住描边和投影），默认按字号自动")
    g.add_argument("--align", default="center", choices=["center", "left", "right"], help="和原标题的对齐方式一致")
    g2 = ap.add_argument_group("账号渐变版（01–04）")
    g2.add_argument("--hook", action="append", default=[], help="封面文案，可重复")
    g2.add_argument("--hooks", help="一次多个，用 | 分隔")
    g2.add_argument("--label", default="", help="下面的小字，通常是《剧名》")
    g2.add_argument("--panel", default="left", choices=["auto", "left", "right", "top", "bottom"])
    g2.add_argument("--anchor", default="auto", choices=["auto", "center", "left", "right"], help="裁切时保留哪一侧")
    ap.add_argument("--font", default="", help="中文字体路径")
    ap.add_argument("--out", default="", help="输出目录，默认 <视频文件夹>/bili/封面")
    args = ap.parse_args()

    if args.stage and not args.check_package:
        ap.error("--stage 与 --check-package 一起使用")
    if args.finalize:
        if args.number or args.translate or args.hook or args.hooks or args.out:
            ap.error("--finalize 只按所选编号排版，不接受新文案、编号或输出目录")
        finalize(Path(args.path).expanduser(), args.finalize, args.font)
        return
    if args.check_package:
        check_package(args.path, args.stage or "auto")
        return
    if args.make_preview:
        make_preview(args.path)
        return

    hooks = list(args.hook)
    if args.hooks:
        hooks += [h.strip() for h in args.hooks.split("|") if h.strip()]
    if args.use_original:
        if args.number not in (None, 5) or args.translate or hooks:
            ap.error("--use-original 仅用于无标题原图的 05 版")
        args.number = 5
    if hooks and args.translate:
        ap.error("请分别生成渐变版和原图译字版")
    if args.number and args.number + len(args.translate or hooks) - 1 > 5:
        ap.error("候选编号不能超过 05")

    def numbered(i, name):
        return f"{args.number + i:02d}-{name}" if args.number else name

    src = find_cover(args.path)
    out_dir = Path(args.out) if args.out else (src.parent / "bili" / "封面")
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.number:
        # 先检查整批输出，避免同号异名导致候选失效。保留用户的旧图。
        names = ["原封面"] if args.use_original else hooks or [
            "".join(t.strip() for t in line.split("|")) for line in args.translate
        ]
        for i, name in enumerate(names):
            dst = out_dir / f"{safe_name(numbered(i, name))}.jpg"
            for other in out_dir.glob(f"{args.number + i:02d}-*.jpg"):
                if other != dst:
                    sys.exit(f"已有同号候选 {other.name}。请用 --out 在临时目录试排，核对后只更新本版。")
    if args.use_original:
        dst = out_dir / "05-原封面.jpg"
        with Image.open(src) as img:
            if img.format == "JPEG":
                shutil.copyfile(src, dst)
            else:
                img.convert("RGB").save(dst, quality=95, subsampling=0)
        print(dst)
        return

    font_path = args.font or pick_font_path()
    with Image.open(src) as img:
        src_img = img.convert("RGB")

    if args.translate:
        boxes = [tuple(float(v) for v in item.split(",")) for item in args.text_box] or [None]
        colors = [parse_color(color) for color in args.text_color] or [(255, 255, 255)]
        for i, t in enumerate(args.translate):
            lines = [x.strip() for x in t.split("|") if x.strip()]
            if not lines:
                ap.error("请提供中文译文，原封面无标题时用 --use-original")
            translate_cover(src_img, lines, boxes, colors, args.tol, args.grow, args.align,
                            font_path, out_dir, numbered(i, "".join(lines)), args.preserve_layout)
        return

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
    source_hash = hashlib.sha256(src.read_bytes()).hexdigest()

    for i, hook in enumerate(hooks):
        img = render(canvas.copy(), hook, args.label, side, font_path)
        dst = out_dir / f"{safe_name(numbered(i, hook))}.jpg"
        recipe = dict(source=source_hash, hook=hook, label=args.label, side=side, anchor=anchor)
        img.save(dst, quality=94, subsampling=0, comment=PANEL_MARKER + json.dumps(recipe).encode("ascii"))
        print(dst)


if __name__ == "__main__":
    main()
