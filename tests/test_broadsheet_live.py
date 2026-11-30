"""TDD tests for Phase 29: pre-downscale broadsheet & 3+ column live escalation."""

import json
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image


def _make_multicolumn_image(width: int, height: int, cols: int) -> Image.Image:
    """Create a synthetic white page with `cols` dark text-like bands separated by white gutters."""
    arr = np.full((height, width, 3), 255, dtype=np.uint8)
    margin = max(20, width // 25)
    usable = width - 2 * margin
    col_w = usable // cols
    gutter = max(12, col_w // 8)
    for c in range(cols):
        x0 = margin + c * col_w + gutter // 2
        x1 = margin + (c + 1) * col_w - gutter // 2
        for y in range(40, height - 40, 24):
            arr[y : y + 10, x0:x1] = 20
    return Image.fromarray(arr)


def test_escalation_policy_closes_three_column_gap() -> None:
    from app.services.broadsheet_live import should_escalate_to_column_crops

    assert should_escalate_to_column_crops({"layout_type": "single-column", "column_count": 1}, (2000, 3000)) is False
    assert should_escalate_to_column_crops({"layout_type": "multi-column", "column_count": 2}, (5000, 7000)) is False
    # Compact 3-column page stays whole-page; oversized 3-column page escalates.
    assert should_escalate_to_column_crops({"layout_type": "multi-column", "column_count": 3}, (2400, 3200)) is False
    assert should_escalate_to_column_crops({"layout_type": "multi-column", "column_count": 3}, (4500, 6000)) is True
    # 4+ columns and mixed layouts always escalate.
    assert should_escalate_to_column_crops({"layout_type": "multi-column", "column_count": 4}, (2400, 3200)) is True
    assert should_escalate_to_column_crops({"layout_type": "mixed", "column_count": 3}, (2000, 3000)) is True


def test_detect_column_slices_preserves_native_resolution_before_downscale() -> None:
    from app.services.broadsheet_live import slice_native_columns

    # Oversized 5-column broadsheet (width > 4096) must be sliced at native 4800x6000 resolution.
    img = _make_multicolumn_image(width=4800, height=6000, cols=5)
    crops = slice_native_columns(img, expected_columns=5, max_tile_height=3500, overlap_px=120)

    assert len(crops) >= 5
    # Verify crops come from native 4800x6000 coordinates, NOT a 4096-downscaled image.
    assert any(c.image.height == 3500 for c in crops)
    assert max(c.native_box[2] for c in crops) == 4800
    assert max(c.native_box[3] for c in crops) == 6000


def test_ocr_processor_escalates_native_image_before_normalizing(tmp_path) -> None:
    from app.services import ocr_processor

    img_path = tmp_path / "page_001.png"
    json_path = tmp_path / "page_001.json"
    _make_multicolumn_image(width=4600, height=3200, cols=4).save(img_path)

    seen_sizes: list[tuple[int, int]] = []
    mock_provider = MagicMock()
    mock_provider.detect_layout_info.return_value = {"layout_type": "multi-column", "column_count": 4}

    def fake_generate(contents, config):
        for item in contents:
            if isinstance(item, Image.Image):
                seen_sizes.append(item.size)
        return json.dumps({
            "metadata": {"volume": "1", "issue": "2", "date": "1845", "page_number": "3"},
            "is_blank": False,
            "layout_type": "multi-column",
            "markdown_content": f"Column text {len(seen_sizes)}",
        })

    mock_provider.generate_content.side_effect = fake_generate

    with patch("app.services.ocr_factory.get_provider", return_value=mock_provider):
        result = ocr_processor.process_single_image(("page_001.png", 1, 0, str(tmp_path), str(tmp_path), None))

    assert "Success" in result
    assert len(seen_sizes) == 4
    # Each column slice must be native height (3200) and narrow column width (< 2000),
    # proving it was sliced BEFORE normalize_broadsheet_image shrunk the 4600px page.
    assert all(h == 3200 and w < 2000 for w, h in seen_sizes)
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert "Column text 1" in saved["markdown_content"]
    assert "Column text 4" in saved["markdown_content"]


def test_three_column_whole_page_truncation_falls_back_to_native_crops(tmp_path) -> None:
    from app.services import ocr_processor

    img_path = tmp_path / "page_002.png"
    json_path = tmp_path / "page_002.json"
    _make_multicolumn_image(width=2400, height=3000, cols=3).save(img_path)

    mock_provider = MagicMock()
    mock_provider.detect_layout_info.return_value = {"layout_type": "multi-column", "column_count": 3}

    calls = {"count": 0}

    def fake_generate(contents, config):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("Gemini response truncated with finish_reason=MAX_TOKENS")
        return json.dumps({
            "metadata": {"volume": None, "issue": None, "date": None, "page_number": None},
            "is_blank": False,
            "layout_type": "multi-column",
            "markdown_content": f"Fallback col {calls['count'] - 1}",
        })

    mock_provider.generate_content.side_effect = fake_generate

    with patch("app.services.ocr_factory.get_provider", return_value=mock_provider):
        ocr_processor.process_single_image(("page_002.png", 1, 0, str(tmp_path), str(tmp_path), None))

    # 1 failed whole-page call + 3 native column crop calls.
    assert calls["count"] == 4
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert "Fallback col 1" in saved["markdown_content"]
    assert "Fallback col 3" in saved["markdown_content"]
