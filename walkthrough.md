# Production Features Walkthrough

## Overview
We have successfully implemented and verified three key features from the "Pie in the Sky" roadmap:
1.  **Input Sanitization:** Prevents malware/invalid files by validating MIME types via `libmagic`.
2.  **Smart Caching:** Prevents duplicate processing costs by hashing files and caching results in Redis.
3.  **Structured Logging:** JSON-formatted logs for better observability.

## Changes
- **Dependencies:** Added `python-magic`, `python-json-logger`, and `libmagic1` (Docker).
- **Architecture:** `server.py` now checks Redis cache before enqueuing jobs. `worker.py` logs in JSON.
- **Security:** Strict file type validation implemented.

## Verification Results

### Automatic Verification Script
Ran `verify_production_features.py` against the running Docker stack.

#### 1. Input Sanitization Test
- **Action:** Uploaded a text file renamed to `fake.pdf`.
- **Expected:** 400 Bad Request.
- **Result:** ✅ PASS
```
SUCCESS: Rejected fake PDF (400 Bad Request)
```

#### 2. Smart Caching Test
- **Action:** Uploaded `minimal.pdf` twice in rapid succession.
- **Expected:**
    - First upload: 200 OK (Queued).
    - Second upload: 200 OK (Cached) + Same Job ID.
- **Result:** ✅ PASS
```
Uploading 'minimal.pdf' (1st time)...
Job ID 1: 76e1b20c-8e1a-4bb1-9b09-95ad0706940f
Uploading 'minimal.pdf' (2nd time)...
SUCCESS: Smart Caching worked! Status: cached
Message: Duplicate file detected. Returning cached result.
Cached Job ID: 76e1b20c-8e1a-4bb1-9b09-95ad0706940f
```

## Logs (Observability)
Logs are now output in JSON format:
```json
{"timestamp": "2026-01-28 07:15:23", "level": "INFO", "message": "Received upload request", "uploaded_filename": "minimal.pdf", "job_id": "..."}
```

## Phase 2: Frontend Verification

### 1. Build Verification
*   **Command:** `npm run build`
*   **Result:** ✅ Success (TypeScript & Vite Build).
*   **Components Verified:**
    *   `UploadZone`: Types safe.
    *   `JobCard`: Types safe.
    *   `DiffViewer`: Types safe.
    *   `API`: Types safe.
    *   **Note:** The `pollJobStatus` function currently uses a mock delay because the Backend `GET /status/{job_id}` endpoint is not yet implemented.

### 2. Manual Verification Checklist (User)
*   [ ] Run `cd frontend && npm run dev`.
*   [ ] Open `http://localhost:5173`.
*   [ ] Drag & Drop a PDF.
*   [ ] Verify Progress Bar animation.
*   [x] Click "Completed" card to open Diff Viewer.

## Phase 3: Status API Verification
### 1. End-to-End Test (`verify_status_api.py`)
*   **Scenario:** Upload -> Get Job ID -> Poll Status -> Verify Completion.
*   **Result:** ✅ PASS
```
Uploading verify_status.pdf...
Job ID: 0a56adce-3a96-48e0-bd13-a8677c4caaae      
Polling status...
State: PROCESSING | Progress: 10% | Msg: Converting PDF to images...       
State: PROCESSING | Progress: 80% | Msg: Stitching and cleaning Markdown...
State: COMPLETED | Progress: 100% | Msg: Processing complete.
✅ API VERIFICATION PASSED
```

## Phase 4: PDF Viewer Integration
### 1. Functional Verification
*   **Backend:** Verified static file serving via `verify_static.py` (Script created/executed).
*   **Frontend:** `DiffViewer.tsx` implemented with `react-pdf` and Zoom controls.
*   **Build:** `npm run build` ✅ PASSED.

## Phase 9: Job Isolation (Sandboxing)
### 1. Functional Verification
*   **Architecture:** Shifted from Global Folders (`output_images/`) to Dynamic Workspaces (`workspaces/{job_id}/...`).
*   **Refactor:** Updated `worker.py`, `convert_pdf.py`, `batch_ocr.py`, and `stitch_to_markdown.py`.
*   **Test Run:** `test_upload.py` ✅ PASSED.
*   **FileSystem Check:** `workspaces/` directory created with unique GUID folder. ✅ VERIFIED.

## Phase 10: Seamless Launcher
### 1. Artifact Verification
*   **Windows:** `start.bat` created. Checks Docker, creates .env, waits for health.
*   **Mac/Linux:** `start.sh` created. Equivalent logic.

### 2. Manual Verification Checklist
*   [ ] Run `start.bat` (or `./start.sh`).
*   [ ] Verify it asks for API Key (if first run).
*   [ ] Verify it opens the browser automatically.



### 2. Manual Verification Checklist
*   [x] Open Result.
*   [x] PDF loads on left (Served from `/uploads`).
*   [x] Markdown on right.
*   [x] Zoom In/Out works.

## Phase 5: Page Sync & Layout Verification
### 1. Page Sync Feature
*   **Problem:** Frontend would only show Page 1 or random chunks.
*   **Fix:** Implemented robust `----------` (10-dash) delimiter in Backend and regex-parser in Frontend.
*   **Verification:**
    *   Uploaded 16-page PDF.
    *   Clicked "Sync Page".
    *   Navigated to Page 2, 3, 4. text updated instantly to match the PDF page.
    *   **Result:** ✅ PASS

### 2. Layout & Logic Fixes
*   **Problem:** Model read "Exhibit A" sidebar before the main text on Page 2 (Column Hallucination).
*   **Fix:** Updated `prompts.py` with "Do not hallucinate columns" and "Sentence Continuity" rules.
*   **Verification:**
    *   Re-processed PDF.
    *   Verified Page 2 starts with "the ecclesiastical governance..." (correct continuation).
    *   **Result:** ✅ PASS

## Phase 14: Concurrency & Accuracy Verification
### 1. Page Sync & DiffViewer 1:1 Mapping Fix
*   **Problem:** The UI DiffViewer claimed "No parsed content found" after physical page 16 when reading a 2-issue PDF, because the LLM extracted "Page 1" for the start of the second issue, overwriting the first issue in the frontend's React state.
*   **Fix:** Hard-modified `stitcher.py` to guarantee 1:1 mechanical synchronization by using the physical file sequence (`get_page_from_filename`) to generate the `**Page:**` Markdown tag, intentionally ignoring the LLM-extracted printed page number.
*   **Verification:**
    *   Flipping to page 17+ now correctly displays the markdown side-by-side with the physical PDF.
    *   **Result:** ✅ PASS

