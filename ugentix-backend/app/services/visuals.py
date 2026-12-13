"""The two pictures every finding carries.

A finding is only worth showing if the reader can see it and see what to change. The browser already stores one
screenshot per finding with the element's box; this module turns that into two readable crops instead of a full
page nobody can read at a glance:

* ``evidence``: the area around the problem, ringed, with the rest of the page dimmed;
* ``fix``: the same area with the change marked, an arrow pointing at the spot to edit.

Text stays out of the image on purpose: the caption lives in the interface, where it can be Arabic, translated and
read by a screen reader. The picture only carries the mark.
"""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

EVIDENCE_ROOT = Path(os.environ.get("UGENTIX_EVIDENCE_DIR") or ".ugentix-evidence").resolve()


def _shot_for(issue, kind: str) -> dict[str, Any] | None:
    """The preview frame for the fix picture when the run captured one; otherwise the marked evidence."""
    items = [i for i in (issue.evidence or []) if i.get("file")]
    if kind == "fix":
        for item in items:
            if item.get("type") == "fix_preview" or item.get("preview"):
                return item
    for item in items:
        if item.get("type") != "fix_preview":
            return item
    return items[0] if items else None


def _crop(img: Image.Image, box: dict | None, viewport: dict | None) -> tuple[Image.Image, tuple[int, int, int, int] | None]:
    """Crop around the marked element so the mark is readable, and keep the box in the crop's coordinates."""
    if not box:
        return img, None
    sx = img.width / float((viewport or {}).get("width") or img.width)
    sy = img.height / float((viewport or {}).get("height") or img.height)
    x, y = box.get("x", 0) * sx, box.get("y", 0) * sy
    w, h = max(box.get("w", 1) * sx, 12), max(box.get("h", 1) * sy, 12)
    pad = max(90, int(max(w, h) * 0.8))
    left = max(0, int(x - pad)); top = max(0, int(y - pad))
    right = min(img.width, int(x + w + pad)); bottom = min(img.height, int(y + h + pad))
    if right - left < 60 or bottom - top < 60:
        return img, None
    crop = img.crop((left, top, right, bottom)).convert("RGB")
    return crop, (int(x - left), int(y - top), int(w), int(h))


def render(issue, kind: str = "evidence") -> bytes | None:
    """One PNG for one finding: the marked problem, or the marked place to change."""
    shot = _shot_for(issue, kind)
    if not shot:
        return None
    path = EVIDENCE_ROOT / str(shot["file"])
    if not path.is_file():
        return None
    if not shot.get("box"):
        # A picture with no marked area is a full page nobody can read at a glance. The card says so in words
        # instead, rather than showing it bare.
        return None
    with Image.open(path) as raw:
        img, rect = _crop(raw.convert("RGB"), shot.get("box"), shot.get("viewport"))

    canvas = img.copy()
    draw = ImageDraw.Draw(canvas, "RGBA")
    if rect:
        x, y, w, h = rect
        ring = (229, 72, 77) if kind == "evidence" else (34, 160, 107)
        # Dim everything except the element, so the eye lands on it and not on the page.
        draw.rectangle([0, 0, canvas.width, y], fill=(12, 12, 30, 120))
        draw.rectangle([0, y + h, canvas.width, canvas.height], fill=(12, 12, 30, 120))
        draw.rectangle([0, y, x, y + h], fill=(12, 12, 30, 120))
        draw.rectangle([x + w, y, canvas.width, y + h], fill=(12, 12, 30, 120))
        for i in range(3):
            draw.rectangle([x - i, y - i, x + w + i, y + h + i], outline=ring + (255,))
        if kind == "fix" and not shot.get("preview"):
            # A short arrow into the element: this is the spot to change.
            ax, ay = x + w + 24, max(y - 24, 18)
            draw.line([(ax, ay), (x + w - 6, y + 6)], fill=ring + (255,), width=4)
            draw.polygon([(x + w - 6, y + 6), (x + w - 2, y + 22), (x + w - 22, y + 12)], fill=ring + (255,))

    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()
