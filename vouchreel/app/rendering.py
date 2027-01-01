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

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
import threading
from typing import Any, Callable
import uuid

from ..config import load_project
from ..verification import _project_hash
from .errors import AppError, ConflictError, NotFoundError, ValidationError
from .file_policy import (
    PathPolicyError,
    is_filesystem_link,
    resolve_contained_directory,
)
from .jobs import TERMINAL_STATES, JobManager
from .persistence import atomic_write_text
from .projects import ProjectService

MANIFEST_FILENAME = "render-run.json"
REPORT_FILENAME = "report.json"
OUTPUT_FILENAME = "walkthrough.mp4"
EVENTS_FILENAME = "events.jsonl"
RUNS_DIRECTORY = "output/render"
MANIFEST_SCHEMA = 1
_STAGE_LABELS = {
    "preflight": "Preflight",
    "capture": "Capture",
    "compose": "Compose",
    "encode": "Encode",
    "validate": "Validate",
}
_STAGE_MESSAGES = {
    "preflight": "Running preflight checks",
    "compose": "Composing walkthrough",
    "encode": "Encoding video with FFmpeg",
    "validate": "Validating output",
}
_SUCCESS_MESSAGE = "Render finished and output validation passed."
_FAILURE_PROGRESS_MESSAGE = "Render failed."
_JOB_KIND = "render"
_RUN_ID_PATTERN = re.compile(r"^run-[0-9A-Za-z_-]+$")
_KEYFRAME_KEY_PATTERN = re.compile(r"^keyframe-(\d{2})$")
_KEYFRAME_FILENAME_PATTERN = re.compile(r"^step-(\d{2})\.png$")
_PREFLIGHT_STATUSES = frozenset({"PASS", "WARNING", "FAIL", "INFO"})
_NARRATION_STATES = frozenset(
    {"approved", "not_approved", "stale", "invalid", "not_applicable"}
)

# Typed render artifacts. Only these known run files can be listed or served.
_ARTIFACT_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    ("video", OUTPUT_FILENAME, "video/mp4", "video", "Walkthrough video"),
    (
        "subtitles",
        "walkthrough.srt",
        "application/x-subrip; charset=utf-8",
        "subtitles",
        "Subtitles",
    ),
    (
        "events",
        "events.jsonl",
        "application/jsonl; charset=utf-8",
        "events",
        "Capture events",
    ),
    (
        "report",
        REPORT_FILENAME,
        "application/json; charset=utf-8",
        "report",
        "Render report",
    ),
    (
        "visual-report",
        "visual-report.json",
        "application/json; charset=utf-8",
        "report",
        "Visual report",
    ),
    (
        "manifest",
        MANIFEST_FILENAME,
        "application/json; charset=utf-8",
        "report",
        "Run manifest",
    ),
    ("failure", "failure.png", "image/png", "image", "Failure screenshot"),
    ("ffmpeg-log", "ffmpeg.log", "text/plain; charset=utf-8", "log", "FFmpeg log"),
    (
        "validation-log",
        "validation.log",
        "text/plain; charset=utf-8",
        "log",
        "Validation log",
    ),
)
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


def _load_saved_project(project_path: Path):
    """Load the project from the saved YAML file, never the session view."""
    try:
        if not project_path.is_file():
            raise NotFoundError(
                "the saved project file was not found", code="project_not_found"
            )
        return load_project(project_path)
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


def _saved_project_hash(project_path: Path) -> str:
    """Hash the project loaded from the saved YAML file, never the session view."""
    return _project_hash(_load_saved_project(project_path))


def _verify_saved_project(project_path: Path, expected_sha256: str) -> None:
    """Refuse to execute if the saved file changed after hashing at start."""
    try:
        current_sha256 = _saved_project_hash(project_path)
    except AppError as error:
        raise _ProjectChangedError from error
    if current_sha256 != expected_sha256:
        raise _ProjectChangedError


def _default_runner(
    project_path: Path, output_dir: Path, on_stage=None
) -> dict:
    """Run the existing standalone render pipeline.

    Imported lazily: ``vouchreel.cli`` pulls in the browser/render stack,
    which merely starting the GUI service must not require. The pipeline loads
    the saved project file itself, so unsaved editor state is never rendered.
    """
    from ..cli import render_project

    evidence = render_project(
        project_path,
        output_dir,
        write_resolved_project=True,
        on_stage=on_stage,
    )
    atomic_write_text(
        output_dir / REPORT_FILENAME,
        json.dumps(evidence, indent=2),
    )
    return evidence