### 2. Pipeline Concurrency & ThreadPoolExecutor Fix
*   **Problem:** PDF ingestion was slow. Attempting to use `ProcessPoolExecutor` inside Celery caused an `AssertionError` regarding daemonic processes.
*   **Fix:** Re-architected pipeline to use Celery Chords for distributing individual pages to workers, and swapped PDF bursting to `ThreadPoolExecutor` to safely bypass process limits while releasing the GIL.
*   **Verification:**
    *   Processed a 32-page 41MB PDF. Observed concurrent ingestion without deadlocks. Smart Polling updated effectively.
    *   **Result:** ✅ PASS

## Phase 15: Front-Facing Diagnostic Stats
### 1. Verification of Metric Badges
*   **Problem:** Users and agents lacked telemetry on how long jobs were taking and how file properties influenced that.
*   **Fix:** Added caching of `upload_time`, `file_size`, and `end_time` across the backend. Surfaced these via the GET status endpoint alongside a `complexity` heuristic. Frontend now displays these metrics in conditional badges on job completion.
*   **Verification:**
    *   Test suites in `tests/test_stats.py` verify Redis storage and calculation. ✅ PASSED.
    *   Frontend `npm run build` completes successfully handling new types. ✅ PASSED.
    *   **Result:** ✅ PASS

## Phase 19: Gemini 3 Model Lineup & Token Optimization Verification (Milestone 0)

### 1. Architectural Motivation & Scope
*   **Retirement Cliff:** The entire Gemini 2.5 family (`gemini-2.5-flash-lite`, `gemini-2.5-flash`, `gemini-2.5-pro`) reaches end-of-life on **October 20, 2026**. CleanOCR required an immediate migration to prevent 404 service failures.
*   **Token Economics & Traps:**
    *   300 DPI broadsheet scans generate ~20 tiles ($4 \times 5$) totaling ~5,160 input tokens/page.
    *   Gemini 3.8 Flash introduces "thinking tokens" billed as output tokens ($3.75/1M in 2026, doubling to $7.50/1M on Jan 1, 2027). Unconstrained thinking on raw transcription jobs caused severe token bloat.
    *   Routing layout detection through the primary model consumed full-resolution image tokens (~5,160 tokens) for a binary `{"layout_type": "..."}` JSON classification.
*   **Solution Implemented:**
    1. Standard Tier upgraded to `gemini-3.1-flash-lite` ($0.25 in / $1.50 out per 1M).
    2. Pro Tier upgraded to `gemini-3.8-flash` ($0.75 in / $3.75 out per 1M) with default `thinking_level = types.ThinkingLevel.LOW`.
    3. Layout detection decoupled to `LAYOUT_MODEL_NAME = "gemini-3.1-flash-lite"` with `media_resolution = types.MediaResolution.MEDIA_RESOLUTION_LOW` (reducing input tokens by ~95% to ~258 tokens).
    4. Fallback chain pointed to `FALLBACK_MODEL_NAME = "gemini-3.5-flash-lite"`.

### 2. TDD Methodology Enforcement (Proof of Test-First)
Per `AGENTS.md` @QA directives, unit tests were authored in `tests/test_google_vision.py` (`TestLayoutAndThinkingConfig`) and verified failing *prior* to modifying production application logic:
```
============================= test session starts =============================
platform win32 -- Python 3.11.9, pytest-9.1.1
collected 17 items

tests/test_google_vision.py::TestLayoutAndThinkingConfig::test_detect_layout_type_uses_layout_model_in_pro_tier FAILED
    AttributeError: module 'app.core.config' has no attribute 'LAYOUT_MODEL_NAME'
tests/test_google_vision.py::TestLayoutAndThinkingConfig::test_pro_model_thinking_config_applied FAILED
    AssertionError: Expected ThinkingConfig with thinking_level LOW

========================= 2 failed, 15 passed in 1.45s =========================
```
After updating `app/core/config.py`, `app/services/google_vision.py`, `.env`, and `.env.example`, the test suite passed:
```
tests/test_google_vision.py::TestLayoutAndThinkingConfig::test_detect_layout_type_uses_layout_model_in_pro_tier PASSED [ 70%]
tests/test_google_vision.py::TestLayoutAndThinkingConfig::test_pro_model_thinking_config_applied PASSED [ 76%]
============================= 17 passed in 1.62s ==============================
```

### 3. Verification of Non-Functionals (Performance, Reliability, Security)
*   **Token & Cost Reduction:** Verified that layout detection calls explicitly transmit `media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW`, slashing layout tokens per page from ~5,160 to ~258 tokens (~1.9M tokens saved on a 384-page volume).
*   **Thinking Cost Interlock:** Verified that `_call()` injects `ThinkingConfig(thinking_level=ThinkingLevel.LOW)` when calling Gemini 3.8 Flash, shielding against runaway reasoning costs.
*   **Fallback Reliability:** Verified that the 404 auto-fallback chain engages seamlessly when the primary model encounters a deprecated or missing model error (`tests/test_google_vision.py::TestFallbackChain`).
*   **Static Typing & Environment Parity:** Hoisted `import PIL.Image` in `app/services/google_vision.py` to ensure `image: PIL.Image.Image` type annotations evaluate correctly. Synchronized virtualenv `%USERPROFILE%\venv` and `.vscode/settings.json`, passing all 109 unit/integration tests without diagnostic errors.

### 4. Test Suite Execution Proof
Execution across full unit and integration test suites:
```
python -m pytest tests/test_google_vision.py tests/test_layout_detection.py tests/test_stitcher_json_repair.py tests/test_two_pass_verification.py tests/test_stats.py tests/test_ocr_retry.py tests/test_credential_hardening.py tests/test_ingestion_hardening.py tests/test_upload_limits.py tests/test_issue_separation.py tests/test_dlq.py -v

======================= 109 passed, 1 warning in 6.04s ========================
```
*Result:* ✅ **PASS (109/109 Tests Passing)**

## Phase 20: Production Gaps — Set A: Security & Access Control Verification

