"""Assisted Narration script sidecars (AN-1).

This module owns the editable, versioned narration script artifact and its
hash-bound approval record.  It is deliberately additive: the project YAML
schema and the existing ``NarrationProvider`` synthesis contract are
unchanged, and nothing here calls a TTS provider or touches render/audio
planning.

Artifacts (project-relative, under ``<project-dir>/narration/``):

* ``script.yaml`` — strict ``NarrationScript`` with one segment per workflow
  step, provenance, review status and overflow policy.
* ``approval.json`` — strict ``NarrationApproval`` recording the canonical
  hashes the user approved.

Approval is a local integrity and consent record, not authentication: it
prevents accidental use of edited or unapproved speech and makes drift
visible.  It does not protect against a local user who edits both the script
and the recorded hashes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from .browser import (
    SENSITIVE_PAIRS,
    SENSITIVE_TOKENS,
    sanitize_text,
    sanitize_url,
)
from .config import Project, load_project
from .events import Event, read_events
from .narration import narration_text
from .recording import (
    INTERACTION_CLICKED,
    INTERACTION_NAVIGATED,
    INTERACTION_SELECTED,
    INTERACTION_TEXT_ENTERED,
)


SCRIPT_SCHEMA_VERSION = 1
APPROVAL_SCHEMA_VERSION = 1
NARRATION_DIRECTORY = "narration"
SCRIPT_FILENAME = "script.yaml"
APPROVAL_FILENAME = "approval.json"

DRAFT_GENERATOR_NAME = "deterministic-evidence-v1"
USER_GENERATOR_NAME = "user-import"

REASON_MISSING_EVIDENCE = "missing_evidence"
REASON_MISSING_SAFE_LABEL = "missing_safe_label"
REASON_MISSING_SAFE_URL = "missing_safe_url"
REASON_SENSITIVE_EVIDENCE = "sensitive_evidence"
REASON_REDACTED_EVIDENCE = "redacted_evidence"

# Derived review-state reasons (not persisted).  These explain why a segment
# that claims to be ready cannot be presented as ready.
REASON_MISSING_NARRATION_TEXT = "missing_narration_text"
REASON_UPLOADED_AUDIO_MISSING = "uploaded_audio_missing"

DISPOSITION_REQUIRED = "required"
DISPOSITION_OMITTED = "omitted"
OMISSION_REASONS = (
    "self_explanatory",
    "transition_only",
    "on_screen_text",
    "other",
)

_ACTION_EVENT_KINDS = {
    "click": INTERACTION_CLICKED,
    "type": INTERACTION_TEXT_ENTERED,
    "select": INTERACTION_SELECTED,
    "navigate": INTERACTION_NAVIGATED,
    # The recording layer currently emits the four interactions above; an
    # optional hover observation is accepted when supplied by a log/fixture.
    "hover": "interaction_hovered",
}
_STEP_HEADING = re.compile(r"^##\s+Step\s+(\d+)\s*$", re.IGNORECASE)
_REDACTION_MARKERS = ("<redacted>", "[redacted]")
_SAFE_LABEL_LIMIT = 120
# Contact details are sensitive as typed values (and are never read), but a
# visible field label such as "Email" is safe to narrate when no high-risk
# secret field is indicated.
_NON_SECRET_PII_TOKENS = {"email", "tel", "telephone", "mobile", "phone"}
_NARRATION_SENSITIVE_TOKENS = SENSITIVE_TOKENS - _NON_SECRET_PII_TOKENS
_NARRATION_SENSITIVE_PAIRS = {
    pair for pair in SENSITIVE_PAIRS if not (set(pair) & _NON_SECRET_PII_TOKENS)
}


class NarrationScriptError(RuntimeError):
    """Raised when a narration script or approval cannot be processed."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _non_empty(value: str, field_name: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"{field_name} must not be empty")
    return value


def _normalise_text(value: str) -> str:
    return " ".join(value.split())


def _relative_posix_path(value: str, field_name: str) -> str:
    raw = value.strip().replace("\\", "/")
    path = Path(raw)
    if not raw or raw.startswith("/") or path.is_absolute() or path.drive:
        raise ValueError(f"{field_name} must be a project-relative path")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ValueError(f"{field_name} must stay inside the project directory")
    return "/".join(parts)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _normalised_tts_options(options: dict[str, Any] | None) -> dict[str, Any]:
    if options is None:
        return {}
    if not isinstance(options, dict):
        raise ValueError("TTS options must be a mapping")
    result: dict[str, Any] = {}
    for key, value in options.items():
        if not isinstance(key, str) or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_.-]*", key
        ):
            raise ValueError(
                "TTS option names must start with a letter and use letters, "
                "digits, dots, underscores or hyphens"
            )
        if isinstance(value, bool):
            result[key] = value
        elif isinstance(value, int):
            result[key] = value
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError(f"TTS option {key!r} must be a finite number")
            result[key] = value
        elif isinstance(value, str):
            if not value.strip():
                raise ValueError(f"TTS option {key!r} must not be empty")
            result[key] = value.strip()
        else:
            raise ValueError(
                f"TTS option {key!r} must be a string, number or boolean"
            )
    return result


def tts_settings_sha256(
    *,
    engine: str,
    provider_spec: str | None,
    voice: str | None,
    options: dict[str, Any] | None,
    model_dir: str | None = None,
    speaker_id: int | None = None,
    lexicon: list[str] | None = None,
) -> str:
    """Return the canonical digest of speech-affecting TTS settings.

    The optional sherpa fields are omitted from the canonical payload when
    unset, preserving existing SAPI/provider digests and approvals.
    """
    payload: dict[str, Any] = {
        "engine": engine,
        "provider_spec": provider_spec,
        "voice": voice,
        "options": _normalised_tts_options(options),
    }
    if model_dir is not None:
        payload["model_dir"] = model_dir
    if speaker_id is not None:
        payload["speaker_id"] = speaker_id
    if lexicon is not None:
        payload["lexicon"] = list(lexicon)
    return _sha256_json(payload)


