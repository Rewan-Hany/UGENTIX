"""The two pictures every finding carries.

A finding is only worth showing if the reader can see it and see what to change. The browser already stores one
screenshot per finding with the element's box; this module turns that into two readable crops instead of a full
page nobody can read at a glance:

* ``evidence``: the area around the problem, ringed, with the rest of the page dimmed;
* ``fix``: the same area with the change marked, an arrow pointing at the spot to edit.

Words stay out of the picture except for one case: when the change previewed cannot be seen in the pixels - a name
a screen reader can now read, a description for an image - the preview frame carries a short Arabic callout beside
the element saying what was added, so the two pictures are visibly different at a glance. The callout is marked as
a preview so nobody reads it as the site having been edited.
"""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

AR_FONT = "/usr/share/fonts/truetype/noto/NotoSansArabic-SemiBold.ttf"

# Changes whose effect cannot be seen on screen: the callout is what makes them visible.
INVISIBLE_CHANGES = {
    "aria_label": "اتضاف اسم يتقرا على قارئ الشاشة",
    "image_alt": "اتضاف وصف للصورة",
}
CALLOUT_TAG = "معاينة"

EVIDENCE_ROOT = Path(os.environ.get("UGENTIX_EVIDENCE_DIR") or ".ugentix-evidence").resolve()


def _shot_for(issue, kind: str) -> dict[str, Any] | None:
    """The preview frame for the fix picture when the run captured one; otherwise the marked evidence."""
    items = [i for i in (issue.evidence or []) if i.get("file")]
    if kind == "fix":
        for item in items:
            if item.get("type") == "fix_preview" or item.get("preview"):
                return item
    # A frame with no marked area cannot be cropped around the element, so a boxed one wins even if it is older.
    for pool in ([i for i in items if i.get("box")], items):
        for item in pool:
            if item.get("type") != "fix_preview":
                return item
    return items[0] if items else None


def _region(box: dict | None, viewport: dict | None, img: Image.Image) -> tuple[int, int, int, int] | None:
    """The window to cut out of a screenshot so the marked element sits in the middle with room around it."""
    if not box:
        return None
    sx = img.width / float((viewport or {}).get("width") or img.width)
    sy = img.height / float((viewport or {}).get("height") or img.height)
    x, y = box.get("x", 0) * sx, box.get("y", 0) * sy
    w, h = max(box.get("w", 1) * sx, 12), max(box.get("h", 1) * sy, 12)
    pad = max(90, int(max(w, h) * 0.8))
    left = max(0, int(x - pad)); top = max(0, int(y - pad))
    right = min(img.width, int(x + w + pad)); bottom = min(img.height, int(y + h + pad))
    if right - left < 60 or bottom - top < 60:
        return None
    return left, top, right, bottom


def _crop(img: Image.Image, box: dict | None, viewport: dict | None,
          window: tuple[int, int, int, int] | None = None) -> tuple[Image.Image, tuple[int, int, int, int] | None]:
    """Crop around the marked element so the mark is readable, and keep the box in the crop's coordinates."""
    if not box:
        return img, None
    win = window or _region(box, viewport, img)
    if not win:
        return img, None
    left, top, right, bottom = win
    sx = img.width / float((viewport or {}).get("width") or img.width)
    sy = img.height / float((viewport or {}).get("height") or img.height)
    crop = img.crop((left, top, right, bottom)).convert("RGB")
    rect = (int(box.get("x", 0) * sx - left), int(box.get("y", 0) * sy - top),
            int(max(box.get("w", 1) * sx, 12)), int(max(box.get("h", 1) * sy, 12)))
    return crop, rect


def _callout(canvas: Image.Image, draw: ImageDraw.ImageDraw, rect: tuple[int, int, int, int], change_code: str) -> None:
    """A small Arabic note beside the element saying what the preview added, inside the picture."""
    body = INVISIBLE_CHANGES.get(change_code)
    if not body:
        return
    x, y, w, h = rect
    size = max(15, min(26, canvas.width // 34))
    try:
        font = ImageFont.truetype(AR_FONT, size)
        tag_font = ImageFont.truetype(AR_FONT, max(12, int(size * 0.8)))
    except OSError:
        return
    green = (34, 160, 107)
    text = f"{body}"
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    tw = int(probe.textlength(text, font=font))
    tag_w = int(probe.textlength(CALLOUT_TAG, font=tag_font))
    box_w = min(canvas.width - 16, max(tw, tag_w) + 34)
    box_h = size * 2 + 42
    # Under the element when there is room, otherwise above it, always inside the picture.
    bx = min(max(8, x), max(8, canvas.width - box_w - 8))
    by = y + h + 16
    if by + box_h > canvas.height - 8:
        by = max(8, y - box_h - 16)
    draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=10, fill=(255, 255, 255, 240), outline=green + (255,), width=2)
    # A short green tick from the note to the element, so the note belongs to it.
    draw.line([(bx + box_w // 2, by if by > y else by + box_h), (bx + box_w // 2, y + h if by > y else y)], fill=green + (255,), width=3)
    draw.text((bx + box_w - 12, by + 10), CALLOUT_TAG, font=tag_font, fill=green + (255,), direction="rtl", anchor="ra")
    draw.text((bx + box_w - 12, by + box_h - 12), text, font=font, fill=(20, 20, 40, 255), direction="rtl", anchor="rd")


def render(issue, kind: str = "evidence") -> bytes | None:
    """One PNG for one finding: the marked problem, or the same view with the change applied."""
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
    # A preview is the same page a moment later, so both pictures are cut with one window: side by side they read
    # as one view before and after, not as two different pictures.
    window = None
    if kind == "fix" and shot.get("preview"):
        evidence = _shot_for(issue, "evidence")
        if evidence and evidence.get("box") and evidence.get("viewport") == shot.get("viewport"):
            with Image.open(path) as raw:
                probe = raw.convert("RGB")
            first = _region(evidence.get("box"), evidence.get("viewport"), probe)
            second = _region(shot.get("box"), shot.get("viewport"), probe)
            if first and second:
                window = (min(first[0], second[0]), min(first[1], second[1]),
                          max(first[2], second[2]), max(first[3], second[3]))
    with Image.open(path) as raw:
        img, rect = _crop(raw.convert("RGB"), shot.get("box"), shot.get("viewport"), window)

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
        if kind == "fix" and shot.get("preview"):
            _callout(canvas, draw, rect, str(shot.get("change_code") or ""))
        if kind == "fix" and not shot.get("preview"):
            # A short arrow into the element: this is the spot to change.
            ax, ay = x + w + 24, max(y - 24, 18)
            draw.line([(ax, ay), (x + w - 6, y + 6)], fill=ring + (255,), width=4)
            draw.polygon([(x + w - 6, y + 6), (x + w - 2, y + 22), (x + w - 22, y + 12)], fill=ring + (255,))

    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()