def _sanitize_preflight_text(value: Any, project_dir: Path) -> str:
    """Remove absolute project paths from read-only preflight detail text."""
    text = str(value)
    replacements = {str(project_dir), str(project_dir.resolve())}
    for candidate in sorted(replacements, key=len, reverse=True):
        if not candidate:
            continue
        for variant in {
            candidate,
            candidate.replace("\\", "/"),
            candidate.replace("/", "\\"),
        }:
            text = text.replace(variant, ".")
    return " ".join(text.split())[:1000]


def _default_preflight_runner(project, project_path: Path) -> dict[str, Any]:
    """Read-only render preflight built from existing doctor/narration APIs."""
    from ..doctor import run_checks
    from ..narration import NarrationError
    from ..narration_alignment import is_managed_project, preflight_managed_narration
    from ..narration_script import (
        NarrationScriptError,
        check_approval,
        load_script,
        script_path,
    )

    checks = [
        {
            "name": diagnostic.name,
            "status": diagnostic.status,
            "message": diagnostic.message,
            "remediation": diagnostic.remediation,
        }
        for diagnostic in run_checks(project)
    ]
    source = is_managed_project(project)
    if source is None:
        narration = {
            "managed": False,
            "state": "not_applicable",
            "ready": True,
            "reasons": [],
            "message": None,
        }
        return {"checks": checks, "narration": narration}

    project_dir = Path(project_path).resolve().parent
    state = "invalid"
    reasons: list[str] = []
    try:
        script = load_script(script_path(source))
        approval = check_approval(source, project, script)
        state = approval["state"]
        reasons = [str(reason) for reason in approval.get("reasons", [])]
    except NarrationScriptError as error:
        reasons = [str(error)]
    reasons = [_sanitize_preflight_text(reason, project_dir) for reason in reasons]

    ready = True
    message = None
    try:
        preflight_managed_narration(source, project)
    except NarrationError as error:
        ready = False
        message = _sanitize_preflight_text(error, project_dir)
        if not message:
            message = (
                "Managed narration is not ready for rendering. Review the "
                "narration script and approval state, then recheck."
            )
    narration = {
        "managed": True,
        "state": state,
        "ready": ready,
        "reasons": reasons,
        "message": message,
    }
    return {"checks": checks, "narration": narration}


def _preflight_failed() -> AppError:
    return AppError(
        "render preflight could not be completed",
        code="render_preflight_failed",
        status=500,
    )


