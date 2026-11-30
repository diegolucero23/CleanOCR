"""Offline propose -> inspect -> approve -> export workflow for broadsheet seams."""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from app.services.broadsheet_crops import REGION_KINDS


logger = logging.getLogger(__name__)


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _validate_spec(spec: dict[str, Any], image_size: tuple[int, int]) -> tuple[int, int, int, list[dict[str, Any]], list[str]]:
    if spec.get("version") != 1:
        raise ValueError("Unsupported spec version; expected 1")
    source_size = spec.get("source_size")
    if source_size != [image_size[0], image_size[1]]:
        raise ValueError(f"Spec source_size {source_size} does not match image dimensions {list(image_size)}")

    w, h = image_size
    row_range = spec.get("row_range")
    if (
        not isinstance(row_range, list)
        or len(row_range) != 2
        or any(type(v) is not int for v in row_range)
        or not (0 <= row_range[0] < row_range[1] <= h)
    ):
        raise ValueError(f"Invalid row_range: {row_range!r}")
    y0, y1 = row_range
    num_rows = y1 - y0

    overlap = spec.get("overlap_pixels", 0)
    if type(overlap) is not int or overlap < 0:
        raise ValueError(f"Invalid overlap_pixels: {overlap!r}")

    raw_regions = spec.get("regions")
    order = spec.get("reading_order")
    if not isinstance(raw_regions, list) or not raw_regions or not isinstance(order, list):
        raise ValueError("Spec requires non-empty regions and reading_order")

    by_id: dict[str, dict[str, Any]] = {}
    for row in raw_regions:
        if not isinstance(row, dict):
            raise ValueError("Each region entry must be a JSON object")
        region_id = row.get("id")
        kind = row.get("kind")
        if not isinstance(region_id, str) or not region_id.strip() or region_id in by_id:
            raise ValueError(f"Missing or duplicate region ID: {region_id!r}")
        if not isinstance(kind, str) or kind not in REGION_KINDS:
            raise ValueError(f"Region {region_id!r} has unsupported kind: {kind!r}")

        if "box" in row:
            box = row["box"]
            if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
                raise ValueError(f"Region {region_id!r} box must be 4 integers")
            bx0, by0, bx1, by1 = box
            if not (0 <= bx0 < bx1 <= w and 0 <= by0 < by1 <= h):
                raise ValueError(f"Region {region_id!r} box {box} is out of bounds for {(w, h)}")
        elif "left_inclusive" in row and "right_exclusive" in row:
            left = row["left_inclusive"]
            right = row["right_exclusive"]
            if (
                not isinstance(left, list)
                or not isinstance(right, list)
                or len(left) != num_rows
                or len(right) != num_rows
                or any(type(v) is not int for v in left)
                or any(type(v) is not int for v in right)
            ):
                raise ValueError(f"Region {region_id!r} seam arrays must match row_range length {num_rows}")
            left_arr = np.asarray(left, dtype=int)
            right_arr = np.asarray(right, dtype=int)
            if not np.all((0 <= left_arr) & (left_arr < right_arr) & (right_arr <= w)):
                raise ValueError(f"Region {region_id!r} has out-of-order or out-of-range seam boundary")
        else:
            raise ValueError(f"Region {region_id!r} must define either 'box' or 'left_inclusive'/'right_exclusive'")

        by_id[region_id] = row

    if any(not isinstance(k, str) for k in order) or len(order) != len(by_id) or set(order) != set(by_id):
        raise ValueError("reading_order must list each region ID exactly once")

    ordered_regions = [by_id[k] for k in order]
    for idx, region in enumerate(ordered_regions):
        if not region.get("shared_with_next"):
            continue
        if idx + 1 >= len(ordered_regions):
            raise ValueError(f"Region {region['id']!r} sets shared_with_next on the final region")
        nxt = ordered_regions[idx + 1]
        if "left_inclusive" not in region or "left_inclusive" not in nxt:
            raise ValueError("shared_with_next requires seam-based regions on both sides")
        l1 = np.asarray(region["left_inclusive"], dtype=int)
        r1 = np.asarray(region["right_exclusive"], dtype=int)
        l2 = np.asarray(nxt["left_inclusive"], dtype=int)
        r2 = np.asarray(nxt["right_exclusive"], dtype=int)
        if not np.all((l1 <= l2) & (l2 < r1) & (r1 <= r2)):
            raise ValueError(f"Seam boundary order invalid between {region['id']!r} and {nxt['id']!r}")
        if not np.all((r1 - l2) == overlap):
            raise ValueError(
                f"Shared overlap width between {region['id']!r} and {nxt['id']!r} does not equal {overlap}"
            )

    return y0, y1, overlap, ordered_regions, order


