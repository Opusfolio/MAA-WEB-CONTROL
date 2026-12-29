from __future__ import annotations

import base64
import binascii
import io
import math
from typing import Any

from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError


MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
GRID_SIZE = 24
# 色序来自 MaaWpfGui/Helper/PixelPaintHelper.cs (MAA v6.22.0，AGPL-3.0)。
PIXEL_PALETTE = [
    (34,34,34),(180,180,180),(234,231,223),(255,255,255),
    (211,47,54),(156,10,0),(214,12,74),(230,150,141),
    (254,152,117),(247,208,192),(252,239,234),(251,246,232),
    (220,210,200),(226,206,171),(213,99,34),(212,140,66),
    (242,153,0),(249,201,51),(252,228,153),(179,180,122),
    (194,218,114),(108,110,0),(177,145,85),(169,143,116),
    (170,146,40),(63,43,18),(116,73,31),(83,70,88),
    (42,36,70),(57,69,153),(90,69,157),(186,163,215),
    (182,188,223),(169,172,190),(99,171,185),(180,210,220),
    (145,216,230),(71,174,160),(182,211,200),(39,56,100),
]


def _decode_rgba(data: str) -> Image.Image:
    if len(data) > MAX_IMAGE_BYTES * 4 // 3 + 128:
        raise ValueError("图片不能超过 8 MiB")
    try:
        encoded = data.split(",", 1)[1] if data.startswith("data:") else data
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"} or source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError("仅支持不超过 1600 万像素的 PNG/JPEG/WebP 图片")
            return ImageOps.exif_transpose(source).convert("RGBA")
    except (binascii.Error, UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取图片") from exc


def decode_image(data: str) -> Image.Image:
    rgba = _decode_rgba(data)
    image = Image.new("RGB", rgba.size, "white")
    image.paste(rgba, mask=rgba.getchannel("A"))
    return image


def background_image(data: str) -> bytes:
    image = decode_image(data)
    image.thumbnail((2560, 1600))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


def _linear(value: float) -> float:
    v = value / 255
    return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4


def _srgb(value: float) -> float:
    return 255 * (12.92 * value if value <= .0031308 else 1.055 * value ** (1 / 2.4) - .055)


def _oklab(rgb: tuple[float, ...]) -> tuple[float, float, float]:
    r, g, b = map(_linear, rgb)
    l = (.4122214708*r + .5363325363*g + .0514459929*b) ** (1/3)
    m = (.2119034982*r + .6806995451*g + .1073969566*b) ** (1/3)
    s = (.0883024619*r + .2817188376*g + .6299787005*b) ** (1/3)
    return (.2104542553*l + .793617785*m - .0040720468*s,
            1.9779984951*l - 2.428592205*m + .4505937099*s,
            .0259040371*l + .7827717662*m - .808675766*s)


# 对照 MaaWpfGui/Helper/PixelPaintHelper.cs (dev-v2 68922ff, AGPL-3.0)。
_PALETTE_LAB = [_oklab(rgb) for rgb in PIXEL_PALETTE]
_WHITE = PIXEL_PALETTE.index((255, 255, 255))
_ATKINSON = [(dx, dy, 1 / 8) for dx, dy in ((1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2))]
_FLOYD = [(dx, dy, .6 * weight / 16) for dx, dy, weight in ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1))]


def _content_bounds(image: Image.Image) -> tuple[int, int, int, int]:
    # 逐通道生成掩码，避免把大图解包成 Python 像素列表。
    darkest = ImageChops.darker(image.getchannel("R"), image.getchannel("G"))
    darkest = ImageChops.darker(darkest, image.getchannel("B"))
    content = darkest.point(lambda v: 255 if v < 250 else 0)
    opaque = image.getchannel("A").point(lambda v: 255 if v >= 16 else 0)
    return ImageChops.darker(content, opaque).getbbox() or (0, 0, *image.size)


def _rgb(pixel):
    alpha = pixel[3] / 255
    return tuple(c * alpha + 255 * (1 - alpha) for c in pixel[:3])


def _sample(image, x, y):
    if not (0 <= x < image.width and 0 <= y < image.height):
        return (255, 255, 255)
    x0, y0 = int(x), int(y)
    x1, y1 = min(x0 + 1, image.width - 1), min(y0 + 1, image.height - 1)

    def lerp(a, b, t):
        return tuple(u + (v - u) * t for u, v in zip(a, b))

    def row(iy):
        return lerp(_rgb(image.getpixel((x0, iy))), _rgb(image.getpixel((x1, iy))), x - x0)

    return lerp(row(y0), row(y1), y - y0)


def _cells(image: Image.Image, fit: str, view: tuple[float, float, float]):
    if image.size == (GRID_SIZE, GRID_SIZE):
        # 手工准备的像素图跳过去边、缩放和插值。
        for y in range(GRID_SIZE):
            for x in range(GRID_SIZE):
                yield [_rgb(image.getpixel((x, y)))]
        return
    x0, y0, scale = view
    width, height = image.width * scale, image.height * scale
    cx, cy = (x0 + scale / 2) * image.width, (y0 + scale / 2) * image.height
    if fit == "contain":
        width = height = max(width, height)
    elif fit == "cover":
        width = height = min(width, height)
    dx, dy = width / GRID_SIZE, height / GRID_SIZE
    nx, ny = min(4, math.ceil(dx)), min(4, math.ceil(dy))
    for y in range(GRID_SIZE):
        top = cy - height / 2 + y / GRID_SIZE * height
        for x in range(GRID_SIZE):
            left = cx - width / 2 + x / GRID_SIZE * width
            yield [_sample(image, left + (i + .5) / nx * dx, top + (j + .5) / ny * dy)
                   for j in range(ny) for i in range(nx)]


