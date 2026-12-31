"""Render runs and latest-run read model for the desktop GUI (GUI-05.1).

This service is a thin adapter over the existing engine: execution delegates
to ``vouchreel.cli.render_project`` (which preserves managed narration
preflight, Playwright capture, FFmpeg rendering and ``validate_output``), and
retrieval reads back the terminal ``render-run.json`` manifest written here.
No rendering or validation logic lives in this module: output facts are copied
from the engine's validated evidence and never recomputed or invented.

Run layout (GUI-owned, inside the project folder)::

    <project>/output/render/
        run-20261231T120000Z-a1b2c3/render-run.json
        run-20261231T120000Z-a1b2c3/report.json          (CLI-compatible evidence)
        run-20261231T120000Z-a1b2c3/walkthrough.mp4
        ...

Every render receives a fresh, empty run directory; previous runs are never
reused or overwritten. A run directory without a terminal manifest (for
example after the app was closed mid-render) is reported as ``incomplete`` and
never as a successful render.

Execution runs on a daemon worker thread tracked by ``JobManager`` so the
loopback API stays responsive. Cancellation is not offered: ``render_project``
has no cooperative cancel hook, so jobs are created with ``cancellable=False``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import threading
from typing import Any, Callable
import uuid

from ..config import load_project
from ..verification import _project_hash
from .errors import AppError, ConflictError, NotFoundError, ValidationError
from .jobs import TERMINAL_STATES, JobManager
from .persistence import atomic_write_text
from .projects import ProjectService

MANIFEST_FILENAME = "render-run.json"
REPORT_FILENAME = "report.json"
OUTPUT_FILENAME = "walkthrough.mp4"
RUNS_DIRECTORY = "output/render"
MANIFEST_SCHEMA = 1
_JOB_KIND = "render"
_FAILURE_MESSAGE = (
    "Render could not be completed and no validated output was produced. "
    "Check the browser and FFmpeg setup and try again."
)
_NARRATION_FAILURE_MESSAGE = (
    "Managed narration is not ready for rendering. Review the narration script "
    "and approval state, then try again."
)
_PROJECT_CHANGED_MESSAGE = (
    "The saved project changed or became unavailable before the render started. "
    "Start a new render to use the latest saved project."
)
# Terminal failed manifests are read back through the API; only error payloads
# this service can actually produce are accepted so an altered manifest cannot
# inject arbitrary text or filesystem details into a response.
_SAFE_FAILED_ERRORS = {
    "render_failed": frozenset({_FAILURE_MESSAGE, _PROJECT_CHANGED_MESSAGE}),
    "render_preflight_failed": frozenset({_NARRATION_FAILURE_MESSAGE}),
}


class _ProjectChangedError(RuntimeError):
    """The saved project no longer matches the document hashed at start."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _saved_project_hash(project_path: Path) -> str:
    """Hash the project loaded from the saved YAML file, never the session view."""
    try:
        if not project_path.is_file():
            raise NotFoundError(
                "the saved project file was not found", code="project_not_found"
            )
        project = load_project(project_path)
    except AppError:
        raise
    except FileNotFoundError as error:
        raise NotFoundError(
            "the saved project file was not found", code="project_not_found"
        ) from error
    except OSError as error:
        raise NotFoundError(
            "the saved project file could not be read", code="project_read_error"
        ) from error
    except Exception as error:
        raise ValidationError(
            "the saved project file is not a valid Vouchreel configuration",
            code="invalid_project",
        ) from error
    return _project_hash(project)


def _verify_saved_project(project_path: Path, expected_sha256: str) -> None:
    """Refuse to execute if the saved file changed after hashing at start."""
    try:
        current_sha256 = _saved_project_hash(project_path)
    except AppError as error:
        raise _ProjectChangedError from error
    if current_sha256 != expected_sha256:
        raise _ProjectChangedError


def _default_runner(project_path: Path, output_dir: Path) -> dict:
    """Run the existing standalone render pipeline.

    Imported lazily: ``vouchreel.cli`` pulls in the browser/render stack,
    which merely starting the GUI service must not require. The pipeline loads
    the saved project file itself, so unsaved editor state is never rendered.
    """
    from ..cli import render_project

    evidence = render_project(
        project_path, output_dir, write_resolved_project=True
    )
    atomic_write_text(
        output_dir / REPORT_FILENAME,
        json.dumps(evidence, indent=2),
    )
    return evidence