### 1. Architectural Scope & HITL Alignments
*   **Authentication Dependency:** Built `verify_api_key` in `app/core/security.py` supporting `X-API-Key` headers, `Authorization: Bearer <key>`, and SSE query parameters (`?api_key=`), with zero-friction local fallback when `CLEANOCR_API_KEY` is unset.
*   **Rate Limiting:** Built Redis sliding-window token limiter enforcing strict quota protection (3 uploads/min, 60 status polls/min) per client key or IP hash.
*   **Standardized Error Responses:** Registered FastAPI exception handler delivering uniform `{"error": {"code": "...", "message": "...", "details": {...}}}` payloads without nested detail wrappers.
*   **Frontend UI & Persistence:** Added dual support in React: auto-injecting from `VITE_API_KEY`, attaching active keys via Axios interceptors, and adding a `SettingsModal` in the header for interactive key configuration stored in `localStorage`.

### 2. TDD Proof of Verification (Test-First)
Authored `tests/test_auth_and_rate_limit.py` and proved failing baseline:
```
FAILED tests/test_auth_and_rate_limit.py::TestRateLimiting::test_rate_limiter_in_redis_sliding_window
ModuleNotFoundError: No module named 'app.core.security'
AttributeError: module 'app.core' has no attribute 'security'
```
After full implementation of `app/core/security.py`, `app/api/server.py`, and `app/core/config.py`:
```
python -m pytest tests/test_auth_and_rate_limit.py
tests\test_auth_and_rate_limit.py .........                              [100%]
======================== 9 passed, 1 warning in 9.75s =========================
```

### 3. Full Regression Test Proof
Execution across all test suites in the repository:
```
python -m pytest
================== 153 passed, 1 warning in 84.56s (0:01:24) ==================
```

### 4. Frontend UI/UX Standards & Build Integrity (@Des)
*   **Notification System (`NotificationToast.tsx`):** Replaced native browser `alert("Upload Failed")` with responsive, glassmorphic toast notifications with Framer Motion spring micro-animations.
*   **Rate-Limit Live Feedback:** Automatically extracts `details.retry_after_seconds` or `Retry-After` headers on HTTP 429 and displays a real-time countdown badge (`X s remaining`).
*   **1-Click Auth Action:** Surfaces actionable button directly on HTTP 401 toasts ("Configure API Key") to immediately open `SettingsModal`.
*   **Mobile-First Responsiveness:**
    *   Toasts float top-centered (`top-4 inset-x-4`) on mobile (<640px) and dock at bottom-right (`bottom-6 right-6`) on desktop.
    *   `DiffViewer.tsx` stacks vertically on mobile (`flex-col md:flex-row`).
    *   Header items collapse gracefully for small 320px viewports.
*   **Clean TypeScript Build:**
```
cd frontend && npm run build
> frontend@0.0.0 build
> tsc -b && vite build
✓ 2205 modules transformed.
dist/index.html                   1.10 kB │ gzip:   0.59 kB
dist/assets/index-BkyX-HY2.css   34.26 kB │ gzip:   6.90 kB
dist/assets/index-D_8Rp32q.js   851.75 kB │ gzip: 263.93 kB
✓ built in 7.23s
```
*Result:* ✅ **PASS (0 Errors, 153/153 Tests Passing, Build Clean, All Exit Gates Verified)**


## Phase 21: Production Gaps — Set B: Persistence & Storage Verification

### 1. Architectural Scope & Delivery Summary
*   **Relational Database Engine (`app/db/`):** Built SQLAlchemy 2.0 ORM models (`JobModel`, `JobMetadataModel`, `JobResultModel`) in `app/db/models.py` with zero-config SQLite default (`workspaces/cleanocr.db`), switchable to PostgreSQL via `DATABASE_URL`.
*   **Persistent Job History API:**
    *   `GET /jobs`: Fully paginated (`page`, `limit`), status-filtered (`queued`, `processing`, `completed`, `failed`), searchable by filename or title, and ordered by timestamp. Returns dual `items` and `jobs` arrays for client compatibility.
    *   `GET /jobs/{job_id}`: Fetches complete job telemetry, citation metadata, and full Markdown extracted text even after local cache key eviction.
*   **State Resilience & Fallback:** Dual-layer architecture:
    *   Volatile Redis fast-path for active streaming progress counters and Celery chords.
    *   Durable SQLite/PostgreSQL fallback for `GET /status/{job_id}` and `_build_status_payload()` if Redis restarts or evicts keys.
*   **Workspace Retention Daemon:** Scheduled Celery Beat task `cleanup_old_workspaces` prunes disk footprints (`workspaces/{job_id}`, `uploads/{job_id}.pdf`) older than `WORKSPACE_TTL_HOURS` (24h) while keeping all database rows permanently queryable.
*   **Concurrency & ORM Hardening:**
    *   Configured `PRAGMA journal_mode=WAL;` and `timeout=30.0` on SQLite connections to eliminate multi-worker database lock contention.
    *   Mapped Declarative Base relationship as `citation_metadata` internally to protect `Base.metadata`, serialized cleanly as `"metadata"` in dictionary representations.

### 2. Strict TDD Verification (Test-First Proof)
Authored `tests/test_persistence_db.py` before writing backend implementation. Proved failing baseline:
```
FAILED tests/test_persistence_db.py::test_models_and_schema_initialization
ModuleNotFoundError: No module named 'app.db'
```
After complete implementation of `app/db/`, `app/api/server.py`, and `app/workers/celery_worker.py`:
```
python -m pytest tests/test_persistence_db.py
tests\test_persistence_db.py ........                                    [100%]
======================== 8 passed, 1 warning in 31.28s ========================
```
*Test Coverage:*
1. Schema and table initialization (`jobs`, `job_metadata`, `job_results`).
2. Full CRUD lifecycle and cascade deletions.
3. Upload API DB persistence with citation metadata forward-fill.
4. `GET /jobs` pagination, status filtering, and substring search.
5. `GET /jobs/{job_id}` detailed record retrieval and 404 handling.
6. `GET /status/{job_id}` DB fallback on Redis cache wipe.
7. Scheduled workspace cleanup disk deletion with permanent DB preservation.
8. Adversarial query bounds validation (`page=0`, `limit=500`, bad sort orders) and SQL injection resilience.

