"""Verification runs and report read model for the desktop GUI (GUI-04.1).

This service is a thin adapter over the existing engine: execution delegates
to ``vouchreel.cli.verify_project`` (which itself drives
``PlaywrightCapture(verification=True)`` and the pure report builder in
``vouchreel.verification``), and retrieval only reads back the
``verification-report.json`` such a run wrote. No verification logic lives
here: statuses, reasons and evidence are copied from the report verbatim and
never recomputed or invented.

Run layout (GUI-owned, inside the project folder)::

    <project>/output/verification/
        run-20261231T120000Z-a1b2c3/verification-report.json
        run-.../events.jsonl            (written by the default provider)

A ``verification-report.json`` placed directly in
``output/verification/`` (for example by a CLI run whose output directory
was this folder) is also honoured. Reports written anywhere else — notably
the CLI default ``output/verification`` relative to some other working
directory — are *not* auto-discovered; the workspace says so explicitly.

Execution runs on a daemon worker thread tracked by ``JobManager`` so the
loopback API stays responsive. Cancellation is deliberately not offered:
``verify_project`` has no cooperative cancel hook mid-capture, so claiming
one would be a fabricated capability.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import uuid
from typing import Any, Callable

from ..verification import REPORT_STATUSES, _project_hash
from .errors import AppError, ConflictError
from .file_policy import (
    PathPolicyError,
    is_filesystem_link,
    resolve_contained_directory,
)
from .jobs import TERMINAL_STATES, JobManager
from .projects import ProjectService

REPORT_FILENAME = "verification-report.json"
RUNS_DIRECTORY = "output/verification"
_JOB_KIND = "verification"
_FAILURE_MESSAGE = (
    "Verification could not be completed and no report was produced. "
    "Check the project settings (starting URL, browser) and try again."
)


def _default_runner(project_path: Path, output_dir: Path) -> dict:
    """Run the existing standalone verification entry point.

    Imported lazily: ``vouchreel.cli`` pulls in the browser/render stack,
    which merely starting the GUI service must not require.
    """
    from ..cli import verify_project

    return verify_project(project_path, output_dir, source=project_path)


class VerificationService:
    """Start verification runs for the open project and serve the latest report."""

    def __init__(
        self,
        projects: ProjectService,
        jobs: JobManager,
        *,
        runner: Callable[[Path, Path], dict] | None = None,
    ) -> None:
        self._projects = projects
        self._jobs = jobs
        self._runner = runner or _default_runner
        self._lock = threading.Lock()
        self._active_projects: dict[str, Path] = {}

    # ------------------------------------------------------------------
    # Report retrieval
    # ------------------------------------------------------------------

    def latest(self) -> dict[str, Any]:
        """Return the newest GUI/CLI-honoured report for the open project.

        The active verification job is project-scoped: only a job whose
        captured project path matches the current session is reported as
        active. A job belonging to another project is not attributed here.
        """
        with self._lock:
            session = self._projects.require_current()
            project_dir = session.path.parent
            active_job = None
            active = self._active_job()
            if active is not None and self._active_projects.get(active.id) == session.path:
                active_job = active.to_dict()
            found = self._find_latest(project_dir)
            if found is None:
                return {
                    "available": False,
                    "runId": None,
                    "reportPath": None,
                    "matchesCurrentProject": None,
                    "report": None,
                    "activeJob": active_job,
                }
            report_path, run_id = found
            report = self._read_report(report_path)
            report_sha = None
            project_field = report.get("project")
            if isinstance(project_field, dict):
                value = project_field.get("sha256")
                report_sha = value if isinstance(value, str) else None
            matches = (
                report_sha is not None
                and report_sha == _project_hash(session.project)
            )
            relative = report_path.relative_to(project_dir.resolve()).as_posix()
            return {
                "available": True,
                "runId": run_id,
                "reportPath": relative,
                "matchesCurrentProject": matches,
                "report": report,
                "activeJob": active_job,
            }

    @staticmethod
    def _find_latest(project_dir: Path) -> tuple[Path, str] | None:
        try:
            base = resolve_contained_directory(
                project_dir,
                RUNS_DIRECTORY,
                label="verification output folder",
                create=False,
            )
        except PathPolicyError:
            return None
        if base is None:
            return None
        candidates: list[Path] = []
        direct = base / REPORT_FILENAME
        if not is_filesystem_link(direct) and direct.is_file():
            candidates.append(direct)
        try:
            children = list(base.iterdir())
        except OSError:
            return None
        for child in children:
            if is_filesystem_link(child) or not child.is_dir():
                continue
            report = child / REPORT_FILENAME
            if not is_filesystem_link(report) and report.is_file():
                candidates.append(report)
        if not candidates:
            return None
        try:
            latest = max(candidates, key=lambda p: p.stat().st_mtime)
            resolved = latest.resolve()
            resolved.relative_to(project_dir.resolve())
        except (OSError, ValueError):
            return None
        parent = resolved.parent
        run_id = "output/verification" if parent == base else parent.name
        return resolved, run_id

    @staticmethod
    def _read_report(path: Path) -> dict[str, Any]:
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise AppError(
                "the latest verification report could not be read",
                code="verification_report_invalid",
                status=500,
            ) from error
        summary = report.get("summary") if isinstance(report, dict) else None
        if (
            not isinstance(report, dict)
            or report.get("schema") != 1
            or not isinstance(summary, dict)
            or summary.get("status") not in REPORT_STATUSES
            or not isinstance(report.get("steps"), list)
        ):
            raise AppError(
                "the latest verification report is not a recognised "
                "Vouchreel verification report",
                code="verification_report_invalid",
                status=500,
            )
        return report

    # ------------------------------------------------------------------
    # Run execution
    # ------------------------------------------------------------------

    def start_run(self) -> dict[str, Any]:
        """Start a verification run for the saved project file, as a job."""
        with self._lock:
            session = self._projects.require_current()
            if self._active_job() is not None:
                raise ConflictError(
                    "a verification run is already in progress",
                    code="verification_already_running",
                )
            project_path = session.path
            run_dir = self._allocate_run_dir(project_path.parent)
            job = self._jobs.create(
                _JOB_KIND, "Workflow verification", cancellable=False
            )
            self._active_projects[job.id] = project_path
            thread = threading.Thread(
                target=self._execute,
                args=(job.id, project_path, run_dir),
                daemon=True,
                name="vouchreel-verification",
            )
            thread.start()
            return job.to_dict()

    def _active_job(self):
        for job in self._jobs.list():
            if job.kind == _JOB_KIND and job.state not in TERMINAL_STATES:
                return job
        return None

    @staticmethod
    def _allocate_run_dir(project_dir: Path) -> Path:
        """Create a fresh, empty run directory (``verify_project`` requires one)."""
        try:
            base = resolve_contained_directory(
                project_dir,
                RUNS_DIRECTORY,
                label="verification output folder",
                create=True,
            )
        except PathPolicyError as error:
            raise AppError(
                error.message,
                code="verification_output_error",
                status=500,
            ) from error
        if base is None:  # pragma: no cover - create=True guarantees a path
            raise AppError(
                "the verification output folder could not be created",
                code="verification_output_error",
                status=500,
            )
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        for _ in range(100):
            candidate = base / f"run-{stamp}-{uuid.uuid4().hex[:6]}"
            try:
                candidate.mkdir()
                return candidate
            except FileExistsError:
                continue
            except OSError as error:
                raise AppError(
                    "the verification output folder could not be created",
                    code="verification_output_error",
                    status=500,
                ) from error
        raise AppError(
            "a fresh verification output folder could not be allocated",
            code="verification_output_error",
            status=500,
        )

    def _execute(self, job_id: str, project_path: Path, run_dir: Path) -> None:
        # A worker thread: the browser (default provider) runs here while the
        # API keeps serving job polls. The project is reloaded from the saved
        # file by verify_project itself, so unsaved drafts are never run.
        self._jobs.start(job_id)
        try:
            report = self._runner(project_path, run_dir)
        except Exception as error:  # defensive boundary: never leak internals
            print(f"[vouchreel] verification run failed: {type(error).__name__}", flush=True)
            self._jobs.fail(
                job_id,
                error={"code": "verification_failed", "message": _FAILURE_MESSAGE},
                message=_FAILURE_MESSAGE,
            )
            return
        status = None
        if isinstance(report, dict):
            summary = report.get("summary")
            if isinstance(summary, dict) and isinstance(summary.get("status"), str):
                status = summary["status"]
        message = (
            f"Verification finished: {status}." if status
            else "Verification finished."
        )
        self._jobs.succeed(job_id, message)