class TtsConfig(_StrictModel):
    """Explicit synthesis configuration bound into approval and cache keys."""

    engine: Literal["sapi", "sherpa", "provider"]
    provider_spec: str | None = None
    voice: str | None = None
    model_dir: str | None = None
    speaker_id: int | None = None
    lexicon: list[str] | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    settings_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("provider_spec", "voice", "model_dir")
    @classmethod
    def validate_optional_text(cls, value: str | None, info):
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError(f"{info.field_name} must not be empty when provided")
        return value

    @field_validator("speaker_id")
    @classmethod
    def validate_speaker_id(cls, value: int | None):
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("speaker_id must be a non-negative integer")
        return value

    @field_validator("lexicon")
    @classmethod
    def validate_lexicon(cls, value: list[str] | None):
        if value is None:
            return None
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("lexicon paths must be non-empty strings")
            cleaned.append(item.strip())
        if not cleaned:
            raise ValueError("lexicon must not be empty when provided")
        return cleaned

    @field_validator("options")
    @classmethod
    def validate_options(cls, value: dict[str, Any]):
        return _normalised_tts_options(value)

    @model_validator(mode="after")
    def validate_configuration(self):
        sherpa_fields = (
            self.model_dir,
            self.speaker_id,
            self.lexicon,
        )
        if self.engine == "sapi":
            if self.provider_spec is not None:
                raise ValueError("sapi TTS must not include a provider specification")
            if any(field is not None for field in sherpa_fields):
                raise ValueError(
                    "sapi TTS must not include sherpa model, speaker or lexicon settings"
                )
            if not self.voice:
                raise ValueError("sapi TTS requires an explicit voice identity")
            from .tts import SapiTtsError, validate_sapi_options

            try:
                validate_sapi_options(self.options)
            except SapiTtsError as error:
                raise ValueError(str(error)) from error
        elif self.engine == "sherpa":
            if self.provider_spec is not None:
                raise ValueError(
                    "sherpa TTS must not include a provider specification"
                )
            if self.voice is not None:
                raise ValueError(
                    "sherpa TTS uses --speaker-id, not --voice"
                )
            if self.options:
                raise ValueError(
                    "sherpa TTS does not accept --option settings; "
                    "use --model-dir, --speaker-id and --lexicon"
                )
            from .tts_sherpa import SherpaTtsError, validate_sherpa_settings

            try:
                validate_sherpa_settings(
                    model_dir=self.model_dir,
                    speaker_id=self.speaker_id,
                    lexicon=self.lexicon,
                )
            except SherpaTtsError as error:
                raise ValueError(str(error)) from error
        elif self.engine == "provider":
            if not self.provider_spec:
                raise ValueError("provider TTS requires provider_spec")
            if any(field is not None for field in sherpa_fields):
                raise ValueError(
                    "provider TTS must not include sherpa model, speaker or "
                    "lexicon settings"
                )
        expected = tts_settings_sha256(
            engine=self.engine,
            provider_spec=self.provider_spec,
            voice=self.voice,
            options=self.options,
            model_dir=self.model_dir,
            speaker_id=self.speaker_id,
            lexicon=self.lexicon,
        )
        if not hmac.compare_digest(self.settings_sha256, expected):
            raise ValueError(
                "settings_sha256 does not match the TTS engine, provider, "
                "voice, model, speaker, lexicon and options"
            )
        return self


def create_tts_config(
    *,
    engine: str,
    provider_spec: str | None = None,
    voice: str | None = None,
    model_dir: str | None = None,
    speaker_id: int | None = None,
    lexicon: list[str] | None = None,
    options: dict[str, Any] | None = None,
    project_dir: str | Path | None = None,
) -> TtsConfig:
    """Build a validated :class:`TtsConfig` with its settings digest.

    When ``project_dir`` is supplied (or ``model_dir`` is already absolute),
    sherpa model assets are validated locally for existence and readability.
    No optional runtime is imported and nothing is downloaded.
    """
    if provider_spec is not None:
        provider_spec = provider_spec.strip() or None
    if voice is not None:
        voice = voice.strip() or None
    if model_dir is not None:
        model_dir = model_dir.strip() or None
    if lexicon is not None:
        lexicon = [
            item.strip() if isinstance(item, str) else item for item in lexicon
        ]
    normalised_options = _normalised_tts_options(options)
    digest = tts_settings_sha256(
        engine=engine,
        provider_spec=provider_spec,
        voice=voice,
        options=normalised_options,
        model_dir=model_dir,
        speaker_id=speaker_id,
        lexicon=lexicon,
    )
    config = TtsConfig(
        engine=engine,
        provider_spec=provider_spec,
        voice=voice,
        model_dir=model_dir,
        speaker_id=speaker_id,
        lexicon=lexicon,
        options=normalised_options,
        settings_sha256=digest,
    )
    if engine == "sherpa" and (
        project_dir is not None
        or (model_dir is not None and Path(model_dir).is_absolute())
    ):
        from .tts_sherpa import resolve_sherpa_paths

        resolve_sherpa_paths(
            model_dir=config.model_dir or "",
            lexicon=config.lexicon or [],
            project_dir=project_dir if project_dir is not None else Path.cwd(),
        )
    return config


def project_tts_config(
    project: Project, project_dir: str | Path | None = None
) -> TtsConfig | None:
    """Return the project's current synthesis configuration as a ``TtsConfig``.

    The project document stores a ``NarrationTtsConfig`` whose
    ``settings_sha256`` may be absent or stale; the digest is always
    recomputed here via :func:`create_tts_config` so the result is the
    canonical synthesis-configuration identity.  Returns ``None`` when the
    project records no ``tts`` configuration.  Invalid stored configurations
    raise :class:`NarrationScriptError` rather than silently falling back.
    """
    stored = project.tts
    if stored is None:
        return None
    try:
        return create_tts_config(
            engine=stored.engine,
            provider_spec=stored.provider_spec,
            voice=stored.voice,
            model_dir=stored.model_dir,
            speaker_id=stored.speaker_id,
            lexicon=stored.lexicon,
            options=dict(stored.options or {}),
            project_dir=project_dir,
        )
    except (ValueError, NarrationScriptError, OSError, RuntimeError) as error:
        raise NarrationScriptError(
            f"invalid project TTS configuration: {error}"
        ) from error


def resolve_synthesis_tts(
    project: Project,
    approval: NarrationApproval | None,
    project_dir: str | Path | None = None,
) -> TtsConfig | None:
    """Resolve the TTS configuration synthesis must use *now*.

    Approval accepts narration content; the current project-level synthesis
    configuration determines how that content is rendered into audio.  The
    project document's ``tts`` therefore takes precedence.  The ``tts``
    snapshot recorded in a legacy (CLI-written) approval is the fallback for
    projects that predate project-level configuration, preserving their
    existing synthesis behaviour exactly.
    """
    current = project_tts_config(project, project_dir)
    if current is not None:
        return current
    return approval.tts if approval is not None else None


