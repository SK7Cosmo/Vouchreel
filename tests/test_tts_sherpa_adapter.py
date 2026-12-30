"""Focused mocked tests for the AN-5 S3 Kokoro/sherpa adapter."""

from __future__ import annotations

import builtins
import math
from pathlib import Path
import sys
import types

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

import vouchreel.cli as cli
import vouchreel.narration as narration_module
import vouchreel.tts_sherpa as sherpa_module
from vouchreel.audio_probe import probe_audio
from vouchreel.config import Action, Card, Project, dump_project
from vouchreel.interfaces import NarrationProvider
from vouchreel.narration import (
    NarrationError,
    audio_manifest_path,
    synthesize_project,
)
from vouchreel.narration_script import (
    NarrationScript,
    ScriptSegment,
    approve_script,
    approval_path,
    create_tts_config,
    script_path,
    write_script,
)
from vouchreel.tts_sherpa import (
    SHERPA_INSTALL_HINT,
    SherpaKokoroTtsProvider,
    SherpaTtsError,
    _load_sherpa,
)


runner = CliRunner()


def _model_dir(base: Path, name: str = "kokoro") -> Path:
    directory = base / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.int8.onnx").write_bytes(b"fake onnx model bytes")
    (directory / "voices.bin").write_bytes(b"fake voices bytes")
    (directory / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    (directory / "lexicon-us-en.txt").write_text(
        "hello hh ax l ow\n", encoding="utf-8"
    )
    (directory / "lexicon-zh.txt").write_text("ni3 n i\n", encoding="utf-8")
    return directory


def _sine_samples(count: int = 2400, rate: int = 24000) -> list[float]:
    return [0.25 * math.sin(2 * math.pi * 440 * i / rate) for i in range(count)]


class FakeGeneratedAudio:
    def __init__(self, samples, sample_rate):
        self.samples = samples
        self.sample_rate = sample_rate


def _fake_sherpa(
    *,
    num_speakers: int = 4,
    sample_rate: int = 24000,
    samples: list[float] | None = None,
    generate_error: Exception | None = None,
    validate_result: bool = True,
    validate_error: Exception | None = None,
    init_error: Exception | None = None,
    include_write_wave: bool = False,
    write_wave_result: bool = True,
    write_wave_error: Exception | None = None,
    write_wave_corrupt: bool = False,
):
    record: dict = {
        "kokoro_configs": [],
        "model_configs": [],
        "tts_configs": [],
        "validate_calls": 0,
        "init_calls": 0,
        "generate_calls": [],
        "write_wave_calls": [],
    }
    audio_samples = _sine_samples() if samples is None else samples

    class KokoroConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            record["kokoro_configs"].append(kwargs)

    class ModelConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            record["model_configs"].append(kwargs)

    class TtsConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            record["tts_configs"].append(kwargs)

        def validate(self):
            record["validate_calls"] += 1
            if validate_error is not None:
                raise validate_error
            return validate_result

    class FakeTts:
        def __init__(self, config):
            record["init_calls"] += 1
            if init_error is not None:
                raise init_error
            self.config = config
            self.num_speakers = num_speakers
            self.sample_rate = sample_rate

        def generate(self, text, sid=0, speed=1.0):
            record["generate_calls"].append((text, sid, speed))
            if generate_error is not None:
                raise generate_error
            return FakeGeneratedAudio(list(audio_samples), sample_rate)

    namespace = types.SimpleNamespace(
        OfflineTtsKokoroModelConfig=KokoroConfig,
        OfflineTtsModelConfig=ModelConfig,
        OfflineTtsConfig=TtsConfig,
        OfflineTts=FakeTts,
    )
    if include_write_wave:
        def write_wave(filename, samples, sample_rate):
            record["write_wave_calls"].append(
                (filename, list(samples), sample_rate)
            )
            if write_wave_error is not None:
                raise write_wave_error
            if write_wave_corrupt:
                Path(filename).write_bytes(b"not a wav")
                return write_wave_result
            if not write_wave_result:
                return False
            from vouchreel.tts_sherpa import _write_pcm16_wav

            _write_pcm16_wav(Path(filename), list(samples), sample_rate)
            return True

        namespace.write_wave = write_wave
    return namespace, record


def _provider(tmp_path, **kwargs):
    model_dir = kwargs.pop("model_dir", None) or _model_dir(tmp_path)
    fake, record = _fake_sherpa(**kwargs)
    provider = SherpaKokoroTtsProvider(
        model_dir=str(model_dir),
        speaker_id=kwargs.pop("speaker_id", 2) if "speaker_id" in kwargs else 2,
        lexicon=["lexicon-us-en.txt", "lexicon-zh.txt"],
        project_dir=tmp_path,
        sherpa_loader=lambda: fake,
    )
    return provider, record, model_dir


def _project(base: Path) -> Path:
    project = Project(
        url="https://example.com/",
        opening=Card(title="Open", subtitle="Opening card."),
        closing=Card(title="Close", subtitle="Closing card."),
        workflow=[Action(action="wait", caption="Hello.")],
    )
    path = base / "project.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_project(project), encoding="utf-8")
    return path


def _write_script(project_path: Path, text: str = "Hello.") -> None:
    script = NarrationScript(
        schema_version=1,
        segments=[
            ScriptSegment(
                id="seg-001",
                step=1,
                text=text,
                status="ready",
                provenance={"kind": "user", "generator": "test"},
            )
        ],
    )
    write_script(script, script_path(project_path))


def test_lazy_runtime_import_and_missing_dependency(monkeypatch):
    assert "sherpa_onnx" not in sys.modules
    real_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "sherpa_onnx" or name.startswith("sherpa_onnx."):
            raise ImportError("simulated missing optional dependency")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    with pytest.raises(SherpaTtsError, match="vouchreel\\[tts-sherpa\\]"):
        _load_sherpa()
    assert "sherpa_onnx" not in sys.modules


def test_runtime_initialization_and_kokoro_configuration(tmp_path):
    model_dir = _model_dir(tmp_path)
    provider, record, _ = _provider(
        tmp_path, model_dir=model_dir, num_speakers=5
    )
    assert isinstance(provider, NarrationProvider)
    assert record["init_calls"] == 1
    assert record["validate_calls"] == 1
    kokoro = record["kokoro_configs"][0]
    assert kokoro == {
        "model": str((model_dir / "model.int8.onnx").resolve()),
        "voices": str((model_dir / "voices.bin").resolve()),
        "tokens": str((model_dir / "tokens.txt").resolve()),
        "lexicon": (
            f"{(model_dir / 'lexicon-us-en.txt').resolve()},"
            f"{(model_dir / 'lexicon-zh.txt').resolve()}"
        ),
    }
    assert record["model_configs"][0] == {
        "kokoro": record["model_configs"][0]["kokoro"],
        "num_threads": 1,
        "debug": False,
        "provider": "cpu",
    }
    assert record["tts_configs"][0]["rule_fsts"] == ""


def test_invalid_model_configuration_and_init_failures(tmp_path):
    model_dir = _model_dir(tmp_path)
    fake, record = _fake_sherpa(validate_result=False)
    with pytest.raises(SherpaTtsError, match="invalid or incomplete"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=lambda: fake,
        )
    assert record["init_calls"] == 0

    fake, record = _fake_sherpa(validate_error=RuntimeError("validation boom"))
    with pytest.raises(SherpaTtsError, match="could not validate"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=lambda: fake,
        )

    fake, record = _fake_sherpa(init_error=RuntimeError("native init boom"))
    with pytest.raises(SherpaTtsError, match="could not initialize"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=lambda: fake,
        )

    def broken_loader():
        raise RuntimeError("loader boom")

    with pytest.raises(SherpaTtsError, match="could not load optional"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=broken_loader,
        )

    # Missing asset validation happens before loading the runtime.
    loader_calls = []

    def should_not_run():
        loader_calls.append(True)
        raise AssertionError("runtime must not load for invalid files")

    with pytest.raises(SherpaTtsError, match="missing an ONNX model file"):
        (model_dir / "model.int8.onnx").unlink()
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=should_not_run,
        )
    assert loader_calls == []