def _render_comparison_board(pixels: np.ndarray, y0: int, y1: int, ordered_regions: list[dict[str, Any]], out_path: Path) -> None:
    strip = Image.fromarray(pixels[y0:y1]).convert("RGB")
    draw = ImageDraw.Draw(strip)
    colors = ("#007577", "#c52335", "#2146d0", "#277023")
    rows = np.arange(y0, y1)
    for idx, region in enumerate(ordered_regions):
        color = colors[idx % len(colors)]
        if "box" in region:
            bx0, by0, bx1, by1 = region["box"]
            top = max(0, by0 - y0)
            bottom = min(y1 - y0 - 1, by1 - y0)
            if top < bottom:
                draw.rectangle((bx0, top, bx1 - 1, bottom), outline=color, width=1)
        else:
            l_arr = region["left_inclusive"]
            r_arr = region["right_exclusive"]
            rel_y = (rows - y0).tolist()
            draw.line(list(zip(l_arr, rel_y)), fill=color, width=1)
            draw.line(list(zip([x - 1 for x in r_arr], rel_y)), fill=color, width=1)
    board = Image.new("RGB", (strip.width, strip.height + 32), "#edf2f0")
    board.paste(strip, (0, 32))
    header = ImageDraw.Draw(board)
    header.text((8, 8), f"Proposal inspection | rows {y0}..{y1}", fill="#12303a")
    board.save(out_path)


def propose_seam_crops(source_path: Path, spec_path: Path, output_dir: Path) -> dict[str, Any]:
    """Validate a geometry spec against the source image and emit a reviewable proposal."""
    source_path = Path(source_path)
    spec_path = Path(spec_path)
    output_dir = Path(output_dir)

    with Image.open(source_path) as img:
        image_size = img.size
        pixels = np.array(img.convert("RGB"))

    spec = _load_json(spec_path)
    y0, y1, overlap, ordered_regions, order = _validate_spec(spec, image_size)

    output_dir.mkdir(parents=True, exist_ok=True)
    comparison_path = output_dir / "comparison.png"
    _render_comparison_board(pixels, y0, y1, ordered_regions, comparison_path)

    proposal = {
        "version": 1,
        "status": "pending_review",
        "case": spec.get("case", "unnamed"),
        "source_sha256": _sha256_file(source_path),
        "spec_sha256": _sha256_file(spec_path),
        "source_size": list(image_size),
        "row_range": [y0, y1],
        "verified_rows": y1 - y0,
        "overlap_pixels_per_row": overlap,
        "reading_order": order,
        "inspection_artifacts": {
            "comparison": comparison_path.name,
        },
    }
    _write_json(output_dir / "proposal.json", proposal)
    logger.info("Created broadsheet seam proposal for %s (%d rows)", proposal["case"], proposal["verified_rows"])
    return proposal


