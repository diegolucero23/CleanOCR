"""Offline layout contracts and original-raster crops for broadsheet OCR."""

from dataclasses import dataclass
from typing import Iterator

from PIL import Image, ImageDraw, ImageOps


SCALE = 1000
Box = tuple[int, int, int, int]  # x0, y0, x1, y1; origin at top left
REGION_KINDS = {"column", "heading", "caption", "advertisement", "other"}


@dataclass(frozen=True)
class Region:
    id: str
    kind: str
    box: Box


@dataclass(frozen=True)
class Crop:
    region_id: str
    box: Box
    image: Image.Image
    tile_index: int


def parse_layout(payload: object) -> tuple[Region, ...]:
    """Validate a JSON layout and return regions in explicit reading order."""
    if not isinstance(payload, dict):
        raise ValueError("Layout must be a JSON object")
    rows, order = payload.get("regions"), payload.get("reading_order")
    if not isinstance(rows, list) or not rows or not isinstance(order, list):
        raise ValueError("Layout requires nonempty regions and a reading_order list")
    regions: dict[str, Region] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each region must be a JSON object")
        region_id, kind, box = row.get("id"), row.get("kind"), row.get("box")
        if not isinstance(region_id, str) or not region_id.strip() or region_id in regions:
            raise ValueError(f"Missing or duplicate region ID: {region_id!r}")
        if not isinstance(kind, str) or kind not in REGION_KINDS:
            raise ValueError(f"Region {region_id!r} has an unsupported kind: {kind!r}")
        if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
            raise ValueError(f"Region {region_id!r} requires four integer box coordinates")
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= SCALE and 0 <= y0 < y1 <= SCALE):
            raise ValueError(f"Region {region_id!r} requires an increasing box within 0–{SCALE}")
        regions[region_id] = Region(region_id, kind, (x0, y0, x1, y1))
    if (any(not isinstance(key, str) for key in order) or len(order) != len(regions)
            or set(order) != set(regions)):
        raise ValueError("reading_order must list each region ID exactly once")
    return tuple(regions[key] for key in order)


def pixel_box(box: Box, size: tuple[int, int]) -> Box:
    """Convert normalized edges to half-open raster edges, rounding outward."""
    x0, y0, x1, y1 = box
    w, h = size
    return (x0 * w // SCALE, y0 * h // SCALE,
            (x1 * w + SCALE - 1) // SCALE, (y1 * h + SCALE - 1) // SCALE)


def iter_crops(
    image: Image.Image, layout: tuple[Region, ...], *,
    max_height: int | None = None, overlap: int = 0,
) -> Iterator[Crop]:
    """Yield original-resolution crops in reading order; tile top to bottom if requested."""
    if type(overlap) is not int or overlap < 0:
        raise ValueError("overlap must be a nonnegative pixel count")
    if max_height is None:
        if overlap:
            raise ValueError("overlap requires max_height")
    elif type(max_height) is not int or max_height <= overlap:
        raise ValueError("max_height must be an integer greater than overlap")

    for region in layout:
        x0, y0, x1, y1 = pixel_box(region.box, image.size)
        tile_index = 1
        while True:
            end = y1 if max_height is None else min(y0 + max_height, y1)
            box = (x0, y0, x1, end)
            yield Crop(region.id, box, image.crop(box), tile_index)
            if end == y1:
                break
            y0 = end - overlap
            tile_index += 1


def render_overlay(image: Image.Image, layout: tuple[Region, ...], max_side: int = 1600) -> Image.Image:
    """Draw numbered region outlines on a reduced copy; do not alter crop geometry."""
    if type(max_side) is not int or max_side < 1:
        raise ValueError("max_side must be a positive integer")
    preview = ImageOps.contain(image, (max_side, max_side), Image.Resampling.LANCZOS).convert("RGB")
    draw = ImageDraw.Draw(preview)
    colors = ("#007577", "#af3700", "#4b3ba1", "#277023", "#a22170")
    for index, region in enumerate(layout, 1):
        left, top, right, bottom = pixel_box(region.box, preview.size)
        color = colors[(index - 1) % len(colors)]
        draw.rectangle((left, top, right - 1, bottom - 1), outline=color, width=2)
        label = f"{index:02d} {region.id}"
        label_left, label_top = left + 3, top + 3
        a, b, c, d = draw.textbbox((label_left, label_top), label)
        draw.rectangle((a - 2, b - 1, c + 2, d + 1), fill=color)
        draw.text((label_left, label_top), label, fill="white")
    return preview
