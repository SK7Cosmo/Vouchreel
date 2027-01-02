"""Timeline planning, validation and audio-only preview for Assisted Narration.

This module is the single home for AN-3 timeline math.  It builds a
``narration/plan.json`` report from the captured scene timings, the approved
``narration/script.yaml`` sidecar, the ``narration/audio.json`` manifest and
the measured durations of the actual audio files.  Both ``narration preview``
and the final render use the same planning code so preview and mux agree.

Overflow policy
---------------
Managed narration defaults to strict ``block`` overflow.  A segment may only
run past its scene window when its script segment explicitly records
``overflow: spill`` and the clip still ends before the end of the full video
(opening + body + closing).  Invalid offsets, unapproved scripts, missing or
tampered audio and clips ending after the video duration always block.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import math
import os
import tempfile
from types import SimpleNamespace
from typing import Any

from .audio import (
    AUDIO_BITRATE,
    AUDIO_SAMPLE_RATE,
    AudioCue,
    AudioPlan,
    build_audio_filter,
)
from .audio_probe import AudioProbeError, probe_audio
from .config import Project, project_source_path
from .narration import (
    NarrationError,
    audio_manifest_path,
    load_audio_manifest,
)
from .narration_script import (
    DISPOSITION_OMITTED,
    NARRATION_DIRECTORY,
    NarrationScriptError,
    approval_blockers,
    check_approval,
    load_approval,
    load_script,
    script_mapping_errors,
    script_path,
)


PLAN_SCHEMA_VERSION = 1
PLAN_FILENAME = "plan.json"
PREVIEW_AUDIO_FILENAME = "preview.m4a"
EPSILON = 1e-6

STATUS_FITS = "fits"
STATUS_OVERFLOW_BLOCKED = "overflow_blocked"
STATUS_OVERFLOW_ALLOWED = "overflow_allowed"
STATUS_MISSING_AUDIO = "missing_audio"
STATUS_UNAPPROVED = "unapproved"
STATUS_STALE_AUDIO = "stale_audio"
STATUS_PROBE_FAILED = "probe_failed"
STATUS_OMITTED = "omitted"


class NarrationAlignmentError(NarrationError):
    """Raised when narration alignment or preview cannot be completed."""


def plan_path(project_path: str | Path) -> Path:
    """Return the default ``narration/plan.json`` path for a project YAML."""
    return (
        Path(project_path).resolve().parent
        / NARRATION_DIRECTORY
        / PLAN_FILENAME
    )


def preview_audio_path(project_path: str | Path) -> Path:
    """Return the default ``narration/preview.m4a`` path for a project YAML."""
    return (
        Path(project_path).resolve().parent
        / NARRATION_DIRECTORY
        / PREVIEW_AUDIO_FILENAME
    )


def _atomic_write_text(path: Path, content: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path


def dump_plan(plan: dict[str, Any]) -> str:
    """Serialize a narration plan deterministically."""
    return json.dumps(plan, indent=2, ensure_ascii=False) + "\n"


def write_plan(plan: dict[str, Any], path: str | Path) -> Path:
    """Atomically write ``narration/plan.json`` when its content changed."""
    path = Path(path)
    content = dump_plan(plan)
    try:
        if path.read_text(encoding="utf-8") == content:
            return path
    except OSError:
        pass
    return _atomic_write_text(path, content)


def load_plan(path: str | Path) -> dict[str, Any]:
    """Load a ``narration/plan.json`` report."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise NarrationAlignmentError(f"cannot read narration plan {path}: {error}") from error
    if not isinstance(data, dict):
        raise NarrationAlignmentError(
            f"invalid narration plan {path}: JSON must contain an object"
        )
    return data


