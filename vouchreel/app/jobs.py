"""Lightweight job model for future long-running GUI operations.

GUI-1 introduces the model only. Recording, narration and rendering jobs are
not implemented in this milestone. The model is thread-safe and independent
of any HTTP or frontend detail so it can back future workers and the local
API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import threading
import uuid
from typing import Any

from .errors import NotFoundError


class JobState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATES = frozenset(
    {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Job:
    """One tracked background operation."""

    id: str
    kind: str
    title: str
    state: JobState = JobState.PENDING
    progress: float = 0.0
    message: str = ""
    error: dict[str, Any] | None = None
    created_at: str = field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    cancellable: bool = True
    cancel_requested: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "state": self.state.value,
            "progress": self.progress,
            "message": self.message,
            "error": self.error,
            "createdAt": self.created_at,
            "startedAt": self.started_at,
            "finishedAt": self.finished_at,
            "cancellable": self.cancellable,
            "cancelRequested": self.cancel_requested,
        }


class JobManager:
    """In-memory, thread-safe job registry.

    Progress is a 0..1 float. Cancellation is a cooperative request: the
    manager records the request and a future worker checks
    :meth:`is_cancel_requested`. No worker implementation exists in GUI-1.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []

    def create(self, kind: str, title: str = "", *, cancellable: bool = True) -> Job:
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError("job kind must be a non-empty string")
        job = Job(
            id=str(uuid.uuid4()),
            kind=kind.strip(),
            title=title.strip() or kind.strip(),
            cancellable=cancellable,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"job not found: {job_id}", code="job_not_found")
        return job

    def list(self) -> list[Job]:
        with self._lock:
            return [self._jobs[job_id] for job_id in self._order]

    def start(self, job_id: str) -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL_STATES:
                raise ValueError(f"job {job_id} is already {job.state.value}")
            job.state = JobState.RUNNING
            job.started_at = _now()
            job.message = job.message or "Started"
        return job

    def progress(self, job_id: str, value: float, message: str | None = None) -> Job:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError("progress must be a number between 0 and 1")
        clamped = max(0.0, min(1.0, float(value)))
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL_STATES:
                raise ValueError(f"job {job_id} is already {job.state.value}")
            job.progress = clamped
            if message is not None:
                job.message = str(message)
        return job

    def succeed(self, job_id: str, message: str = "Completed") -> Job:
        return self._finish(job_id, JobState.SUCCEEDED, message)

    def fail(self, job_id: str, error: dict[str, Any] | None = None,
             message: str = "Failed") -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL_STATES:
                raise ValueError(f"job {job_id} is already {job.state.value}")
            job.state = JobState.FAILED
            job.finished_at = _now()
            job.message = message
            job.error = error or {"code": "job_failed", "message": message}
        return job

    def request_cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL_STATES:
                raise ValueError(f"job {job_id} is already {job.state.value}")
            if not job.cancellable:
                raise ValueError(f"job {job_id} is not cancellable")
            job.cancel_requested = True
            if job.state is JobState.PENDING:
                job.state = JobState.CANCELLED
                job.finished_at = _now()
                job.message = "Cancelled before start"
        return job

    def is_cancel_requested(self, job_id: str) -> bool:
        return self.get(job_id).cancel_requested

    def cancel(self, job_id: str, message: str = "Cancelled") -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL_STATES:
                raise ValueError(f"job {job_id} is already {job.state.value}")
            job.state = JobState.CANCELLED
            job.finished_at = _now()
            job.message = message
            job.cancel_requested = True
        return job

    def _finish(self, job_id: str, state: JobState, message: str) -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL_STATES:
                raise ValueError(f"job {job_id} is already {job.state.value}")
            job.state = state
            job.finished_at = _now()
            job.message = message
            job.progress = 1.0
        return job