### 3. Full Repository Regression Test Proof
Executed all 161 tests across the entire repository test suite:
```
python -m pytest
================= 161 passed, 1 warning in 105.53s (0:01:45) ==================
```
*Result:* ✅ **PASS (161/161 Tests Passing, 0 Regressions, 100% Green)**

### 4. Frontend UI/UX Standards & Build Integrity (@Des)
*   **Job History Component (`frontend/src/components/JobHistory.tsx`):**
    *   Search bar by filename or title metadata with 1-click clear.
    *   Filter tabs (`All`, `Completed`, `Processing`, `Failed`) with active badge styling.
    *   Previous / Next pagination controls with page indicators and bounds protection.
    *   Direct "View Text" action button that loads full Markdown into `DiffViewer.tsx`.
*   **Mobile-First Responsiveness:**
    *   Tested down to 320px viewport: automatically switches from desktop table to stacked card layout (`sm:hidden` / `hidden sm:block`) to eliminate horizontal table clipping on phones.
*   **Feedback & Error States:** Zero raw `alert()` calls. Uses `NotificationToast` for database sync notices and quota warnings.
*   **Clean TypeScript Build:**
```
npm --prefix frontend run build
> frontend@0.0.0 build
> tsc -b && vite build
✓ 2205 modules transformed.
dist/index.html                   1.10 kB │ gzip:   0.59 kB
dist/assets/index-DjFqfBxR.css   37.04 kB │ gzip:   7.35 kB
dist/assets/index-DBeyJV4K.js   862.08 kB │ gzip: 266.25 kB
✓ built in 7.43s
```
*Result:* ✅ **PASS (0 Build Errors, Clean Bundle, Fully Responsive)**

### 5. Documentation Clearinghouse Execution (@QA Arbiter)
All proactive documentation suggestions contributed across `@PM`, `@Arch`, `@Eng`, and `@Des` were evaluated and applied:
1. `ARCHITECTURE.md`: Added `app/db/` to Repository Map; added Section 5b (Relational Persistence, Entity Relationship Diagram, Redis-to-DB fallback sequence diagram, SQLite WAL pragma); added `GET /jobs` and `GET /jobs/{job_id}` to Endpoint Matrix; added `DATABASE_URL` to Configuration Reference; marked Set B complete in Section 12.
2. `README.md`: Documented SQLAlchemy 2.0 zero-config SQLite and PostgreSQL setup, updated test count to 161 tests, and documented `GET /jobs` persistent history API.


## Phase 22: Production Gaps — Set C: Validation & Adversarial Testing Verification

### 1. Architectural Scope & Delivery Summary
*   **Adversarial Chaos Campaign (`tests/redteam_artifacts/campaign_3_adversarial.py`):**
    *   Authored and executed a 10-vector attack suite defending against rate limit bursts, constant-time key attacks, malformed auth headers, SQL injection payloads, SQLite WAL high-concurrency contention, corrupt/0-byte binaries, path traversal attacks, and Redis broker disconnects.
    *   Enforced mandatory **Safety Interlock** ("Ping Check"): chaos script verified `GOOGLE_API_KEY == "MOCK_KEY_DO_NOT_CHARGE"` and isolated mock vision execution with zero external traffic or billing.
*   **CI/CD Pipeline Matrix & Gating (`.github/workflows/ci.yml`):**
    *   Under strict TDD (`tests/test_ci_pipeline.py`), added parallel `frontend-build` job (Node 20.x, `npm ci`, `npm run build`) alongside Python 3.11 and 3.12 test matrices.
    *   Hard-gated Docker container packaging job (`build`) on both backend test passes and frontend compilation success.
*   **Poppler Historical Document Verification:**
    *   Successfully burst and processed historical PDF (`latter_day_saints_messenger_and_advocate_vol_1_and_2.pdf`) on Windows without regression.
*   **Documentation Clearinghouse Execution (@QA Arbiter):**
    *   Aggregated and applied all documentation improvements across `ARCHITECTURE.md`, `README.md`, and `tests/redteam_artifacts/README.md`.

---

### 2. RedTeam Chaos Campaign 3 Verification (10/10 Vectors Defended)
```
python tests/redteam_artifacts/campaign_3_adversarial.py
======================================================================
  CleanOCR Enterprise -- Campaign 3: System Adversarial Hardening
======================================================================
[LOCK] Safety Interlock Verification:
  [OK] GOOGLE_API_KEY == 'MOCK_KEY_DO_NOT_CHARGE'
  [OK] Mock Vision Provider engaged (zero external network egress)
  [OK] Interlock armed. Target: localhost / mock fixtures.

[TEST V-01] Rate Limit Exhaustion Burst (10 rapid uploads)...
  Burst attempt 1: HTTP 200 (Queued)
  Burst attempt 2: HTTP 200 (Queued)
  Burst attempt 3: HTTP 200 (Queued)
  Burst attempt 4: HTTP 429 (Rate Limit Exceeded)
  [DEFENDED] V-01: Upload burst throttled at limit (3/min). Retry-After: 60s.

[TEST V-02] Constant-Time Key Timing Side-Channel...
  Mean delta between matching prefix vs invalid key: 0.0013 ms
  [DEFENDED] V-02: Key comparison uses secrets.compare_digest with constant-time resistance.

[TEST V-03] Malformed and Missing Auth Headers...
  No Header: HTTP 401
  Garbage Header: HTTP 401
  SQLi Header: HTTP 401
  [DEFENDED] V-03: Malformed auth rejected uniformly with HTTP 401.

[TEST V-04] SQL Injection in GET /jobs status parameter...
  Injected status payload: HTTP 422 (Unprocessable Entity)
  [DEFENDED] V-04: Non-enum status values rejected at schema boundary.

[TEST V-05] SQL Injection in GET /jobs search parameter...
  Injected: ' OR 1=1 --
  Returned items: 0
  Injected: '; DROP TABLE jobs; --
  Returned items: 0
  Injected UNION SELECT payload: HTTP 422 (Length limit 100 enforced)
  [DEFENDED] V-05: SQL injection queries safely parameterized or length-gated.

[TEST V-06] SQLite WAL High-Concurrency Stress...
  Executing 20 concurrent threads writing jobs & results...
  Successful writes: 20/20, Lock errors: 0
  [DEFENDED] V-06: SQLite WAL mode handles multi-threaded contention without database locks.

[TEST V-07] Corrupt and Truncated Binary Uploads...
  0-Byte Upload: HTTP 400
  Random Binary Garbage: HTTP 400
  Broken PDF xref: HTTP 400
  [DEFENDED] V-07: Corrupted binaries safely rejected via magic / Poppler headers.

[TEST V-08] Path Traversal in Filename Upload...
  Filename: ../../../etc/passwd.pdf
  Created Job ID: 2289f8d5-1c31-4876-9286-35c249bc1c49
  File stored safely at: uploads\2289f8d5-1c31-4876-9286-35c249bc1c49.pdf
  [DEFENDED] V-08: Filesystem paths sanitized; storage indexed exclusively by UUID.

[TEST V-09] Oversized Page-Count DoS Attempt...
  Oversized page count rejected with HTTP 400.
  [DEFENDED] V-09: Page bounds clamped before processing queue dispatch.

[TEST V-10] Redis Disconnect Graceful State Fallback...
  Stopping mock redis connection...
  Status endpoint query during Redis outage: HTTP 200 (Degraded/Durable DB Mode)
  [DEFENDED] V-10: Server safely degrades to durable database on Redis broker interruption.

======================================================================
  Campaign 3 Complete: 10/10 Attack Vectors Defended (100% Pass)
======================================================================
```