def build_timeline(
    project: Project,
    scenes: list[Any],
    *,
    body_duration: float | None = None,
) -> dict[str, float]:
    """Return the absolute opening/body/closing timeline in seconds.

    ``body_duration`` overrides the default body length (the last captured
    scene end) with the authoritative rendered body duration when known.
    """
    opening = float(project.opening.duration)
    scene_end = max((float(scene.end) for scene in scenes), default=0.0)
    body = float(body_duration) if body_duration is not None else scene_end
    body_start = opening
    body_end = opening + body
    closing = float(project.closing.duration)
    total = body_end + closing
    return {
        "opening_s": _round(opening),
        "body_start_s": _round(body_start),
        "body_end_s": _round(body_end),
        "closing_s": _round(closing),
        "total_s": _round(total),
    }


def _round(value: float) -> float:
    return round(float(value), 6)


def evaluate_narration_window(
    *,
    opening_s: float,
    scene_start: float,
    scene_end: float,
    offset_s: float,
    duration_s: float,
    overflow_policy: str,
    total_s: float,
) -> dict[str, Any]:
    """Evaluate one segment against its scene window and full-video duration.

    ``scene_start`` and ``scene_end`` are body-relative seconds.  Returned
    start/end/scene fields are absolute timeline seconds.  The function is
    pure so timeline policy can be unit-tested without files or FFmpeg.
    """
    offset = float(offset_s)
    duration = float(duration_s)
    scene_length = float(scene_end) - float(scene_start)
    absolute_scene_start = float(opening_s) + float(scene_start)
    absolute_scene_end = float(opening_s) + float(scene_end)
    start = absolute_scene_start + offset
    end = start + duration
    available = scene_length - offset
    slack = max(0.0, absolute_scene_end - end)
    overflow = max(0.0, end - absolute_scene_end)
    errors: list[str] = []
    warnings: list[str] = []
    status = STATUS_FITS
    overflow_allowed = False

    if not all(
        math.isfinite(value)
        for value in (offset, duration, scene_start, scene_end, opening_s, total_s)
    ):
        errors.append("non-finite narration or scene timing")
        status = STATUS_OVERFLOW_BLOCKED
    elif offset < -EPSILON or offset >= scene_length - EPSILON:
        errors.append(
            f"offset {offset:.3f}s is outside the valid scene window "
            f"0.000..{scene_length:.3f}s (available {max(0.0, available):.3f}s, "
            f"duration {duration:.3f}s, overrun {max(0.0, offset + duration - scene_length):.3f}s)"
        )
        status = STATUS_OVERFLOW_BLOCKED
    elif offset + duration > scene_length + EPSILON:
        overrun = offset + duration - scene_length
        if overflow_policy == "spill":
            if end > float(total_s) + EPSILON:
                errors.append(
                    f"spill ends at {end:.3f}s beyond total video duration "
                    f"{float(total_s):.3f}s by {end - float(total_s):.3f}s "
                    f"(available {max(0.0, available):.3f}s, duration {duration:.3f}s)"
                )
                status = STATUS_OVERFLOW_BLOCKED
            else:
                status = STATUS_OVERFLOW_ALLOWED
                overflow_allowed = True
                warnings.append(
                    f"explicit overflow: spill extends {overrun:.3f}s beyond the "
                    f"scene to {end:.3f}s (total video duration {float(total_s):.3f}s)"
                )
        else:
            errors.append(
                f"duration {duration:.3f}s at offset {offset:.3f}s exceeds the "
                f"available scene window {max(0.0, available):.3f}s by {overrun:.3f}s"
            )
            status = STATUS_OVERFLOW_BLOCKED
    elif end > float(total_s) + EPSILON:
        errors.append(
            f"ends at {end:.3f}s beyond total video duration "
            f"{float(total_s):.3f}s by {end - float(total_s):.3f}s "
            f"(available {max(0.0, available):.3f}s, duration {duration:.3f}s)"
        )
        status = STATUS_OVERFLOW_BLOCKED

    return {
        "start_s": _round(start),
        "end_s": _round(end),
        "scene_start_s": _round(absolute_scene_start),
        "scene_end_s": _round(absolute_scene_end),
        "available_s": _round(max(0.0, available)),
        "slack_s": _round(slack),
        "overflow_s": _round(overflow),
        "status": status,
        "overflow_allowed": overflow_allowed,
        "errors": errors,
        "warnings": warnings,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_project_file(project_dir: Path, relative: str) -> Path:
    root = Path(project_dir).resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise NarrationAlignmentError(
            f"narration path must stay inside the project directory: {relative}"
        ) from error
    return candidate


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _approval_errors(
    project_path: Path,
    project: Project,
    script: Any,
) -> tuple[list[str], str | None, dict[str, Any]]:
    state = check_approval(project_path, project, script)
    errors: list[str] = []
    if state["state"] != "approved":
        detail = "; ".join(state["reasons"]) or state["state"]
        errors.append(
            f"narration approval is {state['state']}: {detail}. "
            "Run 'vouchreel narration review' and re-approve."
        )
    blockers = approval_blockers(script, project, project_path.resolve().parent)
    for blocker in blockers:
        errors.append(f"narration script is not approvable: {blocker}")
    approval_sha = None
    approval_file = project_path.resolve().parent / NARRATION_DIRECTORY / "approval.json"
    if approval_file.is_file():
        try:
            approval_sha = load_approval(approval_file).approval_sha256
        except NarrationScriptError:
            approval_sha = None
    return errors, approval_sha, state


def _scene_for_step(scenes: list[Any], step: int) -> Any | None:
    if 1 <= step <= len(scenes):
        return scenes[step - 1]
    return None


def _load_manifest_context(
    project_path: Path,
) -> tuple[Any | None, list[str]]:
    manifest_file = audio_manifest_path(project_path)
    if not manifest_file.is_file():
        return None, [
            f"narration audio manifest not found: {manifest_file}. "
            "Run 'vouchreel narration synthesize' first."
        ]
    try:
        return load_audio_manifest(manifest_file), []
    except NarrationError as error:
        return None, [str(error)]


def build_managed_plan(
    project_path: str | Path,
    project: Project,
    scenes: list[Any],
    *,
    body_duration: float | None = None,
) -> dict[str, Any]:
    """Build the managed narration plan from current sidecars and timings.

    The plan is always returned, including blocking errors, so callers can
    write ``narration/plan.json`` and report exactly why a plan is blocked.
    Invalid script YAML itself raises ``NarrationScriptError`` because no
    segment list can be built from it.
    """
    project_path = Path(project_path)
    project_dir = project_path.resolve().parent
    script = load_script(script_path(project_path))
    mapping_errors = script_mapping_errors(script, project)
    approval_errors, approval_sha, approval_state = _approval_errors(
        project_path, project, script
    )
    manifest, manifest_errors = _load_manifest_context(project_path)
    all_omitted = bool(script.segments) and all(
        getattr(segment, "disposition", None) == DISPOSITION_OMITTED
        for segment in script.segments
    )
    if all_omitted and manifest is None and not audio_manifest_path(
        project_path
    ).is_file():
        # A legitimately all-omitted script expects no narration audio at all;
        # a missing manifest is not an audio blocker for rendering.
        manifest_errors = []
    timeline = build_timeline(project, scenes, body_duration=body_duration)
    total_s = timeline["total_s"]

    blocking_errors: list[str] = []
    warnings: list[str] = []
    for error in mapping_errors:
        blocking_errors.append(error)
    blocking_errors.extend(approval_errors)
    blocking_errors.extend(manifest_errors)
    approval_problem = bool(mapping_errors or approval_errors)

    segments: list[dict[str, Any]] = []
    ordered = sorted(script.segments, key=lambda item: item.step)
    for segment in ordered:
        action = (
            project.workflow[segment.step - 1]
            if 1 <= segment.step <= len(project.workflow)
            else None
        )
        offset = float(action.narration_offset) if action is not None else 0.0
        scene = _scene_for_step(scenes, segment.step)
        entry = (
            manifest.segments.get(segment.id)
            if manifest is not None
            else None
        )
        audio_rel = entry.audio if entry is not None else ""
        duration = 0.0
        segment_errors: list[str] = []
        segment_warnings: list[str] = []
        issue_status: str | None = None

        if getattr(segment, "disposition", None) == DISPOSITION_OMITTED:
            # Omitted segments carry no narration audio and impose no timing
            # or manifest requirements.  Keep an explicit record in the plan
            # so downstream consumers never mistake omission for missing audio.
            segments.append(
                {
                    "id": segment.id,
                    "step": segment.step,
                    "audio": "",
                    "duration_s": 0.0,
                    "offset_s": _round(offset),
                    "start_s": timeline["body_start_s"],
                    "end_s": timeline["body_start_s"],
                    "scene_start_s": timeline["body_start_s"],
                    "scene_end_s": timeline["body_start_s"],
                    "available_s": 0.0,
                    "slack_s": 0.0,
                    "overflow_s": 0.0,
                    "overflow_policy": segment.overflow,
                    "overflow_allowed": False,
                    "status": STATUS_OMITTED,
                    "errors": [],
                    "warnings": [],
                }
            )
            continue
        if approval_problem:
            issue_status = STATUS_UNAPPROVED
            segment_errors.append(
                "narration approval is not valid for the current script/project"
            )

        audio_path: Path | None = None
        if entry is None:
            if manifest is not None:
                message = (
                    f"step {segment.step}: no audio manifest entry for segment "
                    f"{segment.id}"
                )
                segment_errors.append(message)
                blocking_errors.append(f"{segment.id} (step {segment.step}): {message}")
            if issue_status is None:
                issue_status = STATUS_MISSING_AUDIO
        else:
            duration = float(entry.duration_s)
            try:
                audio_path = _resolve_project_file(project_dir, entry.audio)
            except NarrationAlignmentError as error:
                segment_errors.append(str(error))
                blocking_errors.append(f"{segment.id} (step {segment.step}): {error}")
                if issue_status is None:
                    issue_status = STATUS_MISSING_AUDIO
            if audio_path is not None and not audio_path.is_file():
                message = f"audio file is missing: {entry.audio}"
                segment_errors.append(message)
                blocking_errors.append(f"{segment.id} (step {segment.step}): {message}")
                if issue_status is None:
                    issue_status = STATUS_MISSING_AUDIO
            elif audio_path is not None:
                probe = None
                try:
                    probe = probe_audio(audio_path)
                except AudioProbeError as error:
                    message = f"audio could not be probed: {error}"
                    segment_errors.append(message)
                    blocking_errors.append(f"{segment.id} (step {segment.step}): {message}")
                    if issue_status is None:
                        issue_status = STATUS_PROBE_FAILED
                else:
                    duration = float(probe.duration_s)
                try:
                    actual_sha = _sha256_file(audio_path)
                except OSError as error:
                    message = f"audio file is unreadable: {error}"
                    segment_errors.append(message)
                    blocking_errors.append(f"{segment.id} (step {segment.step}): {message}")
                    if issue_status is None:
                        issue_status = STATUS_STALE_AUDIO
                else:
                    if actual_sha != entry.audio_sha256:
                        message = (
                            "audio file hash does not match narration/audio.json "
                            "(stale or modified audio)"
                        )
                        segment_errors.append(message)
                        blocking_errors.append(
                            f"{segment.id} (step {segment.step}): {message}"
                        )
                        if issue_status is None:
                            issue_status = STATUS_STALE_AUDIO
                    elif probe is not None and abs(duration - float(entry.duration_s)) > 0.02:
                        message = (
                            f"audio duration {duration:.3f}s does not match manifest "
                            f"duration {entry.duration_s:.3f}s"
                        )
                        segment_errors.append(message)
                        blocking_errors.append(
                            f"{segment.id} (step {segment.step}): {message}"
                        )
                        if issue_status is None:
                            issue_status = STATUS_STALE_AUDIO

        if scene is None:
            message = (
                f"no captured scene timing exists for workflow step {segment.step}"
            )
            segment_errors.append(message)
            blocking_errors.append(f"{segment.id} (step {segment.step}): {message}")
            timing = {
                "start_s": timeline["body_start_s"],
                "end_s": timeline["body_start_s"],
                "scene_start_s": timeline["body_start_s"],
                "scene_end_s": timeline["body_start_s"],
                "available_s": 0.0,
                "slack_s": 0.0,
                "overflow_s": 0.0,
                "status": STATUS_OVERFLOW_BLOCKED,
                "overflow_allowed": False,
                "errors": [],
                "warnings": [],
            }
        else:
            timing = evaluate_narration_window(
                opening_s=float(project.opening.duration),
                scene_start=float(scene.start),
                scene_end=float(scene.end),
                offset_s=offset,
                duration_s=duration,
                overflow_policy=segment.overflow,
                total_s=total_s,
            )
            for timing_error in timing["errors"]:
                message = (
                    f"{segment.id} (step {segment.step}): {timing_error}"
                )
                segment_errors.append(timing_error)
                blocking_errors.append(message)
            for timing_warning in timing["warnings"]:
                message = f"{segment.id} (step {segment.step}): {timing_warning}"
                segment_warnings.append(timing_warning)
                warnings.append(message)

        if issue_status is not None:
            final_status = issue_status
        elif timing["status"] == STATUS_OVERFLOW_BLOCKED:
            final_status = STATUS_OVERFLOW_BLOCKED
        else:
            final_status = timing["status"]

        segments.append(
            {
                "id": segment.id,
                "step": segment.step,
                "audio": audio_rel,
                "duration_s": _round(duration),
                "offset_s": _round(offset),
                "start_s": timing["start_s"],
                "end_s": timing["end_s"],
                "scene_start_s": timing["scene_start_s"],
                "scene_end_s": timing["scene_end_s"],
                "available_s": timing["available_s"],
                "slack_s": timing["slack_s"],
                "overflow_s": timing["overflow_s"],
                "overflow_policy": segment.overflow,
                "overflow_allowed": bool(timing.get("overflow_allowed", False))
                and final_status == STATUS_OVERFLOW_ALLOWED,
                "status": final_status,
                "errors": _dedupe(segment_errors),
                "warnings": _dedupe(segment_warnings),
            }
        )

    background = project.audio.background
    if background and not Path(background).is_file():
        warning = f"Background audio not found: {background}"
        if warning not in warnings:
            warnings.append(warning)

    return {
        "schema_version": PLAN_SCHEMA_VERSION,
        "approval_sha256": approval_sha,
        "timeline": timeline,
        "segments": segments,
        "warnings": _dedupe(warnings),
        "blocking_errors": _dedupe(blocking_errors),
    }


def preflight_managed_narration(
    project_path: str | Path,
    project: Project,
) -> dict[str, Any]:
    """Fail fast if managed approval/manifest/audio integrity is invalid.

    Called before capture by ``render_project`` so stale approvals, missing
    manifests and corrupt or tampered audio never produce partial renders.
    Timing/overflow checks happen again after the render's fresh capture.
    """
    project_path = Path(project_path)
    project_dir = project_path.resolve().parent
    try:
        script = load_script(script_path(project_path))
    except NarrationScriptError as error:
        raise NarrationError(f"managed narration is invalid: {error}") from error
    errors: list[str] = []
    errors.extend(script_mapping_errors(script, project))
    approval_errors, approval_sha, approval_state = _approval_errors(
        project_path, project, script
    )
    errors.extend(approval_errors)
    manifest, manifest_errors = _load_manifest_context(project_path)
    all_omitted = bool(script.segments) and all(
        getattr(segment, "disposition", None) == DISPOSITION_OMITTED
        for segment in script.segments
    )
    if all_omitted and manifest is None and not audio_manifest_path(
        project_path
    ).is_file():
        # No narration audio is required for an all-omitted script.
        manifest_errors = []
    errors.extend(manifest_errors)
    if manifest is not None:
        for segment in sorted(script.segments, key=lambda item: item.step):
            # Intentionally omitted segments expect no audio and no manifest entry.
            if getattr(segment, "disposition", None) == "omitted":
                continue
            entry = manifest.segments.get(segment.id)
            if entry is None:
                errors.append(
                    f"{segment.id} (step {segment.step}): no audio manifest entry"
                )
                continue
            try:
                audio_path = _resolve_project_file(project_dir, entry.audio)
            except NarrationAlignmentError as error:
                errors.append(f"{segment.id} (step {segment.step}): {error}")
                continue
            if not audio_path.is_file():
                errors.append(
                    f"{segment.id} (step {segment.step}): audio file is missing: "
                    f"{entry.audio}"
                )
                continue
            try:
                probe = probe_audio(audio_path)
            except AudioProbeError as error:
                errors.append(
                    f"{segment.id} (step {segment.step}): audio could not be "
                    f"probed: {error}"
                )
                continue
            try:
                actual_sha = _sha256_file(audio_path)
            except OSError as error:
                errors.append(
                    f"{segment.id} (step {segment.step}): audio file is unreadable: "
                    f"{error}"
                )
                continue
            if actual_sha != entry.audio_sha256:
                errors.append(
                    f"{segment.id} (step {segment.step}): audio file hash does not "
                    "match narration/audio.json (stale or modified audio)"
                )
            elif abs(float(probe.duration_s) - float(entry.duration_s)) > 0.02:
                errors.append(
                    f"{segment.id} (step {segment.step}): audio duration "
                    f"{probe.duration_s:.3f}s does not match manifest duration "
                    f"{entry.duration_s:.3f}s"
                )
    if errors:
        raise NarrationError(
            "managed narration validation failed: " + "; ".join(_dedupe(errors))
        )
    return {
        "approval_sha256": approval_sha,
        "approval_state": approval_state,
        "script": script,
        "manifest": manifest,
    }


def audio_plan_from_managed_plan(
    project: Project,
    plan: dict[str, Any],
    project_dir: str | Path,
) -> AudioPlan:
    """Build the existing :class:`AudioPlan` cues from a managed plan."""
    base = Path(project_dir).resolve()
    cues: list[AudioCue] = []
    warnings = list(plan.get("warnings", []))
    for segment in plan.get("segments", []):
        if segment.get("status") not in {STATUS_FITS, STATUS_OVERFLOW_ALLOWED}:
            continue
        relative = segment.get("audio")
        if not relative:
            continue
        path = _resolve_project_file(base, relative)
        cues.append(
            AudioCue(
                kind="narration",
                path=str(path),
                start=float(segment["start_s"]),
                volume=float(project.audio.narration_volume),
            )
        )
    background = project.audio.background
    if background:
        if Path(background).is_file():
            cues.append(
                AudioCue(
                    kind="background",
                    path=str(background),
                    start=0.0,
                    volume=float(project.audio.background_volume),
                )
            )
        else:
            warning = f"Background audio not found: {background}"
            if warning not in warnings:
                warnings.append(warning)
    cues.sort(
        key=lambda cue: (
            cue.start,
            0 if cue.kind == "narration" else 1,
            cue.path,
        )
    )
    return AudioPlan(cues=cues, warnings=warnings)


def build_preview_audio_args(
    plan: AudioPlan,
    duration: float,
    output: Path,
) -> list[str] | None:
    """Build FFmpeg arguments for an audio-only mix over ``duration``.

    Input 0 is a silent generated track so the existing filter graph's cue
    input numbering (cue ``i`` is input ``i + 1``) is reused unchanged.
    """
    active = [cue for cue in plan.cues if cue.start < duration]
    if not active:
        return None
    arguments = [
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
    ]
    for cue in active:
        if cue.kind == "background":
            arguments += ["-stream_loop", "-1"]
        arguments += ["-i", str(cue.path)]
    arguments += [
        "-filter_complex",
        build_audio_filter(plan, duration),
        "-map",
        "[aout]",
        "-c:a",
        "aac",
        "-b:a",
        AUDIO_BITRATE,
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-ac",
        "2",
        "-t",
        f"{duration:.3f}",
        "-movflags",
        "+faststart",
        str(output),
    ]
    return arguments


def render_preview_audio(
    project: Project,
    plan: dict[str, Any],
    project_dir: Path,
    output: Path,
) -> Path | None:
    """Render ``narration/preview.m4a`` from a valid managed plan."""
    from .render import run_ffmpeg

    audio_plan = audio_plan_from_managed_plan(project, plan, project_dir)
    duration = float(plan["timeline"]["total_s"])
    with tempfile.TemporaryDirectory(prefix="vouchreel-preview-") as work:
        work_dir = Path(work)
        staged = work_dir / PREVIEW_AUDIO_FILENAME
        arguments = build_preview_audio_args(
            AudioPlan(
                cues=[
                    AudioCue(
                        kind=cue.kind,
                        path=str(Path(cue.path).resolve()),
                        start=cue.start,
                        volume=cue.volume,
                    )
                    for cue in audio_plan.cues
                ],
                warnings=audio_plan.warnings,
            ),
            duration,
            staged,
        )
        if arguments is None:
            return None
        run_ffmpeg(work_dir, arguments, log="preview-ffmpeg.log")
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged, output)
    return output


