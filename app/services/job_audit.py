"""Researcher audit trail and HITL uncertain-passage review helpers for job workspaces."""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any

logger = logging.getLogger(__name__)

_UNCERTAIN_RE = re.compile(r"(\[\?\]|\[illegible\]|\[unclear\])", re.IGNORECASE)
MARKER = "[unclear]"
VALID_DECISIONS = {"accept", "reject", "defer", "mark_ambiguous", "replace_selection"}


def _unique_selection_span(text: str, original: str) -> tuple[int, int]:
    pattern = r"(?<!\w)" + re.escape(original) + r"(?!\w)"
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        raise ValueError(f"Original wording {original!r} must match whole words exactly once")
    return matches[0].start(), matches[0].end()


def _page_num_from_name(path: Path) -> int:
    match = re.search(r"(\d+)", path.stem)
    return int(match.group(1)) if match else 0


def resolve_page_image_path(workspaces_dir: str | Path, job_id: str, page_num: int) -> Path | None:
    """Return the native rendered PNG path for `page_num` (1-indexed), or None."""
    if page_num < 1:
        return None
    images_dir = Path(workspaces_dir) / job_id / "images"
    if not images_dir.is_dir():
        return None
    direct = images_dir / f"page_{page_num:03d}.png"
    if direct.is_file():
        return direct
    candidates = sorted(images_dir.glob("*.png"), key=_page_num_from_name)
    for path in candidates:
        if _page_num_from_name(path) == page_num:
            return path
    if page_num <= len(candidates):
        return candidates[page_num - 1]
    return None


def build_job_audit(workspaces_dir: str | Path, job_id: str) -> dict[str, Any]:
    """Summarize how each page in a job workspace was transcribed."""
    ocr_dir = Path(workspaces_dir) / job_id / "ocr_json"
    pages: list[dict[str, Any]] = []
    if ocr_dir.is_dir():
        for json_file in sorted(ocr_dir.glob("page_*.json"), key=_page_num_from_name):
            page_num = _page_num_from_name(json_file)
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            audit = data.get("transcription_audit") or {}
            text = str(data.get("markdown_content") or "")
            strategy = audit.get("strategy") or (
                "native_column_crops" if data.get("broadsheet_escalation") else "whole_page"
            )
            pages.append(
                {
                    "page": page_num,
                    "strategy": strategy,
                    "column_count": int(audit.get("column_count") or data.get("column_count") or 1),
                    "crop_count": int(audit.get("crop_count") or (1 if strategy == "whole_page" else 0)),
                    "layout_type": str(audit.get("layout_type") or data.get("layout_type") or "single-column"),
                    "truncation_fallback": bool(audit.get("truncation_fallback", False)),
                    "is_blank": bool(data.get("is_blank", False)),
                    "word_count": len(text.split()),
                    "quality_warning": data.get("quality_warning"),
                }
            )
    return {"job_id": job_id, "pages": pages}


