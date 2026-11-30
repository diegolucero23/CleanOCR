"""Tests for the offline broadsheet propose -> inspect -> approve -> export workflow."""

import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest


def _make_synthetic_page(path: Path, width: int = 120, height: int = 80) -> np.ndarray:
    rng = np.random.default_rng(42)
    pixels = rng.integers(180, 250, size=(height, width, 3), dtype=np.uint8)
    # Draw distinct dark "ink" bands in left column, seam strip, and right column.
    pixels[15:65, 18:38] = (20, 20, 20)
    pixels[15:65, 58:62] = (35, 35, 35)
    pixels[15:65, 75:100] = (15, 15, 15)
    pixels[2:10, 10:110] = (10, 10, 10)  # running head
    Image.fromarray(pixels).save(path)
    return pixels


def _make_spec(width: int = 120, height: int = 80, y0: int = 12, y1: int = 72) -> dict:
    rows = y1 - y0
    # Slight slanted seam shifting left by 1 pixel every 15 rows, with 6px shared strip.
    seam_left = [56 - (i // 15) for i in range(rows)]
    overlap = 6
    col1_left = [8] * rows
    col1_right = [x + overlap for x in seam_left]
    col2_left = seam_left
    col2_right = [112] * rows
    return {
        "version": 1,
        "case": "synthetic-broadsheet",
        "source_size": [width, height],
        "row_range": [y0, y1],
        "overlap_pixels": overlap,
        "reading_order": ["running-head", "column-01", "column-02"],
        "regions": [
            {"id": "running-head", "kind": "heading", "box": [8, 2, 112, 11]},
            {
                "id": "column-01",
                "kind": "column",
                "left_inclusive": col1_left,
                "right_exclusive": col1_right,
                "shared_with_next": True,
            },
            {
                "id": "column-02",
                "kind": "column",
                "left_inclusive": col2_left,
                "right_exclusive": col2_right,
            },
        ],
    }


def test_propose_inspect_approve_and_export_round_trip(tmp_path: Path) -> None:
    from app.services.broadsheet_seam_workflow import (
        approve_proposal,
        export_approved_crops,
        propose_seam_crops,
    )

    source = tmp_path / "page.png"
    pixels = _make_synthetic_page(source)
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_make_spec()), encoding="utf-8")

    proposal_dir = tmp_path / "proposal"
    proposal = propose_seam_crops(source, spec_path, proposal_dir)
    assert proposal["status"] == "pending_review"
    assert proposal["verified_rows"] == 60
    assert proposal["overlap_pixels_per_row"] == 6
    assert (proposal_dir / "proposal.json").is_file()
    assert (proposal_dir / "comparison.png").is_file()

    approval_path = tmp_path / "approval.json"
    approval = approve_proposal(
        source,
        proposal_dir / "proposal.json",
        approval_path,
        approved_by="qa-reviewer",
        approved_scope="full-spec",
    )
    assert approval["approved"] is True
    assert approval["source_sha256"] == proposal["source_sha256"]

    export_dir = tmp_path / "export"
    manifest = export_approved_crops(
        source,
        spec_path,
        proposal_dir / "proposal.json",
        approval_path,
        export_dir,
    )
    assert manifest["status"] == "approved_for_ocr"
    assert manifest["reading_order"] == ["running-head", "column-01", "column-02"]
    assert all(crop["pixel_verified"] is True for crop in manifest["crops"])
    assert all(crop["overlap_verified"] is True for crop in manifest["crops"])

    # Verify native pixel fidelity and shared overlap equality on disk.
    with Image.open(export_dir / "running-head.png") as rh:
        assert np.array_equal(np.array(rh), pixels[2:11, 8:112])

    with Image.open(export_dir / "column-01.png") as c1, Image.open(export_dir / "column-02.png") as c2:
        arr1, arr2 = np.array(c1), np.array(c2)
        assert arr1.shape[0] == 60 and arr2.shape[0] == 60
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        c1_x0 = min(spec["regions"][1]["left_inclusive"])
        c2_x0 = min(spec["regions"][2]["left_inclusive"])
        for row_idx, seam_x in enumerate(spec["regions"][2]["left_inclusive"]):
            strip1 = arr1[row_idx, seam_x - c1_x0 : seam_x + 6 - c1_x0]
            strip2 = arr2[row_idx, seam_x - c2_x0 : seam_x + 6 - c2_x0]
            assert np.array_equal(strip1, strip2)
            assert np.array_equal(strip1, pixels[12 + row_idx, seam_x : seam_x + 6])


def test_export_fails_closed_without_valid_approval(tmp_path: Path) -> None:
    from app.services.broadsheet_seam_workflow import (
        approve_proposal,
        export_approved_crops,
        propose_seam_crops,
    )

    source = tmp_path / "page.png"
    _make_synthetic_page(source)
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_make_spec()), encoding="utf-8")

    proposal_dir = tmp_path / "proposal"
    propose_seam_crops(source, spec_path, proposal_dir)
    approval_path = tmp_path / "approval.json"
    approve_proposal(
        source,
        proposal_dir / "proposal.json",
        approval_path,
        approved_by="qa-reviewer",
        approved_scope="full-spec",
    )

    # Tamper with approval flag -> must reject.
    tampered = json.loads(approval_path.read_text(encoding="utf-8"))
    tampered["approved"] = False
    approval_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="approved"):
        export_approved_crops(
            source, spec_path, proposal_dir / "proposal.json", approval_path, tmp_path / "out1"
        )

    # Re-approve, then mutate source image -> SHA-256 mismatch must reject.
    approve_proposal(
        source,
        proposal_dir / "proposal.json",
        approval_path,
        approved_by="qa-reviewer",
        approved_scope="full-spec",
    )
    _make_synthetic_page(source, width=121, height=80)
    with pytest.raises(ValueError, match="sha256|dimensions|mismatch"):
        export_approved_crops(
            source, spec_path, proposal_dir / "proposal.json", approval_path, tmp_path / "out2"
        )


def test_propose_rejects_out_of_order_seam_boundaries(tmp_path: Path) -> None:
    from app.services.broadsheet_seam_workflow import propose_seam_crops

    source = tmp_path / "page.png"
    _make_synthetic_page(source)
    bad_spec = _make_spec()
    bad_spec["regions"][1]["right_exclusive"][5] = 40  # narrower than overlap / breaks seam
    spec_path = tmp_path / "bad_spec.json"
    spec_path.write_text(json.dumps(bad_spec), encoding="utf-8")

    with pytest.raises(ValueError, match="overlap|boundary|order"):
        propose_seam_crops(source, spec_path, tmp_path / "bad_proposal")


def test_cli_end_to_end(tmp_path: Path) -> None:
    from scripts.debug.broadsheet_seam_cli import main

    source = tmp_path / "page.png"
    _make_synthetic_page(source)
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_make_spec()), encoding="utf-8")
    proposal_dir = tmp_path / "proposal"
    approval_path = tmp_path / "approval.json"
    export_dir = tmp_path / "export"

    assert main(["propose", str(source), str(spec_path), str(proposal_dir)]) == 0
    assert (proposal_dir / "proposal.json").is_file()
    assert main([
        "approve",
        str(source),
        str(proposal_dir / "proposal.json"),
        str(approval_path),
        "--by",
        "diego",
        "--scope",
        "full-spec",
    ]) == 0
    assert approval_path.is_file()
    assert main([
        "export",
        str(source),
        str(spec_path),
        str(proposal_dir / "proposal.json"),
        str(approval_path),
        str(export_dir),
    ]) == 0
    manifest = json.loads((export_dir / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "approved_for_ocr"