def is_managed_project(project: Project) -> Path | None:
    """Return the project YAML path when ``narration/script.yaml`` exists."""
    source = project_source_path(project)
    if source is None:
        return None
    if script_path(source).is_file():
        return source
    return None


def preview_narration(
    project_path: str | Path,
    *,
    capture_provider: Any | None = None,
    render_audio: bool = True,
) -> dict[str, Any]:
    """Run a timing-only capture, write ``plan.json`` and optional preview mix.

    Never calls TTS and never modifies the script, approval, project YAML,
    captions or cues.  Blocking errors are returned in the result (and written
    to the plan) instead of raising so the CLI can report them clearly.
    """
    from .config import load_project
    from .render import scenes_from

    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationAlignmentError(
            f"invalid project YAML {project_path}: {error}"
        ) from error
    script_file = script_path(project_path)
    if not script_file.is_file():
        raise NarrationAlignmentError(
            f"narration script not found: {script_file}. "
            "Run 'vouchreel narration draft' first."
        )
    try:
        script = load_script(script_file)
    except NarrationScriptError as error:
        raise NarrationAlignmentError(str(error)) from error

    provider = capture_provider
    if provider is None:
        from .browser import PlaywrightCapture

        provider = PlaywrightCapture(timing_only=True)
    if not callable(getattr(provider, "capture", None)):
        raise NarrationAlignmentError(
            "capture provider must implement capture(project, directory)"
        )
    with tempfile.TemporaryDirectory(prefix="vouchreel-timing-") as capture_dir:
        try:
            captured = provider.capture(project, Path(capture_dir))
        except Exception as error:
            raise NarrationAlignmentError(
                f"timing-only capture failed: {error}"
            ) from error
    if getattr(captured, "stopped", False):
        raise NarrationAlignmentError(
            "timing-only capture stopped before completing the workflow; "
            "no narration plan was written."
        )
    events = list(getattr(captured, "events", []) or [])
    scenes = scenes_from(SimpleNamespace(events=events))
    plan = build_managed_plan(project_path, project, scenes)
    target = write_plan(plan, plan_path(project_path))
    audio_output = preview_audio_path(project_path)
    preview_file: Path | None = None
    if plan["blocking_errors"] or not render_audio:
        try:
            audio_output.unlink(missing_ok=True)
        except OSError:
            pass
    else:
        try:
            preview_file = render_preview_audio(
                project, plan, project_path.resolve().parent, audio_output
            )
        except Exception as error:
            raise NarrationAlignmentError(
                f"could not render narration preview audio: {error}"
            ) from error
        if preview_file is None:
            try:
                audio_output.unlink(missing_ok=True)
            except OSError:
                pass
    texts = {segment.id: segment.text for segment in script.segments}
    return {
        "project": str(project_path),
        "plan": plan,
        "plan_path": str(target),
        "preview_audio": str(preview_file) if preview_file is not None else None,
        "blocking_errors": list(plan["blocking_errors"]),
        "texts": texts,
    }
