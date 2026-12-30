"""Validation and adapter for optional Kokoro/sherpa-onnx TTS.

This module never imports ``sherpa_onnx`` at import time.  Configuration
parsing, CLI validation and project-relative path resolution work on a base
installation; the optional runtime is imported lazily only when a sherpa
provider is constructed.

No model files are downloaded, bundled or modified here.  Model assets are
user-managed local files and synthesis is entirely local.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
import os
from pathlib import Path
import sys
from typing import Any, Callable
import uuid
import wave

from .audio_probe import AudioProbeError, probe_audio


SHERPA_ENGINE = "sherpa"
SHERPA_INSTALL_HINT = (
    'Install optional local Kokoro TTS with python -m pip install '
    '"vouchreel[tts-sherpa]" (sherpa-onnx>=2.0.4,<3). Model files are '
    "user-supplied separately and are never downloaded automatically."
)
_MODEL_FILENAMES = ("model.int8.onnx", "model.onnx")
_REQUIRED_FILES = ("voices.bin", "tokens.txt")


class SherpaTtsError(RuntimeError):
    """Raised when the optional Kokoro/sherpa-onnx configuration is invalid."""


@dataclass(frozen=True)
class ResolvedSherpaPaths:
    """Resolved, readable local files for an approved ``sherpa`` config."""

    model_dir: Path
    model_file: Path
    voices_file: Path
    tokens_file: Path
    lexicon_files: tuple[Path, ...]


def validate_sherpa_settings(
    *,
    model_dir: str | None,
    speaker_id: int | None,
    lexicon: list[str] | None,
) -> dict[str, Any]:
    """Validate structural sherpa settings without touching the filesystem.

    Filesystem existence/readability checks are performed by
    :func:`resolve_sherpa_paths` at approval/synthesis time, where the project
    directory is known.  Runtime-specific model limits (for example the
    speaker range) are intentionally left to the sherpa runtime adapter.
    """
    if not isinstance(model_dir, str) or not model_dir.strip():
        raise SherpaTtsError(
            "sherpa TTS requires a local Kokoro model directory; "
            "pass --model-dir <path>"
        )
    if (
        speaker_id is None
        or isinstance(speaker_id, bool)
        or not isinstance(speaker_id, int)
        or speaker_id < 0
    ):
        raise SherpaTtsError(
            "sherpa TTS requires an explicit non-negative integer speaker ID; "
            "pass --speaker-id <id>"
        )
    if not isinstance(lexicon, list) or not lexicon:
        raise SherpaTtsError(
            "sherpa TTS requires at least one explicit lexicon file; "
            "pass --lexicon <path> (repeat the option for multiple files)"
        )
    cleaned_lexicon: list[str] = []
    for item in lexicon:
        if not isinstance(item, str) or not item.strip():
            raise SherpaTtsError(
                "sherpa TTS lexicon paths must be non-empty strings"
            )
        cleaned_lexicon.append(item.strip())
    return {
        "model_dir": model_dir.strip(),
        "speaker_id": speaker_id,
        "lexicon": cleaned_lexicon,
    }


def _is_readable_file(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        if path.stat().st_size <= 0:
            return False
        with path.open("rb") as handle:
            handle.read(1)
        return True
    except OSError:
        return False


def _resolve_project_relative(project_dir: str | Path, raw: str) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path.resolve()
    return (Path(project_dir).resolve() / path).resolve()


def _resolve_lexicon_path(model_dir: Path, raw: str) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path.resolve()
    candidate = (model_dir / path).resolve()
    try:
        candidate.relative_to(model_dir)
    except ValueError as error:
        raise SherpaTtsError(
            "Kokoro lexicon path must stay inside the model directory unless "
            f"it is absolute: {raw}"
        ) from error
    return candidate


def resolve_sherpa_paths(
    *,
    model_dir: str,
    lexicon: list[str],
    project_dir: str | Path,
) -> ResolvedSherpaPaths:
    """Resolve and validate user-managed Kokoro model assets.

    ``model_dir`` may be absolute or project-relative (relative to the
    directory containing ``project.yaml``), matching existing Vouchreel path
    conventions.  Relative lexicon entries resolve inside ``model_dir``;
    absolute lexicon paths are also accepted.  No file is read beyond a
    readability probe and nothing is written or downloaded.
    """
    settings = validate_sherpa_settings(
        model_dir=model_dir, speaker_id=0, lexicon=lexicon
    )
    raw_model_dir = settings["model_dir"]
    resolved_model_dir = _resolve_project_relative(project_dir, raw_model_dir)
    if not resolved_model_dir.exists():
        raise SherpaTtsError(
            f"Kokoro model directory not found: {resolved_model_dir}. "
            "Extract a Kokoro model archive manually and pass --model-dir "
            "<path>; no model is downloaded automatically."
        )
    if not resolved_model_dir.is_dir():
        raise SherpaTtsError(
            f"Kokoro model path is not a directory: {resolved_model_dir}"
        )
    if not os.access(resolved_model_dir, os.R_OK):
        raise SherpaTtsError(
            f"Kokoro model directory is not readable: {resolved_model_dir}"
        )

    model_candidates = [
        resolved_model_dir / name
        for name in _MODEL_FILENAMES
        if (resolved_model_dir / name).exists()
    ]
    if not model_candidates:
        raise SherpaTtsError(
            "Kokoro model directory is missing an ONNX model file "
            f"(expected {' or '.join(_MODEL_FILENAMES)} in "
            f"{resolved_model_dir})"
        )
    if len(model_candidates) > 1:
        names = ", ".join(path.name for path in model_candidates)
        raise SherpaTtsError(
            "Kokoro model directory contains multiple ONNX model files "
            f"({names}); keep exactly one model file in {resolved_model_dir}"
        )
    model_file = model_candidates[0]
    if not _is_readable_file(model_file):
        raise SherpaTtsError(
            f"Kokoro model file is missing, empty or unreadable: {model_file}"
        )

    required_paths: dict[str, Path] = {}
    for name in _REQUIRED_FILES:
        path = resolved_model_dir / name
        if not _is_readable_file(path):
            missing = not path.exists()
            detail = "missing" if missing else "empty or unreadable"
            raise SherpaTtsError(
                f"Kokoro required file is {detail}: {path} "
                "(expected an extracted Kokoro model directory)"
            )
        required_paths[name] = path

    lexicon_files: list[Path] = []
    for entry in settings["lexicon"]:
        path = _resolve_lexicon_path(resolved_model_dir, entry)
        if not _is_readable_file(path):
            missing = not path.exists()
            detail = "not found" if missing else "empty or unreadable"
            raise SherpaTtsError(
                f"Kokoro lexicon file is {detail}: {path}. "
                "Pass a readable lexicon file with --lexicon <path>."
            )
        lexicon_files.append(path)

    return ResolvedSherpaPaths(
        model_dir=resolved_model_dir,
        model_file=model_file,
        voices_file=required_paths["voices.bin"],
        tokens_file=required_paths["tokens.txt"],
        lexicon_files=tuple(lexicon_files),
    )


def _load_sherpa() -> Any:
    """Lazily import the optional sherpa-onnx runtime."""
    try:
        import sherpa_onnx
    except ImportError as error:
        raise SherpaTtsError(
            "Kokoro/sherpa-onnx TTS requires the optional sherpa-onnx dependency. "
            + SHERPA_INSTALL_HINT
        ) from error
    except Exception as error:  # pragma: no cover - defensive import handling
        raise SherpaTtsError(
            f"could not import optional sherpa-onnx dependency: {error}. "
            + SHERPA_INSTALL_HINT
        ) from error
    return sherpa_onnx


def _write_pcm16_wav(path: Path, samples: list[float], sample_rate: int) -> None:
    """Write mono 16-bit PCM WAV data without optional audio dependencies."""
    pcm = array(
        "h",
        (
            max(-32768, min(32767, int(sample * 32767)))
            for sample in samples
        ),
    )
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


class SherpaKokoroTtsProvider:
    """Local Kokoro narration provider backed by optional ``sherpa-onnx``.

    The approved model directory, speaker ID and lexicon files are validated
    before engine construction.  The runtime is imported lazily, output is
    written to a temporary WAV inside the requested directory, validated with
    the shared FFmpeg probe, then atomically promoted to a unique final path.
    No fallback engine, fallback voice or network access is ever used.
    """

    def __init__(
        self,
        *,
        model_dir: str,
        speaker_id: int,
        lexicon: list[str],
        project_dir: str | Path | None = None,
        sherpa_loader: Callable[[], Any] | None = None,
    ) -> None:
        settings = validate_sherpa_settings(
            model_dir=model_dir,
            speaker_id=speaker_id,
            lexicon=lexicon,
        )
        self.model_dir = settings["model_dir"]
        self.speaker_id = settings["speaker_id"]
        self.lexicon = list(settings["lexicon"])
        self._project_dir = (
            Path(project_dir) if project_dir is not None else Path.cwd()
        )
        self._paths = resolve_sherpa_paths(
            model_dir=self.model_dir,
            lexicon=self.lexicon,
            project_dir=self._project_dir,
        )
        self._sherpa = self._load_runtime(sherpa_loader)
        self._tts = self._create_engine()
        self._validate_speaker_id()

    def _load_runtime(
        self, sherpa_loader: Callable[[], Any] | None
    ) -> Any:
        try:
            if sherpa_loader is not None:
                return sherpa_loader()
            return _load_sherpa()
        except SherpaTtsError:
            raise
        except Exception as error:
            raise SherpaTtsError(
                f"could not load optional sherpa-onnx runtime: {error}. "
                + SHERPA_INSTALL_HINT
            ) from error

    def _create_engine(self) -> Any:
        try:
            kokoro_config = self._sherpa.OfflineTtsKokoroModelConfig(
                model=str(self._paths.model_file),
                voices=str(self._paths.voices_file),
                tokens=str(self._paths.tokens_file),
                lexicon=",".join(
                    str(path) for path in self._paths.lexicon_files
                ),
            )
            model_config = self._sherpa.OfflineTtsModelConfig(
                kokoro=kokoro_config,
                num_threads=1,
                debug=False,
                provider="cpu",
            )
            tts_config = self._sherpa.OfflineTtsConfig(
                model=model_config,
                rule_fsts="",
            )
        except Exception as error:
            raise SherpaTtsError(
                f"could not construct Kokoro/sherpa-onnx configuration: {error}"
            ) from error
        try:
            valid = bool(tts_config.validate())
        except Exception as error:
            raise SherpaTtsError(
                f"could not validate Kokoro/sherpa-onnx configuration: {error}"
            ) from error
        if not valid:
            raise SherpaTtsError(
                "Kokoro model configuration is invalid or incomplete. "
                "Verify the model directory, ONNX model, voices.bin, "
                "tokens.txt and lexicon files selected for approval."
            )
        try:
            tts = self._sherpa.OfflineTts(tts_config)
        except Exception as error:
            raise SherpaTtsError(
                f"could not initialize Kokoro/sherpa-onnx engine: {error}"
            ) from error
        if tts is None:
            raise SherpaTtsError(
                "could not initialize Kokoro/sherpa-onnx engine: runtime "
                "returned no engine instance"
            )
        return tts

    def _validate_speaker_id(self) -> None:
        try:
            raw_num_speakers = self._tts.num_speakers
            num_speakers = int(raw_num_speakers)
        except Exception as error:
            raise SherpaTtsError(
                f"could not determine Kokoro speaker support: {error}"
            ) from error
        if num_speakers <= 0:
            if self.speaker_id != 0:
                raise SherpaTtsError(
                    f"approved Kokoro speaker ID {self.speaker_id} is invalid; "
                    "this model supports only speaker ID 0. No fallback voice "
                    "is used."
                )
            return
        if not 0 <= self.speaker_id < num_speakers:
            raise SherpaTtsError(
                f"approved Kokoro speaker ID {self.speaker_id} is out of "
                f"range; this model supports speaker IDs "
                f"0-{num_speakers - 1}. No fallback voice is used."
            )

    def _generate_audio(self, text: str) -> tuple[list[float], int]:
        try:
            audio = self._tts.generate(
                text, sid=self.speaker_id, speed=1.0
            )
        except Exception as error:
            raise SherpaTtsError(f"Kokoro synthesis failed: {error}") from error
        raw_samples = getattr(audio, "samples", None)
        raw_sample_rate = getattr(audio, "sample_rate", None)
        if raw_samples is None:
            raise SherpaTtsError("Kokoro did not produce audio samples")
        try:
            samples = [float(sample) for sample in raw_samples]
        except (TypeError, ValueError) as error:
            raise SherpaTtsError(
                f"Kokoro produced invalid audio samples: {error}"
            ) from error
        if not samples:
            raise SherpaTtsError("Kokoro did not produce audio samples")
        if any(not math.isfinite(sample) for sample in samples):
            raise SherpaTtsError(
                "Kokoro produced non-finite audio samples"
            )
        if isinstance(raw_sample_rate, bool) or raw_sample_rate is None:
            raise SherpaTtsError("Kokoro produced an invalid sample rate")
        try:
            sample_rate = int(raw_sample_rate)
        except (TypeError, ValueError) as error:
            raise SherpaTtsError(
                f"Kokoro produced an invalid sample rate: {raw_sample_rate!r}"
            ) from error
        if sample_rate <= 0:
            raise SherpaTtsError(
                f"Kokoro produced an invalid sample rate: {sample_rate}"
            )
        return samples, sample_rate

    def synthesize(self, text: str, directory: Path) -> Path:
        """Synthesize ``text`` to a unique validated WAV in ``directory``."""
        spoken = str(text or "").strip()
        if not spoken:
            raise SherpaTtsError("cannot synthesize empty narration text")
        destination = Path(directory)
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise SherpaTtsError(
                f"cannot create Kokoro staging directory {destination}: {error}"
            ) from error

        output = destination / f"sherpa-{uuid.uuid4().hex}.wav"
        temporary = destination / f".sherpa-{uuid.uuid4().hex}.tmp.wav"
        try:
            samples, sample_rate = self._generate_audio(spoken)
            write_wave = getattr(self._sherpa, "write_wave", None)
            try:
                if callable(write_wave):
                    written = write_wave(
                        str(temporary), samples, sample_rate
                    )
                    if not written:
                        raise SherpaTtsError(
                            "Kokoro did not write a WAV output file"
                        )
                else:
                    _write_pcm16_wav(temporary, samples, sample_rate)
            except SherpaTtsError:
                raise
            except Exception as error:
                raise SherpaTtsError(
                    f"Kokoro WAV writing failed: {error}"
                ) from error
            if not temporary.is_file() or temporary.stat().st_size <= 0:
                raise SherpaTtsError(
                    "Kokoro did not produce a non-empty WAV file"
                )
            try:
                probe_audio(temporary)
            except AudioProbeError as error:
                raise SherpaTtsError(
                    f"Kokoro produced invalid or undecodable audio: {error}"
                ) from error
            os.replace(temporary, output)
            return output
        except Exception as error:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                if output.exists():
                    output.unlink()
            except OSError:
                pass
            if isinstance(error, SherpaTtsError):
                raise
            raise SherpaTtsError(f"Kokoro synthesis failed: {error}") from error
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
