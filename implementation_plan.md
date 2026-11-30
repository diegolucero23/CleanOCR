# Implementation Plan: Phase 19 — Production Hardening: Broadsheet Newspapers, Failsafe Timeouts & Quality Guardrails

> **Status:** 🏗️ System Design & Architecture Completed (@Arch) — Ready for Construction & TDD (@Eng)  
> **Authors:** @PM, @Arch, @Eng, @Des, @QA  
> **Governing Standards:** [`AGENTS.md`](AGENTS.md) — Production First, Strict TDD, Full Observability, Idempotency, Continuous Documentation Continuity, Human Decision Gate  
> **Target Subsystems:** FastAPI API Server, Celery Worker Pipeline, Broadsheet Layout Engine, Stitcher Two-Pass Processor, React Frontend  

---

## 1. Executive Summary & Design Goals (@Arch)

Following the production autopsy of **Job `06ebe4c7`** (5-column Deseret News broadsheet stall) and **Job `5446a1b6`** (silent page drop, 150-word stitching repeats, and blank-page hallucination), this plan codifies the complete architectural overhaul to make CleanOCR robust against large-format broadsides, eliminate silent failure modes, and provide real-time user-driven job cancellation.

### Core Architectural Pillars
1. **Interactive Job Cancellation API & Failsafe Watchdogs:** First-class cancellation contract (`POST /jobs/{job_id}/cancel`) with Celery task revocation and automatic task/stream timeout guardrails.
2. **Broadsheet Layout & Payload Pipeline (4, 5, 6 Columns):** Dynamic DPI / downscaling to eliminate 75MB payloads causing Gemini 503 deadlines, plus deprecation of 2-column-only `width // 2` gutter splitting.
3. **Fail-Closed File Integrity & Partial Success Transparency:** Atomic file writes to eliminate 0-byte cache poisoning (Page 25 drop), and promotion of failed pages into an honest `partial_failure` status rather than fake `completed`.
4. **Boundary Stitching Deduplication:** Seamless splicing of boundary hyphenation without injecting duplicate 300-word `[LLM Boundary Fix]` blockquotes.
5. **Blank Page & Bleed-Through Protocol:** Prompt contract enabling safe empty-string returns on blank or bleed-through scans.
6. **Recalibrated Real-Time Dynamic Estimator:** Formula based on empirical 1.5–2.5s/page throughput with Gemini 3.1 Flash Lite.
7. **Embedded PDF Text-Layer Ratio Guard:** Guardrail flagging pages where OCR words diverge by $>15\%$ from embedded text.

---

## 2. API Contracts & Endpoint Definitions (@Arch)

### A. Job Cancellation Endpoint: `POST /jobs/{job_id}/cancel`

Allows users or automated watchdogs to cleanly abort in-flight jobs, revoking pending Celery tasks and updating persistent records.

*   **URL:** `/jobs/{job_id}/cancel`
*   **Method:** `POST`
*   **Auth:** Required via `verify_api_key` (`X-API-Key` header or `Authorization: Bearer <key>`)
*   **Rate Limiting:** `rate_limit_status` (60 req/min)
*   **Request Headers:**
    *   `Content-Type: application/json`
    *   `X-API-Key: <key>`
*   **Request Body (Optional):**
    ```json
    {
      "reason": "User requested cancellation via UI"
    }
    ```
*   **Success Response (HTTP 200 OK):**
    ```json
    {
      "job_id": "06ebe4c7-33dd-404c-99a2-67b5fc305e64",
      "status": "cancelled",
      "message": "Job successfully cancelled. Active workers revoked.",
      "cancelled_at": 1793946640.85,
      "details": {
        "processed_pages": 2,
        "total_pages": 4,
        "reason": "User requested cancellation via UI"
      }
    }
    ```
*   **Error Responses:**
    *   `HTTP 400 Bad Request`:
        ```json
        {
          "error": {
            "code": "JOB_ALREADY_TERMINAL",
            "message": "Job is already completed and cannot be cancelled.",
            "details": {"status": "completed"}
          }
        }
        ```
    *   `HTTP 404 Not Found`:
        ```json
        {
          "error": {
            "code": "JOB_NOT_FOUND",
            "message": "No job found with id: 00000000-0000-0000-0000-000000000000"
          }
        }
        ```
    *   `HTTP 401 Unauthorized` / `HTTP 429 Too Many Requests` (Standard envelopes).

