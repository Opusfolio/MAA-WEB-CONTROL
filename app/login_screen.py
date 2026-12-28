"""Read-only title screen evidence using the connected core's own resources."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageStat


# MaaCore StartToWakeUp, not the generic confirm button or the account list.
_ROI = (520, 460, 760, 560)
_MIN_SCORE = .86
_INVALID = (OSError, ValueError, SyntaxError, RuntimeError, Image.DecompressionBombError)


def wake_template(roots: tuple[Path, ...]) -> Image.Image | None:
    """Prefer the loaded client/cache overlay. Do not follow a template link."""
    try:
        for root in reversed(roots):
            base = root.resolve(strict=True) / 'resource' / 'template'
            for folder in (base / 'WakeUp', base):
                path = folder / 'StartToWakeUp.png'
                if not path.exists():
                    continue
                if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 256_000:
                    return None
                with Image.open(path, formats=('PNG',)) as reference:
                    if 160 <= reference.width <= 240 and 45 <= reference.height <= 100:
                        return reference.convert('L')
                    return None
    except _INVALID:
        return None
    return None


def _best(scene: Image.Image, reference: Image.Image, xs: range, ys: range) -> tuple[float, int, int]:
    """Normalized correlation via the mean square difference, without NumPy."""
    w, h = reference.size
    stats = ImageStat.Stat(reference)
    mean, sigma = stats.mean[0], stats.stddev[0]
    best = (0., 0, 0)
    if sigma < 5:
        return best
    for y in ys:
        for x in xs:
            region = scene.crop((x, y, x + w, y + h))
            local = ImageStat.Stat(region)
            spread = local.stddev[0]
            if spread < max(5, .5 * sigma) or spread > 2 * sigma:
                continue
            mse = ImageStat.Stat(ImageChops.difference(region, reference)).sum2[0] / (w * h)
            score = (sigma**2 + spread**2 + (local.mean[0] - mean)**2 - mse) / (2 * sigma * spread)
            if score > best[0]:
                best = score, x, y
    return best


def is_wake_screen(data: bytes, reference: Image.Image) -> bool:
    """Match only inside the wake-button ROI. No OCR, logs, screenshots or taps."""
    if not data or len(data) > 32 * 1024 * 1024:
        return False
    try:
        with Image.open(BytesIO(data), formats=('PNG',)) as frame:
            w, h = frame.size
            if not 360 <= h <= 2880 or abs(9 * w - 16 * h) > 32:
                return False  # Unknown letterboxing / orientation is not a positive result.
            region = frame.resize((1280, 720), Image.Resampling.BILINEAR).crop(_ROI).convert('L')
        # Locate the candidate cheaply; only a full-resolution match counts.
        small, pattern = region.reduce(3), reference.reduce(3)
        _, x, y = _best(small, pattern, range(small.width - pattern.width + 1),
                        range(small.height - pattern.height + 1))
        xs = range(max(0, 3*x - 4), min(region.width - reference.width, 3*x + 4) + 1)
        ys = range(max(0, 3*y - 4), min(region.height - reference.height, 3*y + 4) + 1)
        return _best(region, reference, xs, ys)[0] >= _MIN_SCORE
    except _INVALID:
        return False
