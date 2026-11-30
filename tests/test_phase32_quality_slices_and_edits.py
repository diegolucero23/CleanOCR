"""TDD tests for Phase 32: scan quality warnings, crop_boxes audit, and direct page edits."""

import json
from pathlib import Path
from unittest.mock import MagicMock
import uuid

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image


def _make_sharp_page(width: int, height: int) -> Image.Image:
    arr = np.full((height, width, 3), 255, dtype=np.uint8)
    for y in range(40, height - 40, 20):
        arr[y : y + 6, 40 : width - 40] = 15
    return Image.fromarray(arr)


def test_assess_scan_quality_flags_low_resolution_per_column() -> None:
    from app.services.broadsheet_live import assess_scan_quality

    # 4771px across 7 columns (~681 px/col) -> low_resolution
    salt_lake_like = _make_sharp_page(4771, 600)
    res = assess_scan_quality(salt_lake_like, column_count=7)
    assert res["status"] == "low_resolution"
    assert res["px_per_column"] == 682 or res["px_per_column"] == 681
    assert "warning" in res and res["warning"]

    # 4800px across 4 columns (1200 px/col) and sharp -> good
    crisp_4col = _make_sharp_page(4800, 600)
    ok = assess_scan_quality(crisp_4col, column_count=4)
    assert ok["status"] == "good"
    assert ok["px_per_column"] == 1200


def test_broadsheet_column_ocr_records_crop_boxes_and_scan_quality() -> None:
    from app.services.broadsheet_live import run_broadsheet_column_ocr

    img = _make_sharp_page(2800, 600)
    mock_provider = MagicMock()
    mock_provider.generate_content.return_value = json.dumps({
        "metadata": {"volume": None, "issue": None, "date": None, "page_number": None},
        "is_blank": False,
        "layout_type": "multi-column",
        "markdown_content": "Clean text",
    })

    raw = run_broadsheet_column_ocr(
        mock_provider,
        img,
        {"layout_type": "multi-column", "column_count": 4},
        config={},
    )
    payload = json.loads(raw)
    audit = payload["transcription_audit"]
    assert len(audit["crop_boxes"]) == 4
    assert all(len(box) == 4 for box in audit["crop_boxes"])
    assert audit["scan_quality"]["status"] == "low_resolution"  # 2800 / 4 = 700 px/col


def test_review_auto_flags_low_res_and_direct_edits_update_reviewed_transcript(tmp_path: Path, monkeypatch) -> None:
    from app.api import server

    job_id = str(uuid.uuid4())
    ws = tmp_path / job_id
    (ws / "images").mkdir(parents=True)
    (ws / "ocr_json").mkdir(parents=True)
    (ws / "output").mkdir(parents=True)

    Image.new("RGB", (200, 300), color=(240, 240, 240)).save(ws / "images" / "page_001.png")
    (ws / "ocr_json" / "page_001.json").write_text(
        json.dumps({
            "metadata": {},
            "is_blank": False,
            "layout_type": "multi-column",
            "column_count": 7,
            "broadsheet_escalation": True,
            "transcription_audit": {
                "strategy": "native_column_crops",
                "column_count": 7,
                "crop_count": 14,
                "crop_boxes": [[0, 0, 700, 300]],
                "layout_type": "multi-column",
                "truncation_fallback": False,
                "join_warnings": ["column-01: missing or ambiguous exact overlap"],
                "scan_quality": {
                    "status": "low_resolution",
                    "px_per_column": 681,
                    "sharpness_score": 120.0,
                    "warning": "Low resolution per column (681 px/col < 900 px/col).",
                },
            },
            "markdown_content": "Hallucinated text here without markers.",
        }),
        encoding="utf-8",
    )
    (ws / "output" / "full_extracted_content.md").write_text(
        "<!-- Page 1 -->\nHallucinated text here without markers.\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(server.config, "WORKSPACES_DIR", str(tmp_path))
    client = TestClient(server.app)

    audit_resp = client.get(f"/jobs/{job_id}/audit")
    assert audit_resp.status_code == 200
    page_audit = audit_resp.json()["pages"][0]
    assert page_audit["crop_boxes"] == [[0, 0, 700, 300]]
    assert page_audit["scan_quality"]["status"] == "low_resolution"

    rev_resp = client.get(f"/jobs/{job_id}/review")
    assert rev_resp.status_code == 200
    proposals = rev_resp.json()["proposals"]
    # Auto-flagged even though there are no [?] markers!
    assert len(proposals) >= 2
    assert any("low_resolution" in p["id"] or "quality" in p["id"] for p in proposals)
    assert any("join" in p["id"] for p in proposals)

    edit_resp = client.post(
        f"/jobs/{job_id}/review/edits",
        json={"page": 1, "markdown": "Corrected historical transcription.", "editor": "diego"},
    )
    assert edit_resp.status_code == 200
    data = edit_resp.json()
    assert data["status"] == "saved"
    assert "Corrected historical transcription." in data["reviewed_markdown"]
    assert "Hallucinated text" not in data["reviewed_markdown"]
    assert (ws / "output" / "reviewed_transcript.md").is_file()