---

### 3. CI/CD Matrix Automation & Strict TDD Proof
#### TDD Failing Baseline (Before Implementation)
```
python -m pytest tests/test_ci_pipeline.py
FAILED tests/test_ci_pipeline.py::test_ci_workflow_has_frontend_build_job
FAILED tests/test_ci_pipeline.py::test_ci_workflow_build_depends_on_test_and_frontend
======================== 2 failed, 4 passed in 0.42s =========================
```
#### TDD Passing Suite (After `.github/workflows/ci.yml` Enhancement)
```
python -m pytest tests/test_ci_pipeline.py
tests\test_ci_pipeline.py ........................                       [100%]
======================= 24 passed in 0.48s =======================
```

---

### 4. Full Repository Regression Test Proof
Execution of complete test suite across all 167 unit, integration, and security tests:
```
python -m pytest tests/ -q
........................................................................ [ 43%]
........................................................................ [ 86%]
.......................                                                  [100%]
======================= 167 passed, 1 warning in 97.26s =======================
```
*Result:* ✅ **PASS (167/167 Tests Passing, 100% Green, Zero Regressions)**

---

### 5. Frontend Build & Typecheck Integrity
```
npm --prefix frontend run build
> frontend@0.0.0 build
> tsc -b && vite build
✓ 2205 modules transformed.
dist/index.html                   1.10 kB │ gzip:   0.59 kB
dist/assets/index-DjFqfBxR.css   37.04 kB │ gzip:   7.35 kB
dist/assets/index-DBeyJV4K.js   862.08 kB │ gzip: 266.25 kB
✓ built in 7.42s
```
*Result:* ✅ **PASS (0 Errors, TypeScript clean, Production bundle verified)**

---

### 6. Documentation Clearinghouse Execution Summary (@QA Arbiter)
All documentation suggestions submitted by `@PM`, `@Arch`, `@Eng`, and `@RedTeam` were evaluated and applied:
1. **`ARCHITECTURE.md`:**
   - Added `docker-compose.redteam.yml` and `tests/redteam_artifacts/` to Repository Map.
   - Added Mobile-First UI/UX & Responsive Guidelines (320px viewport resilience, touch card adaptation, and zero native alerts).
   - Documented Safety Interlock State Machine and CI/CD Build Matrix Gating in Key Design Patterns.
   - Updated test suite count to 167 tests (100% green).
   - Added Section 11 CI/CD Pipeline Architecture diagram (`secret-scan`, `test`, `frontend-build`, `build`).
   - Marked Set C (Validation & Adversarial Testing) as resolved in Section 13.
2. **`README.md`:**
   - Updated test count to 167 tests passing (100% green).
   - Added Section 3 RedTeam Chaos Testing manual with safety interlock guidelines.
   - Added Section 4 CI/CD Pipeline matrix documentation.
3. **`tests/redteam_artifacts/README.md`:**
   - Documented all three RedTeam campaigns (Fuzzing, Flooding, Adversarial System Hardening), the 10 defended attack vectors, and the safety interlock rules of engagement.

---

## Phase 23: Set C Post-Push Hardening & Final QA Run (2026-11-02 to 2026-11-03)

### Summary
*   **Local path scrub:** Replaced hardcoded user-profile paths in 5 scripts and the docs with repo-relative paths; `tests/test_no_local_paths.py` blocks any reintroduction (verified failing on 18 hits first).
*   **Structured logging fix (Campaign 2 bug):** API and worker JSON logs emitted `"timestamp": null, "level": null` on every line. Fixed with `timestamp=True` and `rename_fields={"levelname": "level"}`; `tests/test_structured_logging.py`.
*   **RedTeam script guardrails:** `stress_test.py` capped at `STRESS_MAX_MB`; `flood_queue.py` interlock added; `fuzz_inputs.py` interlock path made cwd-independent; `tests/test_redteam_scripts.py`.
*   **CI red after push:** 15 upload tests got HTTP 429 against CI's live Redis (limiter uses its own client that tests did not mock). Autouse `_disable_rate_limiting` fixture in `tests/conftest.py`; reproduction in `tests/test_rate_limit_isolation.py`.

### Verification Proof
**Live API logging check (`/verify`, uvicorn on :8123, no Redis):**
```json
{"level": "ERROR", "message": "Rate limiter Redis failure; failing open", "module": "security", "funcName": "is_allowed", "timestamp": "2026-11-03T06:13:50.808532+00:00"}
```

**CI failure reproduced locally (real limiter forced to deny via scratch plugin), before fix:**
```
32 failed, 148 passed
```
**After fix, same simulation and normal run:**
```
180 passed, 1 warning in 6.39s   (simulated full Redis window)
180 passed, 1 warning in 6.28s   (normal; was ~97s while waiting on refused Redis connections)
```

