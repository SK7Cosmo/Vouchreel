"""Optional real Windows SAPI5 smoke test (acceptance only, not base CI).

This test is skipped automatically off Windows or when the optional
``vouchreel[tts-sapi]`` extra (``pyttsx3``) is not installed.  It never
downloads models and never accesses the network.
"""

from __future__ import annotations

import importlib.util
import sys

import pytest

from vouchreel.audio_probe import probe_audio
from vouchreel.tts import SapiTtsError, SapiTtsProvider, list_sapi_voices


def _require_windows_sapi_extra() -> None:
    if sys.platform != "win32":
        pytest.skip("Windows SAPI5 smoke test only runs on Windows")
    if importlib.util.find_spec("pyttsx3") is None:
        pytest.skip(
            "optional pyttsx3 dependency is not installed; "
            'install with python -m pip install "vouchreel[tts-sapi]"'
        )


def test_real_windows_sapi_lists_voices_synthesizes_wav_and_probes(tmp_path):
    _require_windows_sapi_extra()
    voices = list_sapi_voices()
    if not voices:
        pytest.skip("no Windows SAPI5 voices are installed")
    assert all(isinstance(voice.name, str) for voice in voices)

    # Select an installed voice explicitly; there is no implicit fallback.
    selected = voices[0]
    provider = SapiTtsProvider(voice=selected.id or selected.name)
    output = provider.synthesize(
        "Vouchreel Windows SAPI5 narration smoke test.", tmp_path
    )
    assert output.is_file()
    assert output.stat().st_size > 0
    assert output.parent == tmp_path
    probe = probe_audio(output)
    assert probe.duration_s > 0
    assert probe.size_bytes == output.stat().st_size


def test_real_windows_sapi_missing_voice_fails_without_fallback(tmp_path):
    _require_windows_sapi_extra()
    provider = SapiTtsProvider(voice="__Vouchreel missing voice smoke check__")
    with pytest.raises(SapiTtsError, match="No fallback voice|not found"):
        provider.synthesize("This must not fall back to another voice.", tmp_path)
