"""TDD tests for Phase 30 & 31: native page image, transcription audit, and HITL passage review."""

import json
from pathlib import Path
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
from PIL import Image


def _seed_workspace(tmp_path: Path, job_id: str) -> Path:
    ws = tmp_path / job_id
    images = ws / "images"
    ocr_json = ws / "ocr_json"
    output = ws / "output"
    images.mkdir(parents=True)
    ocr_json.mkdir(parents=True)
    output.mkdir(parents=True)

    Image.new("RGB", (200, 300), color=(245, 240, 230)).save(images / "page_001.png")
    (ocr_json / "page_001.json").write_text(
        json.dumps(
            {
                "metadata": {"volume": "1", "issue": "1", "date": "1845", "page_number": "1"},
                "is_blank": False,
                "layout_type": "multi-column",
                "column_count": 4,
                "broadsheet_escalation": True,
                "transcription_audit": {
                    "strategy": "native_column_crops",
                    "column_count": 4,
                    "crop_count": 4,
                    "layout_type": "multi-column",
                    "truncation_fallback": False,
                },
                "markdown_content": "They were in the bow[?] when the cannon was fired.",
            }
        ),
        encoding="utf-8",
    )
    (output / "full_extracted_content.md").write_text(
        "<!-- Page 1 -->\nThey were in the bow[?] when the cannon was fired.",
        encoding="utf-8",
    )
    return ws


def test_get_native_page_image_and_audit_trail(tmp_path: Path, monkeypatch) -> None:
    from app.api import server

    job_id = str(uuid.uuid4())
    _seed_workspace(tmp_path, job_id)
    monkeypatch.setattr(server.config, "WORKSPACES_DIR", str(tmp_path))

    client = TestClient(server.app)
    img_resp = client.get(f"/jobs/{job_id}/pages/1/image")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/png"
    assert img_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

    missing_resp = client.get(f"/jobs/{job_id}/pages/9/image")
    assert missing_resp.status_code == 404

    audit_resp = client.get(f"/jobs/{job_id}/audit")
    assert audit_resp.status_code == 200
    payload = audit_resp.json()
    assert payload["job_id"] == job_id
    assert len(payload["pages"]) == 1
    page = payload["pages"][0]
    assert page["page"] == 1
    assert page["strategy"] == "native_column_crops"
    assert page["column_count"] == 4
    assert page["crop_count"] == 4
    assert page["truncation_fallback"] is False


def test_hitl_review_extracts_uncertain_passages_and_saves_decisions(tmp_path: Path, monkeypatch) -> None:
    from app.api import server

    job_id = str(uuid.uuid4())
    ws = _seed_workspace(tmp_path, job_id)
    monkeypatch.setattr(server.config, "WORKSPACES_DIR", str(tmp_path))

    client = TestClient(server.app)
    rev_resp = client.get(f"/jobs/{job_id}/review")
    assert rev_resp.status_code == 200
    review = rev_resp.json()
    assert review["job_id"] == job_id
    assert len(review["proposals"]) == 1
    prop = review["proposals"][0]
    assert prop["page"] == 1
    assert "bow[?]" in prop["source_text"]
    assert prop["image_url"] == f"/jobs/{job_id}/pages/1/image"

    dec_resp = client.post(
        f"/jobs/{job_id}/review/decisions",
        json={
            "review_sha256": review["review_sha256"],
            "decisions": {prop["id"]: "mark_ambiguous"},
            "alternatives": {prop["id"]: ["bowery", "bower"]},
            "annotations": {
                prop["id"]: {
                    "preferred": "bowery",
                    "reasoning": "Matches context in native scan",
                }
            },
        },
    )
    assert dec_resp.status_code == 200
    saved = dec_resp.json()
    assert saved["status"] == "saved"
    assert saved["decision_count"] == 1
    assert "[unclear]" in saved["reviewed_markdown"]
    assert (ws / "review_decisions.json").is_file()
    assert (ws / "output" / "reviewed_transcript.md").is_file()


def test_review_decisions_rejects_stale_review_sha(tmp_path: Path, monkeypatch) -> None:
    from app.api import server

    job_id = str(uuid.uuid4())
    _seed_workspace(tmp_path, job_id)
    monkeypatch.setattr(server.config, "WORKSPACES_DIR", str(tmp_path))

    client = TestClient(server.app)
    resp = client.post(
        f"/jobs/{job_id}/review/decisions",
        json={
            "review_sha256": "0" * 64,
            "decisions": {"p1-unclear-1": "reject"},
        },
    )
    assert resp.status_code == 400
