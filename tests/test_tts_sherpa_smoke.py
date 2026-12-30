"""Optional real Kokoro/sherpa-onnx smoke test (acceptance only).

Skipped automatically when ``sherpa_onnx`` is unavailable or when
``VOUCHREEL_SHERPA_MODEL_DIR`` does not point to an extracted Kokoro model
directory.  It never downloads models and never accesses the network.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

from vouchreel.audio_probe import probe_audio
from vouchreel.tts_sherpa import SherpaKokoroTtsProvider, SherpaTtsError


def _require_sherpa_extra() -> None:
    if importlib.util.find_spec("sherpa_onnx") is None:
        pytest.skip(
            "optional sherpa-onnx dependency is not installed; "
            'install with python -m pip install "vouchreel[tts-sherpa]"'
        )


def _require_real_model() -> tuple[Path, list[str], int]:
    _require_sherpa_extra()
    raw = os.environ.get("VOUCHREEL_SHERPA_MODEL_DIR", "").strip()
    if not raw:
        pytest.skip(
            "set VOUCHREEL_SHERPA_MODEL_DIR to an extracted Kokoro model "
            "directory to run the real sherpa smoke test"
        )
    model_dir = Path(raw)
    if not model_dir.is_dir():
        pytest.skip(f"VOUCHREEL_SHERPA_MODEL_DIR is not a directory: {model_dir}")
    raw_lexicon = os.environ.get("VOUCHREEL_SHERPA_LEXICON", "").strip()
    if raw_lexicon:
        lexicon = [item.strip() for item in raw_lexicon.split(",") if item.strip()]
    else:
        lexicon = [
            name
            for name in ("lexicon-us-en.txt", "lexicon-zh.txt")
            if (model_dir / name).is_file()
        ]
    if not lexicon:
        pytest.skip(
            "no lexicon files found; set VOUCHREEL_SHERPA_LEXICON to explicit "
            "lexicon filename(s)"
        )
    raw_speaker = os.environ.get("VOUCHREEL_SHERPA_SPEAKER_ID", "0").strip()
    try:
        speaker_id = int(raw_speaker)
    except ValueError:
        pytest.skip("VOUCHREEL_SHERPA_SPEAKER_ID must be an integer")
    if speaker_id < 0:
        pytest.skip("VOUCHREEL_SHERPA_SPEAKER_ID must be non-negative")
    return model_dir, lexicon, speaker_id


def test_real_kokoro_synthesizes_wav_and_probes(tmp_path):
    model_dir, lexicon, speaker_id = _require_real_model()
    provider = SherpaKokoroTtsProvider(
        model_dir=str(model_dir),
        speaker_id=speaker_id,
        lexicon=lexicon,
        project_dir=model_dir.parent,
    )
    output = provider.synthesize(
        "Vouchreel Kokoro narration smoke test.", tmp_path
    )
    assert output.is_file()
    assert output.stat().st_size > 0
    assert output.parent == tmp_path
    assert output.name.startswith("sherpa-")
    probe = probe_audio(output)
    assert probe.duration_s > 0
    assert probe.size_bytes == output.stat().st_size


def test_real_sherpa_missing_model_directory_fails_without_fallback(tmp_path):
    _require_sherpa_extra()
    with pytest.raises(SherpaTtsError, match="model directory not found"):
        SherpaKokoroTtsProvider(
            model_dir=str(tmp_path / "missing-kokoro-model"),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
        )