class EvidenceRef(_StrictModel):
    """A privacy-bounded reference to one piece of drafting evidence.

    References intentionally carry identifiers, kind and timing only — never
    raw event payloads, typed values, selectors or page content.
    """

    kind: str = Field(min_length=1)
    source: str = Field(min_length=1)
    event_index: int | None = Field(default=None, ge=0)
    time: float | None = Field(default=None, ge=0)

    @field_validator("kind", "source")
    @classmethod
    def validate_text_fields(cls, value: str, info):
        return _non_empty(value, info.field_name)


class ScriptProvenance(_StrictModel):
    kind: Literal[
        "evidence",
        "user",
        "ai_assisted",
        "uploaded_audio",
        "existing_caption",
    ] = "user"
    generator: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)

    @field_validator("generator")
    @classmethod
    def validate_generator(cls, value: str | None):
        if value is None:
            return None
        return _non_empty(value, "generator")

    @model_validator(mode="after")
    def validate_evidence_usage(self):
        if self.kind in {"evidence", "existing_caption"} and not self.evidence:
            raise ValueError(f"provenance kind '{self.kind}' requires evidence references")
        return self


class ScriptSegment(_StrictModel):
    id: str = ""
    step: int = Field(ge=1)
    text: str = ""
    status: Literal["ready", "needs_review"] = "ready"
    review_reasons: list[str] = Field(default_factory=list)
    overflow: Literal["block", "spill"] = "block"
    provenance: ScriptProvenance = Field(default_factory=ScriptProvenance)
    uploaded_audio: str | None = None
    # Explicit per-segment audio mode (GUI-06.4.1). ``None`` means the
    # mode is derived from the existing signals: omitted when
    # ``disposition == "omitted"``, imported when ``uploaded_audio`` is
    # set, otherwise generated.
    audio_mode: Literal["generated", "imported", "omitted"] | None = None
    # Additive, backward-compatible extension: scripts written before this
    # field default to ``required`` and are never reinterpreted as omitted.
    disposition: Literal["required", "omitted"] = DISPOSITION_REQUIRED
    omission_reason: (
        Literal[
            "self_explanatory",
            "transition_only",
            "on_screen_text",
            "other",
        ]
        | None
    ) = None
    # Computed review state and issues, populated by the engine in review
    # payloads.  Not persisted to script.yaml; accepted in JSON round-trips
    # so the frontend can echo the server payload back on save.
    review_state: Literal["ready", "needs_review", "omitted"] | None = None
    review_issues: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str):
        value = value.strip()
        if not value:
            return value
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
            raise ValueError(
                "segment id must use letters, digits, dots, underscores or hyphens"
            )
        return value

    @field_validator("text")
    @classmethod
    def normalise_text(cls, value: str):
        return _normalise_text(value)

    @field_validator("review_reasons")
    @classmethod
    def validate_review_reasons(cls, values: list[str]):
        result: list[str] = []
        for value in values:
            reason = _non_empty(value, "review reason")
            result.append(reason)
        return result

    @field_validator("uploaded_audio")
    @classmethod
    def validate_uploaded_audio(cls, value: str | None):
        if value is None:
            return None
        return _relative_posix_path(value, "uploaded_audio")

    @model_validator(mode="after")
    def validate_segment(self):
        if not self.id:
            self.id = f"seg-{self.step:03d}"
        if self.status == "needs_review" and not self.review_reasons:
            raise ValueError("needs_review segments require at least one review reason")
        if self.status == "ready" and self.review_reasons:
            raise ValueError("ready segments must not carry review reasons")
        if self.provenance.kind == "uploaded_audio" and not self.uploaded_audio:
            raise ValueError("uploaded_audio provenance requires uploaded_audio path")
        if self.uploaded_audio and self.provenance.kind != "uploaded_audio":
            raise ValueError(
                "uploaded_audio path requires provenance kind 'uploaded_audio'"
            )
        if self.audio_mode is not None:
            if self.audio_mode == "omitted":
                if self.disposition != DISPOSITION_OMITTED:
                    raise ValueError(
                        "audio_mode 'omitted' requires disposition 'omitted'"
                    )
                if self.uploaded_audio is not None:
                    raise ValueError(
                        "audio_mode 'omitted' requires uploaded_audio to be None"
                    )
            elif self.audio_mode == "imported":
                if not self.uploaded_audio:
                    raise ValueError(
                        "audio_mode 'imported' requires uploaded_audio path"
                    )
                if self.disposition == DISPOSITION_OMITTED:
                    raise ValueError(
                        "audio_mode 'imported' requires disposition 'required'"
                    )
            else:
                if self.uploaded_audio is not None:
                    raise ValueError(
                        "audio_mode 'generated' requires uploaded_audio to be None"
                    )
                if self.disposition == DISPOSITION_OMITTED:
                    raise ValueError(
                        "audio_mode 'generated' requires disposition 'required'"
                    )
        if self.disposition == "omitted":
            if self.status != "ready":
                raise ValueError("omitted segments must use status 'ready'")
            if self.review_reasons:
                raise ValueError("omitted segments must not carry review reasons")
        elif self.omission_reason is not None:
            raise ValueError(
                "omission_reason is only valid when disposition is 'omitted'"
            )
        return self


def effective_audio_mode(
    segment: "ScriptSegment",
) -> Literal["generated", "imported", "omitted"]:
    """Resolve the effective narration audio mode for a segment.

    ``None`` on ``ScriptSegment.audio_mode`` means the mode is derived
    from the existing signals: omitted when ``disposition`` is
    ``omitted``, imported when ``uploaded_audio`` is set, otherwise
    generated.
    """
    if segment.audio_mode is not None:
        return segment.audio_mode
    if segment.disposition == DISPOSITION_OMITTED:
        return "omitted"
    if segment.uploaded_audio:
        return "imported"
    return "generated"


class ScriptGenerator(_StrictModel):
    mode: Literal["evidence", "user", "mixed"] = "user"
    name: str = USER_GENERATOR_NAME

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str):
        return _non_empty(value, "generator name")


class NarrationScript(_StrictModel):
    """Strict, versioned ``narration/script.yaml`` model."""

    schema_version: Literal[1]
    generator: ScriptGenerator = Field(
        default_factory=lambda: ScriptGenerator(mode="user", name=USER_GENERATOR_NAME)
    )
    segments: list[ScriptSegment] = Field(min_length=1)

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_schema_version(cls, value):
        if type(value) is not int or value != SCRIPT_SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {SCRIPT_SCHEMA_VERSION}")
        return value

    @model_validator(mode="after")
    def validate_unique_mappings(self):
        seen_steps: set[int] = set()
        seen_ids: set[str] = set()
        for segment in self.segments:
            if segment.step in seen_steps:
                raise ValueError(f"duplicate narration mapping for workflow step {segment.step}")
            if segment.id in seen_ids:
                raise ValueError(f"duplicate narration segment id: {segment.id}")
            seen_steps.add(segment.step)
            seen_ids.add(segment.id)
        return self


