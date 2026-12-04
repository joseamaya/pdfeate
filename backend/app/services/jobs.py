import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from app.config import JOB_TTL_SECONDS, MAX_JOBS

TERMINAL_STATUSES = {"done", "error"}
ACTIVE_STATUSES = {"queued", "running"}


class JobCapacityError(RuntimeError):
    """Raised when every tracked job is still active."""


@dataclass
class Job:
    id: str
    kind: str
    status: str = "queued"
    stage: str = "en cola"
    progress: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    updated_at: float = field(default_factory=time.monotonic)


class JobStore:
    """In-process job registry (single uvicorn worker).

    Expired and excess jobs are evicted opportunistically, but only terminal
    jobs are evicted or swept: a running job must never disappear while its
    client is polling for the result.
    """

    def __init__(
        self,
        ttl_seconds: int = JOB_TTL_SECONDS,
        max_jobs: int = MAX_JOBS,
        clock=time.monotonic,
    ):
        self.ttl_seconds = ttl_seconds
        self.max_jobs = max_jobs
        self._clock = clock
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def create(self, kind: str) -> Job:
        now = self._clock()
        with self._lock:
            self._sweep_locked(now)
            if len(self._jobs) >= self.max_jobs:
                self._evict_locked()
            job = Job(id=uuid.uuid4().hex, kind=kind, created_at=now, updated_at=now)
            self._jobs[job.id] = job
            return job

    def set_stage(self, job_id: str, stage: str, progress: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return
            job.status = "running"
            job.stage = stage
            job.progress = max(0, min(100, progress))
            job.updated_at = self._clock()

    def finish(self, job_id: str, result: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = "done"
            job.stage = "completado"
            job.progress = 100
            job.result = result
            job.updated_at = self._clock()

    def fail(self, job_id: str, error: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return
            job.status = "error"
            job.stage = "error"
            job.error = error
            job.updated_at = self._clock()

    def get_snapshot(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._sweep_locked(self._clock())
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {
                "id": job.id,
                "status": job.status,
                "stage": job.stage,
                "progress": job.progress,
                "result": job.result,
                "error": job.error,
            }

    def sweep(self, now: float | None = None) -> int:
        with self._lock:
            return self._sweep_locked(now if now is not None else self._clock())

    def _sweep_locked(self, now: float) -> int:
        cutoff = now - self.ttl_seconds
        stale = [
            job_id
            for job_id, job in self._jobs.items()
            if job.status not in ACTIVE_STATUSES and job.updated_at < cutoff
        ]
        for job_id in stale:
            self._jobs.pop(job_id, None)
        return len(stale)

    def _evict_locked(self) -> None:
        for job_id, job in self._jobs.items():
            if job.status in TERMINAL_STATUSES:
                self._jobs.pop(job_id, None)
                return
        for job_id, job in self._jobs.items():
            if job.status == "queued":
                self._jobs.pop(job_id, None)
                return
        raise JobCapacityError("No hay capacidad para más trabajos en curso.")

    def reset(self) -> None:
        with self._lock:
            self._jobs.clear()


jobs = JobStore()
