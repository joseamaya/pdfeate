import asyncio
import io
import time
import zipfile
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.services.jobs import JobStore, jobs

FIXTURE = Path(__file__).parent / "fixtures" / "sample.pdf"


def _pdf() -> bytes:
    return FIXTURE.read_bytes()


@pytest.fixture(autouse=True)
def _reset_jobs():
    jobs.reset()
    yield
    jobs.reset()


async def _wait_for_job(
    client: AsyncClient, job_id: str, timeout: float = 5.0
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = await client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        data = response.json()
        if data["status"] in {"done", "error"}:
            return data
        await asyncio.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish in time")


@pytest.mark.asyncio
async def test_convert_job_returns_results(client: AsyncClient):
    response = await client.post(
        "/api/jobs",
        data={"operation": "convert"},
        files=[("files", ("sample.pdf", _pdf(), "application/pdf"))],
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    result = await _wait_for_job(client, job_id)

    assert result["status"] == "done"
    assert result["progress"] == 100
    assert result["stage"] == "completado"
    first = result["result"]["results"][0]
    assert first["page_count"] == 3

    download = await client.get(f"/api/download/{first['id']}")
    assert download.status_code == 200
    with zipfile.ZipFile(io.BytesIO(download.content)) as zf:
        assert len(zf.namelist()) == 3


@pytest.mark.asyncio
async def test_merge_job_returns_single_pdf(client: AsyncClient):
    response = await client.post(
        "/api/jobs",
        data={"operation": "merge"},
        files=[
            ("files", ("a.pdf", _pdf(), "application/pdf")),
            ("files", ("b.pdf", _pdf(), "application/pdf")),
        ],
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    result = await _wait_for_job(client, job_id)

    assert result["status"] == "done"
    merged = result["result"]["result"]
    assert merged["page_count"] == 6
    download = await client.get(f"/api/download-pdf/{merged['id']}")
    assert download.status_code == 200


@pytest.mark.asyncio
async def test_split_job_returns_zip(client: AsyncClient):
    response = await client.post(
        "/api/jobs",
        data={"operation": "split", "mode": "ranges", "ranges": "1-2,3"},
        files=[("file", ("sample.pdf", _pdf(), "application/pdf"))],
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    result = await _wait_for_job(client, job_id)

    assert result["status"] == "done"
    split = result["result"]["result"]
    assert split["page_count"] == 3
    download = await client.get(f"/api/download/{split['id']}")
    with zipfile.ZipFile(io.BytesIO(download.content)) as zf:
        assert len(zf.namelist()) == 2


@pytest.mark.asyncio
async def test_compress_job_returns_pdf(client: AsyncClient):
    response = await client.post(
        "/api/jobs",
        data={"operation": "compress", "quality": "60"},
        files=[("file", ("sample.pdf", _pdf(), "application/pdf"))],
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    result = await _wait_for_job(client, job_id)

    assert result["status"] == "done"
    compressed = result["result"]["result"]
    download = await client.get(f"/api/download-pdf/{compressed['id']}")
    assert download.status_code == 200


@pytest.mark.asyncio
async def test_job_rejects_unknown_operation_and_bad_id(client: AsyncClient):
    unsupported = await client.post(
        "/api/jobs", data={"operation": "nope"}, files=[]
    )
    assert unsupported.status_code == 400

    assert (await client.get("/api/jobs/not-an-id")).status_code == 404
    assert (
        await client.get("/api/jobs/" + "0" * 32)
    ).status_code == 404


def test_job_store_transitions_and_limits():
    now = [1000.0]
    store = JobStore(ttl_seconds=10, max_jobs=2, clock=lambda: now[0])

    first = store.create("convert")
    store.create("merge")
    third = store.create("split")

    # Hard cap evicts the oldest entry.
    assert store.get_snapshot(first.id) is None
    assert store.get_snapshot(third.id) is not None

    store.set_stage(third.id, "procesando", 55)
    snapshot = store.get_snapshot(third.id)
    assert snapshot["status"] == "running"
    assert snapshot["progress"] == 55

    store.finish(third.id, {"results": []})
    snapshot = store.get_snapshot(third.id)
    assert snapshot["status"] == "done"
    assert snapshot["progress"] == 100

    # A late failure cannot overwrite a finished job.
    store.fail(third.id, "boom")
    assert store.get_snapshot(third.id)["status"] == "done"

    now[0] += 20
    assert store.get_snapshot(third.id) is None