def test_speaker_id_validation_against_runtime_range(tmp_path):
    model_dir = _model_dir(tmp_path)
    fake, record = _fake_sherpa(num_speakers=3)
    provider = SherpaKokoroTtsProvider(
        model_dir=str(model_dir),
        speaker_id=2,
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
        sherpa_loader=lambda: fake,
    )
    assert provider.speaker_id == 2

    fake, record = _fake_sherpa(num_speakers=3)
    with pytest.raises(SherpaTtsError, match="out of range.*0-2"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=3,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=lambda: fake,
        )
    assert record["generate_calls"] == []

    fake, record = _fake_sherpa(num_speakers=0)
    provider = SherpaKokoroTtsProvider(
        model_dir=str(model_dir),
        speaker_id=0,
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
        sherpa_loader=lambda: fake,
    )
    assert provider.speaker_id == 0
    fake, record = _fake_sherpa(num_speakers=0)
    with pytest.raises(SherpaTtsError, match="only speaker ID 0"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=1,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
            sherpa_loader=lambda: fake,
        )


def test_lexicon_handling_during_initialization(tmp_path):
    model_dir = _model_dir(tmp_path)
    fake, record = _fake_sherpa()
    provider = SherpaKokoroTtsProvider(
        model_dir=str(model_dir),
        speaker_id=1,
        lexicon=["lexicon-zh.txt", "lexicon-us-en.txt"],
        project_dir=tmp_path,
        sherpa_loader=lambda: fake,
    )
    assert provider.lexicon == ["lexicon-zh.txt", "lexicon-us-en.txt"]
    assert record["kokoro_configs"][0]["lexicon"] == (
        f"{(model_dir / 'lexicon-zh.txt').resolve()},"
        f"{(model_dir / 'lexicon-us-en.txt').resolve()}"
    )

    with pytest.raises(SherpaTtsError, match="lexicon file is not found"):
        SherpaKokoroTtsProvider(
            model_dir=str(model_dir),
            speaker_id=1,
            lexicon=["missing.txt"],
            project_dir=tmp_path,
            sherpa_loader=lambda: _fake_sherpa()[0],
        )