def _failure_details(error: Exception) -> tuple[str, str]:
    """Map a worker exception to a safe, bounded error description."""
    if isinstance(error, _ProjectChangedError):
        return "render_failed", _PROJECT_CHANGED_MESSAGE
    try:
        from ..narration import NarrationError

        if isinstance(error, NarrationError):
            return "render_preflight_failed", _NARRATION_FAILURE_MESSAGE
    except Exception:  # pragma: no cover - import boundary protection
        pass
    return "render_failed", _FAILURE_MESSAGE


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)):
        return None
    return value


def _optional_count(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("render evidence count is invalid")
    return value


def _validate_audio(audio: Any) -> dict[str, str] | None:
    if audio is None:
        return None
    if not isinstance(audio, dict):
        raise ValueError("render evidence audio facts are invalid")
    codec = audio.get("codec")
    decode = audio.get("decode")
    if not isinstance(codec, str) or not isinstance(decode, str):
        raise ValueError("render evidence audio facts are invalid")
    return {"codec": codec, "decode": decode}


def _normalize_visual(visual: Any) -> dict[str, Any] | None:
    """Fold the CLI's flattened visual evidence into a bounded facts object.

    ``render_project`` exposes ``evidence["visual"]`` as the visual report
    summary flattened next to ``warnings``, ``notes`` and ``report``. Keep the
    same information separated so manifest facts do not mix summary counts
    with diagnostic lists and can be validated strictly on read-back.
    """
    if visual is None:
        return None
    if not isinstance(visual, dict):
        raise ValueError("render evidence visual facts are invalid")
    warnings = visual.get("warnings", [])
    notes = visual.get("notes", [])
    if not isinstance(warnings, list) or not all(
        isinstance(item, str) for item in warnings
    ):
        raise ValueError("render evidence visual warnings are invalid")
    if not isinstance(notes, list) or not all(isinstance(item, str) for item in notes):
        raise ValueError("render evidence visual notes are invalid")
    summary = {
        key: value
        for key, value in visual.items()
        if key not in {"warnings", "notes", "report"}
    }
    return {
        "summary": summary if summary else None,
        "warnings": list(warnings),
        "notes": list(notes),
        "report": "visual-report.json",
    }


def _validate_visual(visual: Any) -> dict[str, Any] | None:
    if visual is None:
        return None
    if not isinstance(visual, dict):
        raise ValueError("manifest visual facts are invalid")
    summary = visual.get("summary")
    if summary is not None and not isinstance(summary, dict):
        raise ValueError("manifest visual summary is invalid")
    warnings = visual.get("warnings", [])
    notes = visual.get("notes", [])
    if not isinstance(warnings, list) or not all(
        isinstance(item, str) for item in warnings
    ):
        raise ValueError("manifest visual warnings are invalid")
    if not isinstance(notes, list) or not all(isinstance(item, str) for item in notes):
        raise ValueError("manifest visual notes are invalid")
    if visual.get("report") != "visual-report.json":
        raise ValueError("manifest visual report reference is invalid")
    return {
        "summary": summary,
        "warnings": list(warnings),
        "notes": list(notes),
        "report": "visual-report.json",
    }


def _normalize_evidence(evidence: Any, run_dir: Path) -> dict[str, Any]:
    """Convert engine evidence into safe camelCase output facts.

    The pipeline only counts as successful when ``validate_output`` passed
    (``decode == "passed"``) and the validated file exists at the expected
    location inside this run's directory. Anything else is treated as a failed
    run; partial or unvalidated files are never reported as output.
    """
    if not isinstance(evidence, dict):
        raise ValueError("render evidence must be a mapping")
    raw_path = evidence.get("path")
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("render evidence has no output path")
    try:
        output_path = Path(raw_path).resolve()
        expected = (run_dir / OUTPUT_FILENAME).resolve()
    except OSError as error:  # pragma: no cover - defensive filesystem boundary
        raise ValueError("render evidence path is invalid") from error
    if output_path != expected or not output_path.is_file():
        raise ValueError("render evidence does not reference a validated output")
    duration = _number(evidence.get("duration_seconds"))
    if duration is None or duration < 0:
        raise ValueError("render evidence duration is invalid")
    resolution = evidence.get("resolution")
    if (
        not isinstance(resolution, (list, tuple))
        or len(resolution) != 2
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
            for value in resolution
        )
    ):
        raise ValueError("render evidence resolution is invalid")
    fps = _number(evidence.get("fps"))
    if fps is None or fps <= 0:
        raise ValueError("render evidence frame rate is invalid")
    if evidence.get("decode") != "passed":
        raise ValueError("render output validation did not pass")
    size = evidence.get("bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ValueError("render evidence size is invalid")
    return {
        "filename": OUTPUT_FILENAME,
        "durationSeconds": duration,
        "resolution": [resolution[0], resolution[1]],
        "fps": fps,
        "decode": "passed",
        "bytes": size,
        "audio": _validate_audio(evidence.get("audio")),
        "stepsPassed": _optional_count(evidence.get("steps_passed")),
        "assertionsPassed": _optional_count(evidence.get("assertions_passed")),
        "visual": _normalize_visual(evidence.get("visual")),
    }


def _validate_output_facts(facts: Any) -> dict[str, Any]:
    """Validate output facts stored in a manifest, copying only known keys."""
    if not isinstance(facts, dict) or facts.get("filename") != OUTPUT_FILENAME:
        raise ValueError("manifest output facts are invalid")
    duration = _number(facts.get("durationSeconds"))
    if duration is None or duration < 0:
        raise ValueError("manifest output duration is invalid")
    resolution = facts.get("resolution")
    if (
        not isinstance(resolution, list)
        or len(resolution) != 2
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
            for value in resolution
        )
    ):
        raise ValueError("manifest output resolution is invalid")
    fps = _number(facts.get("fps"))
    if fps is None or fps <= 0:
        raise ValueError("manifest output frame rate is invalid")
    if facts.get("decode") != "passed":
        raise ValueError("manifest output validation is invalid")
    size = facts.get("bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ValueError("manifest output size is invalid")
    visual = _validate_visual(facts.get("visual"))
    steps = facts.get("stepsPassed")
    if steps is not None and (
        isinstance(steps, bool) or not isinstance(steps, int) or steps < 0
    ):
        raise ValueError("manifest step count is invalid")
    assertions = facts.get("assertionsPassed")
    if assertions is not None and (
        isinstance(assertions, bool)
        or not isinstance(assertions, int)
        or assertions < 0
    ):
        raise ValueError("manifest assertion count is invalid")
    return {
        "filename": OUTPUT_FILENAME,
        "durationSeconds": duration,
        "resolution": [resolution[0], resolution[1]],
        "fps": fps,
        "decode": "passed",
        "bytes": size,
        "audio": _validate_audio(facts.get("audio")),
        "stepsPassed": steps,
        "assertionsPassed": assertions,
        "visual": visual,
    }


def _run_path(run_id: str) -> str:
    return f"{RUNS_DIRECTORY}/{run_id}"


def _manifest_payload(
    *,
    run_id: str,
    job_id: str,
    status: str,
    project_sha256: str,
    created_at: str,
    started_at: str,
    finished_at: str,
    output_path: str | None,
    output: dict[str, Any] | None,
    error: dict[str, str] | None,
) -> dict[str, Any]:
    return {
        "schema": MANIFEST_SCHEMA,
        "runId": run_id,
        "jobId": job_id,
        "status": status,
        "projectSha256": project_sha256,
        "createdAt": created_at,
        "startedAt": started_at,
        "finishedAt": finished_at,
        "outputPath": output_path,
        "output": output,
        "error": error,
    }


def _write_manifest(run_dir: Path, manifest: dict[str, Any]) -> Path:
    """Atomically replace the run's terminal manifest."""
    return atomic_write_text(
        run_dir / MANIFEST_FILENAME,
        json.dumps(manifest, indent=2) + "\n",
    )


def _manifest_invalid() -> AppError:
    return AppError(
        "the latest render metadata is not a recognised Vouchreel render manifest",
        code="render_run_invalid",
        status=500,
    )


def _validate_manifest(manifest: Any, run_id: str) -> dict[str, Any]:
    """Validate a terminal manifest and return the public run read model."""
    run_path = _run_path(run_id)
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise _manifest_invalid()
    if manifest.get("runId") != run_id:
        raise _manifest_invalid()
    status = manifest.get("status")
    if status not in {"succeeded", "failed"}:
        raise _manifest_invalid()
    job_id = manifest.get("jobId")
    if job_id is not None and not isinstance(job_id, str):
        raise _manifest_invalid()
    project_sha = manifest.get("projectSha256")
    if not isinstance(project_sha, str) or not project_sha:
        raise _manifest_invalid()
    created_at = manifest.get("createdAt")
    finished_at = manifest.get("finishedAt")
    started_at = manifest.get("startedAt")
    if not isinstance(created_at, str) or not created_at:
        raise _manifest_invalid()
    if not isinstance(finished_at, str) or not finished_at:
        raise _manifest_invalid()
    if not isinstance(started_at, str) or not started_at:
        raise _manifest_invalid()

    if status == "succeeded":
        output_path = manifest.get("outputPath")
        if output_path != f"{run_path}/{OUTPUT_FILENAME}":
            raise _manifest_invalid()
        if manifest.get("error") is not None:
            raise _manifest_invalid()
        try:
            output = _validate_output_facts(manifest.get("output"))
        except ValueError as error:
            raise _manifest_invalid() from error
        error_payload = None
    else:
        if manifest.get("outputPath") is not None or manifest.get("output") is not None:
            raise _manifest_invalid()
        raw_error = manifest.get("error")
        if not isinstance(raw_error, dict):
            raise _manifest_invalid()
        code = raw_error.get("code")
        message = raw_error.get("message")
        if not isinstance(code, str) or not isinstance(message, str):
            raise _manifest_invalid()
        if message not in _SAFE_FAILED_ERRORS.get(code, ()):
            raise _manifest_invalid()
        output_path = None
        output = None
        error_payload = {"code": code, "message": message}

    return {
        "runId": run_id,
        "runPath": run_path,
        "jobId": job_id,
        "status": status,
        "projectSha256": project_sha,
        "createdAt": created_at,
        "startedAt": started_at,
        "finishedAt": finished_at,
        "outputPath": output_path,
        "output": output,
        "error": error_payload,
    }


def _read_manifest(run_dir: Path, run_id: str) -> dict[str, Any] | None:
    path = run_dir / MANIFEST_FILENAME
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise AppError(
            "the latest render metadata could not be read",
            code="render_run_invalid",
            status=500,
        ) from error
    return _validate_manifest(payload, run_id)


def _incomplete_run(run_id: str) -> dict[str, Any]:
    return {
        "runId": run_id,
        "runPath": _run_path(run_id),
        "jobId": None,
        "status": "incomplete",
        "projectSha256": None,
        "createdAt": None,
        "startedAt": None,
        "finishedAt": None,
        "outputPath": None,
        "output": None,
        "error": None,
    }


class RenderService:
    """Start render runs for the open project and serve the latest run."""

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
    # Latest-run read model
    # ------------------------------------------------------------------

    def latest(self) -> dict[str, Any]:
        """Return the newest run for the open project and any active job."""
        with self._lock:
            session = self._projects.current()
            if session is None:
                raise ConflictError("no project is open", code="no_project")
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
                    "runPath": None,
                    "matchesCurrentProject": None,
                    "run": None,
                    "activeJob": active_job,
                }
            run_dir, run_id = found
            manifest = _read_manifest(run_dir, run_id)
            if manifest is None:
                run = _incomplete_run(run_id)
                matches = None
            else:
                run = manifest
                matches = manifest["projectSha256"] == _saved_project_hash(
                    session.path
                )
            return {
                "available": True,
                "runId": run_id,
                "runPath": _run_path(run_id),
                "matchesCurrentProject": matches,
                "run": run,
                "activeJob": active_job,
            }

    @staticmethod
    def _find_latest(project_dir: Path) -> tuple[Path, str] | None:
        base = project_dir / RUNS_DIRECTORY
        if not base.is_dir():
            return None
        candidates: list[tuple[int, str, Path]] = []
        for child in base.iterdir():
            if child.is_symlink() or not child.is_dir():
                continue
            if not child.name.startswith("run-"):
                continue
            manifest = child / MANIFEST_FILENAME
            try:
                if manifest.is_file():
                    stamp = manifest.stat().st_mtime_ns
                else:
                    stamp = child.stat().st_mtime_ns
            except OSError:
                continue
            candidates.append((stamp, child.name, child))
        if not candidates:
            return None
        _, name, path = max(candidates, key=lambda item: (item[0], item[1]))
        return path, name

    # ------------------------------------------------------------------
    # Run execution
    # ------------------------------------------------------------------

    def start_run(self) -> dict[str, Any]:
        """Start a render run for the saved project file, as a job."""
        with self._lock:
            session = self._projects.current()
            if session is None:
                raise ConflictError("no project is open", code="no_project")
            if self._active_job() is not None:
                raise ConflictError(
                    "a render is already in progress",
                    code="render_already_running",
                )
            project_path = session.path
            project_sha = _saved_project_hash(project_path)
            run_dir = self._allocate_run_dir(project_path.parent)
            run_id = run_dir.name
            created_at = _now()
            job = self._jobs.create(
                _JOB_KIND, "Render walkthrough", cancellable=False
            )
            initial = job.to_dict()
            self._active_projects[job.id] = project_path
            thread = threading.Thread(
                target=self._execute,
                args=(job.id, project_path, run_dir, project_sha, created_at),
                daemon=True,
                name="vouchreel-render",
            )
            try:
                thread.start()
            except Exception:
                self._active_projects.pop(job.id, None)
                self._jobs.fail(
                    job.id,
                    error={"code": "render_failed", "message": _FAILURE_MESSAGE},
                    message=_FAILURE_MESSAGE,
                )
                raise AppError(
                    "the render could not be started",
                    code="render_failed",
                    status=500,
                ) from None
            return {
                "job": initial,
                "runId": run_id,
                "runPath": _run_path(run_id),
            }

    def _active_job(self):
        for job in self._jobs.list():
            if job.kind == _JOB_KIND and job.state not in TERMINAL_STATES:
                return job
        return None

    @staticmethod
    def _allocate_run_dir(project_dir: Path) -> Path:
        """Create a fresh, empty run directory (``render_project`` requires one)."""
        base = project_dir / RUNS_DIRECTORY
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise AppError(
                "the render output folder could not be created",
                code="render_output_error",
                status=500,
            ) from error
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
                    "the render output folder could not be created",
                    code="render_output_error",
                    status=500,
                ) from error
        raise AppError(
            "a fresh render output folder could not be allocated",
            code="render_output_error",
            status=500,
        )

    def _execute(
        self,
        job_id: str,
        project_path: Path,
        run_dir: Path,
        project_sha: str,
        created_at: str,
    ) -> None:
        # A worker thread: the browser/FFmpeg pipeline runs here while the API
        # keeps serving job polls. The project is reloaded from the saved file
        # by render_project itself, so unsaved drafts are never run.
        started_at = _now()
        try:
            self._jobs.start(job_id)
            try:
                _verify_saved_project(project_path, project_sha)
                evidence = self._runner(project_path, run_dir)
                # The engine loads the saved YAML while running; confirm it is
                # still the document whose hash the manifest will record before
                # accepting any evidence or writing a success manifest.
                _verify_saved_project(project_path, project_sha)
                output = _normalize_evidence(evidence, run_dir)
                run_path = _run_path(run_dir.name)
                output_path = f"{run_path}/{OUTPUT_FILENAME}"
                atomic_write_text(
                    run_dir / REPORT_FILENAME,
                    json.dumps(evidence, indent=2),
                )
                manifest = _manifest_payload(
                    run_id=run_dir.name,
                    job_id=job_id,
                    status="succeeded",
                    project_sha256=project_sha,
                    created_at=created_at,
                    started_at=started_at,
                    finished_at=_now(),
                    output_path=output_path,
                    output=output,
                    error=None,
                )
                _write_manifest(run_dir, manifest)
            except Exception as error:  # defensive boundary: never leak internals
                print(f"[vouchreel] render run failed: {type(error).__name__}", flush=True)
                code, message = _failure_details(error)
                try:
                    manifest = _manifest_payload(
                        run_id=run_dir.name,
                        job_id=job_id,
                        status="failed",
                        project_sha256=project_sha,
                        created_at=created_at,
                        started_at=started_at,
                        finished_at=_now(),
                        output_path=None,
                        output=None,
                        error={"code": code, "message": message},
                    )
                    _write_manifest(run_dir, manifest)
                except Exception as write_error:
                    print(
                        "[vouchreel] render manifest write failed: "
                        f"{type(write_error).__name__}",
                        flush=True,
                    )
                self._jobs.fail(
                    job_id,
                    error={"code": code, "message": message},
                    message=message,
                )
                return
            self._jobs.succeed(
                job_id, "Render finished and output validation passed."
            )
        finally:
            with self._lock:
                self._active_projects.pop(job_id, None)