def _extract_uncertain_proposals(workspaces_dir: str | Path, job_id: str) -> list[dict[str, Any]]:
    ws = Path(workspaces_dir) / job_id
    custom_file = ws / "review_proposals.json"
    if custom_file.is_file():
        try:
            loaded = json.loads(custom_file.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                return loaded
        except (OSError, json.JSONDecodeError):
            pass

    proposals: list[dict[str, Any]] = []
    ocr_dir = ws / "ocr_json"
    if not ocr_dir.is_dir():
        return proposals

    for json_file in sorted(ocr_dir.glob("page_*.json"), key=_page_num_from_name):
        page_num = _page_num_from_name(json_file)
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        text = str(data.get("markdown_content") or "")
        lines = text.splitlines()
        seen_idx = 0
        for line_no, line in enumerate(lines, 1):
            if _UNCERTAIN_RE.search(line):
                seen_idx += 1
                proposals.append(
                    {
                        "id": f"p{page_num}-unclear-{seen_idx}",
                        "page": page_num,
                        "title": f"Page {page_num}, line {line_no} — uncertain marker",
                        "source_text": line.strip(),
                        "candidate": None,
                        "reason": "OCR flagged illegible or uncertain text ([?], [illegible], or [unclear]).",
                        "image_url": f"/jobs/{job_id}/pages/{page_num}/image",
                    }
                )
        if data.get("quality_warning") and seen_idx == 0:
            proposals.append(
                {
                    "id": f"p{page_num}-warning-1",
                    "page": page_num,
                    "title": f"Page {page_num} — quality divergence warning",
                    "source_text": text[:300].strip(),
                    "candidate": None,
                    "reason": str(data["quality_warning"]),
                    "image_url": f"/jobs/{job_id}/pages/{page_num}/image",
                }
            )
    return proposals


def build_job_review(workspaces_dir: str | Path, job_id: str) -> dict[str, Any]:
    """Build the HITL passage-review payload and deterministic SHA-256 digest."""
    ws = Path(workspaces_dir) / job_id
    proposals = _extract_uncertain_proposals(workspaces_dir, job_id)
    digest_bytes = json.dumps(proposals, sort_keys=True, ensure_ascii=False).encode("utf-8")
    review_sha256 = hashlib.sha256(digest_bytes).hexdigest()

    saved_decisions = None
    decisions_path = ws / "review_decisions.json"
    if decisions_path.is_file():
        try:
            saved_decisions = json.loads(decisions_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            saved_decisions = None

    return {
        "job_id": job_id,
        "review_sha256": review_sha256,
        "proposals": proposals,
        "saved_decisions": saved_decisions,
    }


def apply_review_decisions(workspaces_dir: str | Path, job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and apply HITL review decisions, writing reviewed_transcript.md and audit."""
    ws = Path(workspaces_dir) / job_id
    review = build_job_review(workspaces_dir, job_id)
    if payload.get("review_sha256") != review["review_sha256"]:
        raise ValueError("review_sha256 does not match current review proposals")

    proposals_by_id = {p["id"]: p for p in review["proposals"]}
    decisions = payload.get("decisions")
    if not isinstance(decisions, dict) or not decisions:
        raise ValueError("decisions must be a non-empty mapping")

    alternatives = payload.get("alternatives") or {}
    annotations = payload.get("annotations") or {}
    selections = payload.get("selections") or {}

    md_path = ws / "output" / "full_extracted_content.md"
    transcript = md_path.read_text(encoding="utf-8") if md_path.is_file() else ""
    notes: list[str] = []
    audit_entries: list[dict[str, Any]] = []

    for pid, decision in decisions.items():
        if pid not in proposals_by_id:
            raise ValueError(f"Unknown proposal ID: {pid!r}")
        if decision not in VALID_DECISIONS:
            raise ValueError(f"Unsupported decision {decision!r} for {pid!r}")

        prop = proposals_by_id[pid]
        src_text = str(prop.get("source_text") or "")
        cand = prop.get("candidate")

        if decision == "accept" and isinstance(cand, str) and src_text and src_text in transcript:
            transcript = transcript.replace(src_text, cand, 1)
        elif decision == "replace_selection":
            sel = selections.get(pid) or {}
            orig = str(sel.get("original") or "").strip()
            repl = str(sel.get("replacement") or "").strip()
            if not orig or not repl:
                raise ValueError(f"replace_selection for {pid!r} requires original and replacement")
            target_block = src_text if src_text and src_text in transcript else transcript
            start, end = _unique_selection_span(target_block, orig)
            updated_block = target_block[:start] + repl + target_block[end:]
            if src_text and src_text in transcript:
                transcript = transcript.replace(src_text, updated_block, 1)
            else:
                transcript = updated_block
        elif decision == "mark_ambiguous":
            note_idx = len(notes) + 1
            if src_text and src_text in transcript:
                transcript = transcript.replace(src_text, f"{src_text} {MARKER}[^{note_idx}]", 1)
            else:
                transcript = f"{transcript}\n{MARKER}[^{note_idx}]"
            alt_list = alternatives.get(pid) or []
            ann = annotations.get(pid) or {}
            parts = [f"[^{note_idx}]: {prop.get('title', pid)} — marked ambiguous"]
            if alt_list:
                parts.append(f"alternatives: {', '.join(map(str, alt_list))}")
            if ann.get("preferred"):
                parts.append(f"preferred: {ann['preferred']}")
            if ann.get("reasoning"):
                parts.append(f"reasoning: {ann['reasoning']}")
            if ann.get("evidence"):
                parts.append(f"evidence: {ann['evidence']}")
            notes.append("; ".join(parts) + ".")

        audit_entries.append({"id": pid, "decision": decision, "page": prop.get("page")})

    if notes:
        transcript = transcript.rstrip() + "\n\n" + "\n".join(notes) + "\n"

    record = {
        "job_id": job_id,
        "review_sha256": review["review_sha256"],
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "decisions": decisions,
        "alternatives": alternatives,
        "annotations": annotations,
        "selections": selections,
        "entries": audit_entries,
    }
    (ws / "review_decisions.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    out_dir = ws / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "reviewed_transcript.md").write_text(transcript, encoding="utf-8")
    logger.info("Saved %d HITL review decisions for job %s", len(decisions), job_id)

    return {
        "status": "saved",
        "job_id": job_id,
        "decision_count": len(decisions),
        "reviewed_markdown": transcript,
    }