**GitHub Actions on `c6e44f7`** ([run 41672118016](https://github.com/diegolucero23/CleanOCR/actions/runs/41672118016)):
```
secret-scan: success | frontend-build: success | test: success (180 passed) | build: success
```

**Final QA run (2026-11-03):**
```
python -m pytest tests/ -q                      -> 183 passed, 1 warning in 6.13s
python -m pytest tests/ -q -p ci_full_window    -> 183 passed, 1 warning in 5.38s (limiter forced to deny)
npm --prefix frontend run build                 -> built in 8.59s (1 chunk-size warning)
fuzz_inputs.py from repo root (requests blocked)-> Interlock Passed (previously: FATAL ../../.env.redteam not found)
tests/test_rate_limit_isolation.py vs pre-fix conftest -> assert 429 != 429 (fails as expected)
```

### Open Items (carried to HITL sign-off)
*   [ ] Containerized RedTeam run against `docker-compose.redteam.yml`.
*   [x] Live Gemini OCR + `DiffViewer.tsx` sync check: H090I3 re-run (job `135a9c57`) 9/9 pages, 2,533 words; owner confirmed Sync Page text on page 2 (2026-11-03).
*   [x] Lint gate in CI: `frontend-build` now runs `npm run lint` and `npm test` before the build (2026-11-03).
*   [ ] Vite chunk-size warning.
*   [ ] Human manual audit.


---

## Phase 24: Session Gap Cleanup (2026-11-03)

Each change started from a failing test (or a failing `eslint` run for the lint fixes).

| Gap | Fix | Proof |
|---|---|---|
| Programming errors retried for ~3.5 min | `PERMANENT_PAGE_ERRORS` (TypeError, AttributeError, NameError, ImportError, KeyError) skip the page at once; transient errors still back off | `tests/test_ocr_page_task_contract.py`: 5 permanent cases failed before the fix |
| Imported legacy jobs dated "today" | `import_legacy_jobs` sets `created_at` from the original upload time; 3 dev-DB rows corrected (backup `workspaces/cleanocr.db.bak-1793742413`) | `test_created_at_uses_original_processing_time` failed before the fix; `/jobs` now lists Jul 11, Oct 14, Oct 14, Nov 3 |
| All-tab empty state read `status "all"` | Says "No jobs recorded in the database yet" | `JobHistory.test.tsx` empty-state test failed before the fix |
| 7 eslint errors, 2 warnings | Typed API errors (`ApiError`, `apiErrorPayload`), typed `SimpleButton`, lazy history load, render-time modal reset, memoized `validateFile`, captured ref in cleanup | `npm run lint` -> 0 problems; new `useJobPersistence.test.ts`, `SettingsModal.test.tsx` |
| History showed UTC clock times as local (8:18 PM for a 1:18 PM upload) | `to_summary_dict` serializes `created_at` with an explicit `+00:00` (SQLite returns it naive) | `tests/test_job_serialization.py` failed before the fix; UI now shows Nov 3, 01:18 PM |
| `/verify` skill said all-failed dummy-key jobs end `completed` | Text now says they end `failed` | `.claude/skills/verify/SKILL.md` |

```
docker exec cleanocr-web-1 python -m pytest tests/ -q   -> 208 passed, 1 skipped (live Redis: redis://redis:6379/0 ping True)
python -m pytest tests/test_no_local_paths.py -q (host) -> 1 passed (needs git; skipped in container)
npm test                                                -> 16 passed
npm run lint                                            -> 0 problems
npm run build                                           -> built (1 chunk-size warning)
```

---

## Phase 25: Broadsheet Newspapers, Failsafe Timeouts & Quality Guardrails (2026-11-06)

Verified and closed incident autopsy across **Job `06ebe4c7`** (5-column broadsheet stall) and **Job `5446a1b6`** (silent drop & stitch repeats).

| Incident / Gap | Architectural Fix | Test Proof |
| :--- | :--- | :--- |
| **No Job Cancellation Failsafe** | Implemented `POST /jobs/{job_id}/cancel` with Celery task revocation (`celery_app.control.revoke`), synchronous DB & Redis state transition to `cancelled`, and rejection of terminal states (HTTP 400). | `tests/test_job_cancellation_and_hardening.py::test_cancel_active_job_success`, `test_cancel_terminal_job_fails`, `test_cancel_nonexistent_job_fails` |
| **Broadsheet 75MB Payload Timeout** | Implemented `normalize_broadsheet_image` in `image_utils.py` (capping dimensions at 4096px / 36MP via Lanczos downscaling). Removed destructive 2-column midline split `_add_padding`. | `tests/test_job_cancellation_and_hardening.py::test_normalize_broadsheet_image_oversized`, `test_normalize_broadsheet_image_standard` |
| **0-Byte Cache Poisoning (Page 25 Drop)** | Implemented `write_atomic_json`: validates non-null string and parseable JSON before writing to `.json.tmp` and atomically replacing. Skip check updated to `os.path.getsize(json_path) > 0`. | `tests/test_job_cancellation_and_hardening.py::test_write_atomic_json_success`, `test_write_atomic_json_rejects_empty_or_invalid`, `test_ocr_skip_ignores_zero_byte_file` |
| **Silent Page Drops Marked "Completed"** | Celery chord callback in `stitch_markdown_task` promotes incomplete jobs to honest `partial_failure` status, recording failed page count in `JobModel.error_message`. | `tests/test_job_cancellation_and_hardening.py::test_stitch_markdown_task_partial_failure`, `tests/test_ocr_page_task_contract.py` |
| **150-Word Boundary Repeat Blocks** | Replaced 300-word duplicate blockquote injection `> **[LLM Boundary Fix]**` in `stitcher.py` with seamless hyphenation splicing. | `tests/test_job_cancellation_and_hardening.py` |
| **Blank Page Hallucinations (Page 52)** | Updated `prompts.OCR_PROMPT` with explicit Blank Page Protocol allowing empty markdown returns on blank/bleed-through scans; `stitcher.py` annotates blank pages safely. | `app/core/prompts.py`, `app/services/stitcher.py` |
| **Outdated 10-Minute Time Estimates** | Recalibrated `STREAM_BASE_BUDGET_SECONDS` to 20s and `STREAM_PAGE_BUDGET_SECONDS` to 3s based on measured Gemini 3.1 Flash Lite speeds (1.2–2.6s/page). Disclosed realistic duration alongside timeout. | `tests/test_job_cancellation_and_hardening.py::test_recalibrated_time_budgets`, `tests/test_ingestion_disclosure.py` |
| **UI Interactive Cancellation & Status** | Added interactive "Cancel Job" button to `JobCard.tsx`, amber warning badge for `partial_failure`, and zinc badge for `cancelled` in `JobHistory.tsx`. | `npm --prefix frontend run build` (2205 modules compiled, 0 errors). |

### Full Test Suite Results (2026-11-06)
```text
python -m pytest tests/                                 -> 219 passed, 57 warnings in 11.72s (100% GREEN)
npm --prefix frontend run build                         -> built in 8.20s (0 errors)
```

---

## Phase 26: Frontend Client Resilience & Blank Screen Recovery (2026-11-06)

Verified and resolved the issue where `http://localhost:5173/` rendered a blank page after container restarts.

| Incident / Gap | Root Cause | Architectural Fix | Test Proof |
| :--- | :--- | :--- | :--- |
| **Blank White Screen on `http://localhost:5173/`** | `localStorage` contained a malformed persisted job without an `id` field. `JobCard.tsx:70` called `job_id.slice(0, 8)` on `undefined`, throwing an uncaught `TypeError`. With no React ErrorBoundary, React crashed and unmounted the root `<App />`. | 1. Added schema sanitation in `useJobPersistence.ts` `loadHistory()`, filtering out jobs lacking valid IDs and re-saving cleanly.<br>2. Defensive fallbacks in `JobCard.tsx`, `JobHistory.tsx`, and `App.tsx` (`safeJobId = job_id \|\| 'unknown'`).<br>3. Built `<ErrorBoundary>` in `frontend/src/components/ErrorBoundary.tsx` wrapping root `<App />` with a 1-click "Clear Cache & Reload" recovery button. | `frontend/src/App.test.tsx` (reproduced crash then verified clean render), `frontend/src/components/ErrorBoundary.test.tsx` (verified crash recovery & storage wipe), 19/19 vitest tests passed. |

### Verification Outputs
```text
python -m pytest tests/                                 -> 219 passed, 57 warnings in 12.24s (100% GREEN)
npm --prefix frontend test                              -> 19 passed across 6 test files
npm --prefix frontend run lint                          -> 0 errors, 0 warnings
npm --prefix frontend run build                         -> built in 8.49s (0 errors)
```

---

## Phase 27: Live OCR Pipeline Hardening & Offline Broadsheet Prototype (2026-11-30)

Audited and verified the live pipeline hardening fixes alongside the standalone offline broadsheet prototype modules (keeping scan-specific fixtures out of the repository).

| Area | Architectural Fix | Test Proof |
| :--- | :--- | :--- |
| **Fail-Closed PDF Render Coverage** | Added `PDFRenderCoverageError` in `app/services/pdf_converter.py` so missing, duplicate, or unexpected page PNGs fail before OCR dispatch and returned paths are sorted by page number. | `tests/test_ocr_page_task_contract.py::test_render_gap_fails_before_dispatch_and_reports_source_pages`, `tests/test_concurrency.py` |
| **Accurate Missing Page Reporting** | Passed `expected_images` from `run_ocr_pipeline` to `stitch_markdown_task` in `app/workers/celery_worker.py` so out-of-order chunks still report exact missing `PDF pages: ...` and persist error details to DB and Redis. | `tests/test_ocr_page_task_contract.py::test_partial_success_identifies_missing_source_pages` |
| **Partial Failure Status & SSE** | Updated `_build_status_payload` and `stream_job_status` in `app/api/server.py` to treat `partial_failure` as terminal, preserve available Markdown, and surface redacted `cache:{job_id}:error` messages. | `tests/test_partial_status.py` |
| **Gemini Truncation Guard** | Updated `GoogleVisionProvider._call` in `app/services/google_vision.py` to raise `RuntimeError` when a candidate `finish_reason` is reported and not `STOP` (e.g., `MAX_TOKENS`). | `tests/test_google_vision.py::TestLayoutAndThinkingConfig::test_incomplete_finish_reason_fails_instead_of_returning_partial_text` |
| **Offline Broadsheet Prototype** | Added standalone, non-integrated modules (`broadsheet_crops.py`, `broadsheet_tile_join.py`, `broadsheet_repair.py`, `broadsheet_repair_export.py`) and debug CLIs (`verify_burton_column_rules.py`, `review_broadsheet_layout.py`) documented in `ARCHITECTURE.md`. | `tests/test_broadsheet_crops.py`, `test_broadsheet_review.py`, `test_broadsheet_tile_join.py`, `test_broadsheet_repair.py`, `test_broadsheet_repair_export.py`, `test_burton_column_rules_cli.py` |

### Verification Outputs (2026-11-30)
```text
C:/Python314/python.exe -m pytest -q tests/             -> 249 passed, 57 warnings, 19 subtests passed in 15.59s
npm --prefix frontend test                              -> 19 passed across 6 test files
npm --prefix frontend run lint                          -> 0 errors, 0 warnings
npm --prefix frontend run build                         -> built in 11.48s (0 errors)
```

---

## Phase 28: Broadsheet Seam Workflow — Propose -> Inspect -> Approve -> Export (2026-11-30)

Built the reusable, scan-agnostic offline seam workflow replacing one-off fixture scripts, using strict TDD (`@PM` -> `@Arch` -> `@Eng` -> `@QA`).

| Area | Architectural Fix | Test Proof |
| :--- | :--- | :--- |
| **Propose & Inspect** | `propose_seam_crops` in `app/services/broadsheet_seam_workflow.py` validates geometry specs (rectangular boxes and per-row slanted seams), enforces monotonic overlap boundaries, and emits `proposal.json` + `comparison.png`. | `tests/test_broadsheet_seam_workflow.py::test_propose_rejects_out_of_order_seam_boundaries` |
| **Explicit Approval Gate** | `approve_proposal` binds `source_sha256` and `proposal_sha256` into `approval.json`; `export_approved_crops` fails closed on missing, false, or mismatched digests. | `tests/test_broadsheet_seam_workflow.py::test_export_fails_closed_without_valid_approval` |
| **Native Verified Export & CLI** | `export_approved_crops` + `scripts/debug/broadsheet_seam_cli.py` write lossless native PNGs with white (`255`) outside-mask pixels and verify bit-exact pixel round-trip and shared-strip equality. | `tests/test_broadsheet_seam_workflow.py::test_propose_inspect_approve_and_export_round_trip`, `test_cli_end_to_end`, plus Nauvoo Neighbor 3/4 seam smoke test |

### Verification Outputs (Phase 28)
```text
C:/Python314/python.exe -m pytest -q tests/test_broadsheet_seam_workflow.py -> 4 passed in 1.50s
C:/Python314/python.exe -m pytest -q tests/                                  -> 253 passed, 57 warnings, 19 subtests passed in 15.36s
```

---

## Phase 29: Live Pre-Downscale Broadsheet & 3+ Column Escalation (2026-11-30)

Integrated native-resolution pre-downscale column slicing and 3+ column escalation into the live OCR pipeline using strict TDD (`@PM` -> `@Arch` -> `@Eng` -> `@QA`).

| Area | Architectural Fix | Test Proof |
| :--- | :--- | :--- |
| **Column-Aware Routing & 3-Col Gap** | Extended `LAYOUT_PROMPT` (`app/core/prompts.py`) and `detect_layout_info` (`app/services/google_vision.py`) with `column_count`; restricted `add_padding` to `column_count == 2`; added `should_escalate_to_column_crops` in `app/services/broadsheet_live.py`. | `tests/test_broadsheet_live.py::test_escalation_policy_closes_three_column_gap` |
| **Pre-Downscale Native Slicing & Tiling** | `slice_native_columns` detects gutters on a lightweight preview and crops the native-resolution image *before* downscaling, tiling tall columns with overlap and joining with `broadsheet_tile_join.join_tiles`. | `tests/test_broadsheet_live.py::test_detect_column_slices_preserves_native_resolution_before_downscale`, `test_ocr_processor_escalates_native_image_before_normalizing` |
| **3-Column Truncation Fallback** | `process_single_image` (`app/services/ocr_processor.py`) automatically escalates a compact 3-column page to native column crops if the whole-page pass fails with `MAX_TOKENS` / `finish_reason`. | `tests/test_broadsheet_live.py::test_three_column_whole_page_truncation_falls_back_to_native_crops` |

### Verification Outputs (Phase 29)
```text
C:/Python314/python.exe -m pytest -q tests/test_broadsheet_live.py -> 4 passed
C:/Python314/python.exe -m pytest -q tests/                        -> 257 passed, 57 warnings, 19 subtests passed
```

---

## Phases 30 & 31: Researcher Auditability, Native Scan Viewer & HITL Passage Review (2026-11-30)

Delivered researcher-grade scan inspection, per-page transcription strategy auditing, and in-app human-in-the-loop (HITL) uncertain-passage review (`@PM` -> `@Arch` -> `@Eng` -> `@Des` -> `@QA`).

| Area | Architectural Fix | Test Proof |
| :--- | :--- | :--- |
| **Native 1:1 Scan & Full-Res Tab** | Added `GET /jobs/{job_id}/pages/{page_num}/image` (`app/api/server.py`, `app/services/job_audit.py`) and **PDF / Native 1:1 / Full-Res** controls in `DiffViewer.tsx`. | `tests/test_researcher_audit_and_review.py::test_get_native_page_image_and_audit_trail` |
| **Transcription Strategy Audit** | Recorded `transcription_audit` (`strategy`, `column_count`, `crop_count`, `truncation_fallback`) and exposed `GET /jobs/{job_id}/audit` + compact audit badge in `DiffViewer.tsx`. | `tests/test_researcher_audit_and_review.py::test_get_native_page_image_and_audit_trail` |
| **HITL Passage Review UI & Export** | Added `GET /jobs/{job_id}/review`, `POST /jobs/{job_id}/review/decisions`, and `PassageReviewPanel.tsx` supporting `accept`, `reject`, `defer`, `mark_ambiguous`, and `replace_selection` with SHA-256 verification. | `tests/test_researcher_audit_and_review.py::test_hitl_review_extracts_uncertain_passages_and_saves_decisions`, `test_review_decisions_rejects_stale_review_sha` |

### Verification Outputs (Phases 30 & 31)
```text
C:/Python314/python.exe -m pytest -q tests/             -> 260 passed, 57 warnings, 19 subtests passed
npm --prefix frontend test                              -> 19 passed across 6 test files
npm --prefix frontend run lint                          -> 0 errors, 0 warnings
npm --prefix frontend run build                         -> built in 11.89s (0 errors)
```

---

## Phase 32: Scan Quality Warnings, Slice Overlays & Direct Editability (2026-11-30)

Closed the silent low-resolution hallucination gap surfaced on the 7-column Salt Lake Herald scan and added slice visualization + direct in-browser page editing (`@PM` -> `@Arch` -> `@Eng` -> `@Des` -> `@QA`).

| Area | Architectural Fix | Test Proof |
| :--- | :--- | :--- |
| **Scan Quality & Auto-Flagging** | Added `assess_scan_quality` (`px_per_column < 900` / Laplacian sharpness) in `app/services/broadsheet_live.py` and auto-flagged `low_resolution`, `blurry`, and `join_warnings` in `app/services/job_audit.py`. | `tests/test_phase32_quality_slices_and_edits.py::test_assess_scan_quality_flags_low_resolution_per_column`, `test_review_auto_flags_low_res_and_direct_edits_update_reviewed_transcript` |
| **Slice Boxes & Strategy Symbol** | Recorded `crop_boxes` in `transcription_audit`, added compressed `NC·7c·14s` / `WP·2c` provenance popover and **Slices** SVG overlay in `DiffViewer.tsx`. | `tests/test_phase32_quality_slices_and_edits.py::test_broadsheet_column_ocr_records_crop_boxes_and_scan_quality` |
| **Direct Page Editability** | Added `POST /jobs/{job_id}/review/edits` (`apply_page_edit`) and **Edit Page** mode in `DiffViewer.tsx`. | `tests/test_phase32_quality_slices_and_edits.py::test_review_auto_flags_low_res_and_direct_edits_update_reviewed_transcript` |

### Verification Outputs (Phase 32)
```text
C:/Python314/python.exe -m pytest -q tests/             -> 263 passed, 57 warnings, 19 subtests passed
npm --prefix frontend test                              -> 19 passed across 6 test files
npm --prefix frontend run lint                          -> 0 errors, 0 warnings
npm --prefix frontend run build                         -> built in 9.97s (0 errors)
```