class NarrationApproval(_StrictModel):
    """Strict, versioned ``narration/approval.json`` model.

    ``tts`` is optional so approvals written by AN-1 remain loadable and
    integrity-verifiable.  Managed synthesis with generated segments requires
    an approval that records an explicit :class:`TtsConfig`.
    """

    schema_version: Literal[1]
    approved_at: str = Field(min_length=1)
    script_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    workflow_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tts: TtsConfig | None = None
    approval_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_schema_version(cls, value):
        if type(value) is not int or value != APPROVAL_SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {APPROVAL_SCHEMA_VERSION}")
        return value

    @field_validator("approved_at")
    @classmethod
    def validate_approved_at(cls, value: str):
        return _non_empty(value, "approved_at")


# ---------------------------------------------------------------------------
# Paths, serialization and atomic writes
# ---------------------------------------------------------------------------


def script_path(project_path: str | Path) -> Path:
    """Return the default script sidecar path for a project YAML."""
    return Path(project_path).resolve().parent / NARRATION_DIRECTORY / SCRIPT_FILENAME


def approval_path(project_path: str | Path) -> Path:
    """Return the default approval sidecar path for a project YAML."""
    return Path(project_path).resolve().parent / NARRATION_DIRECTORY / APPROVAL_FILENAME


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


def _script_document(script: NarrationScript) -> dict[str, Any]:
    """Return the serializable shape, omitting additive defaults.

    Required segments keep their pre-omission YAML shape so existing scripts
    and CLI output round-trip byte-for-byte where possible.  Computed review
    state and issues are never persisted.
    """
    document = script.model_dump(mode="json")
    for segment in document.get("segments", []):
        if segment.get("disposition", DISPOSITION_REQUIRED) == DISPOSITION_REQUIRED:
            segment.pop("disposition", None)
        if segment.get("omission_reason") is None:
            segment.pop("omission_reason", None)
        if segment.get("audio_mode") is None:
            segment.pop("audio_mode", None)
        segment.pop("review_state", None)
        segment.pop("review_issues", None)
    return document


def dump_script(script: NarrationScript) -> str:
    """Serialize a validated narration script to deterministic YAML."""
    validated = NarrationScript.model_validate(script.model_dump(mode="python"))
    return yaml.safe_dump(
        _script_document(validated),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )


def write_script(script: NarrationScript, path: str | Path) -> Path:
    """Atomically write a narration script sidecar."""
    return _atomic_write_text(Path(path), dump_script(script))


def load_script(path: str | Path) -> NarrationScript:
    """Load and strictly validate a ``script.yaml`` sidecar."""
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise NarrationScriptError(f"cannot read narration script {path}: {error}") from error
    if not isinstance(data, dict):
        raise NarrationScriptError(
            f"invalid narration script {path}: YAML must contain a mapping"
        )
    try:
        return NarrationScript.model_validate(data)
    except ValidationError as error:
        raise NarrationScriptError(
            f"invalid narration script {path}: {_format_validation_error(error)}"
        ) from error


def _prune_approval_document(document: dict[str, Any]) -> dict[str, Any]:
    # Preserve the AN-1 artifact shape when no TTS configuration was recorded.
    if document.get("tts") is None:
        document.pop("tts", None)
        return document
    tts = document.get("tts")
    if isinstance(tts, dict):
        # Preserve existing SAPI/provider artifact shape and approval digests
        # when the new optional sherpa fields are unset.
        for field_name in ("model_dir", "speaker_id", "lexicon"):
            if tts.get(field_name) is None:
                tts.pop(field_name, None)
    return document


def _approval_document(approval: NarrationApproval) -> dict[str, Any]:
    document = approval.model_dump(mode="json")
    return _prune_approval_document(document)


def dump_approval(approval: NarrationApproval) -> str:
    return json.dumps(_approval_document(approval), indent=2, ensure_ascii=False) + "\n"


def write_approval(approval: NarrationApproval, path: str | Path) -> Path:
    """Atomically write an approval sidecar."""
    return _atomic_write_text(Path(path), dump_approval(approval))


def load_approval(path: str | Path) -> NarrationApproval:
    """Load and strictly validate an ``approval.json`` sidecar."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise NarrationScriptError(f"cannot read narration approval {path}: {error}") from error
    if not isinstance(data, dict):
        raise NarrationScriptError(
            f"invalid narration approval {path}: JSON must contain an object"
        )
    try:
        return NarrationApproval.model_validate(data)
    except ValidationError as error:
        raise NarrationScriptError(
            f"invalid narration approval {path}: {_format_validation_error(error)}"
        ) from error


def _format_validation_error(error: ValidationError) -> str:
    parts: list[str] = []
    for item in error.errors():
        location = ".".join(str(part) for part in item.get("loc", ())) or "value"
        parts.append(f"{location}: {item.get('msg', 'invalid value')}")
    return "; ".join(parts) or "validation failed"


# ---------------------------------------------------------------------------
# Canonical hashing and approval validation
# ---------------------------------------------------------------------------


def _uploaded_audio_path(project_dir: Path, relative: str) -> Path:
    root = Path(project_dir).resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise NarrationScriptError(
            f"uploaded audio path must stay inside the project directory: {relative}"
        ) from error
    return candidate


def _uploaded_audio_sha256(project_dir: Path, relative: str | None) -> str | None:
    if not relative:
        return None
    path = _uploaded_audio_path(project_dir, relative)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _uploaded_audio_readable(project_dir: Path, relative: str | None) -> bool:
    if not relative:
        return False
    try:
        path = _uploaded_audio_path(project_dir, relative)
    except NarrationScriptError:
        return False
    if not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            handle.read(1)
    except OSError:
        return False
    return True


def segment_has_uploaded_audio(
    segment: ScriptSegment, project_dir: str | Path
) -> bool:
    """Whether the segment's uploaded audio is present and readable."""
    return bool(segment.uploaded_audio) and _uploaded_audio_readable(
        Path(project_dir), segment.uploaded_audio
    )