---

### B. Recalibrated Time Budget & Limits Disclosure: `GET /limits` & Upload Expectations

Update `compute_stream_timeout_seconds` and expectations in `POST /upload`:

*   **Realistic Expected Duration:**
    $$\text{expected\_duration\_seconds} = 20 + \text{pages} \times 3$$
*   **Maximum Stream Timeout (Safety Guardrail):**
    $$\text{stream\_timeout\_seconds} = \max(120, 2 \times \text{expected\_duration\_seconds})$$
*   **Response Payload Contract (`POST /upload`):**
    ```json
    {
      "job_id": "9738c86f-...",
      "task_id": "9738c86f-...",
      "status": "queued",
      "expectations": {
        "page_count": 52,
        "estimated_duration_seconds": 176,
        "stream_timeout_seconds": 352,
        "limits": {
          "max_upload_mb": 500,
          "max_pdf_pages": 1000,
          "render_dpi": 200,
          "max_page_pixels": 89478485
        }
      }
    }
    ```

---

## 3. System Architecture & Component Design (@Arch)

### A. End-to-End Processing Flow with Failsafes

```mermaid
flowchart TD
    User["Client (Browser / API)"] -->|POST /upload| Web["FastAPI Web API"]
    User -->|POST /jobs/{id}/cancel| Web
    
    Web -->|Enqueue Chord| Broker["Redis Broker"]
    Web -->|Write Job(queued)| DB["SQLite / PostgreSQL DB"]
    
    subgraph CeleryWorker["Celery Worker Pool"]
        WorkerChild["ocr_page_task<br/>(soft_limit: 150s, hard_limit: 180s)"]
        Watchdog["Task Revocation & Watchdog"]
        
        Broker --> WorkerChild
        WorkerChild -->|1. Check DPI & Pixels| Downscaler["Adaptive Image Normalizer<br/>(Cap at 4096px / 36MP)"]
        Downscaler -->|2. Gemini API Call| Gemini["Google Gemini 3.1 Flash Lite"]
        Gemini -->|3. Validate String & JSON| Validator["Atomic JSON Writer<br/>(.tmp -> .json)"]
        Validator -->|4. Return Result Dict| ChordCallback["stitch_markdown_task"]
    end
    
    ChordCallback -->|Audit Missing/Failed Pages| Evaluator{"All Pages Succeeded?"}
    Evaluator -->|Yes| Complete["Job Status: completed"]
    Evaluator -->|No (Some Failed)| Partial["Job Status: partial_failure<br/>(List Dropped Pages)"]
    Evaluator -->|All Failed| Failed["Job Status: failed"]
    
    Complete --> DB
    Partial --> DB
    Failed --> DB
```

---

### B. Detailed Subsystem Specifications

#### 1. Broadsheet Image Normalization (`app/core/image_utils.py`)
*   **Problem:** 75MB PNGs with 114 Million Pixels cause `DecompressionBombWarning` in Pillow and trigger `503 UNAVAILABLE: Deadline expired` from Gemini's payload gateway.
*   **Specification:**
    ```python
    MAX_IMAGE_DIMENSION = 4096
    MAX_SAFE_PIXELS = 36_000_000  # 36 Megapixels (~6000x6000)

    def normalize_broadsheet_image(pil_img: Image.Image) -> Image.Image:
        """Downscales oversized broadside scans while maintaining 100% text legibility."""
        width, height = pil_img.size
        total_pixels = width * height
        if total_pixels > MAX_SAFE_PIXELS or max(width, height) > MAX_IMAGE_DIMENSION:
            scale = min(MAX_IMAGE_DIMENSION / width, MAX_IMAGE_DIMENSION / height)
            new_size = (int(width * scale), int(height * scale))
            return pil_img.resize(new_size, Image.Resampling.LANCZOS)
        return pil_img
    ```
*   **Multi-Column Padding Deprecation:**
    *   Remove destructive `_add_padding` (`width // 2`) from multi-column execution path.
    *   For broadsheet documents (4, 5, 6 columns), the downscaled normalized image is sent directly with the enhanced reading-order prompt, allowing Gemini's spatial attention to read columns sequentially without artificial midline cuts.

