"""
tests/test_ocr_page_task_contract.py

Contract between the Celery page task and the OCR service.

Regression (2026-11-03): commit 4bebf0b changed ocr_page_task to call
process_single_image(img, in_dir, out_dir), but the service takes ONE args
tuple. Every page raised TypeError, was retried for ~3.5 minutes, and the job
was still reported "completed" with empty markdown. Existing tests mocked
process_single_image without a spec, so any call signature passed.

Coverage:
  - ocr_page_task calls the real process_single_image signature
    (autospec enforces it), passing (filename, total, index, in, out, job_id)
"""

import uuid
from unittest.mock import MagicMock, call, patch

from app.db import database
from app.db.models import JobModel
from app.workers.celery_worker import ocr_page_task, stitch_markdown_task


def test_ocr_page_task_calls_process_single_image_with_args_tuple(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    for n in (1, 2, 3):
        (images / f"page_{n:03d}.png").write_bytes(b"png")
    out_dir = tmp_path / "ocr_json"

    with patch("app.workers.celery_worker.batch_ocr.process_single_image", autospec=True) as mock_proc, \
         patch("app.workers.celery_worker.redis.Redis.from_url", return_value=MagicMock()):
        result = ocr_page_task("job-123", "page_002.png", str(images), str(out_dir))

    assert result == "page_002.png"
    mock_proc.assert_called_once_with(("page_002.png", 3, 1, str(images), str(out_dir), "job-123"))


def _seed_job(job_id: str, total_pages: int) -> None:
    with database.get_db_context() as db:
        db.add(JobModel(id=job_id, status="queued", file_hash=f"hash-{job_id}", original_filename="scan.pdf",
                        file_size=1000, total_pages=total_pages, processed_pages=0, model_name="m",
                        upload_time=1.0))


def _run_stitch(job_id: str, results, tmp_path, expected_images=None):
    redis_mock = MagicMock()
    with patch("app.workers.celery_worker.stitch_to_markdown.stitch_markdown"), \
         patch("app.workers.celery_worker.redis.Redis.from_url", return_value=redis_mock):
        stitch_markdown_task(results, job_id, str(tmp_path / "ocr_json"), str(tmp_path / "out"),
                             str(tmp_path / "metadata.json"), f"hash-{job_id}",
                             **({"expected_images": expected_images} if expected_images is not None else {}))
    with database.get_db_context() as db:
        job = db.get(JobModel, job_id)
        return job.status, job.processed_pages, job.error_message, redis_mock


def test_job_with_zero_successful_pages_is_failed_not_completed(tmp_path):
    job_id = str(uuid.uuid4())
    _seed_job(job_id, total_pages=9)

    status, processed, error, redis_mock = _run_stitch(job_id, [None] * 9, tmp_path)

    assert status == "failed"
    assert processed == 0
    assert error and "9" in error
    assert call(f"cache:{job_id}:status", "failed") in redis_mock.set.call_args_list
    # An empty result must not be cached against the file hash, or re-uploads return it.
    assert not any(c.args[0] == f"cache:hash-{job_id}" for c in redis_mock.set.call_args_list)


def test_partial_success_completes_with_accurate_page_count(tmp_path):
    job_id = str(uuid.uuid4())
    _seed_job(job_id, total_pages=3)

    status, processed, _, redis_mock = _run_stitch(job_id, ["page_001.png", None, "page_003.png"], tmp_path)

    assert status == "partial_failure"
    assert processed == 2
    assert call(f"cache:{job_id}:status", "partial_failure") in redis_mock.set.call_args_list


def test_partial_success_identifies_missing_source_pages(tmp_path):
    job_id = str(uuid.uuid4())
    _seed_job(job_id, total_pages=4)
    status, processed, error, cache = _run_stitch(
        job_id, [None, None, "page_003.png", "page_004.png"], tmp_path,
        ["page_002.png", "page_001.png", "page_003.png", "page_004.png"])
    assert status == "partial_failure"
    assert processed == 2
    assert error == "2 of 4 pages failed during extraction and were skipped. PDF pages: 1, 2."
    assert call(f"cache:{job_id}:error", error) in cache.set.call_args_list


def test_render_gap_fails_before_dispatch_and_reports_source_pages(tmp_path):
    import pytest
    from app.workers import celery_worker as worker

    job_id = str(uuid.uuid4())
    _seed_job(job_id, total_pages=12)
    source = tmp_path / 'scan.pdf'
    source.touch()
    info = {'Pages': 12, **{f'Page {n} size': '612 x 792 pts' for n in range(1, 13)}}
    cache = MagicMock()

    def render_chunk(path, output, start, end, poppler):
        if start == 11:
            raise TimeoutError('render timeout')
        return [f'{output}/page_{n:03d}.png' for n in range(start, end + 1)]

    with patch.object(worker.config, 'WORKSPACES_DIR', str(tmp_path)), \
         patch.object(worker.convert_pdf, 'pdfinfo_from_path', return_value=info), \
         patch.object(worker.convert_pdf, 'process_pdf_chunk', side_effect=render_chunk), \
         patch.object(worker.redis.Redis, 'from_url', return_value=cache), \
         patch.object(worker, 'chord') as dispatch:
        with pytest.raises(RuntimeError, match=r'PDF pages: 11, 12\.'):
            worker.run_ocr_pipeline(job_id, str(source))
        dispatch.assert_not_called()

    with database.get_db_context() as db:
        job = db.get(JobModel, job_id)
        assert job is not None
        assert job.status == 'failed'
        assert 'PDF pages: 11, 12.' in job.error_message
        assert job.total_pages == 12
        assert job.processed_pages == 0
        assert call(f'cache:{job_id}:error', job.error_message) in cache.set.call_args_list


# ---------------------------------------------------------------------------
# Retry policy: only transient errors are retried
# ---------------------------------------------------------------------------
# A programming error (TypeError etc.) fails identically on every attempt, so
# retrying it only delays the job (~3.5 min for the 4bebf0b regression).

import pytest  # noqa: E402


def _call_page_task(tmp_path, error):
    images = tmp_path / "images"
    images.mkdir(exist_ok=True)
    (images / "page_001.png").write_bytes(b"png")
    redis_mock = MagicMock()
    with patch("app.workers.celery_worker.batch_ocr.process_single_image", side_effect=error), \
         patch("app.workers.celery_worker.redis.Redis.from_url", return_value=redis_mock), \
         patch.object(ocr_page_task, "retry", side_effect=RuntimeError("retry scheduled")) as mock_retry:
        try:
            result = ocr_page_task("job-retry", "page_001.png", str(images), str(tmp_path / "out"))
        except RuntimeError as exc:
            result = exc
    return result, mock_retry, redis_mock


@pytest.mark.parametrize("error", [TypeError("bad call"), AttributeError("x"), NameError("y"),
                                   ImportError("z"), KeyError("k")])
def test_permanent_errors_skip_page_without_retry(tmp_path, error):
    result, mock_retry, redis_mock = _call_page_task(tmp_path, error)
    assert result is None
    mock_retry.assert_not_called()
    redis_mock.incr.assert_called_once_with("cache:job-retry:completed_pages")


@pytest.mark.parametrize("error", [ConnectionError("reset"), TimeoutError("slow"), RuntimeError("503")])
def test_transient_errors_are_retried(tmp_path, error):
    result, mock_retry, _ = _call_page_task(tmp_path, error)
    assert isinstance(result, RuntimeError) and str(result) == "retry scheduled"
    mock_retry.assert_called_once()
