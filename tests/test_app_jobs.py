"""GUI-1 job model tests (no real long-running jobs in this milestone)."""

from __future__ import annotations

import pytest

from vouchreel.app.errors import NotFoundError
from vouchreel.app.jobs import JobManager, JobState


def test_job_lifecycle_progress_and_result():
    manager = JobManager()
    job = manager.create("render", "Render walkthrough")
    assert job.state is JobState.PENDING
    assert job.progress == 0.0
    assert job.cancellable is True

    manager.start(job.id)
    assert job.state is JobState.RUNNING
    assert job.started_at is not None

    manager.progress(job.id, 0.4, "Capturing")
    assert job.progress == 0.4
    assert job.message == "Capturing"

    manager.progress(job.id, 5)
    assert job.progress == 1.0

    manager.succeed(job.id, "Done")
    assert job.state is JobState.SUCCEEDED
    assert job.finished_at is not None
    assert job.to_dict()["state"] == "succeeded"


def test_job_failure_records_error_and_blocks_further_updates():
    manager = JobManager()
    job = manager.create("verify", "Verify workflow")
    manager.start(job.id)
    manager.fail(job.id, {"code": "capture_failed", "message": "Browser closed"})
    assert job.state is JobState.FAILED
    assert job.error == {"code": "capture_failed", "message": "Browser closed"}
    with pytest.raises(ValueError):
        manager.progress(job.id, 0.5)


def test_job_cancellation_request_and_terminal_state():
    manager = JobManager()
    pending = manager.create("record", "Record session")
    manager.request_cancel(pending.id)
    assert pending.state is JobState.CANCELLED
    assert pending.cancel_requested is True

    running = manager.create("record", "Record session")
    manager.start(running.id)
    manager.request_cancel(running.id)
    assert manager.is_cancel_requested(running.id)
    assert running.state is JobState.RUNNING  # cooperative cancellation
    manager.cancel(running.id)
    assert running.state is JobState.CANCELLED

    locked = manager.create("render", "Render", cancellable=False)
    with pytest.raises(ValueError):
        manager.request_cancel(locked.id)


def test_job_listing_and_unknown_ids():
    manager = JobManager()
    first = manager.create("render")
    second = manager.create("record", " ")
    assert [job.id for job in manager.list()] == [first.id, second.id]
    assert second.title == "record"
    with pytest.raises(NotFoundError):
        manager.get("does-not-exist")
    with pytest.raises(ValueError):
        manager.progress(first.id, "not-a-number")  # type: ignore[arg-type]
