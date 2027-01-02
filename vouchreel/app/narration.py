"""Narration script drafting, review and editing for the GUI.

This service is a thin adapter over :mod:`vouchreel.narration_script`. It never
implements drafting, hashing, approval-state checks or blocker rules itself:
those remain owned by the narration engine. The GUI layer adds only:

* the locked active-project session;
* optimistic concurrency for ``narration/script.yaml`` using its byte hash;
* strict protection of segment identity, ordering and immutable segment
  fields when an existing script is edited;
* safe translation of engine/validation errors into application errors.

Approval creation, synthesis, voice/TTS configuration and audio import are
deliberately out of scope for this slice.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from ..config import Project, load_project
from ..narration_script import (
    DISPOSITION_OMITTED,
    DISPOSITION_REQUIRED,
    NarrationScript,
    NarrationScriptError,
    approval_blockers,
    check_approval,
    draft_project_script,
    load_script,
    review_script,
    segment_content_problems,
    segment_review_issues,
    segment_review_state,
    script_mapping_errors,
    write_script,
)
from .errors import AppError, ConflictError, ValidationError
from .file_policy import PathPolicyError, resolve_project_reference
from .persistence import document_sha256
from .projects import ProjectService

SCRIPT_RELATIVE_PATH = "narration/script.yaml"
APPROVAL_RELATIVE_PATH = "narration/approval.json"
PROJECT_RELATIVE_PATH = "workflow.yaml"


def _scrub_paths(value: Any, start_path: Path) -> Any:
    """Replace project-local absolute paths in engine messages/payloads."""
    if not isinstance(value, str):
        return value
    resolved_parent = start_path.resolve().parent
    candidates = (
        (str(resolved_parent / "narration" / "script.yaml"), SCRIPT_RELATIVE_PATH),
        (str(resolved_parent / "narration" / "approval.json"), APPROVAL_RELATIVE_PATH),
        (str(resolved_parent / start_path.name), PROJECT_RELATIVE_PATH),
        (str(start_path), PROJECT_RELATIVE_PATH),
        (str(start_path.resolve()), PROJECT_RELATIVE_PATH),
        (str(start_path.resolve().parent), "."),
        (str(start_path.parent), "."),
    )
    message = value
    for old, new in candidates:
        if old:
            message = message.replace(old, new).replace(old.replace("\\", "/"), new)
    return message


def _scrub_nested_paths(value: Any, start_path: Path) -> Any:
    if isinstance(value, dict):
        return {key: _scrub_nested_paths(part, start_path) for key, part in value.items()}
    if isinstance(value, list):
        return [_scrub_nested_paths(part, start_path) for part in value]
    return _scrub_paths(value, start_path)


def _resolve_script_path(start_path: Path) -> Path:
    try:
        return resolve_project_reference(
            start_path.parent,
            SCRIPT_RELATIVE_PATH,
            label="narration script path",
        )
    except PathPolicyError as error:
        raise ValidationError(error.message, code="invalid_script_path") from error


def _validation_details(
    payload: Any, error: PydanticValidationError
) -> dict[str, Any]:
    """Map a Pydantic script validation error to segment/field details."""
    raw_segments = payload.get("segments") if isinstance(payload, dict) else None

    def segment_id(index: int) -> str | None:
        # ``index`` is a zero-based Pydantic location; details expose 1-based.
        if isinstance(raw_segments, list) and 0 <= index < len(raw_segments):
            item = raw_segments[index]
            if isinstance(item, dict):
                value = item.get("id")
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return None

    errors: list[dict[str, Any]] = []
    for item in error.errors():
        location = tuple(item.get("loc", ()))
        segment_index: int | None = None
        field: str | None = None
        if (
            len(location) >= 2
            and location[0] == "segments"
            and isinstance(location[1], int)
        ):
            raw_index = location[1]
            segment_index = raw_index + 1
            if len(location) >= 3:
                field = ".".join(str(part) for part in location[2:])
        elif location:
            raw_index = None
            field = ".".join(str(part) for part in location)
        else:
            raw_index = None
        message = str(item.get("msg", "invalid value"))
        prefix = "Value error, "
        if message.startswith(prefix):
            message = message[len(prefix):]
        entry: dict[str, Any] = {
            "segmentIndex": segment_index,
            "segmentId": (
                segment_id(raw_index)
                if raw_index is not None
                else None
            ),
            "field": field,
            "message": message,
        }
        errors.append(entry)
    return {"errors": errors}


def _invalid_script(
    message: str, details: dict[str, Any] | None = None, start_path: Path | None = None
) -> ValidationError:
    safe_message = _scrub_paths(message, start_path) if start_path is not None else message
    safe_details = _scrub_nested_paths(details, start_path) if start_path is not None else details
    return ValidationError(
        safe_message,
        code="invalid_narration_script",
        details=safe_details,
    )


class NarrationService:
    """Script workspace operations for the active project session."""

    def __init__(self, projects: ProjectService) -> None:
        self._projects = projects
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _load_project(session_path: Path) -> Project:
        try:
            return load_project(session_path)
        except Exception as error:
            raise ValidationError(
                _scrub_paths(
                    f"this project is not a valid Vouchreel configuration: {error}",
                    session_path,
                ),
                code="invalid_project",
            ) from error

    @staticmethod
    def _parse_candidate(payload: Any) -> NarrationScript:
        if not isinstance(payload, dict):
            raise ValidationError(
                "script must be a JSON object", code="invalid_request"
            )
        try:
            return NarrationScript.model_validate(payload)
        except PydanticValidationError as error:
            raise _invalid_script(
                "The narration script is not valid.",
                _validation_details(payload, error),
            ) from error

    @staticmethod
    def _blockers(
        script: NarrationScript, project: Project, session_path: Path
    ) -> list[str]:
        try:
            return approval_blockers(script, project, session_path.resolve().parent)
        except NarrationScriptError as error:
            raise _invalid_script(str(error), start_path=session_path) from error

    def _review_segment(
        self, segment, project: Project, project_dir: Path
    ) -> dict[str, Any]:
        action_name = (
            project.workflow[segment.step - 1].action
            if 1 <= segment.step <= len(project.workflow)
            else None
        )
        return {
            "id": segment.id,
            "step": segment.step,
            "action": action_name,
            "text": segment.text,
            "status": segment.status,
            "review_reasons": list(segment.review_reasons),
            "overflow": segment.overflow,
            "provenance": segment.provenance.model_dump(mode="json"),
            "uploaded_audio": segment.uploaded_audio,
            "disposition": segment.disposition,
            "omission_reason": segment.omission_reason,
            "review_state": segment_review_state(segment, project_dir),
            "review_issues": segment_review_issues(segment, project_dir),
        }

    def _candidate_review(
        self,
        session_path: Path,
        project: Project,
        script: NarrationScript,
        *,
        script_label: str,
    ) -> dict[str, Any]:
        """Build the same review shape as ``review_script`` for a candidate."""
        mapping_errors = script_mapping_errors(script, project)
        approval = _scrub_nested_paths(
            check_approval(session_path, project, script), session_path
        )
        project_dir = session_path.resolve().parent
        segments = [
            self._review_segment(segment, project, project_dir)
            for segment in script.segments
        ]
        ready = sum(segment["review_state"] == "ready" for segment in segments)
        needs_review = sum(
            segment["review_state"] == "needs_review" for segment in segments
        )
        omitted = sum(
            segment["review_state"] == "omitted" for segment in segments
        )
        return _scrub_nested_paths(
            {
                "project": str(session_path),
                "script": script_label,
                "schema_version": script.schema_version,
                "generator": script.generator.model_dump(mode="json"),
                "approval": approval,
                "mapping_valid": not mapping_errors,
                "validation_errors": mapping_errors,
                "blockers": self._blockers(script, project, session_path),
                "summary": {
                    "segments": len(segments),
                    "ready": ready,
                    "needs_review": needs_review,
                    "omitted": omitted,
                },
                "segments": segments,
            },
            session_path,
        )

    def _enrich_script_with_review(
        self, script_payload: dict[str, Any], review: dict[str, Any]
    ) -> dict[str, Any]:
        """Copy computed review_state/review_issues from review into script segments.

        ``review_state`` and ``review_issues`` are engine-computed and are not
        stored on ``ScriptSegment``, so a raw ``model_dump`` omits them.  The
        frontend reads them from the script payload (not the review payload)
        for the selected segment, so they must be present on both.  This also
        makes the server payload safe to echo back on save: the fields are
        valid on ``ScriptSegment`` and are stripped before persistence.
        """
        review_segments_by_id = {
            segment["id"]: segment for segment in review.get("segments", [])
        }
        for segment in script_payload.get("segments", []):
            review_segment = review_segments_by_id.get(segment["id"])
            if review_segment:
                segment["review_state"] = review_segment.get(
                    "review_state", "needs_review"
                )
                segment["review_issues"] = review_segment.get("review_issues", [])
        return script_payload

    def _state_for(
        self, session_path: Path, project: Project, path: Path
    ) -> dict[str, Any]:
        if not path.is_file():
            return {
                "available": False,
                "scriptPath": SCRIPT_RELATIVE_PATH,
                "scriptSha256": None,
                "script": None,
                "review": None,
            }
        script_sha256 = document_sha256(path)
        try:
            script = load_script(path)
            review = review_script(session_path)
        except NarrationScriptError as error:
            raise _invalid_script(
                f"The saved narration script could not be read: {error}",
                {"source": SCRIPT_RELATIVE_PATH},
                start_path=session_path,
            ) from error
        review = _scrub_nested_paths(review, session_path)
        review["blockers"] = self._blockers(script, project, session_path)

        # Enrich script segments with computed review state so the frontend can
        # display effective review state (ready / needs_review / omitted) and
        # review issues directly from the script payload, not only from the
        # review payload.  Without them the frontend crashes on first render
        # when a saved script exists.
        script_payload = self._enrich_script_with_review(
            script.model_dump(mode="json"), review
        )

        return {
            "available": True,
            "scriptPath": SCRIPT_RELATIVE_PATH,
            "scriptSha256": script_sha256,
            "script": script_payload,
            "review": review,
        }

    # ------------------------------------------------------------------
    # Public operations
    # ------------------------------------------------------------------

    def current(self) -> dict[str, Any]:
        """Return the saved script and its engine review, if one exists."""
        with self._lock:
            session = self._projects.require_current()
            project = self._load_project(session.path)
            return self._state_for(
                session.path, project, _resolve_script_path(session.path)
            )

    def draft(self) -> dict[str, Any]:
        """Draft a candidate script from project evidence without writing it."""
        with self._lock:
            session = self._projects.require_current()
            path = _resolve_script_path(session.path)
            if path.exists():
                raise ConflictError(
                    "A narration script already exists for this project. Edit the "
                    "saved script instead of drafting a new one.",
                    code="narration_script_exists",
                )
            project = self._load_project(session.path)
            try:
                script = draft_project_script(session.path)
            except NarrationScriptError as error:
                raise _invalid_script(
                    f"The narration script could not be drafted: {error}",
                    start_path=session.path,
                ) from error
            review = self._candidate_review(
                session.path,
                project,
                script,
                script_label=SCRIPT_RELATIVE_PATH,
            )
            return {
                "script": self._enrich_script_with_review(
                    script.model_dump(mode="json"), review
                ),
                "review": review,
            }

    def preview(self, payload: Any) -> dict[str, Any]:
        """Validate and review a candidate script without writing it."""
        with self._lock:
            session = self._projects.require_current()
            project = self._load_project(session.path)
            script = self._parse_candidate(payload)
            review = self._candidate_review(
                session.path,
                project,
                script,
                script_label=SCRIPT_RELATIVE_PATH,
            )
            return {
                "script": self._enrich_script_with_review(
                    script.model_dump(mode="json"), review
                ),
                "review": review,
            }

    def save(
        self, payload: Any, expected_sha256: str | None
    ) -> dict[str, Any]:
        """Validate and atomically save an edited narration script."""
        with self._lock:
            session = self._projects.require_current()
            path = _resolve_script_path(session.path)
            project = self._load_project(session.path)
            exists = path.is_file()
            current_sha256 = document_sha256(path) if exists else None

            if expected_sha256 is None:
                if exists:
                    raise ConflictError(
                        "A narration script was created on disk since this screen "
                        "loaded; reload before saving.",
                        code="stale_script",
                    )
            elif not exists or current_sha256 != expected_sha256:
                raise ConflictError(
                    "The narration script changed on disk since it was loaded; "
                    "reload the script before saving.",
                    code="stale_script",
                )

            candidate = self._parse_candidate(payload)
            if exists:
                try:
                    current = load_script(path)
                except NarrationScriptError as error:
                    raise _invalid_script(
                        f"The saved narration script could not be read: {error}",
                        {"source": SCRIPT_RELATIVE_PATH},
                        start_path=session.path,
                    ) from error
                candidate = self._merge_with_current(
                    current, candidate, session.path.resolve().parent
                )
            else:
                mapping_errors = script_mapping_errors(candidate, project)
                if mapping_errors:
                    raise _invalid_script(
                        "The narration script does not match the current workflow.",
                        {
                            "errors": [
                                {
                                    "segmentIndex": None,
                                    "segmentId": None,
                                    "field": "segments",
                                    "message": message,
                                }
                                for message in mapping_errors
                            ]
                        },
                        start_path=session.path,
                    )

            try:
                write_script(candidate, path)
            except OSError as error:
                raise AppError(
                    "could not save the narration script",
                    code="narration_write_error",
                    status=500,
                ) from error

            return self._state_for(session.path, project, path)

    def _merge_with_current(
        self, current: NarrationScript, candidate: NarrationScript, project_dir: Path
    ) -> NarrationScript:
        """Keep segment identity, order and immutable fields from the file.

        Computes the effective review state from content validation rather
        than trusting the frontend-provided status.  Saving valid narration
        is the user's explicit acceptance of that narration.
        """
        errors: list[dict[str, Any]] = []
        if len(candidate.segments) != len(current.segments):
            errors.append(
                {
                    "segmentIndex": None,
                    "segmentId": None,
                    "field": "segments",
                    "message": "Segments cannot be added or removed in this editor.",
                }
            )
        else:
            for index, (saved, proposed) in enumerate(
                zip(current.segments, candidate.segments)
            ):
                position = index + 1
                if proposed.step != saved.step or proposed.id != saved.id:
                    errors.append(
                        {
                            "segmentIndex": position,
                            "segmentId": saved.id,
                            "field": "step",
                            "message": (
                                "Segment identity, step mapping and ordering "
                                "cannot be changed."
                            ),
                        }
                    )
                if proposed.overflow != saved.overflow:
                    errors.append(
                        {
                            "segmentIndex": position,
                            "segmentId": saved.id,
                            "field": "overflow",
                            "message": "Overflow policy cannot be changed in this editor.",
                        }
                    )
                if proposed.provenance != saved.provenance:
                    errors.append(
                        {
                            "segmentIndex": position,
                            "segmentId": saved.id,
                            "field": "provenance",
                            "message": "Segment provenance cannot be changed in this editor.",
                        }
                    )
                if proposed.uploaded_audio != saved.uploaded_audio:
                    errors.append(
                        {
                            "segmentIndex": position,
                            "segmentId": saved.id,
                            "field": "uploaded_audio",
                            "message": "Uploaded audio cannot be changed in this editor.",
                        }
                    )
        if errors:
            raise _invalid_script(
                "The narration script contains unsupported changes.", {"errors": errors}
            )

        # Compute effective review state from content validation.  The frontend
        # may propose a status, but the backend is authoritative:
        #   * disposition -> omitted: ready (omission is complete, no narration)
        #   * disposition -> required + valid content: ready (save = acceptance)
        #   * disposition -> required + empty/incomplete: needs_review
        #   * text changed + valid content: ready (save = acceptance)
        #   * text changed + empty/incomplete: needs_review
        #   * no content change: keep the existing status
        merged_segments = []
        for saved, proposed in zip(current.segments, candidate.segments):
            text_changed = proposed.text != saved.text
            disposition_changed = (
                proposed.disposition != saved.disposition
                or proposed.omission_reason != saved.omission_reason
            )

            if disposition_changed:
                if proposed.disposition == DISPOSITION_OMITTED:
                    # Intentional omission: complete, no narration required.
                    effective_status = "ready"
                    effective_reasons = []
                else:
                    # Restored to required narration.
                    if not segment_content_problems(proposed, project_dir):
                        effective_status = "ready"
                        effective_reasons = []
                    else:
                        effective_status = "needs_review"
                        effective_reasons = ["narration_required"]
            elif text_changed:
                if not segment_content_problems(proposed, project_dir):
                    effective_status = "ready"
                    effective_reasons = []
                else:
                    effective_status = "needs_review"
                    effective_reasons = ["narration_text_empty"]
            else:
                # No content change: preserve the existing review state.
                effective_status = saved.status
                effective_reasons = list(saved.review_reasons)

            merged_segments.append(
                {
                    "id": saved.id,
                    "step": saved.step,
                    "text": proposed.text,
                    "status": effective_status,
                    "review_reasons": effective_reasons,
                    "overflow": saved.overflow,
                    "provenance": saved.provenance.model_dump(mode="json"),
                    "uploaded_audio": saved.uploaded_audio,
                    "disposition": proposed.disposition,
                    "omission_reason": proposed.omission_reason,
                }
            )
        merged = [
            NarrationScript.model_validate(
                {
                    "schema_version": current.schema_version,
                    "generator": current.generator.model_dump(mode="json"),
                    "segments": merged_segments,
                }
            )
        ]
        return merged[0]