def segment_content_problems(
    segment: ScriptSegment, project_dir: str | Path
) -> list[str]:
    """Return why this segment cannot satisfy the narration completeness rules.

    An omitted segment satisfies the rules by explicit disposition: it has no
    text requirement, because omission means the step needs no narration.
    """
    if segment.disposition == DISPOSITION_OMITTED:
        return []
    problems: list[str] = []
    if not segment.text and not segment_has_uploaded_audio(segment, project_dir):
        problems.append(REASON_MISSING_NARRATION_TEXT)
    if segment.uploaded_audio and not _uploaded_audio_readable(
        Path(project_dir), segment.uploaded_audio
    ):
        problems.append(REASON_UPLOADED_AUDIO_MISSING)
    return problems


def segment_review_state(
    segment: ScriptSegment, project_dir: str | Path
) -> str:
    """Return the effective review state for a segment.

    The stored ``status`` records only the explicit review decision.  The
    effective state additionally enforces the narration completeness rules:
    a stored ``ready`` segment with missing narration text or a missing
    uploaded audio is reported as ``needs_review``.
    """
    if segment.disposition == DISPOSITION_OMITTED:
        return DISPOSITION_OMITTED
    if segment.status == "needs_review":
        return "needs_review"
    if segment_content_problems(segment, project_dir):
        return "needs_review"
    return "ready"


def segment_review_issues(
    segment: ScriptSegment, project_dir: str | Path
) -> list[str]:
    """Return the reasons that explain the effective review state."""
    if segment.disposition == DISPOSITION_OMITTED:
        return []
    if segment.status == "needs_review":
        return list(segment.review_reasons)
    return segment_content_problems(segment, project_dir)


def script_speech_sha256(script: NarrationScript, project_dir: str | Path) -> str:
    """Hash the approved speech content and mapping of a script.

    Exact scope:
    * ``schema_version``;
    * for each segment (ordered by workflow step): segment ``id``, ``step``,
      normalised ``text``, review ``status``, ``overflow`` policy,
      provenance ``kind``, ``uploaded_audio`` path and the SHA-256 of that
      referenced audio file when present; plus ``disposition`` when the
      segment is omitted, and ``audio_mode`` when it is explicitly set
      (``None`` keeps legacy script hashes and approvals valid).

    Generator metadata, review reasons, evidence references and formatting
    are display/provenance details and are excluded.  Timing fields such as
    ``narration_offset`` and ``pause`` live in the project YAML and are not
    part of this hash.
    """
    project_dir = Path(project_dir)
    segments = []
    for segment in sorted(script.segments, key=lambda item: item.step):
        entry: dict[str, Any] = {
            "id": segment.id,
            "step": segment.step,
            "text": segment.text,
            "status": segment.status,
            "overflow": segment.overflow,
            "provenance_kind": segment.provenance.kind,
            "uploaded_audio": segment.uploaded_audio,
            "uploaded_audio_sha256": _uploaded_audio_sha256(
                project_dir, segment.uploaded_audio
            ),
        }
        # Omission changes whether speech is synthesized, so it must affect the
        # hash.  Omitting the key for required segments keeps legacy script
        # hashes (and their approvals) valid.
        if segment.disposition == DISPOSITION_OMITTED:
            entry["disposition"] = DISPOSITION_OMITTED
        # An explicitly declared audio mode is part of the approved
        # intent: setting it (even to the value the signals already
        # imply) changes the script identity so the approval goes
        # stale until re-approved.
        if segment.audio_mode is not None:
            entry["audio_mode"] = segment.audio_mode
        segments.append(entry)
    return _sha256_json(
        {
            "schema_version": script.schema_version,
            "segments": segments,
        }
    )


def workflow_identity_sha256(project: Project) -> str:
    """Hash the workflow identity relevant to narration step mapping.

    Exact scope:
    * the project's starting ``url``;
    * workflow length and step order;
    * for each step: ``action``, ``selector``, ``text``, ``url`` and
      ``scroll_y``.

    Presentation, caption/cue, assertion, pause, narration-path and timing
    fields (including ``narration_offset`` and ``pause``) are deliberately
    excluded, so timing-only tuning does not invalidate approval.
    """
    return _sha256_json(
        {
            "url": project.url,
            "workflow": [
                {
                    "action": action.action,
                    "selector": action.selector,
                    "text": action.text,
                    "url": action.url,
                    "scroll_y": action.scroll_y,
                }
                for action in project.workflow
            ],
        }
    )


def _approval_digest(approval: NarrationApproval) -> str:
    document = approval.model_dump(mode="json", exclude={"approval_sha256"})
    return _sha256_json(_prune_approval_document(document))


def _create_approval(
    project: Project,
    script: NarrationScript,
    project_dir: Path,
    approved_at: str | None = None,
    tts: TtsConfig | None = None,
) -> NarrationApproval:
    timestamp = approved_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    script_hash = script_speech_sha256(script, project_dir)
    workflow_hash = workflow_identity_sha256(project)
    approval = NarrationApproval(
        schema_version=APPROVAL_SCHEMA_VERSION,
        approved_at=timestamp,
        script_sha256=script_hash,
        workflow_sha256=workflow_hash,
        tts=tts,
        approval_sha256="0" * 64,
    )
    return NarrationApproval(
        schema_version=APPROVAL_SCHEMA_VERSION,
        approved_at=timestamp,
        script_sha256=script_hash,
        workflow_sha256=workflow_hash,
        tts=tts,
        approval_sha256=_approval_digest(approval),
    )


def script_mapping_errors(script: NarrationScript, project: Project) -> list[str]:
    """Return missing, duplicate and out-of-range mapping errors."""
    errors: list[str] = []
    expected = set(range(1, len(project.workflow) + 1))
    seen: set[int] = set()
    duplicates: list[int] = []
    for segment in script.segments:
        if segment.step in seen:
            duplicates.append(segment.step)
        seen.add(segment.step)
        if segment.step > len(project.workflow):
            errors.append(
                f"segment {segment.id} maps to out-of-range workflow step "
                f"{segment.step} (workflow has {len(project.workflow)} steps)"
            )
    if duplicates:
        errors.append(
            "duplicate narration mapping for workflow step(s): "
            + ", ".join(str(step) for step in sorted(set(duplicates)))
        )
    missing = sorted(expected - seen)
    if missing:
        errors.append(
            "missing narration segment for workflow step(s): "
            + ", ".join(str(step) for step in missing)
        )
    return errors


def validate_script_for_project(script: NarrationScript, project: Project) -> None:
    """Raise when the script does not map exactly once to every workflow step."""
    errors = script_mapping_errors(script, project)
    if errors:
        raise NarrationScriptError("; ".join(errors))


