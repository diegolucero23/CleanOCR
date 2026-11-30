"""Live pipeline pre-downscale broadsheet & 3+ column escalation helpers."""

from dataclasses import dataclass
import json
import logging
from typing import Any

import numpy as np
from PIL import Image

from app.core import prompts
from app.core.image_utils import MAX_IMAGE_DIMENSION, MAX_SAFE_PIXELS
from app.services.broadsheet_tile_join import TileText, join_tiles


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NativeColumnCrop:
    column_index: int
    tile_index: int
    native_box: tuple[int, int, int, int]
    image: Image.Image


def should_escalate_to_column_crops(layout_info: dict[str, Any], native_size: tuple[int, int]) -> bool:
    """Decide whether a page should be sliced into native-resolution column crops."""
    layout_type = str(layout_info.get("layout_type", "single-column")).lower()
    raw_cols = layout_info.get("column_count", 1)
    try:
        column_count = int(raw_cols)
    except (TypeError, ValueError):
        column_count = 1

    if layout_type == "mixed" or column_count >= 4:
        return True
    if column_count == 3:
        w, h = native_size
        return max(w, h) > MAX_IMAGE_DIMENSION or (w * h) > MAX_SAFE_PIXELS
    return False


def _detect_gutter_cuts(image: Image.Image, expected_columns: int) -> list[int]:
    """Find native x-coordinates of vertical column gutters using a lightweight preview."""
    w, h = image.size
    if expected_columns <= 1:
        return [0, w]

    preview_max = 1200
    scale = min(1.0, preview_max / max(w, h))
    pw = max(1, int(round(w * scale)))
    ph = max(1, int(round(h * scale)))
    gray = np.asarray(image.resize((pw, ph), Image.Resampling.BILINEAR).convert("L"), dtype=np.float32)

    # Dark ink intensity per column, ignoring top/bottom 5% margins (running heads/footers).
    y_top = int(ph * 0.05)
    y_bot = max(y_top + 1, int(ph * 0.95))
    ink = (255.0 - gray[y_top:y_bot, :]).mean(axis=0)

    col_w = pw / expected_columns
    search_half = max(4, int(round(col_w * 0.15)))
    cuts = [0]
    for idx in range(1, expected_columns):
        ideal = int(round(idx * col_w))
        lo = max(cuts[-1] + 8, ideal - search_half)
        hi = min(pw - 8, ideal + search_half)
        if lo >= hi:
            cut_preview = ideal
        else:
            cut_preview = lo + int(np.argmin(ink[lo : hi + 1]))
        cuts.append(cut_preview)
    cuts.append(pw)

    native_cuts = [0] + [max(1, min(w - 1, int(round(c * w / pw)))) for c in cuts[1:-1]] + [w]
    return native_cuts


def slice_native_columns(
    image: Image.Image,
    expected_columns: int,
    *,
    max_tile_height: int = MAX_IMAGE_DIMENSION,
    overlap_px: int = 160,
) -> list[NativeColumnCrop]:
    """Slice an image into native-resolution column crops (and vertical tiles if tall)."""
    w, h = image.size
    cols = max(1, int(expected_columns))
    cuts = _detect_gutter_cuts(image, cols)
    h_margin = min(24, max(4, (w // cols) // 25))

    crops: list[NativeColumnCrop] = []
    for col_idx in range(cols):
        x0 = max(0, cuts[col_idx] - (h_margin if col_idx > 0 else 0))
        x1 = min(w, cuts[col_idx + 1] + (h_margin if col_idx + 1 < cols else 0))
        y0 = 0
        tile_idx = 1
        while y0 < h:
            y1 = min(h, y0 + max_tile_height)
            box = (x0, y0, x1, y1)
            crops.append(
                NativeColumnCrop(
                    column_index=col_idx + 1,
                    tile_index=tile_idx,
                    native_box=box,
                    image=image.crop(box),
                )
            )
            if y1 == h:
                break
            y0 = max(y0 + 1, y1 - overlap_px)
            tile_idx += 1
    return crops


def _parse_ocr_payload(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {"metadata": {}, "is_blank": False, "layout_type": "multi-column", "markdown_content": raw_text}


def run_broadsheet_column_ocr(
    provider: Any,
    opened_img: Image.Image,
    layout_info: dict[str, Any],
    config: Any,
    *,
    truncation_fallback: bool = False,
) -> str:
    """Slice native image into columns/tiles, OCR each, and assemble into standard CleanOCR JSON."""
    cols = max(2, int(layout_info.get("column_count", 4) or 4))
    crops = slice_native_columns(opened_img, expected_columns=cols)
    logger.info("Escalating page (%sx%s, %d cols) to %d native crop/tile request(s).",
                opened_img.width, opened_img.height, cols, len(crops))

    # Strip "LAYOUT DETECTION" trigger so provider does not re-run layout/add_padding on each column slice.
    crop_prompt = prompts.OCR_PROMPT.replace("LAYOUT DETECTION", "COLUMN SLICE")

    by_col: dict[int, list[tuple[NativeColumnCrop, dict[str, Any]]]] = {}
    for crop in crops:
        raw = provider.generate_content(contents=[crop_prompt, crop.image], config=config)
        parsed = _parse_ocr_payload(raw)
        by_col.setdefault(crop.column_index, []).append((crop, parsed))

    merged_metadata: dict[str, Any] = {"volume": None, "issue": None, "date": None, "page_number": None}
    column_texts: list[str] = []
    any_non_blank = False

    for col_idx in sorted(by_col):
        entries = by_col[col_idx]
        for _, payload in entries:
            meta = payload.get("metadata") or {}
            if isinstance(meta, dict):
                for key in merged_metadata:
                    if merged_metadata[key] is None and meta.get(key):
                        merged_metadata[key] = meta[key]
            if not payload.get("is_blank"):
                any_non_blank = True

        tile_texts = [
            TileText(
                region_id=f"column-{col_idx:02d}",
                index=crop.tile_index,
                top=crop.native_box[1],
                bottom=crop.native_box[3],
                text=str(payload.get("markdown_content") or "").strip(),
            )
            for crop, payload in entries
        ]
        if len(tile_texts) == 1:
            col_md = tile_texts[0].text
        else:
            acc = tile_texts[0]
            for nxt in tile_texts[1:]:
                joined = join_tiles(acc, nxt)
                merged_text = joined.text if joined.status == "joined" and joined.text is not None else f"{acc.text}\n{nxt.text}"
                acc = TileText(acc.region_id, nxt.index, acc.top, nxt.bottom, merged_text)
            col_md = acc.text
        if col_md:
            column_texts.append(col_md)

    return json.dumps(
        {
            "metadata": merged_metadata,
            "is_blank": not any_non_blank,
            "layout_type": str(layout_info.get("layout_type", "multi-column")),
            "column_count": cols,
            "broadsheet_escalation": True,
            "transcription_audit": {
                "strategy": "native_column_crops",
                "column_count": cols,
                "crop_count": len(crops),
                "layout_type": str(layout_info.get("layout_type", "multi-column")),
                "truncation_fallback": truncation_fallback,
            },
            "markdown_content": "\n\n".join(column_texts),
        }
    )