def test_successful_synthesis_writes_validated_wav_without_temp_files(tmp_path):
    provider, record, _ = _provider(tmp_path, num_speakers=4)
    staging = tmp_path / "staging" / "step-01"
    existing = tmp_path / "staging" / "existing.txt"
    existing.parent.mkdir(parents=True)
    existing.write_text("keep", encoding="utf-8")
    output = provider.synthesize("Hello from Kokoro.", staging)
    assert isinstance(output, Path)
    assert output.parent == staging
    assert output.name.startswith("sherpa-")
    assert output.suffix == ".wav"
    assert output.is_file()
    assert output.stat().st_size > 0
    probe = probe_audio(output)
    assert probe.duration_s == pytest.approx(0.1, abs=0.02)
    assert probe.codec == "pcm_s16le"
    assert probe.sample_rate == 24000
    assert probe.channels == 1
    assert record["generate_calls"] == [("Hello from Kokoro.", 2, 1.0)]
    assert sorted(path.name for path in staging.iterdir()) == [output.name]
    assert existing.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    "kwargs, error",
    [
        ({"samples": []}, "did not produce audio samples"),
        ({"samples": [0.1, float("nan")]}, "non-finite"),
    ],
)
def test_invalid_generated_audio_is_rejected(tmp_path, kwargs, error):
    provider, record, _ = _provider(tmp_path, **kwargs)
    staging = tmp_path / "staging"
    staging.mkdir()
    existing = staging / "existing.wav"
    existing.write_bytes(b"prior audio artifact")
    with pytest.raises(SherpaTtsError, match=error):
        provider.synthesize("Hello.", staging)
    assert existing.read_bytes() == b"prior audio artifact"
    assert sorted(path.name for path in staging.iterdir()) == ["existing.wav"]