def approval_blockers(
    script: NarrationScript,
    project: Project,
    project_dir: str | Path,
) -> list[str]:
    """Return reasons the current script cannot be approved."""
    project_dir = Path(project_dir)
    errors = list(script_mapping_errors(script, project))
    for segment in sorted(script.segments, key=lambda item: item.step):
        label = f"{segment.id} (step {segment.step})"
        if segment.disposition == DISPOSITION_OMITTED:
            # An explicitly omitted segment has no narration to require and
            # no review decision to satisfy.
            continue
        if segment.status == "needs_review":
            reasons = ", ".join(segment.review_reasons)
            errors.append(f"{label}: needs_review ({reasons})")
        else:
            has_uploaded_audio = segment_has_uploaded_audio(segment, project_dir)
            if not segment.text and not has_uploaded_audio:
                errors.append(
                    f"{label}: narration text is empty and no uploaded audio is provided"
                )
        if segment.uploaded_audio and not _uploaded_audio_readable(
            project_dir, segment.uploaded_audio
        ):
            errors.append(
                f"{label}: uploaded audio file is missing or unreadable: "
                f"{segment.uploaded_audio}"
            )
    return errors


_MISSING = object()


def approve_script(
    project_path: str | Path,
    *,
    script_file: str | Path | None = None,
    approval_file: str | Path | None = None,
    approved_at: str | None = None,
    tts: TtsConfig | None = None,
) -> NarrationApproval:
    """Validate a script and write its hash-bound approval sidecar.

    ``tts`` records the synthesis configuration in effect at approval time.
    It is part of the approval document (and therefore covered by
    ``approval_sha256``) for backward compatibility, doctor diagnostics and
    CLI synthesis of projects that have no project-level ``tts`` configuration.
    It is **not** an approval freshness gate: changing voice, rate, volume or
    model settings after approval must not invalidate approval of unchanged
    narration content (see :func:`check_approval`).  Such changes instead
    change the synthesis settings digest, which makes previously generated
    audio stale through the synthesis cache key.  ``tts`` remains optional
    for backwards compatibility with AN-1 callers and for fully
    uploaded-audio scripts; managed synthesis refuses to generate speech
    when neither the project document nor the approval records a TTS
    configuration.
    """
    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationScriptError(f"invalid project YAML {project_path}: {error}") from error
    script_file = Path(script_file) if script_file is not None else script_path(project_path)
    script = load_script(script_file)
    if tts is not None and not isinstance(tts, TtsConfig):
        raise NarrationScriptError(
            "tts must be a TtsConfig built with create_tts_config()"
        )
    project_dir = project_path.resolve().parent
    blockers = approval_blockers(script, project, project_dir)
    if blockers:
        raise NarrationScriptError(
            "cannot approve narration script: " + "; ".join(blockers)
        )
    approval = _create_approval(
        project, script, project_dir, approved_at=approved_at, tts=tts
    )
    target = Path(approval_file) if approval_file is not None else approval_path(project_path)
    write_approval(approval, target)
    return approval


def check_approval(
    project_path: str | Path,
    project: Project,
    script: NarrationScript,
    *,
    approval_file: str | Path | None = None,
    tts: TtsConfig | None | object = _MISSING,
) -> dict:
    """Return ``{"state": ..., "reasons": [...]}`` for the current artifacts.

    States: ``approved``, ``not_approved``, ``stale`` or ``invalid``.

    Approval freshness is bound only to the workflow identity, the script
    speech content/mapping and the approval document digest.  Synthesis
    configuration (engine, voice, rate, volume, model, speaker) deliberately
    does **not** participate: approval accepts narration *content*, while the
    current synthesis configuration determines how that content is rendered
    into audio and makes previously generated audio stale when it changes
    (see ``vouchreel.narration.synthesis_key_for``).

    The ``tts`` parameter is accepted for backward compatibility with callers
    written against the older coupled semantics and is ignored for freshness.
    Legacy approvals that record a ``tts`` snapshot remain valid on exactly
    the same terms as before for script/workflow: their ``approval_sha256``
    still covers the recorded snapshot, so tampering is still ``invalid``.
    """
    path = (
        Path(approval_file)
        if approval_file is not None
        else approval_path(project_path)
    )
    if not path.is_file():
        return {
            "state": "not_approved",
            "reasons": ["approval file does not exist"],
        }
    try:
        approval = load_approval(path)
    except NarrationScriptError as error:
        return {"state": "invalid", "reasons": [str(error)]}
    if not hmac.compare_digest(approval.approval_sha256, _approval_digest(approval)):
        return {
            "state": "invalid",
            "reasons": ["approval digest does not match approval contents"],
        }
    project_dir = Path(project_path).resolve().parent
    reasons: list[str] = []
    if not hmac.compare_digest(
        approval.workflow_sha256, workflow_identity_sha256(project)
    ):
        reasons.append("workflow identity has changed since approval")
    if not hmac.compare_digest(
        approval.script_sha256, script_speech_sha256(script, project_dir)
    ):
        reasons.append("script speech content or mapping has changed since approval")
    if reasons:
        return {"state": "stale", "reasons": reasons}
    return {"state": "approved", "reasons": []}


# ---------------------------------------------------------------------------
# Deterministic evidence-based drafting
# ---------------------------------------------------------------------------


def _source_label(path: Path, project_dir: Path) -> str:
    try:
        return path.resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return path.name


def _is_sensitive_data(data: dict) -> bool:
    """Whether event metadata indicates a high-risk secret field.

    Typed values are never read regardless; this check keeps password/secret
    field labels out of narration while still allowing ordinary labels such
    as "Email" when no secret field is indicated.
    """
    if data.get("sensitive") is True:
        return True
    hints = " ".join(
        str(data.get(key) or "")
        for key in (
            "type", "name", "id", "autocomplete", "label", "placeholder",
            "selector",
        )
    )
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", hints)
    tokens = re.findall(r"[a-z0-9]+", spaced.lower())
    if any(token in _NARRATION_SENSITIVE_TOKENS for token in tokens):
        return True
    return any(
        pair in _NARRATION_SENSITIVE_PAIRS
        or pair[::-1] in _NARRATION_SENSITIVE_PAIRS
        for pair in zip(tokens, tokens[1:])
    )