#### 2. Atomic Output Writing (`app/services/ocr_processor.py`)
*   **Problem:** `open(json_path, "w")` creates a 0-byte file before checking if `response_text` is non-null. On retry, `os.path.exists()` skips the 0-byte file.
*   **Specification:**
    ```python
    def write_atomic_json(output_path: str, data_str: str) -> None:
        if not data_str or not isinstance(data_str, str) or len(data_str.strip()) == 0:
            raise ValueError("Cannot write empty OCR response")
        # Validate JSON parseable before touching disk
        json.loads(data_str)
        tmp_path = output_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(data_str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, output_path)
    ```
*   **Skip Condition:**
    ```python
    if os.path.exists(json_path) and os.path.getsize(json_path) > 10:
        return f"[{index+1}/{total_files}] Skipped {filename} (Exists)"
    ```

#### 3. Celery Task Timeouts & Honest Job Reporting (`app/workers/celery_worker.py`)
*   **Task Configuration:**
    ```python
    @celery_app.task(
        name="ocr_page_task",
        bind=True,
        max_retries=2,
        default_retry_delay=15,
        time_limit=180,       # SIGKILL hard limit
        soft_time_limit=150,  # SoftTimeLimitExceeded exception
    )
    def ocr_page_task(self, job_id, img_filename, input_images_dir, ocr_json_dir):
        ...
    ```
*   **Honest Failure Tracking:**
    *   If a page permanently fails, return `{"page": img_filename, "success": False, "error": str(exc)}`.
    *   DO NOT increment `cache:{job_id}:completed_pages` for failed pages; increment `cache:{job_id}:failed_pages`.
*   **Chord Callback (`stitch_markdown_task`):**
    *   If `succeeded == total_pages`: `status = "completed"`.
    *   If `0 < succeeded < total_pages`: `status = "partial_failure"`, store missing page list in `JobModel.error_message`.
    *   If `succeeded == 0`: `status = "failed"`.

#### 4. Stitcher Boundary Deduplication (`app/services/stitcher.py`)
*   **Problem:** Two-pass verification injects the entire 300-word blockquote `[LLM Boundary Fix]` into the text, duplicating 150 words from the previous page and 150 words from the current page.
*   **Specification:**
    *   When hyphenation is detected between `prev_sample` (trailing 150 words of Page $N-1$) and `next_sample` (leading 150 words of Page $N$):
    *   Ask LLM to return strictly the resolved connecting sentence (e.g. "dis- / course" $\to$ "discourse").
    *   Splice the resolved connecting word directly into Page $N-1$'s tail and trim Page $N$'s head.
    *   Remove the duplicate `> **[LLM Boundary Fix]**` markdown blockquote insertion entirely.

#### 5. Blank Page & Bleed-Through Protocol (`app/core/prompts.py`)
*   **Prompt Contract Update:**
    ```text
    3. **Blank / Empty Page Protocol**:
       - If the page contains NO intentional printed text (e.g. blank page, illustration, or faint bleed-through from reverse side):
         Set "is_blank": true and "markdown_content": "".
       - DO NOT invent, hallucinate, or extrapolate names, directories, or text from faint bleed-through.
    ```
*   **Stitcher Handling:**
    *   If `data.get("is_blank") is True` or `data.get("markdown_content", "").strip() == ""`:
        Insert an explicit visual indicator: `*<!-- Page {num} is blank -->*` without failing the stitcher.

#### 6. PDF Embedded Text-Layer Ratio Guard (`app/services/pdf_validator.py`)
*   **Specification:**
    *   Using Poppler `pdftotext` (already installed and verified in PATH), extract text per page into memory if available.
    *   Calculate embedded word count: `pdf_words = len(page_text.split())`.
    *   If `pdf_words >= 50`:
        Compute ratio: $R = \frac{\text{ocr\_words}}{\text{pdf\_words}}$.
        If $R < 0.85$ or $R > 1.15$:
        Append warning flag to page JSON metadata:
        `"quality_warning": "Word count divergence detected (ratio: {R:.2f}). Possible missing or hallucinated text."`

---

## 4. UI/UX Design Standards & Interaction Contracts (@Des)

1. **Job Cancellation Micro-Interaction:**
   * In `JobCard.tsx` and `JobHistory.tsx`:
   * Render an interactive "Cancel Job" button with a red/amber outline when `status === "queued" || status === "processing"`.
   * On click: Show an inline confirmation popover (zero `window.confirm`!).
   * On confirmation: Send `POST /jobs/{id}/cancel`, disable button, show spinner, and animate status transition to `cancelled` with a styled badge.
