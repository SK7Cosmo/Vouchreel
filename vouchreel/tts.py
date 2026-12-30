"""Optional local TTS adapters for Assisted Narration (AN-2).

Only the Windows SAPI5 adapter lives here.  It is deliberately optional:
``pyttsx3`` is imported lazily and is never a base-install dependency.  The
adapter implements the existing :class:`~vouchreel.interfaces.NarrationProvider`
contract (``synthesize(text, directory) -> Path``) and validates every output
with the shared FFmpeg audio probe.  No model download, network access, API key
or implicit engine/voice fallback is ever performed.
"""

from __future__ import annotations

import gc
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .audio_probe import AudioProbeError, probe_audio


SAPI_ENGINE = "sapi"
SAPI_INSTALL_HINT = (
    'Install optional Windows SAPI5 TTS with python -m pip install "vouchreel[tts-sapi]" '
    "(pyttsx3>=2.99,<3)."
)
_SAPI_ALLOWED_OPTIONS = frozenset({"rate", "volume"})


class SapiTtsError(RuntimeError):
    """Raised when the optional Windows SAPI5 adapter is unavailable or fails."""


def validate_sapi_options(options: dict[str, Any] | None) -> dict[str, Any]:
    """Validate SAPI5 speech settings without loading pyttsx3.

    ``rate`` is an integer from 0 to 500 (the pyttsx3 WPM range) and
    ``volume`` is a number from 0 to 1.  Unknown option names are rejected so
    a typo cannot silently produce differently-sounded narration.
    """
    if options is None:
        return {}
    if not isinstance(options, dict):
        raise SapiTtsError("SAPI5 options must be a mapping")
    unknown = sorted(set(options) - _SAPI_ALLOWED_OPTIONS)
    if unknown:
        raise SapiTtsError(
            "unsupported SAPI5 option(s): "
            + ", ".join(str(item) for item in unknown)
            + "; supported options are rate and volume"
        )
    if "rate" in options:
        rate = options["rate"]
        if (
            isinstance(rate, bool)
            or not isinstance(rate, int)
            or not 0 <= rate <= 500
        ):
            raise SapiTtsError("SAPI5 rate must be an integer from 0 to 500 WPM")
    if "volume" in options:
        volume = options["volume"]
        if (
            isinstance(volume, bool)
            or not isinstance(volume, (int, float))
            or not 0 <= float(volume) <= 1
        ):
            raise SapiTtsError("SAPI5 volume must be a number from 0 to 1")
    return dict(options)


@dataclass(frozen=True)
class SapiVoice:
    """A voice reported by the local Windows SAPI5 driver."""

    id: str
    name: str
    languages: tuple[str, ...] = ()
    gender: str | None = None


def _load_pyttsx3():
    if sys.platform != "win32":
        raise SapiTtsError(
            "Windows SAPI5 TTS is only supported on Windows (current platform: "
            f"{sys.platform}). Choose an explicit provider instead; no fallback "
            "engine is selected automatically."
        )
    try:
        import pyttsx3
    except ImportError as error:
        raise SapiTtsError(
            "Windows SAPI5 TTS requires the optional pyttsx3 dependency. "
            + SAPI_INSTALL_HINT
        ) from error
    except Exception as error:  # pragma: no cover - defensive import handling
        raise SapiTtsError(
            f"could not import optional pyttsx3 dependency for Windows SAPI5: {error}. "
            + SAPI_INSTALL_HINT
        ) from error
    return pyttsx3


def _dispose_engine(engine: Any) -> None:
    """Best-effort cleanup of pyttsx3's driver and COM resources."""
    for method_name in ("stop", "shutdown", "endLoop"):
        method = getattr(engine, method_name, None)
        if callable(method):
            try:
                method()
            except Exception:
                pass
    try:
        del engine
    except Exception:
        pass
    gc.collect()


def _voice_entries(engine: Any) -> list[SapiVoice]:
    raw_voices = engine.getProperty("voices") or []
    voices: list[SapiVoice] = []
    for raw in raw_voices:
        voice_id = str(getattr(raw, "id", "") or "")
        name = str(getattr(raw, "name", "") or voice_id)
        languages_raw = getattr(raw, "languages", None) or []
        languages: list[str] = []
        for language in languages_raw:
            if isinstance(language, bytes):
                languages.append(language.decode("utf-8", errors="replace"))
            else:
                languages.append(str(language))
        gender = getattr(raw, "gender", None)
        voices.append(
            SapiVoice(
                id=voice_id,
                name=name,
                languages=tuple(languages),
                gender=str(gender) if gender is not None else None,
            )
        )
    return voices


