import asyncio
import json
from unittest.mock import patch


def test_render_failure_status_exposes_missing_source_pages():
    from app.api import server

    job_id = '646cabc1-a9b3-4a75-b51e-92835d831bbe'
    message = 'PDF rendering was incomplete or inconsistent. OCR was not started. PDF pages: 11, 12.'
    cache = {f'cache:{job_id}:status': b'failed', f'cache:{job_id}:error': message.encode()}
    with patch.object(server.redis_client, 'get', side_effect=cache.get):
        payload = server._build_status_payload(job_id)
    assert payload['status'] == 'failed'
    assert payload['message'] == message


def test_partial_status_reports_missing_pages_and_retains_markdown(tmp_path, monkeypatch):
    from app.api import server

    job_id = '646cabc1-a9b3-4a75-b51e-92835d831bbe'
    output = tmp_path / job_id / 'output'
    output.mkdir(parents=True)
    (output / 'full_extracted_content.md').write_text('Readable pages 3 and 4', encoding='utf-8')
    monkeypatch.setattr(server.config, 'WORKSPACES_DIR', str(tmp_path))
    message = '2 of 4 pages failed during extraction and were skipped. PDF pages: 1, 2.'
    cache = {f'cache:{job_id}:status': b'partial_failure', f'cache:{job_id}:error': message.encode()}
    with patch.object(server.redis_client, 'get', side_effect=cache.get):
        payload = server._build_status_payload(job_id)
    assert payload['status'] == 'partial_failure'
    assert payload['progress'] == 100
    assert payload['message'] == message
    assert payload['markdown'] == 'Readable pages 3 and 4'

    async def collect():
        response = await server.stream_job_status(job_id)
        return [chunk async for chunk in response.body_iterator]

    with patch.object(server.redis_client, 'get', side_effect=cache.get):
        events = asyncio.run(asyncio.wait_for(collect(), timeout=2))
    assert len(events) == 1
    assert isinstance(events[0], str)
    assert json.loads(events[0].removeprefix('data: '))['message'] == message