2. **Partial Failure Transparency:**
   * If `status === "partial_failure"`: Render an amber warning badge with tooltip: `"Completed with 2 dropped pages (Pages 1, 2). Click to inspect error."`
3. **Realistic Time Estimates:**
   * Display realistic duration in `JobCard`: `"Estimated: ~2 min (Timeout: 4 min)"`.

---

## 5. Proactive Documentation Suggestions (@Arch)

1. **`ARCHITECTURE.md` (§3 Processing Pipeline & §8 Configuration):**
   * Document `POST /jobs/{job_id}/cancel` API contract and Celery revocation sequence.
   * Document broadsheet downscaling policy (`MAX_IMAGE_DIMENSION=4096`, `MAX_SAFE_PIXELS=36M`).
   * Document new `partial_failure` status semantics in relational database schema.
2. **`README.md` (Operational Limits):**
   * Update the Supported Document Formats section to highlight broadsheet newspaper support (up to 6 columns) and explain automated downscaling.

---

## Persona Exit Gate Checklist (@Arch)
- [x] **`implementation_plan.md`:** Updated with complete architecture, algorithms, and specifications.
- [x] **API Contracts:** `POST /jobs/{job_id}/cancel` and `POST /upload` expectations explicitly defined.
- [x] **Architecture Diagrams:** Mermaid flowcharts detailing worker lifecycle, failsafes, and chord aggregation.
- [x] **Documentation Suggestions:** Suggested updates for `ARCHITECTURE.md` and `README.md`.

*Handoff to @Eng to begin construction and strict test-first development.*

---

## Phase 28: Broadsheet Seam Workflow — Propose -> Inspect -> Approve -> Export (@Arch)

### Module & CLI Layout
*   **Core Service:** `app/services/broadsheet_seam_workflow.py` (`propose_seam_crops`, `approve_proposal`, `export_approved_crops`)
*   **CLI Wrapper:** `scripts/debug/broadsheet_seam_cli.py` (`propose`, `approve`, `export`)
*   **Tests:** `tests/test_broadsheet_seam_workflow.py`

### Data Contracts & Invariants
1. **Geometry Spec (`spec.json`):**
   *   `source_size`: `[width, height]`
   *   `row_range`: `[y0, y1]` (half-open vertical slice, `0 <= y0 < y1 <= height`)
   *   `reading_order`: ordered list of region IDs
   *   `overlap_pixels`: integer `>= 0` (shared strip width between adjacent seam-split regions)
   *   `regions`: list of `{id, kind, box? | (left_inclusive[], right_exclusive[])}`
2. **Proposal (`proposal.json` + `comparison.png`):**
   *   `version: 1`, `status: "pending_review"`, `source_sha256`, `spec_sha256`, `source_size`, `row_range`, `overlap_pixels_per_row`, `verified_rows`, `regions`.
   *   Fails closed on dimension mismatch, out-of-range coordinates, or non-monotonic seam ordering.
3. **Approval (`approval.json`):**
   *   `version: 1`, `approved: true`, `source_sha256`, `proposal_sha256`, `approved_by`, `approved_scope`, `approved_at`.
4. **Export (`export_manifest.json` + native PNGs):**
   *   Requires valid `approval.json` matching both `source_sha256` and `proposal_sha256`.
   *   Writes lossless native-resolution PNGs per region with `255` outside the kept mask, verifies bit-exact pixel round-trip and shared-strip equality, and records `status: "approved_for_ocr"`.

---

## Phase 29: Live Pipeline Pre-Downscale Broadsheet & 3+ Column Escalation (@PM / @Arch)

### Problem Statement (@PM)
1. `app/core/prompts.py` (`LAYOUT_PROMPT`) only returns binary `"single-column" | "multi-column"`, leaving 3-column pages in a gap and causing `GoogleVisionProvider.generate_content` to run `add_padding(width // 2)` on 3–6 column pages (cutting straight through middle columns).
2. `app/services/ocr_processor.py` calls `normalize_broadsheet_image(opened_img)` *before* layout routing, destroying native typography on large broadsheets before slicing.