def list_sapi_voices(*, engine_factory: Callable[[], Any] | None = None) -> list[SapiVoice]:
    """Enumerate installed SAPI5 voices without synthesizing speech.

    ``engine_factory`` is an internal testing seam; normal callers use the
    optional ``pyttsx3`` dependency.  Engines are always disposed/cleaned up.
    """
    if engine_factory is None:
        pyttsx3 = _load_pyttsx3()

        def engine_factory():
            return pyttsx3.init()

    engine = None
    try:
        engine = engine_factory()
        return _voice_entries(engine)
    except SapiTtsError:
        raise
    except Exception as error:
        raise SapiTtsError(f"could not enumerate Windows SAPI5 voices: {error}") from error
    finally:
        if engine is not None:
            _dispose_engine(engine)


def _format_available_voices(voices: list[SapiVoice]) -> str:
    if not voices:
        return "no SAPI5 voices are installed"
    return ", ".join(
        f"{voice.name or '<unnamed>'} ({voice.id or 'no-id'})" for voice in voices
    )


class SapiTtsProvider:
    """Windows SAPI5 narration provider backed by optional ``pyttsx3``.

    The approved voice is matched by exact id or name and never silently
    replaced with another voice.  ``rate`` (0-500, passed to pyttsx3) and
    ``volume`` (0-1) options are applied only when explicitly configured.
    """

    def __init__(
        self,
        *,
        voice: str,
        options: dict[str, Any] | None = None,
        engine_factory: Callable[[], Any] | None = None,
    ) -> None:
        if not isinstance(voice, str) or not voice.strip():
            raise SapiTtsError(
                "SAPI5 TTS requires an explicit voice identity; select one with "
                "--voice and re-approve."
            )
        self.voice = voice.strip()
        self.options = validate_sapi_options(options)
        self._engine_factory = engine_factory
        if engine_factory is None:
            # Fail fast on missing platform/dependency/package before staging.
            _load_pyttsx3()

    def _new_engine(self):
        if self._engine_factory is not None:
            try:
                return self._engine_factory()
            except Exception as error:
                raise SapiTtsError(
                    f"could not initialize Windows SAPI5 engine: {error}"
                ) from error
        pyttsx3 = _load_pyttsx3()
        try:
            return pyttsx3.init()
        except Exception as error:
            raise SapiTtsError(
                f"could not initialize Windows SAPI5 engine: {error}"
            ) from error

    def _configure_engine(self, engine: Any) -> None:
        try:
            voices = _voice_entries(engine)
        except Exception as error:
            raise SapiTtsError(
                f"could not enumerate Windows SAPI5 voices: {error}"
            ) from error
        requested = self.voice
        matches = [
            voice for voice in voices if requested in {voice.id, voice.name}
        ]
        if len(matches) > 1:
            id_matches = [voice for voice in matches if requested == voice.id]
            if len(id_matches) == 1:
                matches = id_matches
        if not matches:
            folded = requested.casefold()
            matches = [
                voice
                for voice in voices
                if folded in {voice.id.casefold(), voice.name.casefold()}
            ]
        if len(matches) != 1:
            if len(matches) > 1:
                detail = "is ambiguous; matching voices: " + ", ".join(
                    f"{voice.name} ({voice.id})" for voice in matches
                )
            else:
                detail = (
                    f"was not found; available SAPI5 voices: "
                    + _format_available_voices(voices)
                )
            raise SapiTtsError(
                f"approved SAPI5 voice {requested!r} {detail}. No fallback "
                "voice is used; re-approve with an installed voice."
            )
        selected = matches[0]
        try:
            engine.setProperty("voice", selected.id or selected.name)
            if "rate" in self.options:
                engine.setProperty("rate", int(self.options["rate"]))
            if "volume" in self.options:
                engine.setProperty("volume", float(self.options["volume"]))
        except Exception as error:
            raise SapiTtsError(
                f"could not apply approved SAPI5 settings for voice "
                f"{selected.name!r}: {error}"
            ) from error

    def synthesize(self, text: str, directory: Path) -> Path:
        """Synthesize ``text`` to a unique WAV file inside ``directory``."""
        spoken = str(text or "").strip()
        if not spoken:
            raise SapiTtsError("cannot synthesize empty narration text")
        destination = Path(directory)
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise SapiTtsError(
                f"cannot create SAPI5 staging directory {destination}: {error}"
            ) from error
        output = destination / f"sapi-{uuid.uuid4().hex}.wav"
        engine = None
        try:
            engine = self._new_engine()
            self._configure_engine(engine)
            engine.save_to_file(spoken, str(output))
            engine.runAndWait()
            if not output.is_file():
                raise SapiTtsError("SAPI5 did not produce an audio file")
            if output.stat().st_size <= 0:
                raise SapiTtsError("SAPI5 produced an empty audio file")
            try:
                probe_audio(output)
            except AudioProbeError as error:
                raise SapiTtsError(
                    f"SAPI5 produced invalid or undecodable audio: {error}"
                ) from error
            return output
        except SapiTtsError:
            try:
                output.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        except Exception as error:
            try:
                output.unlink(missing_ok=True)
            except OSError:
                pass
            raise SapiTtsError(f"Windows SAPI5 synthesis failed: {error}") from error
        finally:
            if engine is not None:
                _dispose_engine(engine)
