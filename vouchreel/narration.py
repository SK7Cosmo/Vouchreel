"""Optional narration synthesis orchestration.

This module is the only place that invokes a :class:`NarrationProvider`.
It is opt-in: rendering and workflow generation never import or call a
provider, and projects with prerecorded narration paths continue to work
without one.

The script text for an action is derived from its existing presentation
copy: timed caption cues (in chronological order) take precedence over the
legacy scene caption. No text is invented; actions without copy and actions
that already specify a narration audio path are left untouched.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from .config import Action, load_project
from .interfaces import NarrationProvider
from .providers import (
    ProviderError,
    resolve_narration_provider,
    validate_provider,
)


DEFAULT_NARRATION_DIRECTORY = "narration"
NARRATION_DIRECTORY = DEFAULT_NARRATION_DIRECTORY
AUDIO_MANIFEST_FILENAME = "audio.json"
AUDIO_MANIFEST_SCHEMA_VERSION = 1
STAGING_DIRECTORY = ".staging"
_UPLOADED_AUDIO_GENERATOR = "uploaded-audio-import-v1"


class NarrationError(RuntimeError):
    """Raised when narration synthesis cannot be completed."""


def narration_text(action: Action) -> str:
    """Return the script text to synthesize for one action.

    Timed caption cues, ordered chronologically and joined with spaces, take
    precedence over ``Action.caption``. Whitespace-only scripts return ``""``
    and are skipped.
    """
    if action.cues:
        ordered = sorted(action.cues, key=lambda cue: (cue.start, cue.end))
        texts = [cue.text.strip() for cue in ordered if cue.text.strip()]
        if texts:
            return " ".join(texts)
    return action.caption.strip()


def _validate_provider(provider: NarrationProvider | None) -> NarrationProvider:
    if provider is None:
        raise NarrationError(
            "No narration provider was supplied; pass an explicit provider "
            "implementing synthesize(text, directory) -> Path."
        )
    try:
        return validate_provider(
            provider, method="synthesize", label="narration provider"
        )
    except ProviderError as error:
        raise NarrationError(
            "Narration provider must implement synthesize(text, directory) -> Path."
        ) from error


def _relative_to(path: Path, base: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(base.resolve()).as_posix()
    except ValueError:
        try:
            return Path(os.path.relpath(resolved, base.resolve())).as_posix()
        except ValueError:
            return str(resolved)


def narrate_project(
    project_path: str | Path,
    provider: NarrationProvider | None,
    *,
    directory: str | Path = DEFAULT_NARRATION_DIRECTORY,
    output_path: str | Path | None = None,
) -> list[Path]:
    """Synthesize missing narration for a project YAML and update that YAML.

    Actions with caption text (or cues) and no existing ``narration`` path are
    synthesized through the explicitly supplied ``provider``. Each action gets
    an isolated, deterministic destination directory under
    ``<project-dir>/<directory>/step-NN/``; the provider chooses the audio
    filename inside it. Generated files are written as project-relative
    ``narration`` paths. Already-specified narration paths and unrelated
    configuration are preserved, and the YAML is only rewritten after every
    requested synthesis succeeds.

    Returns the list of generated audio paths. Raises :class:`NarrationError`
    when no provider is supplied, a provider fails, or it does not produce an
    audio file.
    """
    provider = _validate_provider(provider)
    path = Path(project_path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise NarrationError(f"cannot read project YAML {path}: {error}") from error
    if not isinstance(raw, dict):
        raise NarrationError("Project YAML must contain a mapping")
    workflow_data = raw.get("workflow")
    if not isinstance(workflow_data, list):
        raise NarrationError("Project YAML workflow must be a list")
    try:
        project = load_project(path)
    except Exception as error:
        raise NarrationError(f"invalid project YAML {path}: {error}") from error
    if len(workflow_data) != len(project.workflow):
        raise NarrationError("Project YAML workflow does not match validated project")

    project_dir = path.parent.resolve()
    base_dir = Path(directory)
    if not base_dir.is_absolute():
        base_dir = project_dir / base_dir
    base_dir = base_dir.resolve()

    generated: list[Path] = []
    for index, action in enumerate(project.workflow, 1):
        if action.narration:
            continue
        text = narration_text(action)
        if not text:
            continue
        destination = base_dir / f"step-{index:02d}"
        destination.mkdir(parents=True, exist_ok=True)
        try:
            result = provider.synthesize(text, destination)
        except Exception as error:
            raise NarrationError(
                f"Step {index}: narration synthesis failed: {error}"
            ) from error
        if not isinstance(result, (str, Path)):
            raise NarrationError(
                f"Step {index}: narration provider returned an invalid path: "
                f"{result!r}"
            )
        audio = Path(result)
        if not audio.is_absolute():
            audio = destination / audio
        audio = audio.resolve()
        if not audio.is_file():
            raise NarrationError(
                f"Step {index}: narration provider did not produce an audio file: "
                f"{audio}"
            )
        workflow_data[index - 1]["narration"] = _relative_to(audio, project_dir)
        generated.append(audio)

    if generated:
        target = Path(output_path) if output_path is not None else path
        try:
            target.write_text(
                yaml.safe_dump(
                    raw,
                    sort_keys=False,
                    allow_unicode=True,
                    default_flow_style=False,
                ),
                encoding="utf-8",
            )
        except Exception as error:
            raise NarrationError(f"cannot update project YAML {target}: {error}") from error
    return generated


def load_narration_provider(spec: str) -> NarrationProvider:
    """Resolve a provider from an import spec such as ``module:attribute``.

    The attribute may be a provider instance, a no-argument provider class or
    a no-argument callable factory returning a provider. ``module.attribute``
    is also accepted, as is a bare module with a module-level ``provider``
    attribute. This is a generic explicit seam for CLI use; no concrete
    provider or credential handling is bundled and no discovery is performed.
    """
    try:
        return resolve_narration_provider(spec)
    except ProviderError as error:
        raise NarrationError(str(error)) from error


# ---------------------------------------------------------------------------
# AN-2: audio manifest, uploaded audio import and approved synthesis
# ---------------------------------------------------------------------------


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _normalise_manifest_path(value: str, field_name: str = "audio") -> str:
    raw = value.strip().replace("\\", "/")
    path = Path(raw)
    if not raw or raw.startswith("/") or path.is_absolute() or path.drive:
        raise ValueError(f"{field_name} must be a project-relative path")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ValueError(f"{field_name} must stay inside the project directory")
    return "/".join(parts)


class AudioEntry(_StrictModel):
    """One segment's validated audio file and provenance in ``audio.json``."""

    step: int = Field(ge=1)
    audio: str = Field(min_length=1)
    audio_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    duration_s: float = Field(gt=0)
    source: Literal["generated", "uploaded"]
    status: Literal["generated", "cached", "uploaded"]
    engine: str | None = None
    provider_spec: str | None = None
    voice: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    settings_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    text_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    synthesis_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    codec: str | None = None
    sample_rate: int | None = Field(default=None, ge=1)
    channels: int | None = Field(default=None, ge=1)

    @field_validator("audio")
    @classmethod
    def validate_audio_path(cls, value: str):
        return _normalise_manifest_path(value, "audio")

    @field_validator("duration_s")
    @classmethod
    def validate_duration(cls, value: float):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("duration_s must be a positive finite number")
        return value

    @model_validator(mode="after")
    def validate_source_and_status(self):
        if self.source == "uploaded":
            if self.status != "uploaded":
                raise ValueError("uploaded audio entries must have status 'uploaded'")
        else:
            if self.status not in {"generated", "cached"}:
                raise ValueError(
                    "generated audio entries must have status 'generated' or 'cached'"
                )
            if not self.engine:
                raise ValueError("generated audio entries require engine identity")
            for field_name in ("settings_sha256", "text_sha256", "synthesis_key"):
                if getattr(self, field_name) is None:
                    raise ValueError(
                        f"generated audio entries require {field_name}"
                    )
        return self


