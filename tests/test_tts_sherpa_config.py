"""Focused tests for AN-5 S2 sherpa configuration and CLI validation."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

import vouchreel.cli as cli
from vouchreel.config import Action, Card, Project, dump_project
from vouchreel.narration_script import (
    NarrationScript,
    ScriptSegment,
    TtsConfig,
    approve_script,
    approval_path,
    check_approval,
    create_tts_config,
    load_approval,
    load_script,
    script_path,
    tts_settings_sha256,
    write_script,
)
from vouchreel.tts_sherpa import (
    SHERPA_INSTALL_HINT,
    SherpaTtsError,
    resolve_sherpa_paths,
    validate_sherpa_settings,
)


runner = CliRunner()
ROOT = Path(__file__).resolve().parents[1]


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


def _write_script(project_path: Path) -> None:
    script = NarrationScript(
        schema_version=1,
        segments=[
            ScriptSegment(
                id="seg-001",
                step=1,
                text="Hello.",
                status="ready",
                provenance={"kind": "user", "generator": "test"},
            )
        ],
    )
    write_script(script, script_path(project_path))


def test_sherpa_configuration_parsing_and_digest(tmp_path):
    model_dir = _model_dir(tmp_path)
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=3,
        lexicon=["lexicon-us-en.txt", "lexicon-zh.txt"],
    )
    assert config.engine == "sherpa"
    assert config.provider_spec is None
    assert config.voice is None
    assert config.model_dir == str(model_dir)
    assert config.speaker_id == 3
    assert config.lexicon == ["lexicon-us-en.txt", "lexicon-zh.txt"]
    assert config.options == {}
    assert config.settings_sha256 == tts_settings_sha256(
        engine="sherpa",
        provider_spec=None,
        voice=None,
        options={},
        model_dir=str(model_dir),
        speaker_id=3,
        lexicon=["lexicon-us-en.txt", "lexicon-zh.txt"],
    )

    other_speaker = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=4,
        lexicon=["lexicon-us-en.txt", "lexicon-zh.txt"],
    )
    other_lexicon = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=3,
        lexicon=["lexicon-zh.txt", "lexicon-us-en.txt"],
    )
    assert other_speaker.settings_sha256 != config.settings_sha256
    assert other_lexicon.settings_sha256 != config.settings_sha256

    project_path = _project(tmp_path)
    _write_script(project_path)
    approval = approve_script(project_path, tts=config)
    assert approval.tts == config
    raw = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    assert raw["tts"]["engine"] == "sherpa"
    assert raw["tts"]["model_dir"] == str(model_dir)
    assert raw["tts"]["speaker_id"] == 3
    assert raw["tts"]["lexicon"] == ["lexicon-us-en.txt", "lexicon-zh.txt"]
    assert load_approval(approval_path(project_path)).tts == config
    assert check_approval(
        project_path, load_project(project_path), load_script(script_path(project_path))
    )["state"] == "approved"


def test_sherpa_configuration_requires_model_speaker_and_lexicon(tmp_path):
    model_dir = _model_dir(tmp_path)
    with pytest.raises(ValidationError, match="model directory"):
        create_tts_config(engine="sherpa")
    with pytest.raises(ValidationError, match="speaker ID"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            lexicon=["lexicon-us-en.txt"],
        )
    with pytest.raises(ValidationError, match="lexicon"):
        create_tts_config(
            engine="sherpa", model_dir=str(model_dir), speaker_id=0
        )
    with pytest.raises(ValidationError, match="lexicon"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=[],
        )
    with pytest.raises(ValidationError, match="provider"):
        create_tts_config(
            engine="sherpa",
            provider_spec="pkg.mod:provider",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )
    with pytest.raises(ValidationError, match="voice"):
        create_tts_config(
            engine="sherpa",
            voice="af_heart",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )
    with pytest.raises(ValidationError, match="option"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            options={"speed": 1.0},
        )


@pytest.mark.parametrize("speaker_id", [-1, True, "3", 1.5])
def test_sherpa_speaker_id_must_be_non_negative_integer(tmp_path, speaker_id):
    model_dir = _model_dir(tmp_path)
    with pytest.raises(ValidationError):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=speaker_id,
            lexicon=["lexicon-us-en.txt"],
        )


def test_sherpa_missing_or_invalid_model_directory(tmp_path):
    with pytest.raises(SherpaTtsError, match="model directory not found"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(tmp_path / "missing"),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )
    with pytest.raises(SherpaTtsError, match="model directory not found"):
        create_tts_config(
            engine="sherpa",
            model_dir="models/missing",
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
            project_dir=tmp_path,
        )

    not_a_directory = tmp_path / "model-file"
    not_a_directory.write_bytes(b"not a directory")
    with pytest.raises(SherpaTtsError, match="not a directory"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(not_a_directory),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )

    missing_model = _model_dir(tmp_path, "missing-model")
    (missing_model / "model.int8.onnx").unlink()
    with pytest.raises(SherpaTtsError, match="missing an ONNX model file"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(missing_model),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )

    missing_voices = _model_dir(tmp_path, "missing-voices")
    (missing_voices / "voices.bin").unlink()
    with pytest.raises(SherpaTtsError, match="voices.bin"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(missing_voices),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )

    missing_tokens = _model_dir(tmp_path, "missing-tokens")
    (missing_tokens / "tokens.txt").unlink()
    with pytest.raises(SherpaTtsError, match="tokens.txt"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(missing_tokens),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )

    ambiguous = _model_dir(tmp_path, "ambiguous")
    (ambiguous / "model.onnx").write_bytes(b"another model")
    with pytest.raises(SherpaTtsError, match="multiple ONNX model files"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(ambiguous),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )

    empty_model = _model_dir(tmp_path, "empty-model")
    (empty_model / "model.int8.onnx").write_bytes(b"")
    with pytest.raises(SherpaTtsError, match="empty or unreadable"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(empty_model),
            speaker_id=0,
            lexicon=["lexicon-us-en.txt"],
        )


def test_sherpa_lexicon_path_validation(tmp_path):
    model_dir = _model_dir(tmp_path)

    with pytest.raises(SherpaTtsError, match="lexicon file is not found"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["missing-lexicon.txt"],
        )

    empty_lexicon = model_dir / "empty-lexicon.txt"
    empty_lexicon.write_bytes(b"")
    with pytest.raises(SherpaTtsError, match="empty or unreadable"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["empty-lexicon.txt"],
        )

    outside = tmp_path / "outside-lexicon.txt"
    outside.write_text("outside ow t s ay d\n", encoding="utf-8")
    with pytest.raises(SherpaTtsError, match="stay inside the model directory"):
        create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=0,
            lexicon=["../outside-lexicon.txt"],
        )

    # Absolute lexicon paths are explicit and allowed outside the model dir.
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=0,
        lexicon=[str(outside)],
    )
    assert config.lexicon == [str(outside)]

    # Relative lexicon entries resolve inside the model directory.
    resolved = resolve_sherpa_paths(
        model_dir=str(model_dir),
        lexicon=["lexicon-us-en.txt", "lexicon-zh.txt"],
        project_dir=tmp_path,
    )
    assert resolved.lexicon_files == (
        (model_dir / "lexicon-us-en.txt").resolve(),
        (model_dir / "lexicon-zh.txt").resolve(),
    )


def test_sherpa_project_relative_path_resolution(tmp_path):
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    model_dir = _model_dir(project_dir / "models", "kokoro")

    resolved = resolve_sherpa_paths(
        model_dir="models/kokoro",
        lexicon=["lexicon-us-en.txt"],
        project_dir=project_dir,
    )
    assert resolved.model_dir == model_dir.resolve()
    assert resolved.model_file == (model_dir / "model.int8.onnx").resolve()
    assert resolved.voices_file == (model_dir / "voices.bin").resolve()
    assert resolved.tokens_file == (model_dir / "tokens.txt").resolve()
    assert resolved.lexicon_files == (
        (model_dir / "lexicon-us-en.txt").resolve(),
    )

    config = create_tts_config(
        engine="sherpa",
        model_dir="models/kokoro",
        speaker_id=2,
        lexicon=["lexicon-us-en.txt"],
        project_dir=project_dir,
    )
    assert config.model_dir == "models/kokoro"

    project_path = _project(project_dir)
    _write_script(project_path)
    result = runner.invoke(
        cli.app,
        [
            "narration",
            "approve",
            str(project_path),
            "--engine",
            "sherpa",
            "--model-dir",
            "models/kokoro",
            "--speaker-id",
            "2",
            "--lexicon",
            "lexicon-us-en.txt,lexicon-zh.txt",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "TTS: engine=sherpa" in result.output
    assert "Speaker ID: 2" in result.output
    assert "Model directory: models/kokoro" in result.output
    assert "Lexicon: lexicon-us-en.txt, lexicon-zh.txt" in result.output
    approval = load_approval(approval_path(project_path))
    assert approval.tts is not None
    assert approval.tts.model_dir == "models/kokoro"
    assert approval.tts.speaker_id == 2
    assert approval.tts.lexicon == ["lexicon-us-en.txt", "lexicon-zh.txt"]


def test_sherpa_cli_options_help_and_incomplete_configuration(tmp_path):
    result = runner.invoke(cli.app, ["narration", "approve", "--help"])
    assert result.exit_code == 0, result.output
    for option in (
        "--engine",
        "--model-dir",
        "--speaker-id",
        "--lexicon",
    ):
        assert option in result.output
    assert "Kokoro + sherpa-onnx" in result.output
    assert "Windows built-in speech synthesis" in result.output

    project_path = _project(tmp_path)
    _write_script(project_path)
    model_dir = _model_dir(tmp_path)
    base = [
        "--engine",
        "sherpa",
        "--model-dir",
        str(model_dir),
        "--speaker-id",
        "0",
        "--lexicon",
        "lexicon-us-en.txt",
    ]
    cases = [
        (["--engine", "sherpa", "--speaker-id", "0", "--lexicon", "lexicon-us-en.txt"], "--model-dir"),
        (["--engine", "sherpa", "--model-dir", str(model_dir), "--lexicon", "lexicon-us-en.txt"], "--speaker-id"),
        (["--engine", "sherpa", "--model-dir", str(model_dir), "--speaker-id", "0"], "--lexicon"),
        (["--engine", "sherpa", "--model-dir", str(model_dir), "--speaker-id", "-1", "--lexicon", "lexicon-us-en.txt"], "speaker"),
        (["--engine", "sherpa", "--model-dir", str(tmp_path / "missing"), "--speaker-id", "0", "--lexicon", "lexicon-us-en.txt"], "not found"),
        (["--engine", "sherpa", "--model-dir", str(model_dir), "--speaker-id", "0", "--lexicon", "missing.txt"], "lexicon"),
        (["--engine", "sherpa", "--model-dir", str(model_dir), "--speaker-id", "0", "--lexicon", "lexicon-us-en.txt", "--voice", "V"], "speaker-id"),
        (["--engine", "sherpa", "--model-dir", str(model_dir), "--speaker-id", "0", "--lexicon", "lexicon-us-en.txt", "--option", "rate=1"], "does not accept --option"),
        (["--engine", "sapi", "--voice", "V", "--model-dir", str(model_dir)], "only valid with --engine sherpa"),
    ]
    for args, message in cases:
        result = runner.invoke(
            cli.app, ["narration", "approve", str(project_path), *args]
        )
        assert result.exit_code == 1, (args, result.output)
        assert message in result.output, (args, result.output)
        assert not approval_path(project_path).exists()

    result = runner.invoke(
        cli.app, ["narration", "approve", str(project_path), *base]
    )
    assert result.exit_code == 0, result.output


def test_sherpa_no_eager_runtime_import(tmp_path):
    model_dir = _model_dir(tmp_path)
    assert "sherpa_onnx" not in sys.modules
    assert "vouchreel.tts_sherpa" in sys.modules
    config = create_tts_config(
        engine="sherpa",
        model_dir=str(model_dir),
        speaker_id=0,
        lexicon=["lexicon-us-en.txt"],
    )
    assert config.engine == "sherpa"
    resolve_sherpa_paths(
        model_dir=str(model_dir),
        lexicon=["lexicon-us-en.txt"],
        project_dir=tmp_path,
    )
    validate_sherpa_settings(
        model_dir=str(model_dir), speaker_id=0, lexicon=["lexicon-us-en.txt"]
    )
    assert "sherpa_onnx" not in sys.modules

    code = (
        "import sys; "
        "import vouchreel.cli, vouchreel.narration_script, vouchreel.tts_sherpa; "
        "assert not any(name == 'sherpa_onnx' or name.startswith('sherpa_onnx.') "
        "for name in sys.modules), 'sherpa_onnx imported eagerly'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_existing_sapi_and_provider_configuration_compatibility(tmp_path):
    sapi = create_tts_config(
        engine="sapi", voice="Fake Voice", options={"rate": 170}
    )
    assert sapi.model_dir is None
    assert sapi.speaker_id is None
    assert sapi.lexicon is None
    legacy_payload = {
        "engine": "sapi",
        "provider_spec": None,
        "voice": "Fake Voice",
        "options": {"rate": 170},
    }
    import hashlib

    legacy_digest = hashlib.sha256(
        json.dumps(
            legacy_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    assert sapi.settings_sha256 == legacy_digest

    provider = create_tts_config(
        engine="provider",
        provider_spec="pkg.mod:provider",
        voice="Provider Voice",
        options={"rate": 160},
    )
    assert provider.model_dir is None
    assert provider.speaker_id is None
    assert provider.lexicon is None

    with pytest.raises(ValidationError, match="sherpa"):
        create_tts_config(
            engine="sapi",
            voice="Fake Voice",
            speaker_id=0,
        )
    with pytest.raises(ValidationError, match="sherpa"):
        create_tts_config(
            engine="provider",
            provider_spec="pkg.mod:provider",
            lexicon=["lexicon-us-en.txt"],
        )

    # Approved SAPI artifacts keep the old shape and verify without the new keys.
    project_path = _project(tmp_path)
    _write_script(project_path)
    approve_script(project_path, tts=sapi)
    raw = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    assert "model_dir" not in raw["tts"]
    assert "speaker_id" not in raw["tts"]
    assert "lexicon" not in raw["tts"]
    assert load_approval(approval_path(project_path)).tts == sapi
    assert check_approval(
        project_path, load_project(project_path), load_script(script_path(project_path))
    )["state"] == "approved"

    # Old TtsConfig JSON without the new keys remains loadable.
    legacy_tts = {
        "engine": "sapi",
        "provider_spec": None,
        "voice": "Fake Voice",
        "options": {"rate": 170},
        "settings_sha256": legacy_digest,
    }
    assert TtsConfig.model_validate(legacy_tts) == sapi

    assert "vouchreel[tts-sherpa]" in SHERPA_INSTALL_HINT


def load_project(path: Path):
    from vouchreel.config import load_project as _load_project

    return _load_project(path)