def _safe_event_label(data: dict) -> tuple[str | None, str | None]:
    """Return ``(label, reason)`` using only explicit, non-sensitive label data."""
    if _is_sensitive_data(data):
        return None, REASON_SENSITIVE_EVIDENCE
    raw = data.get("label")
    if not isinstance(raw, str):
        return None, REASON_MISSING_SAFE_LABEL
    collapsed = _normalise_text(raw)
    if not collapsed:
        return None, REASON_MISSING_SAFE_LABEL
    lowered = collapsed.lower()
    if any(marker in lowered for marker in _REDACTION_MARKERS):
        return None, REASON_REDACTED_EVIDENCE
    sanitized = sanitize_text(collapsed) or ""
    sanitized = _normalise_text(sanitized)
    if not sanitized or not any(character.isalnum() for character in sanitized):
        return None, REASON_MISSING_SAFE_LABEL
    lowered = sanitized.lower()
    if any(marker in lowered for marker in _REDACTION_MARKERS):
        return None, REASON_REDACTED_EVIDENCE
    if len(sanitized) > _SAFE_LABEL_LIMIT:
        sanitized = sanitized[:_SAFE_LABEL_LIMIT].rstrip()
    if not sanitized:
        return None, REASON_MISSING_SAFE_LABEL
    return sanitized, None


def _safe_narration_url(url: str | None) -> tuple[str | None, str | None]:
    """Return a credential/query/fragment-free ``scheme://host/path`` string."""
    if not isinstance(url, str):
        return None, REASON_MISSING_SAFE_URL
    raw = url.strip()
    if not raw:
        return None, REASON_MISSING_SAFE_URL
    sanitized = sanitize_url(raw)
    if not sanitized:
        return None, REASON_MISSING_SAFE_URL
    try:
        parts = urlsplit(sanitized)
    except ValueError:
        return None, REASON_MISSING_SAFE_URL
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        return None, REASON_MISSING_SAFE_URL
    netloc = parts.netloc.rsplit("@", 1)[-1]
    if not netloc or not parts.hostname:
        return None, REASON_MISSING_SAFE_URL
    path = parts.path or ""
    lowered = f"{netloc}{path}".lower()
    if any(marker in lowered for marker in _REDACTION_MARKERS):
        return None, REASON_REDACTED_EVIDENCE
    if path == "/":
        path = ""
    return f"{scheme}://{netloc}{path}", None


def _url_identity(url: str | None) -> str | None:
    safe, _ = _safe_narration_url(url)
    return safe.lower() if safe else None


def _event_matches_action(action, event: Event) -> bool:
    expected_kind = _ACTION_EVENT_KINDS.get(action.action)
    if expected_kind is None or event.kind != expected_kind:
        return False
    data = event.data or {}
    if action.action == "navigate":
        return _url_identity(data.get("url")) == _url_identity(action.url)
    return data.get("selector") == action.selector


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    return text if text[-1] in ".!?" else text + "."


def _label_sentence(prefix: str, label: str) -> str:
    return _sentence(f"{prefix} {label}")


def _draft_segment(
    action,
    index: int,
    *,
    workflow_source: str,
    matched_event: tuple[int, Event] | None,
    events_source: str | None,
) -> ScriptSegment:
    step = index + 1
    segment_id = f"seg-{step:03d}"
    existing_copy = _normalise_text(narration_text(action))
    if existing_copy:
        return ScriptSegment(
            id=segment_id,
            step=step,
            text=existing_copy,
            status="ready",
            overflow="block",
            provenance=ScriptProvenance(
                kind="existing_caption",
                generator=DRAFT_GENERATOR_NAME,
                evidence=[
                    EvidenceRef(kind="existing_caption", source=workflow_source)
                ],
            ),
        )

    refs = [
        EvidenceRef(kind=f"workflow_{action.action}", source=workflow_source)
    ]
    if matched_event is not None:
        event_index, event = matched_event
        refs.append(
            EvidenceRef(
                kind=event.kind,
                source=events_source or "events.jsonl",
                event_index=event_index,
                time=max(0.0, float(event.time)),
            )
        )

    def reviewed(reason: str) -> ScriptSegment:
        return ScriptSegment(
            id=segment_id,
            step=step,
            text="",
            status="needs_review",
            review_reasons=[reason],
            overflow="block",
            provenance=ScriptProvenance(
                kind="evidence",
                generator=DRAFT_GENERATOR_NAME,
                evidence=refs,
            ),
        )

    def ready(text: str) -> ScriptSegment:
        return ScriptSegment(
            id=segment_id,
            step=step,
            text=text,
            status="ready",
            overflow="block",
            provenance=ScriptProvenance(
                kind="evidence",
                generator=DRAFT_GENERATOR_NAME,
                evidence=refs,
            ),
        )

    action_name = action.action
    if action_name == "wait":
        return ready("Pause on this view.")
    if action_name == "scroll":
        return ready("Scroll the page.")

    if action_name == "navigate":
        safe_url, reason = _safe_narration_url(action.url)
        if safe_url is None:
            return reviewed(reason or REASON_MISSING_SAFE_URL)
        return ready(_sentence(f"Open {safe_url}"))

    if action_name in {"click", "type", "select", "hover"}:
        if matched_event is None:
            return reviewed(REASON_MISSING_EVIDENCE)
        _, event = matched_event
        data = event.data if isinstance(event.data, dict) else {}
        label, reason = _safe_event_label(data)
        if label is None:
            return reviewed(reason or REASON_MISSING_SAFE_LABEL)
        if action_name == "click":
            return ready(_label_sentence("Select", label))
        if action_name == "type":
            return ready(_sentence(f"Enter text in the {label} field"))
        if action_name == "select":
            return ready(_sentence(f"Choose an option in the {label} field"))
        return ready(_label_sentence("Point to", label))

    return reviewed(REASON_MISSING_EVIDENCE)


def draft_from_evidence(
    project: Project,
    *,
    events: Iterable[Event] | None = None,
    events_source: str | None = None,
    workflow_source: str = "project.yaml",
) -> NarrationScript:
    """Deterministically draft a narration script from workflow/event evidence.

    Offline and repeatable: no model, network, API key or TTS provider is
    involved.  Existing user-authored captions/cues are reused as-is; all
    other copy comes from conservative action templates and explicit,
    sanitized event labels/URLs.  Missing, weak, redacted, sensitive or
    ambiguous evidence yields an empty ``needs_review`` segment rather than a
    guess.  No outcome or success claims are ever generated.
    """
    event_list = list(events or [])
    interaction_indices = [
        index
        for index, event in enumerate(event_list)
        if event.kind in set(_ACTION_EVENT_KINDS.values())
    ]
    cursor = 0
    segments: list[ScriptSegment] = []
    for index, action in enumerate(project.workflow):
        matched: tuple[int, Event] | None = None
        if action.action in _ACTION_EVENT_KINDS:
            for position in range(cursor, len(interaction_indices)):
                event_index = interaction_indices[position]
                if _event_matches_action(action, event_list[event_index]):
                    matched = (event_index, event_list[event_index])
                    cursor = position + 1
                    break
        segments.append(
            _draft_segment(
                action,
                index,
                workflow_source=workflow_source,
                matched_event=matched,
                events_source=events_source,
            )
        )
    return NarrationScript(
        schema_version=SCRIPT_SCHEMA_VERSION,
        generator=ScriptGenerator(mode="evidence", name=DRAFT_GENERATOR_NAME),
        segments=segments,
    )