class AudioManifest(_StrictModel):
    """Strict, versioned ``narration/audio.json`` model."""

    schema_version: Literal[1]
    segments: dict[str, AudioEntry] = Field(default_factory=dict)

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_schema_version(cls, value):
        if type(value) is not int or value != AUDIO_MANIFEST_SCHEMA_VERSION:
            raise ValueError(
                f"schema_version must be {AUDIO_MANIFEST_SCHEMA_VERSION}"
            )
        return value

    @model_validator(mode="after")
    def validate_segment_keys_and_steps(self):
        seen_steps: set[int] = set()
        for segment_id, entry in self.segments.items():
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", segment_id):
                raise ValueError(f"invalid segment id in audio manifest: {segment_id!r}")
            if entry.step in seen_steps:
                raise ValueError(
                    f"duplicate workflow step {entry.step} in audio manifest"
                )
            seen_steps.add(entry.step)
        return self


def audio_manifest_path(project_path: str | Path) -> Path:
    """Return the default audio manifest path for a project YAML."""
    return (
        Path(project_path).resolve().parent
        / NARRATION_DIRECTORY
        / AUDIO_MANIFEST_FILENAME
    )


def manifest_path(project_path: str | Path) -> Path:
    """Backward-friendly alias for :func:`audio_manifest_path`."""
    return audio_manifest_path(project_path)