def _clip(value):
    return min(255, max(0, value))


def _distance(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def _illustration(samples) -> list[int]:
    # 每格保留最接近均值的实际子样，避免在色块交界制造过渡色。
    representatives = []
    for cell in samples:
        colors = [_oklab(tuple(map(round, rgb))) for rgb in cell]
        mean = tuple(sum(channel) / len(colors) for channel in zip(*colors))
        representatives.append(min(colors, key=lambda lab: _distance(lab, mean)))

    costs = [[_distance(lab, color) for color in _PALETTE_LAB] for lab in representatives]
    labels = [row.index(min(row)) for row in costs]
    # 相邻两格的原色越接近，选同一色号的代价越低。按行就地更新，最多三轮。
    for _ in range(3):
        changed = False
        for i, lab in enumerate(representatives):
            y, x = divmod(i, GRID_SIZE)
            energy = costs[i].copy()
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                if 0 <= x + dx < GRID_SIZE and 0 <= y + dy < GRID_SIZE:
                    j = i + dy * GRID_SIZE + dx
                    energy[labels[j]] -= .0012 * math.exp(-_distance(lab, representatives[j]) / .0025)
            label = energy.index(min(energy))
            if labels[i] != label:
                changed = True
                labels[i] = label
        if not changed:
            break
    return labels


def _diffuse(pixels: list[list[float]], mode: str) -> list[int]:
    offsets = {"none": (), "floyd_steinberg": _FLOYD, "atkinson": _ATKINSON}[mode]
    labels = [0] * len(pixels)
    for y in range(GRID_SIZE):
        direction = -1 if mode == "floyd_steinberg" and y % 2 else 1
        for x in range(GRID_SIZE)[::direction]:
            i = y * GRID_SIZE + x
            rgb = pixels[i]
            lab = _oklab(tuple(map(round, rgb)))
            color = min(range(len(_PALETTE_LAB)), key=lambda c: _distance(lab, _PALETTE_LAB[c]))
            labels[i] = color
            if offsets:
                error = [v - p for v, p in zip(rgb, PIXEL_PALETTE[color])]
                for dx, dy, weight in offsets:
                    nx = x + direction * dx
                    if 0 <= nx < GRID_SIZE and y + dy < GRID_SIZE:
                        dest = pixels[(y + dy) * GRID_SIZE + nx]
                        for channel in range(3):
                            dest[channel] = _clip(dest[channel] + weight * error[channel])
    return labels


def pixel_paint(data: str, *, fit: str = "cover", dither: bool | str = False,
                brightness: float = 1, contrast: float = 1, saturation: float = 1,
                paint_white: bool = True, trim_border: bool = False,
                view: tuple[float, float, float] = (0, 0, 1)) -> dict[str, Any]:
    if (not isinstance(view, (tuple, list)) or len(view) != 3
            or not all(type(v) in (int, float) and 0 <= v <= 1 for v in view)
            or view[2] < .05 or max(view[:2]) + view[2] > 1 + 1e-9):
        raise ValueError("取景范围须在去边后的图片内，取景尺寸为原图的 5%–100%")
    if fit not in ("cover", "contain", "stretch"):
        raise ValueError("无效构图模式")
    if isinstance(dither, bool):
        dither = "floyd_steinberg" if dither else "none"
    if dither not in ("none", "floyd_steinberg", "atkinson", "illustration"):
        raise ValueError("无效像素画量化模式")
    if not all(0 <= factor <= 3 for factor in (brightness, contrast, saturation)):
        raise ValueError("图像调整范围为 0–3")

    def adjust(rgb):
        if brightness == contrast == saturation == 1:
            return list(rgb)
        values = [((v * brightness / 255 - .5) * contrast + .5) * 255 for v in rgb]
        luma = .2126 * values[0] + .7152 * values[1] + .0722 * values[2]
        return [_clip(luma + (v - luma) * saturation) for v in values]

    image = _decode_rgba(data)
    bounds = (0, 0, *image.size)
    if trim_border and image.size != (GRID_SIZE, GRID_SIZE):
        bounds = _content_bounds(image)
        if bounds != (0, 0, *image.size):
            image = image.crop(bounds)
    cells = _cells(image, fit, view)
    if dither == "illustration":
        labels = _illustration([adjust(rgb) for rgb in cell] for cell in cells)
    else:
        # 在线性光空间求格内均值，再做亮度、对比度、饱和度调整。
        pixels = []
        for cell in cells:
            if len(cell) == 1:
                pixels.append(adjust(cell[0]))
            else:
                average = [_srgb(sum(map(_linear, channel)) / len(cell)) for channel in zip(*cell)]
                pixels.append(adjust(average))
        labels = _diffuse(pixels, dither)

    groups: dict[int, list[list[int]]] = {}
    result = Image.new("RGB", (GRID_SIZE, GRID_SIZE))
    # 即使蛇形扫描也按行从左至右分组，便于核心合并连续的同色格。
    for i, color in enumerate(labels):
        y, x = divmod(i, GRID_SIZE)
        result.putpixel((x, y), PIXEL_PALETTE[color])
        if paint_white or color != _WHITE:
            groups.setdefault(color, []).append([x, y])
    painted = sum(map(len, groups.values()))
    out = io.BytesIO()
    result.resize((288, 288), Image.Resampling.NEAREST).save(out, "PNG")
    return {"preview": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode(),
            "painted_cells": painted, "skipped_white": len(labels) - painted,
            "frame_bounds": None if image.size == (GRID_SIZE, GRID_SIZE) else list(bounds),
            "view": [0, 0, 1] if image.size == (GRID_SIZE, GRID_SIZE) else list(view),
            "groups": [{"color": color, "points": points} for color, points in sorted(groups.items())]}