def draft_project_script(
    project_path: str | Path,
    *,
    events_path: str | Path | None = None,
) -> NarrationScript:
    """Load a project and optional event log, then draft a script."""
    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationScriptError(f"invalid project YAML {project_path}: {error}") from error
    project_dir = project_path.resolve().parent
    events: list[Event] | None = None
    events_source: str | None = None
    if events_path is not None:
        events_file = Path(events_path)
        if events_file.is_dir():
            events_file = events_file / "events.jsonl"
        try:
            events = read_events(events_file)
        except Exception as error:
            raise NarrationScriptError(
                f"cannot read recording events {events_file}: {error}"
            ) from error
        events_source = _source_label(events_file, project_dir)
    return draft_from_evidence(
        project,
        events=events,
        events_source=events_source,
        workflow_source=project_path.name,
    )


# ---------------------------------------------------------------------------
# User script import
# ---------------------------------------------------------------------------


def parse_plain_text_script(
    text: str,
    workflow_steps: int,
    *,
    workflow_source: str = "project.yaml",
) -> NarrationScript:
    """Parse a user script using strict ``## Step N`` headings."""
    lines = text.splitlines()
    if not any(line.strip().startswith("#") for line in lines):
        raise NarrationScriptError("plain-text script contains no '## Step N' headings")
    sections: dict[int, list[str]] = {}
    current_step: int | None = None
    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            match = _STEP_HEADING.match(stripped)
            if not match:
                raise NarrationScriptError(
                    f"line {line_number}: unrecognized heading; expected '## Step N'"
                )
            step = int(match.group(1))
            if step < 1 or step > workflow_steps:
                raise NarrationScriptError(
                    f"line {line_number}: Step {step} is outside workflow range "
                    f"1..{workflow_steps}"
                )
            if step in sections:
                raise NarrationScriptError(
                    f"line {line_number}: duplicate mapping for Step {step}"
                )
            sections[step] = []
            current_step = step
            continue
        if current_step is None:
            if stripped:
                raise NarrationScriptError(
                    f"line {line_number}: text before the first '## Step N' "
                    "heading is unmapped"
                )
            continue
        sections[current_step].append(line)
    if not sections:
        raise NarrationScriptError("plain-text script contains no '## Step N' headings")
    expected = set(range(1, workflow_steps + 1))
    missing = sorted(expected - set(sections))
    if missing:
        raise NarrationScriptError(
            "missing narration heading for workflow step(s): "
            + ", ".join(str(step) for step in missing)
        )
    segments: list[ScriptSegment] = []
    for step in range(1, workflow_steps + 1):
        body = _normalise_text("\n".join(sections[step]))
        if not body:
            raise NarrationScriptError(f"Step {step}: narration text is empty")
        segments.append(
            ScriptSegment(
                id=f"seg-{step:03d}",
                step=step,
                text=body,
                status="ready",
                overflow="block",
                provenance=ScriptProvenance(
                    kind="user", generator=USER_GENERATOR_NAME
                ),
            )
        )
    return NarrationScript(
        schema_version=SCRIPT_SCHEMA_VERSION,
        generator=ScriptGenerator(mode="user", name=USER_GENERATOR_NAME),
        segments=segments,
    )


def import_user_script(
    project_path: str | Path,
    source_path: str | Path,
) -> NarrationScript:
    """Import a user-authored plain-text or strict-YAML script for a project."""
    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationScriptError(f"invalid project YAML {project_path}: {error}") from error
    source = Path(source_path)
    try:
        content = source.read_text(encoding="utf-8")
    except Exception as error:
        raise NarrationScriptError(f"cannot read user script {source}: {error}") from error
    if source.suffix.lower() in {".yaml", ".yml"}:
        try:
            data = yaml.safe_load(content)
        except Exception as error:
            raise NarrationScriptError(
                f"cannot parse user script {source}: {error}"
            ) from error
        if not isinstance(data, dict):
            raise NarrationScriptError(
                f"invalid user script {source}: YAML must contain a mapping"
            )
        try:
            script = NarrationScript.model_validate(data)
        except ValidationError as error:
            raise NarrationScriptError(
                f"invalid user script {source}: {_format_validation_error(error)}"
            ) from error
    else:
        script = parse_plain_text_script(
            content,
            len(project.workflow),
            workflow_source=project_path.name,
        )
    validate_script_for_project(script, project)
    return script


# ---------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------


def review_script(
    project_path: str | Path,
    *,
    script_file: str | Path | None = None,
    approval_file: str | Path | None = None,
) -> dict:
    """Build the read-only review payload for a project's narration script."""
    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationScriptError(f"invalid project YAML {project_path}: {error}") from error
    script_file = Path(script_file) if script_file is not None else script_path(project_path)
    script = load_script(script_file)
    mapping_errors = script_mapping_errors(script, project)
    project_dir = project_path.resolve().parent
    approval = check_approval(
        project_path, project, script, approval_file=approval_file
    )
    segments = []
    for segment in script.segments:
        action_name = (
            project.workflow[segment.step - 1].action
            if 1 <= segment.step <= len(project.workflow)
            else None
        )
        state = segment_review_state(segment, project_dir)
        segments.append(
            {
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
                "review_state": state,
                "review_issues": segment_review_issues(segment, project_dir),
            }
        )
    ready = sum(item["review_state"] == "ready" for item in segments)
    needs_review = sum(item["review_state"] == "needs_review" for item in segments)
    omitted = sum(item["review_state"] == "omitted" for item in segments)
    return {
        "project": str(project_path),
        "script": _source_label(script_file, project_path.resolve().parent),
        "schema_version": script.schema_version,
        "generator": script.generator.model_dump(mode="json"),
        "approval": approval,
        "mapping_valid": not mapping_errors,
        "validation_errors": mapping_errors,
        "summary": {
            "segments": len(segments),
            "ready": ready,
            "needs_review": needs_review,
            "omitted": omitted,
        },
        "segments": segments,
    }