def _normalize_preflight_result(result: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(result, dict):
        raise _preflight_failed()
    raw_checks = result.get("checks")
    raw_narration = result.get("narration")
    if not isinstance(raw_checks, list) or not isinstance(raw_narration, dict):
        raise _preflight_failed()
    checks: list[dict[str, Any]] = []
    for item in raw_checks:
        if isinstance(item, dict):
            name = item.get("name")
            status = item.get("status")
            message = item.get("message")
            remediation = item.get("remediation")
        elif all(
            hasattr(item, attribute)
            for attribute in ("name", "status", "message", "remediation")
        ):
            name = item.name
            status = item.status
            message = item.message
            remediation = item.remediation
        else:
            raise _preflight_failed()
        if not isinstance(name, str) or not name:
            raise _preflight_failed()
        if status not in _PREFLIGHT_STATUSES:
            raise _preflight_failed()
        if not isinstance(message, str):
            raise _preflight_failed()
        if remediation is not None and not isinstance(remediation, str):
            raise _preflight_failed()
        checks.append(
            {
                "name": name,
                "status": status,
                "message": message,
                "remediation": remediation,
            }
        )
    managed = raw_narration.get("managed")
    state = raw_narration.get("state")
    ready = raw_narration.get("ready")
    reasons = raw_narration.get("reasons")
    message = raw_narration.get("message")
    if not isinstance(managed, bool) or not isinstance(ready, bool):
        raise _preflight_failed()
    if state not in _NARRATION_STATES:
        raise _preflight_failed()
    if managed and state == "not_applicable":
        raise _preflight_failed()
    if not managed and state != "not_applicable":
        raise _preflight_failed()
    if not isinstance(reasons, list) or not all(
        isinstance(reason, str) for reason in reasons
    ):
        raise _preflight_failed()
    if message is not None and not isinstance(message, str):
        raise _preflight_failed()
    return checks, {
        "managed": managed,
        "state": state,
        "ready": ready,
        "reasons": list(reasons),
        "message": message,
    }


def _default_folder_opener(folder: Path) -> None:
    """Open a validated render run directory in the OS file manager."""
    if sys.platform != "win32":
        raise AppError(
            "opening folders is not supported on this platform",
            code="open_folder_unsupported",
            status=500,
        )
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise AppError(
            "opening folders is not supported on this platform",
            code="open_folder_unsupported",
            status=500,
        )
    try:
        startfile(str(folder))
    except OSError as error:
        raise AppError(
            "the render folder could not be opened",
            code="open_folder_failed",
            status=500,
        ) from error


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


def _incomplete_run(
    run_id: str, artifacts: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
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
        "artifacts": list(artifacts or []),
    }


@dataclass(frozen=True)
class ArtifactFile:
    """Resolved render artifact. ``path`` is internal and never serialized."""

    key: str
    label: str
    filename: str
    media_type: str
    kind: str
    relative_path: str
    bytes: int
    path: Path

    def public(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "filename": self.filename,
            "mediaType": self.media_type,
            "kind": self.kind,
            "path": self.relative_path,
            "bytes": self.bytes,
        }


def _run_not_found() -> AppError:
    return NotFoundError(
        "the requested render run was not found", code="render_run_not_found"
    )


def _artifact_not_found() -> AppError:
    return NotFoundError(
        "the requested render artifact was not found",
        code="render_artifact_not_found",
    )


def _resolve_run_dir(project_dir: Path, run_id: Any) -> Path:
    """Resolve a run directory strictly under ``<project>/output/render``."""
    if (
        not isinstance(run_id, str)
        or len(run_id) > 128
        or not _RUN_ID_PATTERN.fullmatch(run_id)
    ):
        raise _run_not_found()
    try:
        base = resolve_contained_directory(
            project_dir,
            RUNS_DIRECTORY,
            label="render output folder",
            create=False,
        )
        if base is None:
            raise _run_not_found()
        candidate = base / run_id
        if is_filesystem_link(candidate) or not candidate.is_dir():
            raise _run_not_found()
        resolved = candidate.resolve()
        if resolved.parent != base:
            raise _run_not_found()
        return resolved
    except AppError:
        raise
    except (PathPolicyError, OSError, ValueError) as error:
        raise _run_not_found() from error


def _resolve_contained_file(run_dir: Path, relative: str) -> tuple[Path, int]:
    """Resolve a known relative file inside a run dir without symlink escapes."""
    parts = relative.split("/")
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise _artifact_not_found()
    try:
        base = run_dir.resolve()
        current = run_dir
        for part in parts:
            current = current / part
            if is_filesystem_link(current):
                raise _artifact_not_found()
        resolved = current.resolve()
        resolved.relative_to(base)
        if not resolved.is_file():
            raise _artifact_not_found()
        return resolved, resolved.stat().st_size
    except AppError:
        raise
    except (OSError, ValueError) as error:
        raise _artifact_not_found() from error


def _artifact_spec_for_key(key: Any) -> tuple[str, str, str, str, str]:
    if not isinstance(key, str):
        raise _artifact_not_found()
    for spec in _ARTIFACT_SPECS:
        if spec[0] == key:
            return spec
    match = _KEYFRAME_KEY_PATTERN.fullmatch(key)
    if match:
        number = match.group(1)
        return (
            f"keyframe-{number}",
            f"keyframes/step-{number}.png",
            "image/png",
            "image",
            f"Keyframe {number}",
        )
    raise _artifact_not_found()


def _run_status(run_dir: Path, run_id: str) -> str:
    try:
        manifest = _read_manifest(run_dir, run_id)
    except AppError:
        return "invalid"
    if manifest is None:
        return "incomplete"
    return manifest["status"]


def _artifact_files(
    run_dir: Path, run_id: str, status: str
) -> list[ArtifactFile]:
    files: list[ArtifactFile] = []
    for key, relative, media_type, kind, label in _ARTIFACT_SPECS:
        # A partial/unvalidated video is never exposed as a render artifact.
        if key == "video" and status != "succeeded":
            continue
        try:
            path, size = _resolve_contained_file(run_dir, relative)
        except AppError:
            continue
        files.append(
            ArtifactFile(
                key=key,
                label=label,
                filename=Path(relative).name,
                media_type=media_type,
                kind=kind,
                relative_path=f"{_run_path(run_id)}/{relative}",
                bytes=size,
                path=path,
            )
        )
    keyframes_dir = run_dir / "keyframes"
    if keyframes_dir.is_dir() and not keyframes_dir.is_symlink():
        try:
            children = sorted(keyframes_dir.iterdir(), key=lambda entry: entry.name)
        except OSError:
            children = []
        for child in children:
            match = _KEYFRAME_FILENAME_PATTERN.fullmatch(child.name)
            if not match:
                continue
            number = match.group(1)
            relative = f"keyframes/{child.name}"
            try:
                path, size = _resolve_contained_file(run_dir, relative)
            except AppError:
                continue
            files.append(
                ArtifactFile(
                    key=f"keyframe-{number}",
                    label=f"Keyframe {number}",
                    filename=child.name,
                    media_type="image/png",
                    kind="image",
                    relative_path=f"{_run_path(run_id)}/{relative}",
                    bytes=size,
                    path=path,
                )
            )
    return files


@dataclass
class _RenderProgress:
    """Live stage progress for one render run (guarded by RenderService lock)."""

    job_id: str
    run_id: str
    project_path: Path
    run_dir: Path
    capture_total: int | None
    stage: str | None = None
    state: str = "active"


def _read_capture_events(events_path: Path) -> dict[str, Any]:
    """Read capture step progress from ``events.jsonl`` truthfully.

    Missing files, empty files and partially written final lines are treated
    as "no progress yet" rather than as errors. Only step lifecycle events
    drive the reported step; elapsed time is never used.
    """
    result: dict[str, Any] = {
        "step": None,
        "failed": False,
        "completed": False,
    }
    try:
        text = events_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return result
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except ValueError:
            # A partially written trailing line (or corrupt record) is ignored.
            continue
        if not isinstance(record, dict):
            continue
        kind = record.get("kind")
        step = record.get("step")
        if isinstance(step, bool) or not isinstance(step, int):
            step = None
        if kind == "step_started":
            if step is not None:
                result["step"] = step
        elif kind == "step_passed":
            if step is not None:
                result["step"] = step
        elif kind == "step_failed":
            result["failed"] = True
            if step is not None:
                result["step"] = step
        elif kind == "capture_complete":
            result["completed"] = True
    return result


def _capture_message(
    step: int | None, total: int | None, *, failed: bool, completed: bool
) -> str:
    if failed:
        if step is not None and total is not None:
            return f"Capture failed at step {step} of {total}"
        if step is not None:
            return f"Capture failed at step {step}"
        return "Capture failed"
    if completed:
        return "Capture complete"
    if step is not None:
        if total is not None:
            return f"Capturing step {step} of {total}"
        return f"Capturing step {step}"
    if total is not None:
        return f"Capturing workflow ({total} steps)"
    return "Capturing workflow"


def _progress_payload(progress: _RenderProgress) -> dict[str, Any]:
    """Build the public live-progress view for one render run."""
    stage = progress.stage
    label = _STAGE_LABELS.get(stage) if stage is not None else None
    capture_step: int | None = None
    capture_total: int | None = progress.capture_total
    capture_failed = False
    state = progress.state

    if stage == "capture" and state != "completed":
        captured = _read_capture_events(progress.run_dir / EVENTS_FILENAME)
        capture_step = captured["step"]
        capture_completed = captured["completed"]
        capture_failed = captured["failed"] or state == "failed"
        message = _capture_message(
            capture_step,
            capture_total,
            failed=capture_failed,
            completed=capture_completed and state == "active",
        )
        if state == "active" and captured["failed"]:
            state = "failed"
    elif state == "failed":
        message = _FAILURE_PROGRESS_MESSAGE
    elif state == "completed":
        message = _SUCCESS_MESSAGE
    elif stage == "capture":
        message = _capture_message(
            None, capture_total, failed=False, completed=True
        )
    else:
        message = _STAGE_MESSAGES.get(stage, "Preparing render")

    return {
        "jobId": progress.job_id,
        "runId": progress.run_id,
        "state": state,
        "stage": stage,
        "stageLabel": label,
        "message": message,
        "captureStep": capture_step,
        "captureTotal": capture_total,
    }


class RenderService:
    """Start render runs for the open project and serve the latest run."""

    def __init__(
        self,
        projects: ProjectService,
        jobs: JobManager,
        *,
        runner: Callable[[Path, Path], dict] | None = None,
        preflight_runner: Callable[[Any, Path], dict] | None = None,
        folder_opener: Callable[[Path], None] | None = None,
    ) -> None:
        self._projects = projects
        self._jobs = jobs
        self._runner = runner or _default_runner
        self._runner_is_default = runner is None
        self._preflight_runner = preflight_runner or _default_preflight_runner
        self._folder_opener = folder_opener or _default_folder_opener
        self._lock = threading.Lock()
        self._preflight_lock = threading.Lock()
        self._active_projects: dict[str, Path] = {}
        self._progress: dict[str, _RenderProgress] = {}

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
            progress = None
            active = self._active_job()
            if active is not None and self._active_projects.get(active.id) == session.path:
                active_job = active.to_dict()
                record = self._progress.get(active.id)
                if record is not None and record.project_path == session.path:
                    progress = _progress_payload(record)
            found = self._find_latest(project_dir)
            if progress is None and found is not None:
                progress = self._progress_for_run(found[1], session.path)
            if found is None:
                return {
                    "available": False,
                    "runId": None,
                    "runPath": None,
                    "matchesCurrentProject": None,
                    "run": None,
                    "activeJob": active_job,
                    "progress": progress,
                }
            run_dir, run_id = found
            manifest = _read_manifest(run_dir, run_id)
            if manifest is None:
                run = _incomplete_run(
                    run_id,
                    [
                        item.public()
                        for item in _artifact_files(run_dir, run_id, "incomplete")
                    ],
                )
                matches = None
            else:
                run = manifest
                run["artifacts"] = [
                    item.public()
                    for item in _artifact_files(run_dir, run_id, manifest["status"])
                ]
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
                "progress": progress,
            }

    # ------------------------------------------------------------------
    # Read-only preflight
    # ------------------------------------------------------------------

    def preflight(self) -> dict[str, Any]:
        """Run read-only environment/narration preflight for the open project."""
        with self._preflight_lock:
            session = self._projects.current()
            if session is None:
                raise ConflictError("no project is open", code="no_project")
            project_path = session.path
            project = _load_saved_project(project_path)
            try:
                result = self._preflight_runner(project, project_path)
            except Exception as error:  # defensive boundary: never leak details
                print(
                    "[vouchreel] render preflight failed: "
                    f"{type(error).__name__}",
                    flush=True,
                )
                raise _preflight_failed() from None
            checks, narration = _normalize_preflight_result(result)
            blocking = sum(1 for check in checks if check["status"] == "FAIL")
            warnings = sum(1 for check in checks if check["status"] == "WARNING")
            return {
                "checkedAt": _now(),
                "projectSha256": _project_hash(project),
                "ready": blocking == 0 and narration["ready"],
                "blockingCount": blocking,
                "warningCount": warnings,
                "checks": checks,
                "narration": narration,
            }

    # ------------------------------------------------------------------
    # Typed artifact access and open-folder
    # ------------------------------------------------------------------

    def artifact(self, run_id: str, key: str) -> ArtifactFile:
        """Resolve one allow-listed artifact inside the open project's run."""
        session = self._projects.current()
        if session is None:
            raise ConflictError("no project is open", code="no_project")
        run_dir = _resolve_run_dir(session.path.parent, run_id)
        spec = _artifact_spec_for_key(key)
        spec_key, relative, media_type, kind, label = spec
        if spec_key == "video" and _run_status(run_dir, run_id) != "succeeded":
            raise _artifact_not_found()
        path, size = _resolve_contained_file(run_dir, relative)
        return ArtifactFile(
            key=spec_key,
            label=label,
            filename=Path(relative).name,
            media_type=media_type,
            kind=kind,
            relative_path=f"{_run_path(run_id)}/{relative}",
            bytes=size,
            path=path,
        )

    def open_folder(self, run_id: str) -> dict[str, Any]:
        """Open a validated render run folder in the OS file manager."""
        session = self._projects.current()
        if session is None:
            raise ConflictError("no project is open", code="no_project")
        run_dir = _resolve_run_dir(session.path.parent, run_id)
        try:
            self._folder_opener(run_dir)
        except AppError:
            raise
        except Exception as error:
            print(
                "[vouchreel] open render folder failed: "
                f"{type(error).__name__}",
                flush=True,
            )
            raise AppError(
                "the render folder could not be opened",
                code="open_folder_failed",
                status=500,
            ) from None
        return {"opened": True, "runId": run_id}

    @staticmethod
    def _find_latest(project_dir: Path) -> tuple[Path, str] | None:
        try:
            base = resolve_contained_directory(
                project_dir,
                RUNS_DIRECTORY,
                label="render output folder",
                create=False,
            )
        except PathPolicyError:
            return None
        if base is None:
            return None
        base_resolved = base
        candidates: list[tuple[int, str, Path]] = []
        for child in base.iterdir():
            if is_filesystem_link(child) or not child.is_dir():
                continue
            try:
                resolved = child.resolve()
                if resolved.parent != base_resolved:
                    continue
                manifest = resolved / MANIFEST_FILENAME
                if manifest.is_file():
                    stamp = manifest.stat().st_mtime_ns
                else:
                    stamp = resolved.stat().st_mtime_ns
            except OSError:
                continue
            if not child.name.startswith("run-"):
                continue
            candidates.append((stamp, child.name, resolved))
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
            capture_total = len(_load_saved_project(project_path).workflow)
            run_dir = self._allocate_run_dir(project_path.parent)
            run_id = run_dir.name
            created_at = _now()
            job = self._jobs.create(
                _JOB_KIND, "Render walkthrough", cancellable=False
            )
            initial = job.to_dict()
            self._active_projects[job.id] = project_path
            # A new run never inherits progress from an earlier run.
            self._progress.clear()
            self._progress[job.id] = _RenderProgress(
                job_id=job.id,
                run_id=run_id,
                project_path=project_path,
                run_dir=run_dir,
                capture_total=capture_total,
            )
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
                record = self._progress.get(job.id)
                if record is not None:
                    record.state = "failed"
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

    def _progress_for_run(
        self, run_id: str, project_path: Path
    ) -> dict[str, Any] | None:
        for record in self._progress.values():
            if record.run_id == run_id and record.project_path == project_path:
                return _progress_payload(record)
        return None

    def _set_stage(self, job_id: str, stage: str) -> None:
        if stage not in _STAGE_LABELS:
            return
        with self._lock:
            record = self._progress.get(job_id)
            if record is None or record.state != "active":
                return
            record.stage = stage

    def _finish_progress(self, job_id: str, state: str) -> None:
        with self._lock:
            record = self._progress.get(job_id)
            if record is not None and record.state == "active":
                record.state = state

    @staticmethod
    def _allocate_run_dir(project_dir: Path) -> Path:
        """Create a fresh, empty run directory (``render_project`` requires one)."""
        try:
            base = resolve_contained_directory(
                project_dir,
                RUNS_DIRECTORY,
                label="render output folder",
                create=True,
            )
        except PathPolicyError as error:
            raise AppError(
                error.message,
                code="render_output_error",
                status=500,
            ) from error
        if base is None:  # pragma: no cover - create=True guarantees a path
            raise AppError(
                "the render output folder could not be created",
                code="render_output_error",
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
                if self._runner_is_default:
                    evidence = self._runner(
                        project_path,
                        run_dir,
                        on_stage=lambda stage: self._set_stage(job_id, stage),
                    )
                else:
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
                job_id, _SUCCESS_MESSAGE
            )
            self._finish_progress(job_id, "completed")
        finally:
            with self._lock:
                self._active_projects.pop(job_id, None)
                record = self._progress.get(job_id)
                if record is not None and record.state == "active":
                    record.state = "failed"