def test_generation_wav_write_probe_and_cleanup_failures(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    existing = staging / "existing.wav"
    existing.write_bytes(b"prior audio artifact")

    provider, record, _ = _provider(
        tmp_path, generate_error=RuntimeError("runtime synth boom")
    )
    with pytest.raises(SherpaTtsError, match="Kokoro synthesis failed: runtime synth boom"):
        provider.synthesize("Hello.", staging)
    assert sorted(path.name for path in staging.iterdir()) == ["existing.wav"]

    provider, record, _ = _provider(
        tmp_path, sample_rate=0, num_speakers=4
    )
    with pytest.raises(SherpaTtsError, match="invalid sample rate"):
        provider.synthesize("Hello.", staging)
    assert sorted(path.name for path in staging.iterdir()) == ["existing.wav"]

    provider, record, _ = _provider(
        tmp_path,
        include_write_wave=True,
        write_wave_result=False,
    )
    with pytest.raises(SherpaTtsError, match="did not write a WAV"):
        provider.synthesize("Hello.", staging)
    assert len(record["write_wave_calls"]) == 1
    assert sorted(path.name for path in staging.iterdir()) == ["existing.wav"]

    provider, record, _ = _provider(
        tmp_path,
        include_write_wave=True,
        write_wave_corrupt=True,
        write_wave_result=True,
    )
    with pytest.raises(SherpaTtsError, match="invalid or undecodable audio"):
        provider.synthesize("Hello.", staging)
    assert sorted(path.name for path in staging.iterdir()) == ["existing.wav"]


def test_empty_text_fails_before_generation(tmp_path):
    provider, record, _ = _provider(tmp_path)
    with pytest.raises(SherpaTtsError, match="empty narration text"):
        provider.synthesize("   ", tmp_path / "staging")
    assert record["generate_calls"] == []


def test_approved_provider_dispatch_and_no_fallback(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    _write_script(project_path)
    model_dir = _model_dir(tmp_path)
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=2,
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
    )
    approve_script(project_path, tts=config)

    captured = {}

    class FakeSherpaProvider:
        def __init__(self, *, model_dir, speaker_id, lexicon, project_dir):
            captured.update(
                model_dir=model_dir,
                speaker_id=speaker_id,
                lexicon=lexicon,
                project_dir=project_dir,
            )

    monkeypatch.setattr(sherpa_module, "SherpaKokoroTtsProvider", FakeSherpaProvider)
    provider = narration_module._build_approved_provider(
        config, project_dir=tmp_path
    )
    assert isinstance(provider, FakeSherpaProvider)
    assert captured == {
        "model_dir": str(model_dir),
        "speaker_id": 2,
        "lexicon": ["lexicon-us-en.txt"],
        "project_dir": tmp_path,
    }

    def unavailable(**kwargs):
        raise SherpaTtsError("runtime missing")

    monkeypatch.setattr(sherpa_module, "SherpaKokoroTtsProvider", unavailable)
    with pytest.raises(NarrationError, match="unavailable.*runtime missing"):
        narration_module._build_approved_provider(config, project_dir=tmp_path)


def test_failed_sherpa_synthesis_preserves_narration_artifacts(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    _write_script(project_path)
    model_dir = _model_dir(tmp_path)
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=2,
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
    )
    approve_script(project_path, tts=config)
    before_project = project_path.read_text(encoding="utf-8")
    before_approval = approval_path(project_path).read_bytes()

    def failing_loader():
        raise SherpaTtsError("simulated missing runtime")

    # Missing runtime during synthesis must fail without touching artifacts.
    monkeypatch.setattr(sherpa_module, "_load_sherpa", failing_loader)
    with pytest.raises(NarrationError, match="Kokoro/sherpa-onnx engine"):
        synthesize_project(project_path)
    assert project_path.read_text(encoding="utf-8") == before_project
    assert approval_path(project_path).read_bytes() == before_approval
    assert not audio_manifest_path(project_path).exists()
    assert not (tmp_path / "narration" / ".staging").exists()


def test_sherpa_synthesis_integration_with_mocked_provider(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    _write_script(project_path, "Synthesized line.")
    model_dir = _model_dir(tmp_path)
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=2,
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
    )
    approve_script(project_path, tts=config)

    provider, record, _ = _provider(tmp_path, model_dir=model_dir, num_speakers=4)
    monkeypatch.setattr(
        sherpa_module,
        "SherpaKokoroTtsProvider",
        lambda **kwargs: provider,
    )
    result = synthesize_project(project_path)
    assert result.generated == 1
    assert result.engine == "sherpa"
    assert result.segments[0]["engine"] == "sherpa"
    assert result.segments[0]["settings_sha256"] == config.settings_sha256
    assert record["generate_calls"] == [("Synthesized line.", 2, 1.0)]
    assert audio_manifest_path(project_path).is_file()
    assert probe_audio(
        tmp_path / result.segments[0]["audio"]
    ).duration_s > 0

    second = synthesize_project(project_path)
    assert second.reused_cache == 1
    assert record["generate_calls"] == [("Synthesized line.", 2, 1.0)]


def test_sherpa_cli_synthesize_reports_speaker_id(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    _write_script(project_path, "Synthesized line.")
    model_dir = _model_dir(tmp_path)
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=2,
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
    )
    approve_script(project_path, tts=config)
    provider, _, _ = _provider(tmp_path, model_dir=model_dir, num_speakers=4)
    monkeypatch.setattr(
        sherpa_module,
        "SherpaKokoroTtsProvider",
        lambda **kwargs: provider,
    )

    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path)]
    )

    assert result.exit_code == 0, result.output
    assert "Engine: sherpa" in result.output
    assert "Speaker ID: 2" in result.output
    assert "Voice: none" not in result.output