def approve_proposal(
    source_path: Path,
    proposal_path: Path,
    approval_path: Path,
    *,
    approved_by: str,
    approved_scope: str,
) -> dict[str, Any]:
    """Record explicit human approval bound to source and proposal SHA-256 digests."""
    source_path = Path(source_path)
    proposal_path = Path(proposal_path)
    approval_path = Path(approval_path)

    if not approved_by.strip():
        raise ValueError("approved_by must be non-empty")
    if not approved_scope.strip():
        raise ValueError("approved_scope must be non-empty")

    proposal = _load_json(proposal_path)
    if proposal.get("version") != 1 or proposal.get("status") != "pending_review":
        raise ValueError("Proposal must be version 1 with status 'pending_review'")

    actual_source_sha = _sha256_file(source_path)
    if proposal.get("source_sha256") != actual_source_sha:
        raise ValueError("Proposal source_sha256 does not match source image")

    approval = {
        "version": 1,
        "approved": True,
        "source_sha256": actual_source_sha,
        "proposal_sha256": _sha256_file(proposal_path),
        "approved_by": approved_by.strip(),
        "approved_scope": approved_scope.strip(),
        "approved_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_json(approval_path, approval)
    logger.info("Approved proposal %s by %s", proposal_path.name, approval["approved_by"])
    return approval


def export_approved_crops(
    source_path: Path,
    spec_path: Path,
    proposal_path: Path,
    approval_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    """Export native-resolution verified crops only when bound approval is valid."""
    source_path = Path(source_path)
    spec_path = Path(spec_path)
    proposal_path = Path(proposal_path)
    approval_path = Path(approval_path)
    output_dir = Path(output_dir)

    if not approval_path.is_file():
        raise ValueError(f"Approval file not found: {approval_path}")

    approval = _load_json(approval_path)
    if approval.get("version") != 1 or approval.get("approved") is not True:
        raise ValueError("Export requires an explicit approved=true approval record")

    proposal = _load_json(proposal_path)
    actual_source_sha = _sha256_file(source_path)
    actual_spec_sha = _sha256_file(spec_path)
    actual_proposal_sha = _sha256_file(proposal_path)

    if proposal.get("source_sha256") != actual_source_sha or approval.get("source_sha256") != actual_source_sha:
        raise ValueError("source_sha256 mismatch between source image, proposal, and approval")
    if proposal.get("spec_sha256") != actual_spec_sha:
        raise ValueError("spec_sha256 mismatch between spec and proposal")
    if approval.get("proposal_sha256") != actual_proposal_sha:
        raise ValueError("proposal_sha256 mismatch between proposal and approval")

    with Image.open(source_path) as img:
        image_size = img.size
        pixels = np.array(img.convert("RGB"))

    spec = _load_json(spec_path)
    y0, y1, overlap, ordered_regions, order = _validate_spec(spec, image_size)

    output_dir.mkdir(parents=True, exist_ok=True)
    exported_arrays: dict[str, tuple[int, np.ndarray]] = {}
    crops_meta: list[dict[str, Any]] = []

    for region in ordered_regions:
        rid = region["id"]
        out_file = output_dir / f"{rid}.png"
        if "box" in region:
            bx0, by0, bx1, by1 = region["box"]
            patch = pixels[by0:by1, bx0:bx1]
            Image.fromarray(patch).save(out_file)
            with Image.open(out_file) as saved:
                verified = np.array(saved)
            if not np.array_equal(verified, patch):
                raise ValueError(f"Round-trip pixel verification failed for {rid}")
            exported_arrays[rid] = (bx0, verified)
            crops_meta.append(
                {
                    "region": rid,
                    "kind": region["kind"],
                    "file": out_file.name,
                    "source_box": [bx0, by0, bx1, by1],
                    "pixel_verified": True,
                    "overlap_verified": True,
                }
            )
        else:
            left = np.asarray(region["left_inclusive"], dtype=int)
            right = np.asarray(region["right_exclusive"], dtype=int)
            x0, x1 = int(left.min()), int(right.max())
            xx = np.arange(x0, x1)[None, :]
            keep = (xx >= left[:, None]) & (xx < right[:, None])
            patch = pixels[y0:y1, x0:x1]
            crop = np.where(keep[..., None], patch, 255).astype(np.uint8)
            Image.fromarray(crop).save(out_file)
            with Image.open(out_file) as saved:
                verified = np.array(saved)
            if not (np.array_equal(verified[keep], patch[keep]) and np.all(verified[~keep] == 255)):
                raise ValueError(f"Round-trip masked pixel verification failed for {rid}")
            exported_arrays[rid] = (x0, verified)
            crops_meta.append(
                {
                    "region": rid,
                    "kind": region["kind"],
                    "file": out_file.name,
                    "source_box": [x0, y0, x1, y1],
                    "pixel_verified": True,
                    "overlap_verified": True,
                }
            )

    for idx, region in enumerate(ordered_regions):
        if not region.get("shared_with_next"):
            continue
        nxt = ordered_regions[idx + 1]
        x0_a, arr_a = exported_arrays[region["id"]]
        x0_b, arr_b = exported_arrays[nxt["id"]]
        seam_left = nxt["left_inclusive"]
        for row_idx, sx in enumerate(seam_left):
            strip_a = arr_a[row_idx, sx - x0_a : sx + overlap - x0_a]
            strip_b = arr_b[row_idx, sx - x0_b : sx + overlap - x0_b]
            if not np.array_equal(strip_a, strip_b):
                raise ValueError(f"Shared overlap mismatch at row {row_idx} between {region['id']} and {nxt['id']}")

    manifest = {
        "version": 1,
        "status": "approved_for_ocr",
        "case": spec.get("case", "unnamed"),
        "source_sha256": actual_source_sha,
        "approval_sha256": _sha256_file(approval_path),
        "source_size": list(image_size),
        "row_range": [y0, y1],
        "overlap_pixels_per_row": overlap,
        "reading_order": order,
        "crops": crops_meta,
    }
    _write_json(output_dir / "export_manifest.json", manifest)
    logger.info("Exported %d verified broadsheet crops to %s", len(crops_meta), output_dir)
    return manifest
