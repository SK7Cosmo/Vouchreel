"""Focused AN-5 S4 diagnostics tests for optional Kokoro/sherpa-onnx TTS."""

from __future__ import annotations

import builtins
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

from vouchreel.config import Action, Card, Project, dump_project
from vouchreel.doctor import (
    FAIL,
    INFO,
    PASS,
    WARNING,
    optional_engine_diagnostics,
    tts_diagnostics,
)
import vouchreel.doctor as doctor_module
from vouchreel.narration_script import (
    NarrationScript,
    ScriptSegment,
    approve_script,
    create_tts_config,
    script_path,
    write_script,
)


def _model_dir(base: Path, name: str = "kokoro") -> Path:
    directory = base / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.int8.onnx").write_bytes(b"fake onnx model bytes")
    (directory / "voices.bin").write_bytes(b"fake voices bytes")
    (directory / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    (directory / "lexicon-us-en.txt").write_text(
        "hello hh ax l ow\n", encoding="utf-8"
    )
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


def _approve_sherpa(
    project_path: Path,
    *,
    model_dir: Path | str,
    lexicon: list[str],
    speaker_id: int = 3,
) -> None:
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
    approve_script(
        project_path,
        tts=create_tts_config(
            engine="sherpa",
            model_dir=str(model_dir),
            speaker_id=speaker_id,
            lexicon=lexicon,
        ),
    )


def test_fully_configured_sherpa_diagnostics_are_all_pass(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: True)

    diagnostics = tts_diagnostics(project_path)

    assert diagnostics
    assert all(item.status == PASS for item in diagnostics)
    assert all(item.name == "Optional Kokoro (sherpa-onnx) TTS" for item in diagnostics)
    combined = " ".join(item.message for item in diagnostics)
    assert "model.int8.onnx" in combined
    assert "lexicon-us-en.txt" in combined
    assert "speaker ID" in combined
    assert not any(item.status == "FAIL" for item in diagnostics)


def test_missing_sherpa_dependency_is_a_warning(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: False)

    diagnostics = tts_diagnostics(project_path)

    dependency = diagnostics[0]
    assert dependency.status == WARNING
    assert "not installed" in dependency.message
    assert "vouchreel[tts-sherpa]" in dependency.remediation
    assert all(item.status != "FAIL" for item in diagnostics)


def test_missing_model_directory_is_a_warning_with_remediation(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    shutil.rmtree(model_dir)
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: True)

    diagnostics = tts_diagnostics(project_path)

    assert any(
        item.status == WARNING
        and "model directory not found" in item.message
        and item.remediation is not None
        for item in diagnostics
    )
    assert all(item.status != "FAIL" for item in diagnostics)


def test_missing_model_files_are_warnings_naming_required_assets(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    for name in ("model.int8.onnx", "voices.bin", "tokens.txt"):
        (model_dir / name).unlink()
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: True)

    diagnostics = tts_diagnostics(project_path)

    asset_warning = next(
        item for item in diagnostics if "model assets are incomplete" in item.message
    )
    assert asset_warning.status == WARNING
    assert "model.int8.onnx" in asset_warning.message or "model.onnx" in asset_warning.message
    assert "voices.bin" in asset_warning.message
    assert "tokens.txt" in asset_warning.message
    assert asset_warning.remediation


def test_missing_lexicon_is_a_warning(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    (model_dir / "lexicon-missing.txt").write_text("hello h h\n", encoding="utf-8")
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-missing.txt"],
    )
    (model_dir / "lexicon-missing.txt").unlink()
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: True)

    diagnostics = tts_diagnostics(project_path)

    assert any(
        item.status == WARNING and "lexicon configuration is incomplete" in item.message
        for item in diagnostics
    )


def test_missing_speaker_id_is_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: True)
    model_dir = _model_dir(tmp_path)
    tts = SimpleNamespace(
        model_dir=str(model_dir),
        speaker_id=None,
        lexicon=["lexicon-us-en.txt"],
    )

    diagnostics = doctor_module._sherpa_tts_diagnostics(
        tmp_path / "project.yaml", tts, needs_tts=True
    )

    assert any(
        item.status == WARNING and "speaker ID" in item.message
        for item in diagnostics
    )


def test_default_sapi_reports_optional_sherpa_engine_as_info(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path)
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
    approve_script(
        project_path,
        tts=create_tts_config(engine="sapi", voice="Installed Voice"),
    )

    diagnostics = optional_engine_diagnostics(project_path)

    assert len(diagnostics) == 1
    info = diagnostics[0]
    assert info.status == INFO
    assert "Kokoro + sherpa-onnx" in info.name
    assert "Not configured" in info.message
    assert 'pip install "vouchreel[tts-sherpa]"' in info.message
    assert "model directory" in info.message
    assert "lexicon" in info.message
    assert "speaker ID" in info.message


def test_optional_engine_info_hidden_for_sherpa_and_provider(tmp_path):
    sherpa_project = _project(tmp_path / "sherpa")
    model_dir = _model_dir(tmp_path / "sherpa")
    _approve_sherpa(
        sherpa_project,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    assert optional_engine_diagnostics(sherpa_project) == []

    provider_project = _project(tmp_path / "provider")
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
    write_script(script, script_path(provider_project))
    approve_script(
        provider_project,
        tts=create_tts_config(engine="provider", provider_spec="demo:Provider"),
    )
    assert optional_engine_diagnostics(provider_project) == []


def test_doctor_does_not_import_sherpa_onnx(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: True)

    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "sherpa_onnx" or name.startswith("sherpa_onnx."):
            raise AssertionError("doctor must not import sherpa_onnx")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)

    diagnostics = tts_diagnostics(project_path)

    assert all(item.status != "FAIL" for item in diagnostics)
    assert "sherpa_onnx" not in sys.modules


def test_sherpa_statuses_are_never_fail(tmp_path, monkeypatch):
    project_path = _project(tmp_path)
    model_dir = _model_dir(tmp_path)
    _approve_sherpa(
        project_path,
        model_dir=model_dir,
        lexicon=["lexicon-us-en.txt"],
    )
    shutil.rmtree(model_dir)
    monkeypatch.setattr(doctor_module, "_sherpa_dependency_available", lambda: False)

    diagnostics = tts_diagnostics(project_path)

    statuses = {item.status for item in diagnostics}
    assert statuses <= {PASS, WARNING}
    assert WARNING in statuses
    assert FAIL not in statuses