### Routing & Pre-Downscale Slicing Architecture (@Arch)
1. **Column-Aware Layout Detection (`app/core/prompts.py`, `app/services/google_vision.py`):**
   *   Extend `LAYOUT_PROMPT` to return `{"layout_type": "single-column" | "multi-column" | "mixed", "column_count": int}`.
   *   Add `detect_layout_info(image) -> dict` (keeping `detect_layout_type(image) -> str` backwards-compatible).
   *   Only apply `add_padding` when `column_count == 2` (never on 3+ columns).
2. **Pre-Downscale Routing (`app/services/broadsheet_live.py`, `app/services/ocr_processor.py`):**
   *   **Routine Whole-Page:** `column_count <= 2`, or `column_count == 3` when native `max(w, h) <= 4096` and `w * h <= 36M`.
   *   **Escalation Path:** `column_count >= 4`, `layout_type == "mixed"`, or `column_count == 3` when oversized (`> 4096px` or `> 36M` pixels), or as an automatic fallback if a `column_count == 3` whole-page call fails with `MAX_TOKENS` truncation.
   *   **Slicing Order:** Detect column gutters on a lightweight grayscale preview, map cut x-coordinates back to **native resolution**, slice `opened_img` *before* any downscaling (with small overlap margin), and tile tall columns vertically (`max_height=4096, overlap=160`) rather than downscaling.
   - **Assembly:** OCR each native crop/tile via `provider.generate_content`, join vertical tiles conservatively (`broadsheet_tile_join.join_tiles`, falling back to newline join if needed without dropping text), and emit standard CleanOCR JSON (`metadata`, `is_blank`, `layout_type`, `markdown_content`).

### Target Files
*   `app/core/prompts.py` (update `LAYOUT_PROMPT`)
*   `app/services/google_vision.py` (`detect_layout_info`, guard `add_padding` to 2-column only)
*   `app/services/broadsheet_live.py` (gutter detection, pre-downscale native slicing/tiling, escalation decision, assembly)
*   `app/services/ocr_processor.py` (wire native `opened_img` through escalation check before `normalize_broadsheet_image`)
*   `tests/test_broadsheet_live.py` (strict TDD suite)

---

## Phase 30 & 31: Researcher Auditability, Native Scan Viewer & HITL Passage Review (@PM / @Arch / @Des)

### Goals (@PM)
1. **Native-Resolution Scan Inspection (Phase 30):** Researchers must be able to view the unretouched native-resolution page PNG (`workspaces/{job_id}/images/page_XXX.png`) side-by-side at 1:1 scale or open it in a separate tab.
2. **Per-Page Transcription Audit Trail (Phase 30):** Every processed page records *how* it was transcribed (`whole_page` vs. `native_column_crops`, `column_count`, `crop_count`, `layout_type`, `truncation_fallback`) in `ocr_json/page_XXX.json` and exposes it via `GET /jobs/{job_id}/audit` and a subtle badge in `DiffViewer.tsx`.
3. **Human-in-the-Loop (HITL) Passage Review UI (Phase 31):** Surface uncertain/flagged OCR passages (`[?]`, `[illegible]`, `quality_warning`, or `review_proposals.json`) in `DiffViewer.tsx` (`PassageReviewPanel.tsx`) with native scan evidence and the 5 scholarly actions (`accept`, `reject`, `defer`, `mark_ambiguous`, `replace_selection`), persisted via `GET /jobs/{job_id}/review` and `POST /jobs/{job_id}/review/decisions`.

### API & Service Contracts (@Arch)
*   `GET /jobs/{job_id}/pages/{page_num}/image` -> `200 image/png` (native rendered page PNG) or `404`.
*   `GET /jobs/{job_id}/audit` -> `{"job_id": str, "pages": [{"page": int, "strategy": str, "column_count": int, "crop_count": int, "layout_type": str, "truncation_fallback": bool, "is_blank": bool, "word_count": int}]}`.
*   `GET /jobs/{job_id}/review` -> `{"job_id": str, "review_sha256": str, "proposals": [...], "saved_decisions": dict | null}`.
*   `POST /jobs/{job_id}/review/decisions` -> validates `review_sha256`, saves `review_decisions.json`, applies scholarly edits to produce `reviewed_transcript.md`, returns `{"status": "saved", "job_id": str, "decision_count": int, "reviewed_markdown": str}`.
*   New backend module: `app/services/job_audit.py`.
*   New frontend component: `frontend/src/components/PassageReviewPanel.tsx` + updates to `DiffViewer.tsx` and `lib/api.ts`.

---

