"""Narration script drafting, review, editing and engine configuration for the GUI.

This service is a thin adapter over :mod:`vouchreel.narration_script`. It never
implements drafting, hashing, approval-state checks or blocker rules itself:
those remain owned by the narration engine. The GUI layer adds only:

* the locked active-project session;
* optimistic concurrency for ``narration/script.yaml`` using its byte hash;
* strict protection of segment identity, ordering and immutable segment
  fields when an existing script is edited;
* TTS engine configuration retrieval, validation and persistence;
* narration approval triggered through the engine's ``approve_script()``
  contract (approval binds script content and workflow identity only;
  synthesis settings are recorded as a snapshot and do not gate freshness);
* GUI-triggered synthesis delegated to the engine's ``synthesize_project()``
  orchestration on a tracked, non-cancellable ``JobManager`` job, plus a
  grounded per-segment audio read model (freshness via ``synthesis_key_for``);
* safe translation of engine/validation errors into application errors.

Audio import, playback and waveform display remain out of scope for this
slice (GUI-06.4).
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError as PydanticValidationError

from ..config import Project, load_project
from ..narration import (
    NarrationError,
    audio_manifest_path,
    load_audio_manifest,
    synthesis_key_for,
    synthesize_project,
)
from ..narration_script import (
    DISPOSITION_OMITTED,
    DISPOSITION_REQUIRED,
    NarrationScript,
    NarrationScriptError,
    TtsConfig,
    approve_script,
    approval_blockers,
    approval_path,
    check_approval,
    create_tts_config,
    draft_project_script,
    load_approval,
    load_script,
    project_tts_config,
    resolve_synthesis_tts,
    review_script,
    segment_content_problems,
    segment_review_issues,
    segment_review_state,
    script_mapping_errors,
    tts_settings_sha256,
    write_script,
)
from ..tts import SAPI_INSTALL_HINT, SapiTtsError, list_sapi_voices
from ..tts_sherpa import SHERPA_INSTALL_HINT, SherpaTtsError
from .errors import AppError, ConflictError, ValidationError
from .file_policy import PathPolicyError, resolve_project_reference
from .jobs import TERMINAL_STATES, JobManager
from .persistence import document_sha256, update_project_document
from .projects import ProjectService

SCRIPT_RELATIVE_PATH = "narration/script.yaml"
APPROVAL_RELATIVE_PATH = "narration/approval.json"
PROJECT_RELATIVE_PATH = "workflow.yaml"
SYNTHESIS_JOB_KIND = "narration_synthesis"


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

    def __init__(
        self,
        projects: ProjectService,
        jobs: JobManager | None = None,
        *,
        synthesis_runner: Callable[[Path], Any] | None = None,
    ) -> None:
        self._projects = projects
        self._jobs = jobs if jobs is not None else JobManager()
        self._synthesis_runner = synthesis_runner or synthesize_project
        self._lock = threading.RLock()
        self._synthesis_projects: dict[str, Path] = {}
        self._synthesis_results: dict[str, dict[str, Any]] = {}
        self._synthesis_audio: dict[str, dict[str, Any]] = {}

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

    # ------------------------------------------------------------------
    # TTS engine configuration
    # ------------------------------------------------------------------

    def current_tts(self) -> dict[str, Any]:
        """Return the current TTS configuration for the active project."""
        with self._lock:
            session = self._projects.require_current()
            project = self._load_project(session.path)
            tts = project.tts
            doc_sha256 = document_sha256(session.path)
            if tts is None:
                return {
                    "tts": None,
                    "settings_sha256": None,
                    "documentSha256": doc_sha256,
                }
            return {
                "tts": tts.model_dump(mode="json"),
                "settings_sha256": tts.settings_sha256,
                "documentSha256": doc_sha256,
            }

    def available_engines(self) -> dict[str, Any]:
        """Return available TTS engines with availability diagnostics."""
        with self._lock:
            session = self._projects.require_current()
            engines: list[dict[str, Any]] = []

            # SAPI5
            sapi_available = (
                sys.platform == "win32"
                and importlib.util.find_spec("pyttsx3") is not None
            )
            sapi_diagnostic: str | None = None
            sapi_hint: str | None = None
            if not sapi_available:
                if sys.platform != "win32":
                    sapi_diagnostic = (
                        "Windows SAPI5 TTS is only supported on Windows "
                        f"(current platform: {sys.platform}). "
                        "Use an explicit provider implementation on this platform, "
                        "or upload prerecorded audio. No fallback TTS engine is selected."
                    )
                else:
                    sapi_diagnostic = "pyttsx3 is not installed."
                    sapi_hint = SAPI_INSTALL_HINT
            engines.append(
                {
                    "engine": "sapi",
                    "available": sapi_available,
                    "diagnostic": sapi_diagnostic,
                    "install_hint": sapi_hint,
                }
            )

            # Sherpa / Kokoro
            sherpa_available = importlib.util.find_spec("sherpa_onnx") is not None
            sherpa_hint: str | None = None
            if not sherpa_available:
                sherpa_hint = SHERPA_INSTALL_HINT
            engines.append(
                {
                    "engine": "sherpa",
                    "available": sherpa_available,
                    "diagnostic": None,
                    "install_hint": sherpa_hint,
                }
            )

            # Provider
            engines.append(
                {
                    "engine": "provider",
                    "available": True,
                    "diagnostic": None,
                    "install_hint": None,
                }
            )

            return {"engines": engines}

    def sapi_voices(self) -> dict[str, Any]:
        """Return available SAPI5 voices.

        Each voice carries a canonical ``value``: the exact identity the
        frontend must submit back. Some SAPI5 drivers report an empty
        ``id``; the provider matches an approved voice by id *or* name, so
        the value falls back to the name in that case. Voices with neither
        identity cannot be selected honestly and are omitted.
        """
        with self._lock:
            session = self._projects.require_current()
            try:
                voices = list_sapi_voices()
            except SapiTtsError as error:
                return {"voices": [], "error": str(error)}
            result: list[dict[str, Any]] = []
            seen: set[str] = set()
            for voice in voices:
                value = voice.id or voice.name
                if not value or value in seen:
                    continue
                seen.add(value)
                result.append(
                    {
                        "id": voice.id,
                        "name": voice.name,
                        "value": value,
                        "languages": list(voice.languages),
                        "gender": voice.gender,
                    }
                )
            return {"voices": result}

    def validate_tts_config(self, config_dict: dict[str, Any]) -> dict[str, Any]:
        """Validate a proposed TTS configuration without saving it."""
        with self._lock:
            session = self._projects.require_current()
            try:
                config = create_tts_config(
                    engine=config_dict.get("engine", "sapi"),
                    provider_spec=config_dict.get("provider_spec"),
                    voice=config_dict.get("voice"),
                    model_dir=config_dict.get("model_dir"),
                    speaker_id=config_dict.get("speaker_id"),
                    lexicon=config_dict.get("lexicon"),
                    options=config_dict.get("options"),
                    project_dir=session.path.resolve().parent,
                )
            except ValueError as error:
                raise ValidationError(str(error), code="invalid_tts_config") from error
            return config.model_dump(mode="json")

    def save_tts_config(
        self, config_dict: dict[str, Any], expected_sha256: str | None
    ) -> dict[str, Any]:
        """Validate and save a TTS configuration to the project document."""
        with self._lock:
            session = self._projects.require_current()
            if expected_sha256 is not None and expected_sha256 != document_sha256(
                session.path
            ):
                raise ConflictError(
                    "the project file changed on disk since it was loaded; "
                    "reload the project",
                    code="stale_document",
                )

            # Validate the config before saving
            try:
                config = create_tts_config(
                    engine=config_dict.get("engine", "sapi"),
                    provider_spec=config_dict.get("provider_spec"),
                    voice=config_dict.get("voice"),
                    model_dir=config_dict.get("model_dir"),
                    speaker_id=config_dict.get("speaker_id"),
                    lexicon=config_dict.get("lexicon"),
                    options=config_dict.get("options"),
                    project_dir=session.path.resolve().parent,
                )
            except ValueError as error:
                raise ValidationError(str(error), code="invalid_tts_config") from error

            patch = {"tts": config.model_dump(mode="json")}
            update_project_document(session.path, patch)
            self._projects._open_file(session.path, remember=False)

            project = self._load_project(session.path)
            return {
                "tts": project.tts.model_dump(mode="json")
                if project.tts
                else None,
                "settings_sha256": project.tts.settings_sha256
                if project.tts
                else None,
                "documentSha256": document_sha256(session.path),
            }

    def approve_narration(self) -> dict[str, Any]:
        """Approve the saved narration script's content and workflow mapping.

        Loads the current saved script, runs the engine's actual
        review/blocker validation, and writes a hash-bound approval via
        ``approve_script()``.  The frontend never constructs or asserts an
        approval record; it only triggers the backend-owned approval.

        Approval is bound to the exact saved script speech content and
        workflow identity.  The saved project TTS configuration is recorded
        in the approval as a snapshot (for CLI/doctor compatibility), but
        synthesis settings do **not** gate approval freshness: changing
        WPM, volume, voice or model settings afterwards leaves approval
        valid and instead makes previously generated audio stale through
        the synthesis key.  Returns the authoritative approval state.
        """
        with self._lock:
            session = self._projects.require_current()
            project = self._load_project(session.path)
            script_path = _resolve_script_path(session.path)
            if not script_path.is_file():
                raise ValidationError(
                    "No narration script exists. Draft and save a script before "
                    "approving.",
                    code="narration_script_missing",
                )
            try:
                script = load_script(script_path)
            except NarrationScriptError as error:
                raise _invalid_script(
                    f"The saved narration script could not be read: {error}",
                    {"source": SCRIPT_RELATIVE_PATH},
                    start_path=session.path,
                ) from error

            # Run the engine's actual review and blocker validation.
            blockers = self._blockers(script, project, session.path)
            if blockers:
                raise ValidationError(
                    "Cannot approve narration script: " + "; ".join(blockers),
                    code="narration_approval_blocked",
                    details={"blockers": blockers},
                )

            # Record the saved synthesis configuration as a snapshot in the
            # approval document (CLI/doctor compatibility).  It does not gate
            # approval freshness: ``check_approval`` binds approval only to
            # script content and workflow identity.
            project_dir = session.path.resolve().parent
            try:
                tts = project_tts_config(project, project_dir)
            except NarrationScriptError as error:
                raise _invalid_script(str(error), start_path=session.path) from error
            try:
                approval = approve_script(session.path, tts=tts)
            except NarrationScriptError as error:
                raise ValidationError(str(error), code="narration_approval_failed") from error

            # Return the authoritative post-approval state (content-bound).
            state = check_approval(session.path, project, script)
            synthesis_digest = tts.settings_sha256 if tts else None
            return {
                "approval": state,
                "tts": tts.model_dump(mode="json") if tts else None,
                "script_sha256": approval.script_sha256,
                "workflow_sha256": approval.workflow_sha256,
                "settings_sha256": synthesis_digest,
                "synthesis_settings_sha256": synthesis_digest,
                "blockers": [],
            }

    # ------------------------------------------------------------------
    # Synthesis (GUI-06.3.3)
    # ------------------------------------------------------------------

    def _file_sha256(self, path: Path) -> str | None:
        try:
            from ..narration import _sha256_file

            return _sha256_file(path)
        except Exception:
            return None

    def _engine_available(self, engine: str) -> tuple[bool, str | None]:
        engines = {
            e["engine"]: e for e in self.available_engines()["engines"]
        }
        info = engines.get(engine)
        if info is None:
            return False, f"unknown narration engine {engine!r}"
        if info["available"]:
            return True, None
        hint = info.get("install_hint")
        diagnostic = info.get("diagnostic") or "engine is unavailable"
        return False, (f"{diagnostic} {hint}".strip() if hint else diagnostic)

    def audio_state(self) -> dict[str, Any]:
        """Return the grounded per-segment audio read model for the saved script."""
        with self._lock:
            session = self._projects.require_current()
            project = self._load_project(session.path)
            project_dir = session.path.resolve().parent
            script_path = _resolve_script_path(session.path)

            approval_state: dict[str, Any] = {
                "state": "not_approved",
                "reasons": ["approval file does not exist"],
            }
            tts = None
            approval = None
            tts_error: str | None = None
            blockers: list[str] = []
            script = None
            if script_path.is_file():
                try:
                    script = load_script(script_path)
                except NarrationScriptError as error:
                    raise _invalid_script(
                        f"The saved narration script could not be read: {error}",
                        {"source": SCRIPT_RELATIVE_PATH},
                        start_path=session.path,
                    ) from error
                approval_state = _scrub_nested_paths(
                    check_approval(session.path, project, script), session.path
                )
                blockers = self._blockers(script, project, session.path)
                # Resolve the synthesis configuration in effect now.
                if approval_path(session.path).is_file():
                    try:
                        approval = load_approval(approval_path(session.path))
                    except NarrationScriptError:
                        approval = None
                try:
                    tts = resolve_synthesis_tts(project, approval, project_dir)
                except NarrationScriptError as error:
                    tts_error = _scrub_paths(str(error), session.path)

            engine_available = True
            engine_diagnostic: str | None = None
            if tts is not None:
                engine_available, engine_diagnostic = self._engine_available(tts.engine)
            elif tts_error:
                engine_available = False
                engine_diagnostic = tts_error

            can_synthesize = bool(
                script is not None
                and approval_state["state"] == "approved"
                and not blockers
                and tts_error is None
                and (
                    tts is not None
                    or all(
                        s.disposition == DISPOSITION_OMITTED or s.uploaded_audio
                        for s in script.segments
                    )
                )
                and engine_available
            )

            # Load the audio manifest if present (absent => no audio yet).
            manifest = None
            manifest_error: str | None = None
            manifest_file = audio_manifest_path(session.path)
            if manifest_file.is_file():
                try:
                    manifest = load_audio_manifest(manifest_file)
                except Exception as error:  # NarrationError on corrupt manifest
                    manifest_error = _scrub_paths(str(error), session.path)

            segments: list[dict[str, Any]] = []
            if script is not None:
                for segment in sorted(script.segments, key=lambda s: s.step):
                    disposition = segment.disposition
                    entry = manifest.segments.get(segment.id) if manifest else None
                    base: dict[str, Any] = {
                        "id": segment.id,
                        "step": segment.step,
                        "disposition": disposition,
                        "omissionReason": segment.omission_reason,
                        "uploadedAudio": segment.uploaded_audio,
                        "available": False,
                        "freshness": "missing",
                        "source": None,
                        "audio": None,
                        "durationSeconds": None,
                        "codec": None,
                        "sampleRate": None,
                        "channels": None,
                        "engine": None,
                        "voice": None,
                        "settingsSha256": None,
                        "error": None,
                    }
                    if disposition == DISPOSITION_OMITTED:
                        base["freshness"] = "omitted"
                        base["source"] = "omitted"
                        segments.append(base)
                        continue
                    if entry is not None:
                        base.update(
                            {
                                "available": True,
                                "source": entry.source,
                                "audio": entry.audio,
                                "durationSeconds": entry.duration_s,
                                "codec": entry.codec,
                                "sampleRate": entry.sample_rate,
                                "channels": entry.channels,
                                "engine": entry.engine,
                                "voice": entry.voice,
                                "settingsSha256": entry.settings_sha256,
                            }
                        )
                    if entry is None:
                        base["freshness"] = "missing"
                        if segment.uploaded_audio:
                            uploaded_path = project_dir / segment.uploaded_audio
                            if uploaded_path.is_file():
                                base["freshness"] = "stale"
                                base["source"] = "uploaded"
                                base["audio"] = segment.uploaded_audio
                                base["available"] = True
                                base["error"] = (
                                    "Uploaded audio has not been materialized by a synthesis run yet."
                                )
                        segments.append(base)
                        continue
                    # Entry exists: freshness via the engine synthesis key.
                    audio_path = project_dir / entry.audio
                    if not audio_path.is_file():
                        base["freshness"] = "stale"
                        base["error"] = "Audio file is missing; regenerate it."
                        segments.append(base)
                        continue
                    actual_sha = self._file_sha256(audio_path)
                    if actual_sha is None or actual_sha != entry.audio_sha256:
                        base["freshness"] = "stale"
                        base["error"] = "Audio file does not match the manifest; regenerate it."
                        segments.append(base)
                        continue
                    if entry.source == "uploaded":
                        base["freshness"] = "current"
                    elif tts is None:
                        base["freshness"] = "stale"
                        base["error"] = "No synthesis configuration is recorded; configure an engine and regenerate."
                    else:
                        _, expected_key = synthesis_key_for(segment.text, tts)
                        if (
                            entry.synthesis_key == expected_key
                            and entry.text_sha256 is not None
                            and entry.settings_sha256 == tts.settings_sha256
                        ):
                            base["freshness"] = "current"
                        else:
                            base["freshness"] = "stale"
                            base["error"] = (
                                "Audio was generated with different narration text or "
                                "synthesis settings; regenerate it."
                            )
                    segments.append(base)

            ready_reasons: list[str] = []
            if script is None:
                ready_reasons.append("No narration script exists. Draft and save a script first.")
            if approval_state["state"] != "approved":
                ready_reasons.append("Narration is not approved. Approve the saved script first.")
            if blockers:
                ready_reasons.append(f"{len(blockers)} review blocker(s) must be resolved first.")
            if tts_error:
                ready_reasons.append("Synthesis configuration is invalid.")
            elif tts is None and can_synthesize is not True:
                generated = script is not None and any(
                    s.disposition != DISPOSITION_OMITTED and not s.uploaded_audio
                    for s in script.segments
                )
                if generated:
                    ready_reasons.append("No synthesis engine is configured yet.")
            if not engine_available and engine_diagnostic:
                ready_reasons.append(engine_diagnostic)
            if manifest_error:
                ready_reasons.append(manifest_error)

            return _scrub_nested_paths(
                {
                    "scriptAvailable": script is not None,
                    "approval": approval_state,
                    "blockers": blockers,
                    "tts": tts.model_dump(mode="json") if tts else None,
                    "settingsSha256": tts.settings_sha256 if tts else None,
                    "engineAvailable": engine_available,
                    "engineDiagnostic": engine_diagnostic,
                    "canSynthesize": can_synthesize,
                    "readyReasons": ready_reasons,
                    "manifestError": manifest_error,
                    "segments": segments,
                },
                session.path,
            )

    def _active_synthesis_job(self):
        for job in self._jobs.list():
            if job.kind == SYNTHESIS_JOB_KIND and job.state not in TERMINAL_STATES:
                return job
        return None

    def _latest_synthesis_job(self, project_path: Path):
        active = self._active_synthesis_job()
        if active is not None and self._synthesis_projects.get(active.id) == project_path:
            return active
        for job in reversed(self._jobs.list()):
            if (
                job.kind == SYNTHESIS_JOB_KIND
                and self._synthesis_projects.get(job.id) == project_path
            ):
                return job
        return None

    def synthesis_status(self) -> dict[str, Any]:
        """Return job state plus the authoritative audio read model.

        While a synthesis job is active, the last authoritative audio snapshot
        taken before it started is returned instead of re-reading the project
        document.  This keeps status polling responsive and avoids reading
        ``workflow.yaml`` concurrently with the worker's atomic commit (on
        Windows an open read handle can make ``os.replace`` fail).  Once the
        job reaches a terminal state the read model is recomputed from disk.
        """
        with self._lock:
            session = self._projects.require_current()
            job = self._latest_synthesis_job(session.path)
            result = (
                self._synthesis_results.get(job.id) if job is not None else None
            )
            if job is not None and job.state not in TERMINAL_STATES:
                audio = self._synthesis_audio.get(session.path)
                if audio is None:
                    audio = self.audio_state()
            else:
                audio = self.audio_state()
            return {
                "job": job.to_dict() if job is not None else None,
                "result": result,
                "audio": audio,
            }

    def start_synthesis(self) -> dict[str, Any]:
        """Start GUI-triggered synthesis as a tracked, non-cancellable job.

        Preflight mirrors the engine gates (approved, no blockers, synthesis
        configuration resolved, engine available) and raises before any job
        is created.  Execution delegates entirely to ``synthesize_project()``;
        its atomic commit means a job never reports complete when required
        segments failed, and previous audio is preserved on failure.
        """
        with self._lock:
            session = self._projects.require_current()
            audio = self.audio_state()
            if audio["approval"]["state"] != "approved":
                reasons = "; ".join(audio["approval"].get("reasons", [])) or audio["approval"]["state"]
                raise ConflictError(
                    f"Narration approval is {audio['approval']['state']}: {reasons} "
                    "Approve the saved script before synthesis.",
                    code="narration_not_approved",
                )
            if audio["blockers"]:
                raise ValidationError(
                    "Cannot synthesize: " + "; ".join(audio["blockers"]),
                    code="narration_synthesis_blocked",
                    details={"blockers": audio["blockers"]},
                )
            if not audio["canSynthesize"]:
                detail = (audio.get("engineDiagnostic") or "Synthesis is not ready yet.")
                if audio.get("tts") is None and audio.get("segments") and any(
                    s["disposition"] != "omitted" and not s.get("uploadedAudio")
                    for s in audio["segments"]
                ):
                    detail = (
                        "No synthesis engine is configured. Choose an engine and "
                        "voice in Narration configuration, then synthesize."
                    )
                raise ValidationError(
                    detail,
                    code="narration_synthesis_not_ready",
                    details={"readyReasons": audio.get("readyReasons", [])},
                )
            if self._active_synthesis_job() is not None:
                raise ConflictError(
                    "A narration synthesis is already in progress.",
                    code="narration_synthesis_already_running",
                )
            job = self._jobs.create(
                SYNTHESIS_JOB_KIND, "Narration synthesis", cancellable=False
            )
            self._synthesis_projects[job.id] = session.path
            self._synthesis_audio[session.path] = audio
            thread = threading.Thread(
                target=self._execute_synthesis,
                args=(job.id, session.path),
                daemon=True,
                name="vouchreel-narration-synthesis",
            )
            thread.start()
            return {"job": job.to_dict()}

    def _execute_synthesis(self, job_id: str, project_path: Path) -> None:
        self._jobs.start(job_id)
        try:
            result = self._synthesis_runner(project_path)
        except NarrationError as error:
            message = _scrub_paths(str(error), project_path)
            print(
                f"[vouchreel] narration synthesis failed: {type(error).__name__}",
                flush=True,
            )
            self._jobs.fail(
                job_id,
                error={"code": "narration_synthesis_failed", "message": message},
                message=message,
            )
            return
        except Exception as error:  # defensive boundary: never leak internals
            print(f"[vouchreel] narration synthesis failed: {type(error).__name__}", flush=True)
            message = "Narration synthesis failed. Check the configured engine and try again."
            self._jobs.fail(
                job_id,
                error={"code": "narration_synthesis_failed", "message": message},
                message=message,
            )
            return
        payload = result.to_dict() if hasattr(result, "to_dict") else {}
        with self._lock:
            self._synthesis_results[job_id] = payload
        counts = payload.get("counts", {}) if isinstance(payload, dict) else {}
        self._jobs.succeed(
            job_id,
            "Synthesis complete: "
            f"generated={counts.get('generated', 0)}, "
            f"uploaded={counts.get('uploaded', 0)}, "
            f"reused-cache={counts.get('reused_cache', 0)}, "
            f"omitted={counts.get('omitted', 0)}.",
        )
