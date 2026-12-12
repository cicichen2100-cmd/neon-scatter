#!/usr/bin/env python3
"""Render a fixed em and circular U+3002, minimizing overlap with marked faces."""

import argparse
import hashlib
import io
import json
import math
import os
import random
import re
import sys
import unicodedata
from colorsys import rgb_to_hsv
from pathlib import Path

try:
    from PIL import Image, ImageCms, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat
except ImportError:
    sys.exit("需要 Pillow。请使用已安装 Pillow 的 Python，或在当前环境安装 Pillow。")


EM_RATIO = 0.38
PALETTE = {
    "red": "#FF160B",
    "orange": "#FF5C00",
    "amber": "#FFAA00",
    "yellow": "#FFF000",
    "chartreuse": "#BCFF00",
    "lime": "#3DFA1C",
    "green": "#00F600",
    "mint": "#00FFA1",
    "turquoise": "#00FFD8",
    "cyan": "#00D1F6",
    "azure": "#0098FF",
    "blue": "#1749FF",
    "indigo": "#4310FF",
    "violet": "#8628FF",
    "purple": "#BA00FF",
    "magenta": "#FF00E5",
    "pink": "#FF1E91",
    "rose": "#ED004E",
}
FONT_CANDIDATES = (
    (str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"), 0),
    ("/System/Library/Fonts/PingFang.ttc", 2),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf", 0),
    ("NotoSansCJKsc-Regular.otf", 0),
    ("NotoSansSC-Regular.ttf", 0),
    ("simhei.ttf", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc", 2),
    (str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyhbd.ttc"), 0),
)
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


def parse_character(value):
    if isinstance(value, str):
        character = value.strip().removesuffix("。")
        if len(character) == 1 and unicodedata.name(character, "").startswith(
            ("CJK UNIFIED IDEOGRAPH-", "CJK COMPATIBILITY IDEOGRAPH-")
        ):
            return character
    raise ValueError("character 需要一个汉字，可带一个中文句号。")


def number(job, key, default, lower, upper):
    value = job.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lower <= value <= upper:
        raise ValueError(f"{key} 需要是 {lower:g} 至 {upper:g} 之间的数字。")
    return value


def read_photo(path):
    with Image.open(path) as source:
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("需要一张静态照片。")
        photo = ImageOps.exif_transpose(source)
        alpha = None
        if "A" in photo.getbands() or "transparency" in photo.info:
            alpha = photo.convert("RGBA").getchannel("A")

        rgb = photo.convert("RGB")
        profile = photo.info.get("icc_profile")
        if profile:
            try:
                profile_image = photo if photo.mode in ("L", "RGB", "CMYK", "LAB") else rgb
                rgb = ImageCms.profileToProfile(
                    profile_image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), SRGB, outputMode="RGB"
                )
            except (ImageCms.PyCMSError, OSError, ValueError):
                print(f"警告：{path.name} 的色彩配置不可用，按 RGB 继续处理。", file=sys.stderr)
        return rgb, alpha


def grade_photo(rgb, strength):
    if strength == 0:
        return rgb

    median = ImageStat.Stat(rgb.convert("L")).median[0]
    shadow_protection = min(1.0, max(0.08, median / 108))
    stops = 0.22 * strength * shadow_protection
    curve = []
    for value in range(256):
        position = value / 255
        weight = 0.38 + 0.62 * math.sin(math.pi * position)
        curve.append(round(value * 2 ** (-stops * weight / 2.2)))

    reduced = rgb.point(curve * 3)
    light, blue, red = reduced.convert("YCbCr").split()
    light = light.filter(
        ImageFilter.UnsharpMask(
            radius=max(0.65, min(1.5, min(rgb.size) / 950)),
            percent=round(23 * strength * (0.55 + 0.45 * shadow_protection)),
            threshold=4,
        )
    )
    return Image.merge("YCbCr", (light, blue, red)).convert("RGB")


def glyph_mask(font, character):
    left, top, right, bottom = font.getbbox(character)
    mask = Image.new("L", (max(1, right - left), max(1, bottom - top)))
    ImageDraw.Draw(mask).text(
        (-left, -top), character, font=font, fill=255
    )
    bounds = mask.getbbox()
    return mask.crop(bounds) if bounds else None


def font_glyph(character, em, candidates):
    # Use one square em for every character, preserving the font's natural
    # proportions even when a character fills very little of the square.
    for path, index in candidates:
        try:
            font = ImageFont.truetype(path, max(384, min(2048, em * 3)), index=index)
        except OSError:
            continue

        style = font.getname()[1].lower()
        bold = any(weight in style for weight in ("bold", "heavy", "black", "w6"))
        if bold:
            font = font.font_variant(size=280)
        glyph = glyph_mask(font, character)
        missing = glyph_mask(font, chr(0x10FFFF))
        if glyph is None or max(glyph.size) > font.size:
            continue
        if missing is not None and glyph.size == missing.size and glyph.tobytes() == missing.tobytes():
            continue
        square = Image.new("L", (font.size, font.size))
        square.paste(glyph, ((font.size - glyph.width) // 2, (font.size - glyph.height) // 2))
        if bold:
            thinned = square.filter(ImageFilter.MinFilter(7))
            if thinned.getbbox():
                square = thinned
        return square.resize((em, em), Image.Resampling.LANCZOS)

    raise ValueError(f"找不到支持「{character}」的字体。可用 --font 指定常规字重的中文黑体。")


def layout_mask(character, em, candidates):
    glyph = font_glyph(character, em, candidates)
    diameter = round(em * 0.22)
    gap = round(em * 0.055)
    ring = Image.new("L", (256, 256))
    ImageDraw.Draw(ring).ellipse((0, 0, 255, 255), outline=255, width=34)
    period = ring.resize((diameter, diameter), Image.Resampling.LANCZOS)
    layout = Image.new("L", (em + gap + diameter, em))
    layout.paste(glyph, (0, 0))
    layout.paste(period, (em + gap, em - diameter))
    return layout


def linear_channel(byte):
    value = byte / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    return sum(
        coefficient * linear_channel(channel)
        for channel, coefficient in zip(rgb, (0.2126, 0.7152, 0.0722))
    )


def pixels(image):
    if hasattr(image, "get_flattened_data"):
        return image.get_flattened_data()
    return image.getdata()


def photo_boxes(job, width, height):
    """Read normalized rectangles after EXIF correction. No box can resize the type."""
    groups = {}
    for key in ("faces", "avoid", "subjects"):
        # Standard model output contains input + character. Extra rectangles
        # refine placement but are not part of deciding which glyph to draw.
        # A prepared job still needs its explicit face review to be completed.
        required = key == "faces" and "sha256" in job
        raw = job.get(key, None if required else [])
        if not isinstance(raw, list):
            raise ValueError(f"{key} 必须是框列表。先逐图检查人脸，确认无人脸时填写 faces: []。")
        groups[key] = []
        for rect in raw:
            if not isinstance(rect, list) or len(rect) != 4 or not all(
                type(v) in (int, float) and 0 <= v <= 1 for v in rect
            ):
                raise ValueError(f"{key} 需要 [左, 上, 右, 下]，各项均为 0 到 1 的数。")
            left, top, right, bottom = rect
            if left >= right or top >= bottom:
                raise ValueError(f"{key} 框坐标顺序有误或面积为零。")
            groups[key].append((math.floor(left * width), math.floor(top * height),
                                math.ceil(right * width), math.ceil(bottom * height)))
    return groups["faces"], groups["avoid"], groups["subjects"]


def axis_positions(length, extent, short_side, boundaries, rng):
    """Try a regular inset, tight edges and the exact boundaries of usable gaps."""
    margin = math.ceil(short_side * 0.01)
    inset = math.ceil(short_side * 0.065)
    low, high = margin, length - extent - margin
    points = {low, high, inset, length - extent - inset}
    for i in range(1, 10):
        points.add(round(low + (high - low) * (i + rng.uniform(-0.25, 0.25)) / 10))
    for start, end in boundaries:
        points.update(p for p in (start - extent, end) if low <= p <= high)
    return sorted(points)


def covered_area(x, y, w, h, boxes):
    return sum(max(0, min(x+w, r) - max(x, l)) * max(0, min(y+h, b) - max(y, t))
               for l, t, r, b in boxes)


def ink_on_boxes(x, y, mask, boxes):
    """Count actual stroke opacity, including the ring. Blank parts cost nothing."""
    ink = 0
    for left, top, right, bottom in boxes:
        l, t = max(0, left - x), max(0, top - y)
        r, b = min(mask.width, right - x), min(mask.height, bottom - y)
        if l < r and t < b:
            hist = mask.crop((l, t, r, b)).histogram()
            ink += sum(value * count for value, count in enumerate(hist))
    return ink


def least_overlap(points, mask, boxes):
    if not boxes:
        return points
    # First try moving the entire type block clear. On crowded photos fall back
    # to the least ink over the subject, even if no fully clear position exists.
    clear = [(x, y) for x, y in points if not covered_area(x, y, *mask.size, boxes)]
    if clear:
        return clear
    costs = [(ink_on_boxes(x, y, mask, boxes), x, y) for x, y in points]
    minimum = min(costs)[0]
    return [(x, y) for cost, x, y in costs if cost == minimum]


def zone(cx, cy):
    return (min(2, int(cx * 3)), min(2, int(cy * 3)))


def choose_placement(rgb, mask, faces, avoid, subjects, previous, rng):
    width, height = rgb.size
    w, h = mask.size
    short = min(rgb.size)
    pad = math.ceil(short * 0.045)
    padded = [(l-pad, t-pad, r+pad, b+pad) for l, t, r, b in faces]
    bounds = faces + padded + avoid + subjects
    xs = axis_positions(width, w, short, [(l, r) for l, _, r, _ in bounds], rng)
    ys = axis_positions(height, h, short, [(t, b) for _, t, _, b in bounds], rng)
    points = [(x, y) for x in xs for y in ys]
    points = least_overlap(points, mask, faces)
    # For a full-frame portrait, prefer a peripheral hit over crossing the eyes or nose.
    cores = [(l + (r-l)//5, t + (b-t)//4, r - (r-l)//5, b - (b-t)//4)
             for l, t, r, b in faces]
    if len(points) > 1 and faces and ink_on_boxes(*points[0], mask, faces):
        points = least_overlap(points, mask, cores)
    points = least_overlap(points, mask, avoid)

    factor = min(1, 240 / max(rgb.size))
    thumb = rgb.resize((max(1, round(width * factor)), max(1, round(height * factor))),
                       Image.Resampling.BOX).convert("L")
    last = [zone(*p) for p in previous[-7:]]
    candidates = {}
    for x, y in points:
        cx, cy = (x + w / 2) / width, (y + h / 2) / height
        region = zone(cx, cy)
        patch = thumb.crop((math.floor(x * factor), math.floor(y * factor),
                            math.ceil((x + w) * factor), math.ceil((y + h) * factor)))
        texture = ImageStat.Stat(patch).stddev[0]
        covered = covered_area(x, y, w, h, subjects) / (w * h)
        near_face = covered_area(x, y, w, h, padded) / (w * h)
        edge = min(x, width-x-w, y, height-y-h) / short
        score = -texture / 22 + rng.uniform(0, 0.85) - 5 * min(covered, 1)
        score -= 3 * min(1, near_face * 8) + 75 * max(0, 0.065 - edge)
        score -= 1.35 * last.count(region)
        if previous:
            score -= 3.5 * max(0, 1 - math.dist(previous[-1], (cx, cy)) / 0.48)
        if region not in candidates or score > candidates[region][0]:
            candidates[region] = (score, (x, y), (cx, cy))

    if len(candidates) > 1:
        candidates.pop((1, 1), None)
    if len(candidates) > 1 and last and last[-1] in candidates and any(
        v[0] >= candidates[last[-1]][0] - 1 for k, v in candidates.items() if k != last[-1]
    ):
        candidates.pop(last[-1], None)
    options = list(candidates.values())
    best = max(score for score, _, _ in options)
    return rng.choices(options, weights=[math.exp((s - best) * 2) for s, _, _ in options])[0][1:]


def hue_of(color):
    return rgb_to_hsv(*(v / 255 for v in bytes.fromhex(color[1:])))[0]


def hue_gap(a, b):
    diff = abs(hue_of(a) - hue_of(b))
    return min(diff, 1 - diff)


def choose_color(rgb, mask, position, requested, preferred, previous, rng):
    if not isinstance(requested, str):
        raise ValueError("color 需要是 auto、色名或 #RRGGBB。")
    if requested.lower() != "auto":
        color = PALETTE.get(requested.lower(), requested)
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError(f"无法识别颜色 {requested!r}。可用色名或 #RRGGBB。")
        return color.upper()
    if preferred is not None and (not isinstance(preferred, str) or preferred not in PALETTE):
        raise ValueError(f"prefer 需要是以下色名之一：{', '.join(PALETTE)}。")

    x, y = position
    size = (min(mask.width, 36), min(mask.height, 36))
    sample = rgb.crop((x, y, x + mask.width, y + mask.height)).resize(size, Image.Resampling.BOX)
    ink = mask.resize(size, Image.Resampling.BOX)
    background = [luminance(pixel) for pixel, opacity in zip(pixels(sample), pixels(ink))
                  if opacity > 24]
    if not background:
        raise ValueError("笔画太细，无法判断颜色。")
    scores = {}
    for color in PALETTE.values():
        light = luminance(bytes.fromhex(color[1:]))
        ratios = sorted((max(light, v) + 0.05) / (min(light, v) + 0.05) for v in background)
        scores[color] = 0.7 * ratios[len(ratios) // 4] + 0.3 * ratios[len(ratios) // 2]

    # Randomize within a legible set. Avoid both literal repeats and near-identical hues.
    ranked = sorted(scores.values(), reverse=True)
    # Offer more than blue/purple on pale backgrounds while retaining a contrast floor.
    threshold = min(3.1, ranked[0] * 0.76, max(2.1, ranked[4]))
    pool = [color for color, score in scores.items() if score >= threshold]
    if len(pool) > 1 and previous and previous[-1] in pool:
        pool.remove(previous[-1])
    recent = previous[-15:]
    age = {c: recent[::-1].index(c) if c in recent else 16 for c in pool}
    oldest = max(age.values())
    pool = [c for c in pool if age[c] == oldest]
    if previous:
        distinct = [c for c in pool if hue_gap(c, previous[-1]) >= 0.12]
        pool = distinct or pool
    weights = []
    for c in pool:
        distance = min((hue_gap(c, old) for old in previous[-4:]), default=0.2)
        weight = min(1.6, scores[c] / 3) * (0.2 + min(1, distance * 9))
        weights.append(weight * (1.4 if c == PALETTE.get(preferred) else 1))
    return rng.choices(pool, weights=weights)[0]


def save_png(image, output):
    try:
        target = output.open("xb")
    except FileExistsError as error:
        raise ValueError(f"输出已存在：{output.name}。请换一个输出目录。") from error
    try:
        with target:
            image.save(target, "PNG", icc_profile=SRGB.tobytes())
    except Exception:
        output.unlink(missing_ok=True)
        raise


def photo_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare_jobs(manifest, photos):
    """Make a fresh, unlabelled set of tasks for the vision model."""
    jobs = [
        {"input": str(path), "sha256": photo_digest(path), "character": None, "faces": None}
        for path in photos
    ]
    manifest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with manifest.open("x", encoding="utf-8") as target:
            json.dump(jobs, target, ensure_ascii=False, indent=2)
            target.write("\n")
    except FileExistsError as error:
        raise ValueError("清单已存在。请为本次选图新建清单，不覆盖或沿用旧清单。") from error


def check_selection(jobs, photos):
    """Check the whole selection before writing any results, including reused filenames."""
    if not photos:
        if any(isinstance(job, dict) and "sha256" in job for job in jobs):
            raise ValueError("请用 --photos 按顺序传入本次实际选中的全部原图。")
        return  # The visual model normally writes a fresh input/character list.
    if len(jobs) != len(photos):
        raise ValueError("本次照片数量与清单不符。请重新准备清单并逐图识别。")
    for index, (job, path) in enumerate(zip(jobs, photos), 1):
        if (not isinstance(job, dict) or job.get("input") != str(path)
                or job.get("sha256") != photo_digest(path)):
            raise ValueError(f"第 {index} 项的照片、次序或内容已变。请重新准备清单并逐图识别。")


def render(job, manifest_dir, output_dir, index, fonts, centers, colors, rng):
    if not isinstance(job, dict):
        raise ValueError("每一项需要是一个包含 input 和 character 的对象。")
    path = job.get("input")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("input 需要是待处理图片的路径。")
    character = parse_character(job.get("character"))
    strength = number(job, "strength", 1.0, 0, 1.35)
    rgb, alpha = read_photo(manifest_dir / Path(path).expanduser())
    faces, avoid, subjects = photo_boxes(job, *rgb.size)
    # Legacy per-image size fields no longer change the batch's typography.
    em = round(min(rgb.size) * EM_RATIO)
    if em < 16:
        raise ValueError("照片太小，中文句号无法清晰显示。")
    mask = layout_mask(character, em, fonts)
    rgb = grade_photo(rgb, strength)
    position, center = choose_placement(rgb, mask, faces, avoid, subjects, centers, rng)
    color = choose_color(rgb, mask, position, job.get("color", "auto"), job.get("prefer"), colors, rng)
    if alpha is None:
        rgb.paste(color, position, mask)
        result = rgb
    else:
        rgb.putalpha(alpha)
        overlay = Image.new("RGBA", mask.size, color)
        overlay.putalpha(mask)
        rgb.alpha_composite(overlay, dest=position)
        result = rgb

    # Old prepared lists use numbered names. Direct runs name each result
    # with the resolved glyph, so a revised character has its own output.
    filename = f"{index:02d}.png" if "sha256" in job else f"{index:02d}-{character}.png"
    output = output_dir / filename
    save_png(result, output)
    centers.append(center)
    colors.append(color)
    return output, color, position, mask.size


def main():
    parser = argparse.ArgumentParser(description="使用本次逐图选出的汉字在原照片上排版。")
    parser.add_argument("manifest", type=Path, help="按原图顺序排列的 JSON 数组，每项包含 input 和 character")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true", help="兼容旧版的两步清单模式")
    mode.add_argument("--output-dir", type=Path, help="成片目录")
    parser.add_argument("--photos", nargs="+", type=Path, help="仅旧版两步模式需要传入原图路径")
    parser.add_argument("--font", type=Path, help="常规字重的中文黑体文件")
    parser.add_argument("--seed", type=int, help="仅用于复现排版。默认每次随机")
    parser.add_argument("--font-index", type=int, default=0, help="自选 TTC 字体索引")
    args = parser.parse_args()

    if args.font_index < 0:
        parser.error("--font-index 需要为非负整数。")
    if args.font and not args.font.expanduser().is_file():
        parser.error("--font 指定的文件不存在。")

    try:
        manifest = args.manifest.expanduser().absolute()
        photos = [path.expanduser().resolve(strict=True) for path in args.photos or []]
        if args.prepare:
            if not photos:
                parser.error("--prepare 需要用 --photos 传入本次原图。")
            prepare_jobs(manifest, photos)
            print(f"已准备 {len(photos)} 项，等待逐图识别并填写 character 和 faces。")
            return 0
        jobs = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(jobs, list) or not jobs:
            raise ValueError("清单需要是至少包含一项的 JSON 数组。")
        check_selection(jobs, photos)
        output_dir = args.output_dir.expanduser().absolute()
        output_dir.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    fonts = ((str(args.font.expanduser()), args.font_index),) if args.font else FONT_CANDIDATES
    rng = random.Random(args.seed)
    centers, colors = [], []
    failed = 0
    for index, job in enumerate(jobs, start=1):
        try:
            output, color, xy, wh = render(job, manifest.parent, output_dir, index, fonts,
                                           centers, colors, rng)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            failed += 1
            print(f"[{index:02d}] 失败：{error}", file=sys.stderr)
        else:
            print(f"[{index:02d}] {output}  {color}  xy={xy}  wh={wh}")

    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