def dump_audio_manifest(manifest: AudioManifest) -> str:
    validated = AudioManifest.model_validate(manifest.model_dump(mode="python"))
    return json.dumps(
        validated.model_dump(mode="json"),
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    ) + "\n"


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


def _restore_text(path: Path, content: str) -> None:
    """Rollback helper independent of a possibly monkeypatched writer."""
    path = Path(path)
    temporary = path.with_name(f".{path.name}.restore.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(content, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            path.write_text(content, encoding="utf-8")
        except Exception:
            pass


def write_audio_manifest(manifest: AudioManifest, path: str | Path) -> Path:
    """Atomically write the ``audio.json`` manifest sidecar."""
    return _atomic_write_text(Path(path), dump_audio_manifest(manifest))


def load_audio_manifest(path: str | Path) -> AudioManifest:
    """Load and strictly validate a ``narration/audio.json`` manifest."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise NarrationError(
            f"cannot read narration audio manifest {path}: {error}"
        ) from error
    if not isinstance(data, dict):
        raise NarrationError(
            f"invalid narration audio manifest {path}: JSON must contain an object"
        )
    try:
        return AudioManifest.model_validate(data)
    except ValidationError as error:
        raise NarrationError(
            f"invalid narration audio manifest {path}: {error}"
        ) from error


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()


def _resolve_project_file(project_dir: Path, relative: str) -> Path:
    root = project_dir.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise NarrationError(
            f"narration path must stay inside the project directory: {relative}"
        ) from error
    return candidate


def _probe(path: Path) -> Any:
    from .audio_probe import AudioProbeError, probe_audio

    try:
        return probe_audio(path)
    except AudioProbeError as error:
        raise NarrationError(str(error)) from error


def _audio_suffix(path: Path, *, fallback: str = ".wav") -> str:
    suffix = path.suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return fallback


def _stage_run_directory(project_dir: Path) -> tuple[Path, Path]:
    staging_parent = project_dir / NARRATION_DIRECTORY / STAGING_DIRECTORY
    run_dir = staging_parent / uuid.uuid4().hex
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir, staging_parent


def _cleanup_staging(run_dir: Path, staging_parent: Path) -> None:
    shutil.rmtree(run_dir, ignore_errors=True)
    try:
        staging_parent.rmdir()
    except OSError:
        pass


@dataclass(frozen=True)
class ImportAudioResult:
    step: int
    segment_id: str
    audio: str
    audio_sha256: str
    duration_s: float
    source_file: str
    approval_state: str
    approval_reasons: tuple[str, ...] = ()
    codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "segment_id": self.segment_id,
            "audio": self.audio,
            "audio_sha256": self.audio_sha256,
            "duration_s": self.duration_s,
            "source_file": self.source_file,
            "approval": {
                "state": self.approval_state,
                "reasons": list(self.approval_reasons),
            },
            "properties": {
                "codec": self.codec,
                "sample_rate": self.sample_rate,
                "channels": self.channels,
            },
        }


@dataclass(frozen=True)
class SynthesizeResult:
    manifest: AudioManifest
    generated: int
    uploaded: int
    reused_cache: int
    engine: str | None
    voice: str | None
    approval_sha256: str
    segments: tuple[dict[str, Any], ...] = ()
    omitted: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest": f"{NARRATION_DIRECTORY}/{AUDIO_MANIFEST_FILENAME}",
            "approval_sha256": self.approval_sha256,
            "engine": self.engine,
            "voice": self.voice,
            "counts": {
                "generated": self.generated,
                "uploaded": self.uploaded,
                "reused_cache": self.reused_cache,
                "omitted": self.omitted,
            },
            "segments": list(self.segments),
        }


def import_audio(
    project_path: str | Path,
    *,
    step: int,
    file: str | Path,
    text: str | None = None,
) -> ImportAudioResult:
    """Copy user-provided audio into a project and bind it to one step.

    The source is validated and decoded with FFmpeg before copying.  The copy
    is stored under ``narration/step-NN/`` with a content-addressed name so an
    unrelated existing file is never overwritten or deleted.  ``script.yaml``
    is replaced atomically only after the audio file is in place; any failure
    rolls the copy and script back.  Existing approval remains on disk but its
    hashes make the changed script visibly stale until it is re-approved.
    """
    from .narration_script import (
        NarrationScript,
        ScriptProvenance,
        ScriptSegment,
        check_approval,
        dump_script,
        load_script,
        script_path,
    )

    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationError(
            f"invalid project YAML {project_path}: {error}"
        ) from error
    if not isinstance(step, int) or isinstance(step, bool) or step < 1:
        raise NarrationError("step must be a positive integer")
    if step > len(project.workflow):
        raise NarrationError(
            f"step {step} is outside workflow range 1..{len(project.workflow)}"
        )
    script_file = script_path(project_path)
    script = load_script(script_file)
    segment_index = next(
        (index for index, segment in enumerate(script.segments) if segment.step == step),
        None,
    )
    if segment_index is None:
        raise NarrationError(
            f"no narration segment is mapped to workflow step {step}; run "
            "'vouchreel narration draft' or add the segment before importing audio"
        )

    source = Path(file)
    try:
        source_probe = _probe(source)
        source_sha = _sha256_file(source)
    except NarrationError as error:
        raise NarrationError(
            f"Step {step}: cannot import audio {source}: {error}"
        ) from error
    except OSError as error:
        raise NarrationError(
            f"Step {step}: cannot read audio {source}: {error}"
        ) from error

    project_dir = project_path.resolve().parent
    run_dir, staging_parent = _stage_run_directory(project_dir)
    target_path = None
    created_target = False
    try:
        suffix = _audio_suffix(source, fallback=".audio")
        staged_copy = run_dir / f"uploaded{suffix}"
        try:
            shutil.copyfile(source, staged_copy)
        except OSError as error:
            raise NarrationError(
                f"Step {step}: cannot copy audio {source}: {error}"
            ) from error
        try:
            copied_probe = _probe(staged_copy)
            copied_sha = _sha256_file(staged_copy)
        except (NarrationError, OSError) as error:
            raise NarrationError(
                f"Step {step}: copied audio failed validation: {error}"
            ) from error
        if copied_sha != source_sha:
            raise NarrationError(
                f"Step {step}: audio changed while it was being copied: {source}"
            )

        relative = (
            f"{NARRATION_DIRECTORY}/step-{step:02d}/"
            f"uploaded-{copied_sha[:16]}{suffix}"
        )
        target_path = _resolve_project_file(project_dir, relative)
        target_exists = target_path.exists()
        if target_exists:
            if not target_path.is_file() or _sha256_file(target_path) != copied_sha:
                raise NarrationError(
                    f"Step {step}: refusing to overwrite unrelated file at {relative}"
                )
        # Existing sibling files are unrelated and are always preserved.

        new_text = text if text is not None else script.segments[segment_index].text
        old_segment = script.segments[segment_index]
        updated_segment = ScriptSegment.model_validate(
            {
                **old_segment.model_dump(mode="python"),
                "text": new_text,
                "status": "ready",
                "review_reasons": [],
                "provenance": ScriptProvenance(
                    kind="uploaded_audio",
                    generator=_UPLOADED_AUDIO_GENERATOR,
                    evidence=[],
                ).model_dump(mode="python"),
                "uploaded_audio": relative,
            }
        )
        updated_segments = list(script.segments)
        updated_segments[segment_index] = updated_segment
        updated_script = NarrationScript.model_validate(
            {
                **script.model_dump(mode="python"),
                "segments": [
                    item.model_dump(mode="python") for item in updated_segments
                ],
            }
        )
        new_script_text = dump_script(updated_script)
        old_script_text = script_file.read_text(encoding="utf-8")
        script_attempted = False
        parent_existed = target_path.parent.exists()
        try:
            if not target_exists:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged_copy, target_path)
                created_target = True
            script_attempted = True
            _atomic_write_text(script_file, new_script_text)
        except Exception as error:
            if script_attempted:
                _restore_text(script_file, old_script_text)
            if created_target and target_path is not None:
                try:
                    target_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if created_target and not parent_existed:
                try:
                    target_path.parent.rmdir()
                except OSError:
                    pass
            if isinstance(error, NarrationError):
                raise
            raise NarrationError(
                f"Step {step}: cannot import uploaded audio: {error}"
            ) from error

        approval_state = check_approval(project_path, project, updated_script)
        probe = copied_probe if copied_probe is not None else source_probe
        return ImportAudioResult(
            step=step,
            segment_id=updated_segment.id,
            audio=relative,
            audio_sha256=copied_sha,
            duration_s=probe.duration_s,
            source_file=str(source),
            approval_state=approval_state["state"],
            approval_reasons=tuple(approval_state["reasons"]),
            codec=probe.codec,
            sample_rate=probe.sample_rate,
            channels=probe.channels,
        )
    finally:
        _cleanup_staging(run_dir, staging_parent)


def _build_approved_provider(
    tts: Any, *, project_dir: str | Path | None = None
) -> NarrationProvider:
    if tts.engine == "sapi":
        try:
            from .tts import SapiTtsError, SapiTtsProvider
        except Exception as error:  # pragma: no cover - defensive import guard
            raise NarrationError(
                f"cannot load Windows SAPI5 adapter: {error}"
            ) from error
        try:
            return SapiTtsProvider(
                voice=tts.voice or "",
                options=tts.options,
            )
        except SapiTtsError as error:
            raise NarrationError(
                f"approved Windows SAPI5 engine is unavailable: {error}"
            ) from error
        except Exception as error:
            raise NarrationError(
                f"cannot initialize approved Windows SAPI5 engine: {error}"
            ) from error
    if tts.engine == "sherpa":
        try:
            from .tts_sherpa import SherpaKokoroTtsProvider, SherpaTtsError
        except Exception as error:  # pragma: no cover - defensive import guard
            raise NarrationError(
                f"cannot load Kokoro/sherpa-onnx adapter: {error}"
            ) from error
        try:
            return SherpaKokoroTtsProvider(
                model_dir=tts.model_dir or "",
                speaker_id=tts.speaker_id if tts.speaker_id is not None else -1,
                lexicon=list(tts.lexicon or []),
                project_dir=project_dir,
            )
        except SherpaTtsError as error:
            raise NarrationError(
                f"approved Kokoro/sherpa-onnx engine is unavailable: {error}"
            ) from error
        except Exception as error:
            raise NarrationError(
                f"cannot initialize approved Kokoro/sherpa-onnx engine: {error}"
            ) from error
    if tts.engine == "provider":
        if not tts.provider_spec:
            raise NarrationError(
                "approved provider TTS configuration has no provider_spec"
            )
        try:
            return resolve_narration_provider(tts.provider_spec)
        except ProviderError as error:
            raise NarrationError(
                f"cannot resolve approved narration provider "
                f"{tts.provider_spec!r}: {error}"
            ) from error
    raise NarrationError(f"unsupported approved TTS engine: {tts.engine!r}")


def _synthesize_to_staging(
    provider: NarrationProvider,
    text: str,
    step: int,
    staging_step_dir: Path,
) -> tuple[Path, Any]:
    from .audio_probe import AudioProbeError, probe_audio

    try:
        result = provider.synthesize(text, staging_step_dir)
    except Exception as error:
        raise NarrationError(
            f"Step {step}: narration synthesis failed: {error}"
        ) from error
    if not isinstance(result, (str, Path)):
        raise NarrationError(
            f"Step {step}: narration provider returned an invalid path: {result!r}"
        )
    audio = Path(result)
    if not audio.is_absolute():
        audio = staging_step_dir / audio
    audio = audio.resolve()
    try:
        audio.relative_to(staging_step_dir.resolve())
    except ValueError as error:
        raise NarrationError(
            f"Step {step}: narration provider returned a path outside its "
            f"staging directory: {audio}"
        ) from error
    if not audio.is_file():
        raise NarrationError(
            f"Step {step}: narration provider did not produce an audio file: {audio}"
        )
    try:
        probe = probe_audio(audio)
    except AudioProbeError as error:
        raise NarrationError(
            f"Step {step}: narration provider produced invalid audio: {error}"
        ) from error
    return audio, probe


def synthesis_key_for(text: str, tts: Any) -> tuple[str, str]:
    """Return ``(text_sha256, synthesis_key)`` — the audio freshness identity.

    The synthesis key combines the approved segment text with the full
    synthesis configuration identity (engine, provider, voice, options and
    the canonical ``settings_sha256`` digest).  Changing WPM, volume, voice
    or model settings therefore changes the key and makes previously
    generated audio stale, even though narration approval of the unchanged
    text remains valid.
    """
    text_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    synthesis_key = _canonical_sha256(
        {
            "text": text,
            "text_sha256": text_sha256,
            "engine": tts.engine,
            "provider_spec": tts.provider_spec,
            "voice": tts.voice,
            "options": tts.options,
            "settings_sha256": tts.settings_sha256,
        }
    )
    return text_sha256, synthesis_key


def _cache_hit(
    entry: AudioEntry | None,
    *,
    segment: Any,
    tts: Any,
    project_dir: Path,
    text_sha256: str,
    synthesis_key: str,
) -> Any | None:
    from .audio_probe import AudioProbeError, probe_audio

    if entry is None or entry.source != "generated":
        return None
    if entry.step != segment.step:
        return None
    if (
        entry.synthesis_key != synthesis_key
        or entry.text_sha256 != text_sha256
        or entry.settings_sha256 != tts.settings_sha256
        or entry.engine != tts.engine
        or entry.provider_spec != tts.provider_spec
        or entry.voice != tts.voice
        or entry.options != tts.options
    ):
        return None
    try:
        audio_path = _resolve_project_file(project_dir, entry.audio)
    except NarrationError:
        return None
    if not audio_path.is_file():
        return None
    try:
        if _sha256_file(audio_path) != entry.audio_sha256:
            return None
        probe = probe_audio(audio_path)
    except (OSError, AudioProbeError):
        return None
    if abs(probe.duration_s - entry.duration_s) > 0.01:
        return None
    return probe


def synthesize_project(project_path: str | Path) -> SynthesizeResult:
    """Synthesize or validate all approved narration segments atomically.

    Approval is validated before any manifest read, provider resolution or
    filesystem staging.  Unchanged generated clips are reused from
    ``narration/audio.json`` when their synthesis key, settings and file hash
    remain valid; uploaded audio never calls a TTS provider.  All staged audio,
    the manifest and ``Action.narration`` updates commit only after every
    segment succeeds; failures roll back and clean staging.
    """
    from .narration_script import (
        approval_blockers,
        approval_path,
        check_approval,
        load_approval,
        load_script,
        resolve_synthesis_tts,
        script_path,
        validate_script_for_project,
    )

    project_path = Path(project_path)
    try:
        project = load_project(project_path)
    except Exception as error:
        raise NarrationError(
            f"invalid project YAML {project_path}: {error}"
        ) from error
    script = load_script(script_path(project_path))
    # Approval gate: always validate before manifest/provider work.
    approval_state = check_approval(project_path, project, script)
    if approval_state["state"] != "approved":
        detail = "; ".join(approval_state["reasons"]) or approval_state["state"]
        raise NarrationError(
            f"narration approval is {approval_state['state']}: {detail}. "
            "Run 'vouchreel narration review' and re-approve before synthesis."
        )
    try:
        validate_script_for_project(script, project)
    except Exception as error:
        raise NarrationError(str(error)) from error
    project_dir = project_path.resolve().parent
    blockers = approval_blockers(script, project, project_dir)
    if blockers:
        raise NarrationError(
            "narration script is not synthesizable: " + "; ".join(blockers)
        )
    try:
        approval = load_approval(approval_path(project_path))
    except Exception as error:
        raise NarrationError(str(error)) from error
    # Synthesis configuration is resolved at synthesis time: the current
    # project-level TTS configuration wins, falling back to the snapshot
    # recorded in a legacy approval.  Approval itself (checked above) binds
    # only script content and workflow identity, so changing WPM/volume/
    # voice/model never requires re-approving unchanged text — it changes
    # the synthesis key instead, making prior audio stale.
    try:
        tts = resolve_synthesis_tts(project, approval, project_dir)
    except Exception as error:
        raise NarrationError(str(error)) from error
    ordered_segments = sorted(script.segments, key=lambda item: item.step)
    # Intentionally omitted segments are excluded from synthesis entirely:
    # no generated audio is expected, no manifest entry is written, and no
    # ``Action.narration`` path is bound for their step.
    from .narration_script import DISPOSITION_OMITTED

    def _is_omitted(segment: Any) -> bool:
        return getattr(segment, "disposition", None) == DISPOSITION_OMITTED

    omitted_segments = [s for s in ordered_segments if _is_omitted(s)]
    generated_segments = [
        segment
        for segment in ordered_segments
        if not segment.uploaded_audio and not _is_omitted(segment)
    ]
    if generated_segments and tts is None:
        raise NarrationError(
            "the project document or approval does not record an explicit "
            "TTS engine, voice and settings for generated segments. "
            "Configure an engine "
            "in Narration Studio (or the project document), or re-run "
            "'vouchreel narration approve' with "
            "--engine sapi --voice <voice>, --engine sherpa "
            "--model-dir <dir> --speaker-id <id> --lexicon <path>, or "
            "--provider module:attribute."
        )

    manifest_file = audio_manifest_path(project_path)
    if manifest_file.exists():
        try:
            old_manifest_text = manifest_file.read_text(encoding="utf-8")
        except OSError as error:
            raise NarrationError(
                f"cannot read narration audio manifest {manifest_file}: {error}"
            ) from error
        manifest = load_audio_manifest(manifest_file)
    else:
        old_manifest_text = None
        manifest = AudioManifest(
            schema_version=AUDIO_MANIFEST_SCHEMA_VERSION, segments={}
        )

    try:
        old_project_text = project_path.read_text(encoding="utf-8")
        raw_project = yaml.safe_load(old_project_text)
    except Exception as error:
        raise NarrationError(
            f"cannot read project YAML {project_path}: {error}"
        ) from error
    if (
        not isinstance(raw_project, dict)
        or not isinstance(raw_project.get("workflow"), list)
        or len(raw_project["workflow"]) != len(project.workflow)
        or any(not isinstance(item, dict) for item in raw_project["workflow"])
    ):
        raise NarrationError(
            "project YAML workflow does not match validated project"
        )

    new_entries: dict[str, AudioEntry] = {}
    pending_generated: list[tuple[Any, str, str]] = []
    generated_count = 0
    uploaded_count = 0
    reused_cache_count = 0
    run_dir, staging_parent = _stage_run_directory(project_dir)
    moves: list[tuple[Path, Path, str]] = []
    try:
        for segment in ordered_segments:
            if _is_omitted(segment):
                # Excluded from synthesis; no manifest entry, no audio file.
                continue
            if segment.uploaded_audio:
                relative = segment.uploaded_audio
                audio_path = _resolve_project_file(project_dir, relative)
                if not audio_path.is_file():
                    raise NarrationError(
                        f"Step {segment.step}: uploaded audio file is missing: "
                        f"{relative}"
                    )
                try:
                    probe = _probe(audio_path)
                    audio_sha = _sha256_file(audio_path)
                except (NarrationError, OSError) as error:
                    raise NarrationError(
                        f"Step {segment.step}: uploaded audio is invalid: {error}"
                    ) from error
                new_entries[segment.id] = AudioEntry(
                    step=segment.step,
                    audio=relative,
                    audio_sha256=audio_sha,
                    duration_s=probe.duration_s,
                    source="uploaded",
                    status="uploaded",
                    codec=probe.codec,
                    sample_rate=probe.sample_rate,
                    channels=probe.channels,
                )
                uploaded_count += 1
                continue

            if not segment.text.strip():
                raise NarrationError(
                    f"Step {segment.step}: narration text is empty"
                )
            text_sha256, synthesis_key = synthesis_key_for(segment.text, tts)
            cached_probe = _cache_hit(
                manifest.segments.get(segment.id),
                segment=segment,
                tts=tts,
                project_dir=project_dir,
                text_sha256=text_sha256,
                synthesis_key=synthesis_key,
            )
            if cached_probe is not None:
                cached_entry = manifest.segments[segment.id]
                new_entries[segment.id] = AudioEntry.model_validate(
                    {
                        **cached_entry.model_dump(mode="python"),
                        "step": segment.step,
                        "status": "cached",
                        "duration_s": cached_probe.duration_s,
                    }
                )
                reused_cache_count += 1
                continue
            pending_generated.append((segment, text_sha256, synthesis_key))

        provider = (
            _build_approved_provider(tts, project_dir=project_dir)
            if pending_generated
            else None
        )
        for segment, text_sha256, synthesis_key in pending_generated:
            stage_step_dir = run_dir / f"step-{segment.step:02d}"
            stage_step_dir.mkdir(parents=True, exist_ok=True)
            staged_audio, probe = _synthesize_to_staging(
                provider, segment.text, segment.step, stage_step_dir
            )
            audio_sha = _sha256_file(staged_audio)
            suffix = _audio_suffix(staged_audio, fallback=".wav")
            base_name = f"{segment.id}-{synthesis_key[:12]}"
            relative = (
                f"{NARRATION_DIRECTORY}/step-{segment.step:02d}/"
                f"{base_name}{suffix}"
            )
            target_path = _resolve_project_file(project_dir, relative)
            needs_move = True
            if target_path.exists():
                if target_path.is_file() and _sha256_file(target_path) == audio_sha:
                    needs_move = False
                else:
                    # Never overwrite an unrelated/existing clip with different bytes.
                    relative = (
                        f"{NARRATION_DIRECTORY}/step-{segment.step:02d}/"
                        f"{base_name}-{audio_sha[:8]}{suffix}"
                    )
                    target_path = _resolve_project_file(project_dir, relative)
                    if target_path.exists():
                        if (
                            target_path.is_file()
                            and _sha256_file(target_path) == audio_sha
                        ):
                            needs_move = False
                        else:
                            relative = (
                                f"{NARRATION_DIRECTORY}/step-{segment.step:02d}/"
                                f"{base_name}-{audio_sha}{suffix}"
                            )
                            target_path = _resolve_project_file(
                                project_dir, relative
                            )
                            if target_path.exists() and (
                                not target_path.is_file()
                                or _sha256_file(target_path) != audio_sha
                            ):
                                raise NarrationError(
                                    f"Step {segment.step}: refusing to overwrite "
                                    f"existing audio file {relative}"
                                )
                            if not target_path.exists():
                                needs_move = True
            if needs_move:
                moves.append((staged_audio, target_path, relative))
            new_entries[segment.id] = AudioEntry(
                step=segment.step,
                audio=relative,
                audio_sha256=audio_sha,
                duration_s=probe.duration_s,
                source="generated",
                status="generated",
                engine=tts.engine,
                provider_spec=tts.provider_spec,
                voice=tts.voice,
                options=dict(tts.options),
                settings_sha256=tts.settings_sha256,
                text_sha256=text_sha256,
                synthesis_key=synthesis_key,
                codec=probe.codec,
                sample_rate=probe.sample_rate,
                channels=probe.channels,
            )
            generated_count += 1

        new_manifest = AudioManifest.model_validate(
            {
                "schema_version": AUDIO_MANIFEST_SCHEMA_VERSION,
                "segments": {
                    segment.id: new_entries[segment.id]
                    for segment in ordered_segments
                    if not _is_omitted(segment)
                },
            }
        )
        new_manifest_text = dump_audio_manifest(new_manifest)

        updated_project = copy.deepcopy(raw_project)
        for segment in ordered_segments:
            step_index = segment.step - 1
            if _is_omitted(segment):
                updated_project["workflow"][step_index]["narration"] = None
            else:
                updated_project["workflow"][step_index]["narration"] = new_entries[
                    segment.id
                ].audio
        new_project_text = yaml.safe_dump(
            updated_project,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
        )

        created_targets: list[Path] = []
        created_directories: list[Path] = []
        manifest_attempted = False
        project_attempted = False
        try:
            for staged_audio, target_path, relative in moves:
                if target_path.exists():
                    staged_sha = _sha256_file(staged_audio)
                    if (
                        not target_path.is_file()
                        or _sha256_file(target_path) != staged_sha
                    ):
                        raise NarrationError(
                            f"refusing to overwrite existing audio file {relative}"
                        )
                    continue
                parent_existed = target_path.parent.exists()
                target_path.parent.mkdir(parents=True, exist_ok=True)
                if not parent_existed:
                    created_directories.append(target_path.parent)
                os.replace(staged_audio, target_path)
                created_targets.append(target_path)
            if old_manifest_text != new_manifest_text:
                manifest_attempted = True
                _atomic_write_text(manifest_file, new_manifest_text)
            if old_project_text != new_project_text:
                project_attempted = True
                _atomic_write_text(project_path, new_project_text)
        except Exception as error:
            if project_attempted:
                _restore_text(project_path, old_project_text)
            if manifest_attempted:
                if old_manifest_text is None:
                    try:
                        manifest_file.unlink(missing_ok=True)
                    except OSError:
                        pass
                else:
                    _restore_text(manifest_file, old_manifest_text)
            for created in reversed(created_targets):
                try:
                    created.unlink(missing_ok=True)
                except OSError:
                    pass
            for directory in reversed(created_directories):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            if isinstance(error, NarrationError):
                raise
            raise NarrationError(
                f"cannot commit narration synthesis: {error}"
            ) from error

        stored_manifest = load_audio_manifest(manifest_file)
        segments_payload = tuple(
            {
                "segment_id": segment.id,
                **new_entries[segment.id].model_dump(mode="json"),
            }
            for segment in ordered_segments
            if not _is_omitted(segment)
        )
        return SynthesizeResult(
            manifest=stored_manifest,
            generated=generated_count,
            uploaded=uploaded_count,
            reused_cache=reused_cache_count,
            engine=tts.engine if tts is not None else None,
            voice=tts.voice if tts is not None else None,
            approval_sha256=approval.approval_sha256,
            segments=segments_payload,
            omitted=len(omitted_segments),
        )
    finally:
        _cleanup_staging(run_dir, staging_parent)
