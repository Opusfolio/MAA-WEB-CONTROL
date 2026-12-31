"""Read only the current page of the installed MaaCore operator templates."""
from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from typing import Annotated

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field


class AvatarPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[Annotated[str, Field(pattern=r"^char_[0-9]+_[A-Za-z0-9_]+$", max_length=64)]] = Field(
        min_length=1, max_length=40
    )


def avatar_page(root: Path, page: AvatarPage) -> dict[str, str]:
    result = {}
    try:
        base = root.resolve(strict=True) / "resource" / "template" / "avatar"
        if not base.is_dir() or base.resolve(strict=True) != base:
            return result
    except (OSError, RuntimeError):
        return result
    # Upstream templates are square 120 px PNGs, currently under 40 KiB.
    # A broken or missing template should never hide the roster or its text.
    limit = 64 * 1024
    for key in dict.fromkeys(page.ids):
        path = base / (key + ".png")
        try:
            if not path.is_file() or path.resolve(strict=True) != path:
                continue
            with path.open("rb") as stream:
                blob = stream.read(limit + 1)
            if len(blob) > limit:
                continue
            with Image.open(BytesIO(blob), formats=["PNG"]) as image:
                if image.size != (120, 120) or image.is_animated:
                    continue
                image.verify()
            result[key] = base64.b64encode(blob).decode("ascii")
        except (OSError, RuntimeError, ValueError, SyntaxError, Image.DecompressionBombError):
            continue
    return result