## Phase 32: Scan Quality Warnings, Slice Overlays, Direct Editability & `frontend-v2` Plan (@PM / @Arch — Awaiting HITL Sign-Off)

### 1. Low-Resolution & Sharpness Warning (`scan_quality`)
*   **Backend (`broadsheet_live.py`, `ocr_processor.py`, `job_audit.py`):**
    *   Compute `px_per_column = round(image.width / max(1, column_count))` and grayscale Laplacian variance (`cv2.Laplacian(gray, cv2.CV_64F).var()`) on the native image.
    *   Classify `scan_quality.status`: `"low_resolution"` (`px_per_column < 900`), `"blurry"` (`sharpness < 80`), or `"good"`, with a clear human-readable `warning`.
    *   Persist `scan_quality` in `transcription_audit` (`ocr_json/page_XXX.json`) and expose in `GET /jobs/{job_id}/audit`.
*   **Frontend (`DiffViewer.tsx`, `JobCard.tsx`):**
    *   Display an amber warning banner when `scan_quality.status !== "good"` explaining why dense text may contain hallucinations.

### 2. Compressed Strategy Symbol & Slice Overlay in Frontend v1 (`DiffViewer.tsx`)
*   **Backend:** Persist `crop_boxes: [[x0, y0, x1, y1], ...]` and `join_warnings` in `transcription_audit` whenever `native_column_crops` runs.
*   **Frontend:**
    *   Render a compressed strategy badge (e.g., `NC·7c·14s` or `WP·2c`) with a hover/click breakdown popover showing exact actions taken (layout model, padding/slicing, tile joins, fallback, scan quality).
    *   Add a **Show Slices** toggle on the **Native 1:1** viewer that renders a scaled SVG overlay of `crop_boxes` directly over the scan.

### 3. Direct Editability & Smarter `Passage Audit`
*   **Backend (`job_audit.py`, `server.py`):**
    *   Auto-include `scan_quality` warnings and `broadsheet_tile_join` `review_needed` seams in `GET /jobs/{job_id}/review` so low-res scans never report "0 issues".
    *   Add `POST /jobs/{job_id}/review/edits` allowing researchers to save direct per-page text corrections into `reviewed_transcript.md` + `review_decisions.json` with audit provenance.
*   **Frontend (`DiffViewer.tsx`, `PassageReviewPanel.tsx`):**
    *   Add an **Edit Page** toggle in `Sync Page` so researchers can fix hallucinated passages directly in-browser alongside the Native 1:1 scan.

### 4. `frontend-v2/` Integration Plan
*   `frontend-v2/` (`2026-07-08`) predates Phases 19–31 (`ErrorBoundary`, `localStorage` sanitization, job cancellation, `Native 1:1`, `PassageReviewPanel`).
*   **Strategy:** Audit `frontend-v2/src/tokens.css` and components, then unify on a single frontend (porting `frontend-v2`'s visual system onto the hardened `frontend/` hooks/components) so we never maintain two diverging UIs.

---

## Phase 33: Port Skew-Aware Gutter & Clearance Audit + Layout Review Separation (@PM / @Arch — Awaiting HITL Sign-Off)

### Problem Statement (@PM)
Live `broadsheet_live.py` currently slices straight vertical `x` cuts without running the offline-proven global/local skew consensus, gutter-band tracking, or ink-clearance audit from `~/hermes-first-task/`. In addition, pre-OCR **Layout Review** (skew, gutter clearance, slice geometry) should be distinct from post-OCR **Passage Audit** (transcription disagreements and tile joins).

### Architecture (@Arch)
1. **Port Offline Geometry & Skew Safeguards (`broadsheet_live.py`):**
   *   Reuse the multi-window consensus deskew pattern (`verify_herald_deskew.py`) and horizontal-band rule/gutter tracking (`refine_reference_geometry.py`, `verify_herald_gutters.py`).
   *   Audit each candidate cut against connected-component text ink (`±3px` clearance) before sending crops to Gemini; flag weak or ink-crossing cuts for **Layout Review**.
   *   Exclude facing-page strips rather than counting them as body columns.
2. **UI Separation (`DiffViewer.tsx`):**
   *   Separate **Layout Review** (pre-OCR / slice geometry, skew, clearance, editable cut review) from **Passage Audit** (post-OCR uncertain markers, tile seams, and scholarly decisions).
3. **Follow-Up:** `frontend-v2/` visual unification once Phase 33 is verified.
