"""Tests for AN-2: approved narration synthesis, uploads, manifest and SAPI5."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import types

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

import vouchreel.cli as cli
import vouchreel.doctor as doctor_module
import vouchreel.narration as narration_module
from vouchreel.audio_probe import AudioProbeError, probe_audio
from vouchreel.config import (
    Action,
    Annotation,
    Assertion,
    CaptionCue,
    Card,
    Project,
    dump_project,
    load_project,
)
from vouchreel.doctor import FAIL, PASS, WARNING, run_checks, tts_diagnostics
from vouchreel.interfaces import NarrationProvider
from vouchreel.narration import (
    AUDIO_MANIFEST_FILENAME,
    AUDIO_MANIFEST_SCHEMA_VERSION,
    AudioEntry,
    AudioManifest,
    NarrationError,
    SynthesizeResult,
    audio_manifest_path,
    dump_audio_manifest,
    import_audio,
    load_audio_manifest,
    synthesize_project,
    write_audio_manifest,
)
from vouchreel.narration_script import (
    APPROVAL_FILENAME,
    SCRIPT_FILENAME,
    NarrationScript,
    NarrationScriptError,
    ScriptSegment,
    TtsConfig,
    approve_script,
    approval_path,
    check_approval,
    create_tts_config,
    dump_approval,
    dump_script,
    load_approval,
    load_script,
    script_path,
    tts_settings_sha256,
    write_script,
)
from vouchreel.tts import (
    SAPI_INSTALL_HINT,
    SapiTtsError,
    SapiTtsProvider,
    SapiVoice,
    list_sapi_voices,
)


runner = CliRunner()


# ---------------------------------------------------------------------------
# Helpers and fixtures
# ---------------------------------------------------------------------------


def _write_wav(
    path: Path,
    *,
    seconds: float = 0.1,
    rate: int = 16000,
    frequency: float = 440.0,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(rate * seconds))
    data = bytearray()
    for index in range(frames):
        sample = int(3000 * math.sin(2 * math.pi * frequency * index / rate))
        data += struct.pack("<h", sample)
    import wave

    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(data))
    return path


def _project(
    directory: Path,
    workflow: list[Action],
    *,
    name: str = "project.yaml",
) -> Path:
    project = Project(
        url="https://example.com/",
        opening=Card(title="Open", subtitle="Opening card."),
        closing=Card(title="Close", subtitle="Closing card."),
        workflow=workflow,
    )
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_project(project), encoding="utf-8")
    return path


def _script(
    texts: list[str],
    *,
    uploaded_audio: dict[int, str] | None = None,
) -> NarrationScript:
    uploaded_audio = uploaded_audio or {}
    segments = []
    for index, text in enumerate(texts, 1):
        uploaded = uploaded_audio.get(index)
        if uploaded:
            segments.append(
                ScriptSegment(
                    id=f"seg-{index:03d}",
                    step=index,
                    text=text,
                    status="ready",
                    provenance={
                        "kind": "uploaded_audio",
                        "generator": "test",
                        "evidence": [],
                    },
                    uploaded_audio=uploaded,
                )
            )
        else:
            segments.append(
                ScriptSegment(
                    id=f"seg-{index:03d}",
                    step=index,
                    text=text,
                    status="ready",
                    provenance={"kind": "user", "generator": "test"},
                )
            )
    return NarrationScript(schema_version=1, segments=segments)


def _install_provider(monkeypatch, name: str, provider) -> str:
    module = types.ModuleType(name)
    module.provider = provider
    module.__dict__["__vouchreel_test_provider"] = provider
    monkeypatch.setitem(sys.modules, name, module)
    return f"{name}:provider"


def _omitted_segment(index: int) -> ScriptSegment:
    return ScriptSegment(
        id=f"seg-{index:03d}",
        step=index,
        text="",
        status="ready",
        review_reasons=[],
        provenance={"kind": "user", "generator": "test"},
        disposition="omitted",
        omission_reason="self_explanatory",
    )


def test_synthesize_excludes_omitted_segments(tmp_path, monkeypatch):
    """Omitted segments produce no audio, no manifest entry, no narration path."""
    from vouchreel.narration_alignment import preflight_managed_narration

    project_path = _project(
        tmp_path,
        [
            Action(action="wait", caption="Hello."),
            Action(action="wait", caption="Skipped on screen."),
        ],
    )
    required = _script(["Hello."]).segments[0]
    write_script(
        NarrationScript(schema_version=1, segments=[required, _omitted_segment(2)]),
        script_path(project_path),
    )
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_omitted_provider", fake)
    _approve_provider(project_path, spec)

    result = synthesize_project(project_path)
    assert result.generated == 1
    assert result.omitted == 1
    assert result.to_dict()["counts"]["omitted"] == 1
    assert [entry["segment_id"] for entry in result.segments] == ["seg-001"]
    assert len(fake.calls) == 1

    manifest = load_audio_manifest(audio_manifest_path(project_path))
    assert set(manifest.segments) == {"seg-001"}

    loaded = load_project(project_path)
    assert loaded.workflow[0].narration is not None
    assert loaded.workflow[1].narration is None

    # Render preflight accepts the omitted segment without audio.
    outcome = preflight_managed_narration(project_path, loaded)
    assert outcome["approval_state"]["state"] == "approved"


def test_synthesize_all_omitted_without_tts(tmp_path):
    """An all-omitted approved script needs no TTS config or audio manifest."""
    from vouchreel.narration_alignment import preflight_managed_narration

    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(
        NarrationScript(schema_version=1, segments=[_omitted_segment(1)]),
        script_path(project_path),
    )
    approve_script(project_path)  # legacy no-TTS approval
    # Missing audio is not a universal export blocker when no narration is
    # required: preflight accepts the all-omitted approved script.
    loaded = load_project(project_path)
    outcome = preflight_managed_narration(project_path, loaded)
    assert outcome["approval_state"]["state"] == "approved"
    result = synthesize_project(project_path)
    assert (result.generated, result.uploaded, result.reused_cache) == (0, 0, 0)
    assert result.omitted == 1
    assert result.segments == ()
    assert load_audio_manifest(audio_manifest_path(project_path)).segments == {}


class RecordingProvider:
    """Deterministic fake NarrationProvider that writes genuine WAV files."""

    def __init__(
        self,
        *,
        fail_at_call: int | None = None,
        mode: str = "wav",
        outside_dir: Path | None = None,
    ):
        self.calls: list[tuple[str, Path]] = []
        self.fail_at_call = fail_at_call
        self.mode = mode
        self.outside_dir = outside_dir

    def synthesize(self, text: str, directory: Path) -> Path:
        directory = Path(directory)
        self.calls.append((text, directory))
        call_number = len(self.calls)
        if self.fail_at_call is not None and call_number == self.fail_at_call:
            raise RuntimeError("synthetic TTS outage")
        if self.mode == "invalid-return":
            return object()  # type: ignore[return-value]
        if self.mode == "outside":
            assert self.outside_dir is not None
            target = self.outside_dir / f"outside-{call_number}.wav"
            return _write_wav(target, seconds=0.12)
        if self.mode == "relative":
            output = _write_wav(
                directory / "voice.wav", seconds=0.12, frequency=220.0
            )
            return Path(output.name)
        output = directory / f"voice-{call_number}.wav"
        if self.mode == "empty":
            output.write_bytes(b"")
            return output
        if self.mode == "corrupt":
            output.write_bytes(b"definitely not audio data")
            return output
        if self.mode == "directory":
            output.mkdir()
            return output
        seconds = 0.1 + 0.01 * min(len(text), 10)
        return _write_wav(output, seconds=seconds, frequency=330.0 + 10 * call_number)


def _approve_provider(
    project_path: Path,
    provider_spec: str,
    *,
    voice: str | None = "Test Voice",
    options: dict | None = None,
) -> TtsConfig:
    tts = create_tts_config(
        engine="provider",
        provider_spec=provider_spec,
        voice=voice,
        options=options,
    )
    approve_script(project_path, tts=tts)
    return tts


# ---------------------------------------------------------------------------
# Approval extension: explicit synthesis configuration
# ---------------------------------------------------------------------------


def test_tts_config_validation_and_settings_digest():
    sapi = create_tts_config(
        engine="sapi", voice="Fake Voice", options={"rate": 170, "volume": 0.5}
    )
    assert sapi.engine == "sapi"
    assert sapi.provider_spec is None
    assert sapi.settings_sha256 == tts_settings_sha256(
        engine="sapi",
        provider_spec=None,
        voice="Fake Voice",
        options={"rate": 170, "volume": 0.5},
    )

    provider = create_tts_config(
        engine="provider", provider_spec="pkg.mod:provider", voice="Provider Voice"
    )
    assert provider.engine == "provider"
    # Options order and surrounding whitespace do not alter the digest.
    reordered = create_tts_config(
        engine="sapi",
        voice=" Fake Voice ",
        options={"volume": 0.5, "rate": 170},
    )
    assert reordered.settings_sha256 == sapi.settings_sha256

    digests = {
        sapi.settings_sha256,
        provider.settings_sha256,
        create_tts_config(engine="sapi", voice="Other Voice").settings_sha256,
        create_tts_config(
            engine="sapi", voice="Fake Voice", options={"rate": 171}
        ).settings_sha256,
        create_tts_config(
            engine="provider", provider_spec="pkg.mod:other", voice="Provider Voice"
        ).settings_sha256,
    }
    assert len(digests) == 5

    with pytest.raises(ValidationError):
        create_tts_config(engine="sapi")
    with pytest.raises(ValidationError):
        create_tts_config(engine="sapi", voice="V", provider_spec="pkg.mod:provider")
    with pytest.raises(ValidationError):
        create_tts_config(engine="provider")
    with pytest.raises(ValidationError):
        create_tts_config(engine="unknown")
    with pytest.raises(ValueError):
        create_tts_config(engine="sapi", voice="V", options={"rate": float("nan")})
    with pytest.raises(ValueError):
        create_tts_config(engine="sapi", voice="V", options={"bad key": 1})
    with pytest.raises(ValueError):
        create_tts_config(engine="sapi", voice="V", options={"nested": {"a": 1}})

    data = sapi.model_dump(mode="json")
    data["settings_sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="settings_sha256"):
        TtsConfig.model_validate(data)


def test_approval_records_tts_and_detects_settings_changes(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    sapi_config = create_tts_config(
        engine="sapi", voice="Fake Voice", options={"rate": 170}
    )
    approval = approve_script(project_path, tts=sapi_config)
    assert approval.tts == sapi_config
    data = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    assert data["tts"]["engine"] == "sapi"
    assert data["tts"]["voice"] == "Fake Voice"
    assert data["tts"]["options"] == {"rate": 170}
    assert data["tts"]["settings_sha256"] == sapi_config.settings_sha256

    project = load_project(project_path)
    script = load_script(script_path(project_path))
    assert check_approval(project_path, project, script)["state"] == "approved"
    assert (
        check_approval(project_path, project, script, tts=sapi_config)["state"]
        == "approved"
    )
    changed = create_tts_config(
        engine="sapi", voice="Fake Voice", options={"rate": 180}
    )
    # GUI-06.3.2: synthesis settings are deliberately decoupled from approval
    # freshness.  A different TTS configuration does not stale approval of
    # unchanged content (direct legacy callers passing ``tts=`` included);
    # it changes the synthesis settings digest / audio freshness instead.
    stale = check_approval(project_path, project, script, tts=changed)
    assert stale == {"state": "approved", "reasons": []}

    # Changing settings through approval changes the approval digest and
    # leaves the script/workflow hashes intact.
    old_script_hash = approval.script_sha256
    old_workflow_hash = approval.workflow_sha256
    updated = approve_script(project_path, tts=changed)
    assert updated.script_sha256 == old_script_hash
    assert updated.workflow_sha256 == old_workflow_hash
    assert updated.approval_sha256 != approval.approval_sha256
    assert check_approval(project_path, project, script, tts=changed) == {
        "state": "approved",
        "reasons": [],
    }


def test_approval_settings_tampering_is_invalid_and_an1_shape_is_preserved(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    legacy = approve_script(project_path)
    assert legacy.tts is None
    data = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    assert "tts" not in data
    assert "tts" not in dump_approval(legacy)
    project = load_project(project_path)
    script = load_script(script_path(project_path))
    assert check_approval(project_path, project, script)["state"] == "approved"

    config = create_tts_config(engine="sapi", voice="Fake Voice")
    approve_script(project_path, tts=config)
    raw = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    raw["tts"]["options"] = {"rate": 180}
    approval_path(project_path).write_text(
        json.dumps(raw, indent=2) + "\n", encoding="utf-8"
    )
    state = check_approval(project_path, project, script)
    assert state["state"] == "invalid"
    with pytest.raises(NarrationScriptError, match="settings_sha256"):
        load_approval(approval_path(project_path))


# ---------------------------------------------------------------------------
# GUI-06.3.2: approval / synthesis-configuration decoupling
# ---------------------------------------------------------------------------


def test_synthesis_key_changes_with_voice_rate_volume_and_model_settings():
    """Audio freshness identity tracks synthesis settings, not approval."""
    from vouchreel.narration import synthesis_key_for

    base = create_tts_config(
        engine="sapi", voice="Fake Voice", options={"rate": 170, "volume": 0.9}
    )
    _, base_key = synthesis_key_for("Hello.", base)
    variants = [
        create_tts_config(engine="sapi", voice="Fake Voice", options={"rate": 180, "volume": 0.9}),
        create_tts_config(engine="sapi", voice="Fake Voice", options={"rate": 170, "volume": 0.8}),
        create_tts_config(engine="sapi", voice="Other Voice", options={"rate": 170, "volume": 0.9}),
    ]
    for changed in variants:
        assert changed.settings_sha256 != base.settings_sha256
        assert synthesis_key_for("Hello.", changed)[1] != base_key
    # Same settings reproduce the same freshness identity.
    same = create_tts_config(
        engine="sapi", voice="Fake Voice", options={"rate": 170, "volume": 0.9}
    )
    assert synthesis_key_for("Hello.", same) == synthesis_key_for("Hello.", base)


def test_project_tts_change_keeps_approval_and_regenerates_stale_audio(tmp_path, monkeypatch):
    """Changing project WPM/voice keeps approval valid; synthesis uses the
    new configuration and regenerates instead of reusing stale audio."""
    from vouchreel.config import NarrationTtsConfig

    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_decoupled_provider", fake)
    first_tts = _approve_provider(project_path, spec, voice="Narrator One")

    first = synthesize_project(project_path)
    assert first.generated == 1
    assert first.voice == "Narrator One"
    assert len(fake.calls) == 1

    # Re-synthesis with unchanged settings reuses the cache.
    again = synthesize_project(project_path)
    assert again.reused_cache == 1
    assert len(fake.calls) == 1

    # Change only the project-level synthesis configuration (voice).
    project = load_project(project_path)
    second_tts = create_tts_config(engine="provider", provider_spec=spec, voice="Narrator Two")
    project.tts = NarrationTtsConfig(
        engine="provider",
        provider_spec=spec,
        voice="Narrator Two",
        settings_sha256=second_tts.settings_sha256,
    )
    project_path.write_text(dump_project(project), encoding="utf-8")

    # Approval of unchanged content remains valid (no re-approval needed)...
    project = load_project(project_path)
    script = load_script(script_path(project_path))
    assert check_approval(project_path, project, script) == {
        "state": "approved",
        "reasons": [],
    }
    # ...the approval snapshot still records the settings at approval time.
    assert load_approval(approval_path(project_path)).tts == first_tts

    # Synthesis now renders with the current configuration and regenerates.
    second = synthesize_project(project_path)
    assert second.generated == 1
    assert second.reused_cache == 0
    assert second.voice == "Narrator Two"
    assert second.segments[0]["settings_sha256"] == second_tts.settings_sha256
    assert len(fake.calls) == 2


def test_legacy_approvals_remain_valid_under_content_binding_only(tmp_path):
    """Legacy approval shapes load and stay content-bound; tampering the
    recorded snapshot remains invalid (no silently weaker validation)."""
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    project = load_project(project_path)
    script = load_script(script_path(project_path))

    # AN-1 shape: no tts snapshot at all.
    approve_script(project_path)
    assert check_approval(project_path, project, script)["state"] == "approved"

    # Snapshot shape: valid while script/workflow match, whatever the
    # current project synthesis configuration is.
    config = create_tts_config(engine="sapi", voice="Fake Voice", options={"rate": 170})
    approve_script(project_path, tts=config)
    assert check_approval(project_path, project, script)["state"] == "approved"

    # Tampering with the recorded snapshot still breaks the approval digest.
    raw = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    raw["tts"]["voice"] = "Tampered Voice"
    raw["tts"]["settings_sha256"] = create_tts_config(
        engine="sapi", voice="Tampered Voice", options={"rate": 170}
    ).settings_sha256
    approval_path(project_path).write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    assert check_approval(project_path, project, script)["state"] == "invalid"


# ---------------------------------------------------------------------------
# Uploaded audio import
# ---------------------------------------------------------------------------


def test_import_audio_copies_validates_hashes_maps_and_marks_approval_stale(tmp_path):
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    project_path = _project(
        project_dir,
        [
            Action(
                action="wait",
                caption="Caption one.",
                cues=[CaptionCue(text="Cue one.", start=0, end=1)],
                narration_offset=0.5,
                chapter="INTRO",
            ),
            Action(
                action="wait",
                caption="Caption two.",
                cues=[CaptionCue(text="Cue two.", start=0, end=2)],
                annotations=[Annotation(text="Callout", placement="right", start=0.2)],
                assertions=[Assertion(kind="visible", selector="#done")],
            ),
        ],
    )
    original_project_text = project_path.read_text(encoding="utf-8")
    write_script(_script(["Line one.", "Line two."]), script_path(project_path))
    approve_script(project_path)
    unrelated = project_dir / "narration" / "step-02" / "keep.txt"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("unrelated", encoding="utf-8")

    source = tmp_path / "external" / "my-voice.wav"
    _write_wav(source, seconds=0.25, rate=16000)
    source_bytes = source.read_bytes()
    expected_sha = hashlib.sha256(source_bytes).hexdigest()

    result = import_audio(
        project_path, step=2, file=source, text="Uploaded line two."
    )
    assert result.step == 2
    assert result.segment_id == "seg-002"
    assert result.audio == (
        f"narration/step-02/uploaded-{expected_sha[:16]}.wav"
    )
    assert result.audio_sha256 == expected_sha
    assert result.duration_s == pytest.approx(0.25, abs=0.02)
    assert result.codec == "pcm_s16le"
    assert result.sample_rate == 16000
    assert result.channels == 1
    assert result.approval_state == "stale"
    assert any("script speech content" in reason for reason in result.approval_reasons)
    copied = project_dir / result.audio
    assert copied.read_bytes() == source_bytes
    assert source.is_file()  # copied, never moved or deleted
    assert unrelated.read_text(encoding="utf-8") == "unrelated"
    assert project_path.read_text(encoding="utf-8") == original_project_text

    script = load_script(script_path(project_path))
    first, second = script.segments
    assert first.text == "Line one."
    assert first.provenance.kind == "user"
    assert first.uploaded_audio is None
    assert second.text == "Uploaded line two."
    assert second.status == "ready"
    assert second.review_reasons == []
    assert second.uploaded_audio == result.audio
    assert second.provenance.kind == "uploaded_audio"
    assert second.provenance.generator == "uploaded-audio-import-v1"

    project = load_project(project_path)
    assert check_approval(project_path, project, script)["state"] == "stale"
    assert project.workflow[0].caption == "Caption one."
    assert project.workflow[0].cues == [CaptionCue(text="Cue one.", start=0, end=1)]
    assert project.workflow[1].caption == "Caption two."
    assert project.workflow[1].annotations[0].text == "Callout"
    assert project.workflow[1].assertions == [Assertion(kind="visible", selector="#done")]


def test_import_audio_rejects_missing_corrupt_empty_and_bad_mapping(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait"), Action(action="scroll")])
    write_script(_script(["One.", "Two."]), script_path(project_path))
    script_before = script_path(project_path).read_bytes()

    missing = tmp_path / "missing.wav"
    with pytest.raises(
        NarrationError, match=r"Step 1: cannot import audio .*not found"
    ):
        import_audio(project_path, step=1, file=missing)

    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    with pytest.raises(NarrationError, match="empty"):
        import_audio(project_path, step=1, file=empty)

    corrupt = tmp_path / "corrupt.wav"
    corrupt.write_bytes(b"not a real audio file at all")
    with pytest.raises(NarrationError, match="corrupt|invalid"):
        import_audio(project_path, step=1, file=corrupt)

    valid = _write_wav(tmp_path / "valid.wav")
    with pytest.raises(NarrationError, match="outside workflow range"):
        import_audio(project_path, step=3, file=valid)
    with pytest.raises(NarrationError, match="positive integer"):
        import_audio(project_path, step=0, file=valid)

    script_before_missing_map = script_path(project_path).read_bytes()
    assert script_before_missing_map == script_before
    assert not (tmp_path / "narration" / "step-01").exists()

    # A workflow step with no mapped segment gets an actionable error.
    no_mapping = _project(
        tmp_path / "no-mapping",
        [Action(action="wait"), Action(action="scroll")],
    )
    write_script(
        NarrationScript(
            schema_version=1,
            segments=[
                ScriptSegment(
                    step=2,
                    text="Two.",
                    provenance={"kind": "user", "generator": "test"},
                )
            ],
        ),
        script_path(no_mapping),
    )
    before = script_path(no_mapping).read_bytes()
    with pytest.raises(NarrationError, match="no narration segment is mapped"):
        import_audio(no_mapping, step=1, file=valid)
    assert script_path(no_mapping).read_bytes() == before


def test_import_audio_rejects_path_traversal_and_unrelated_target_overwrite(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait")])
    write_script(_script(["Hello."]), script_path(project_path))

    # Traversal/absolute references are rejected by the strict script model.
    for bad_path in ("../outside.wav", "C:/outside.wav", "/absolute.wav"):
        script_file = script_path(project_path)
        script_file.write_text(
            yaml.safe_dump(
                {
                    "schema_version": 1,
                    "segments": [
                        {
                            "step": 1,
                            "text": "Hello.",
                            "provenance": {
                                "kind": "uploaded_audio",
                                "generator": "test",
                                "evidence": [],
                            },
                            "uploaded_audio": bad_path,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(NarrationScriptError, match="project-relative|inside"):
            load_script(script_file)

    # Restore a valid script and import once.
    write_script(_script(["Hello."]), script_path(project_path))
    source = _write_wav(tmp_path / "source.wav", seconds=0.1)
    first = import_audio(project_path, step=1, file=source)
    target = tmp_path / first.audio
    script_after_first = script_path(project_path).read_bytes()
    unrelated_bytes = b"unrelated bytes that must never be overwritten"
    target.write_bytes(unrelated_bytes)

    with pytest.raises(NarrationError, match="refusing to overwrite unrelated"):
        import_audio(project_path, step=1, file=source, text="Changed text.")
    assert target.read_bytes() == unrelated_bytes
    assert script_path(project_path).read_bytes() == script_after_first


def test_import_audio_rolls_back_copied_file_when_script_write_fails(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait")])
    write_script(_script(["Hello."]), script_path(project_path))
    old_script = script_path(project_path).read_text(encoding="utf-8")
    source = _write_wav(tmp_path / "source.wav", seconds=0.1)
    expected_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    target = tmp_path / "narration" / "step-01" / f"uploaded-{expected_sha[:16]}.wav"
    sibling = tmp_path / "narration" / "step-01" / "keep.wav"
    sibling.parent.mkdir(parents=True, exist_ok=True)
    sibling.write_bytes(b"keep")

    real_atomic_write = narration_module._atomic_write_text

    def failing_write(path, content):
        if Path(path).name == SCRIPT_FILENAME:
            raise OSError("simulated script write failure")
        return real_atomic_write(path, content)

    monkeypatch.setattr(narration_module, "_atomic_write_text", failing_write)
    with pytest.raises(NarrationError, match="simulated script write failure"):
        import_audio(project_path, step=1, file=source)
    assert script_path(project_path).read_text(encoding="utf-8") == old_script
    assert not target.exists()
    assert sibling.read_bytes() == b"keep"
    assert not (tmp_path / "narration" / ".staging").exists()


def test_import_audio_same_content_existing_target_is_reused(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait")])
    write_script(_script(["Hello."]), script_path(project_path))
    source = _write_wav(tmp_path / "source.wav", seconds=0.1)
    first = import_audio(project_path, step=1, file=source)
    target = tmp_path / first.audio
    target.write_bytes(source.read_bytes())
    second = import_audio(project_path, step=1, file=source)
    assert second.audio == first.audio
    assert second.audio_sha256 == first.audio_sha256
    assert target.read_bytes() == source.read_bytes()


# ---------------------------------------------------------------------------
# Audio manifest strictness
# ---------------------------------------------------------------------------


def _valid_manifest_dict() -> dict:
    return {
        "schema_version": 1,
        "segments": {
            "seg-001": {
                "step": 1,
                "audio": "narration/step-01/seg-001-abc.wav",
                "audio_sha256": "a" * 64,
                "duration_s": 1.25,
                "source": "generated",
                "status": "generated",
                "engine": "provider",
                "provider_spec": "pkg.provider:provider",
                "voice": "Voice",
                "options": {"rate": 170},
                "settings_sha256": "b" * 64,
                "text_sha256": "c" * 64,
                "synthesis_key": "d" * 64,
                "codec": "pcm_s16le",
                "sample_rate": 16000,
                "channels": 1,
            },
            "seg-002": {
                "step": 2,
                "audio": "narration/step-02/uploaded.wav",
                "audio_sha256": "e" * 64,
                "duration_s": 2.0,
                "source": "uploaded",
                "status": "uploaded",
            },
        },
    }


def test_audio_manifest_strict_models_round_trip_and_reject_invalid_data(tmp_path):
    manifest = AudioManifest.model_validate(_valid_manifest_dict())
    assert manifest.schema_version == 1
    assert manifest.segments["seg-001"].engine == "provider"
    path = audio_manifest_path(tmp_path / "project.yaml")
    write_audio_manifest(manifest, path)
    assert path == tmp_path / "narration" / AUDIO_MANIFEST_FILENAME
    loaded = load_audio_manifest(path)
    assert loaded == manifest
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1
    # Path separators are normalised to project-relative POSIX form.
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["audio"] = "narration\\step-01\\clip.wav"
    normalized = AudioManifest.model_validate(data)
    assert normalized.segments["seg-001"].audio == "narration/step-01/clip.wav"

    invalid_cases = []
    data = _valid_manifest_dict()
    data["unexpected"] = True
    invalid_cases.append(data)
    for version in (0, 2, "1", True, None):
        data = _valid_manifest_dict()
        data["schema_version"] = version
        invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["unexpected"] = 1
    invalid_cases.append(data)
    for bad_path in ("../outside.wav", "/abs/audio.wav", "C:/audio.wav", ""):
        data = _valid_manifest_dict()
        data["segments"]["seg-001"]["audio"] = bad_path
        invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["duration_s"] = 0
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["duration_s"] = float("nan")
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["audio_sha256"] = "not-a-sha"
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["source"] = "uploaded"
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["engine"] = None
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-001"]["synthesis_key"] = None
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-002"]["source"] = "generated"
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-002"]["step"] = 1
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["bad id!"] = data["segments"].pop("seg-002")
    invalid_cases.append(data)
    data = _valid_manifest_dict()
    data["segments"]["seg-002"]["extra"] = "nope"
    invalid_cases.append(data)

    for bad in invalid_cases:
        with pytest.raises(ValidationError):
            AudioManifest.model_validate(bad)

    path.write_text("{not-json", encoding="utf-8")
    with pytest.raises(NarrationError, match="cannot read narration audio manifest"):
        load_audio_manifest(path)
    path.write_text(json.dumps({"schema_version": 2, "segments": {}}), encoding="utf-8")
    with pytest.raises(NarrationError, match="invalid narration audio manifest"):
        load_audio_manifest(path)
    _ = dump_audio_manifest(manifest)


# ---------------------------------------------------------------------------
# Synthesis orchestration and caching
# ---------------------------------------------------------------------------


def test_synthesize_approval_gate_runs_before_manifest_and_provider(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    manifest_file = audio_manifest_path(project_path)
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.write_text("{broken manifest", encoding="utf-8")
    project_before = project_path.read_text(encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("provider resolution must not happen before approval")

    monkeypatch.setattr(narration_module, "resolve_narration_provider", forbidden)

    with pytest.raises(NarrationError, match="approval is not_approved"):
        synthesize_project(project_path)
    assert manifest_file.read_text(encoding="utf-8") == "{broken manifest"
    assert project_path.read_text(encoding="utf-8") == project_before
    assert not (tmp_path / "narration" / ".staging").exists()

    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_gate_provider", fake)
    _approve_provider(project_path, spec)
    raw = json.loads(approval_path(project_path).read_text(encoding="utf-8"))
    raw["approval_sha256"] = "0" * 64
    approval_path(project_path).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(NarrationError, match="approval is invalid"):
        synthesize_project(project_path)
    assert manifest_file.read_text(encoding="utf-8") == "{broken manifest"
    assert fake.calls == []

    # Restore a valid approval, then edit script text without re-approval.
    _approve_provider(project_path, spec)
    changed = load_script(script_path(project_path))
    changed.segments[0].text = "Edited without approval."
    write_script(changed, script_path(project_path))
    with pytest.raises(NarrationError, match="approval is stale"):
        synthesize_project(project_path)
    assert manifest_file.read_text(encoding="utf-8") == "{broken manifest"
    assert fake.calls == []


def test_synthesize_requires_explicit_tts_for_generated_segments(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    approve_script(project_path)  # AN-1 style approval with no TTS config
    project_before = project_path.read_text(encoding="utf-8")
    with pytest.raises(
        NarrationError, match="does not record an explicit TTS engine"
    ):
        synthesize_project(project_path)
    assert project_path.read_text(encoding="utf-8") == project_before
    assert not audio_manifest_path(project_path).exists()
    assert not (tmp_path / "narration" / ".staging").exists()


def test_synthesize_generated_audio_manifest_yaml_and_counts(tmp_path, monkeypatch):
    project_path = _project(
        tmp_path,
        [
            Action(
                action="wait",
                caption="Caption one.",
                cues=[CaptionCue(text="Cue one.", start=0, end=1)],
                narration_offset=0.5,
                pause=2,
                chapter="INTRO",
                annotations=[Annotation(text="Callout", placement="right", start=0.2)],
            ),
            Action(
                action="scroll",
                caption="Caption two.",
                cues=[CaptionCue(text="Cue two.", start=0, end=2)],
                assertions=[Assertion(kind="visible", selector="#done")],
            ),
        ],
    )
    write_script(_script(["First line.", "Second line."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_generated_provider", fake)
    options = {"speed": 1.25, "pitch": "low", "flag": True}
    tts = _approve_provider(
        project_path, spec, voice="Narrator One", options=options
    )

    result = synthesize_project(project_path)
    assert isinstance(result, SynthesizeResult)
    assert (result.generated, result.uploaded, result.reused_cache) == (2, 0, 0)
    assert result.engine == "provider"
    assert result.voice == "Narrator One"
    assert result.approval_sha256 == load_approval(approval_path(project_path)).approval_sha256
    assert [text for text, _ in fake.calls] == ["First line.", "Second line."]
    assert all(not directory.exists() for _, directory in fake.calls)
    assert not (tmp_path / "narration" / ".staging").exists()

    manifest_file = audio_manifest_path(project_path)
    assert manifest_file.is_file()
    manifest = load_audio_manifest(manifest_file)
    assert manifest.schema_version == AUDIO_MANIFEST_SCHEMA_VERSION
    assert set(manifest.segments) == {"seg-001", "seg-002"}
    assert len(result.segments) == 2

    loaded_project = load_project(project_path)
    for index, (segment_id, entry) in enumerate(manifest.segments.items(), 1):
        assert entry.step == index
        assert entry.source == "generated"
        assert entry.status == "generated"
        assert entry.audio.startswith(f"narration/step-{index:02d}/")
        audio_path = tmp_path / entry.audio
        assert audio_path.is_file()
        assert entry.audio_sha256 == hashlib.sha256(audio_path.read_bytes()).hexdigest()
        probe = probe_audio(audio_path)
        assert entry.duration_s == pytest.approx(probe.duration_s, abs=0.01)
        assert entry.codec == probe.codec
        assert entry.sample_rate == probe.sample_rate
        assert entry.channels == probe.channels
        assert entry.engine == "provider"
        assert entry.provider_spec == spec
        assert entry.voice == "Narrator One"
        assert entry.options == options
        assert entry.settings_sha256 == tts.settings_sha256
        assert entry.text_sha256 == hashlib.sha256(
            load_script(script_path(project_path)).segments[index - 1].text.encode()
        ).hexdigest()
        assert len(entry.synthesis_key or "") == 64
        assert Path(loaded_project.workflow[index - 1].narration or "").resolve() == (
            tmp_path / entry.audio
        ).resolve()

    assert loaded_project.workflow[0].caption == "Caption one."
    assert loaded_project.workflow[0].cues == [
        CaptionCue(text="Cue one.", start=0, end=1)
    ]
    assert loaded_project.workflow[0].narration_offset == 0.5
    assert loaded_project.workflow[0].pause == 2
    assert loaded_project.workflow[0].chapter == "INTRO"
    assert loaded_project.workflow[0].annotations[0].text == "Callout"
    assert loaded_project.workflow[1].caption == "Caption two."
    assert loaded_project.workflow[1].cues == [
        CaptionCue(text="Cue two.", start=0, end=2)
    ]
    assert loaded_project.workflow[1].assertions == [
        Assertion(kind="visible", selector="#done")
    ]
    payload = result.to_dict()
    assert payload["counts"] == {
        "generated": 2,
        "uploaded": 0,
        "reused_cache": 0,
        "omitted": 0,
    }
    assert payload["manifest"] == "narration/audio.json"
    assert [entry["segment_id"] for entry in payload["segments"]] == [
        "seg-001",
        "seg-002",
    ]


def test_synthesize_timing_only_changes_reuse_cache_without_provider(
    tmp_path, monkeypatch
):
    project_path = _project(
        tmp_path,
        [
            Action(action="wait", caption="Caption one."),
            Action(action="scroll", caption="Caption two."),
        ],
    )
    write_script(_script(["First line.", "Second line."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_timing_provider", fake)
    _approve_provider(project_path, spec)
    first = synthesize_project(project_path)
    assert first.generated == 2
    assert len(fake.calls) == 2
    first_manifest_text = audio_manifest_path(project_path).read_text(encoding="utf-8")
    first_paths = [entry["audio"] for entry in first.segments]

    # Timing/caption/cue/pause changes do not require re-approval or TTS.
    raw = yaml.safe_load(project_path.read_text(encoding="utf-8"))
    raw["workflow"][0]["narration_offset"] = 2.5
    raw["workflow"][0]["pause"] = 7
    raw["workflow"][0]["caption"] = "Rewritten caption."
    raw["workflow"][0]["cues"] = [{"text": "New cue.", "start": 0, "end": 1}]
    project_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    before_text = project_path.read_text(encoding="utf-8")
    project = load_project(project_path)
    script = load_script(script_path(project_path))
    assert check_approval(project_path, project, script)["state"] == "approved"

    second = synthesize_project(project_path)
    assert (second.generated, second.uploaded, second.reused_cache) == (0, 0, 2)
    assert [entry["status"] for entry in second.segments] == ["cached", "cached"]
    assert [entry["audio"] for entry in second.segments] == first_paths
    assert len(fake.calls) == 2
    assert project_path.read_text(encoding="utf-8") == before_text
    cached_manifest_text = audio_manifest_path(project_path).read_text(encoding="utf-8")
    assert cached_manifest_text != first_manifest_text
    assert '"status": "cached"' in cached_manifest_text
    assert '"source": "generated"' in cached_manifest_text

    # Repeat is stable and still never calls TTS.
    third = synthesize_project(project_path)
    assert third.reused_cache == 2
    assert len(fake.calls) == 2


def test_synthesize_cache_invalidates_on_text_settings_voice_and_file_tamper(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Caption.")])
    write_script(_script(["Line A."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_invalidate_provider", fake)
    _approve_provider(project_path, spec, voice="Voice A", options={"pitch": "low"})
    first = synthesize_project(project_path)
    first_audio = tmp_path / first.segments[0]["audio"]
    assert fake.calls and len(fake.calls) == 1

    # Text change requires re-approval and invalidates the cache key.
    changed_script = load_script(script_path(project_path))
    changed_script.segments[0].text = "Line B."
    write_script(changed_script, script_path(project_path))
    with pytest.raises(NarrationError, match="approval is stale"):
        synthesize_project(project_path)
    approve_script(project_path, tts=load_approval(approval_path(project_path)).tts)
    second = synthesize_project(project_path)
    assert second.generated == 1
    assert len(fake.calls) == 2
    second_entry = second.segments[0]
    assert second_entry["audio"] != first.segments[0]["audio"]
    assert first_audio.is_file()  # previous clip is preserved, never deleted

    # Settings option change requires re-approval and invalidates the cache.
    old_tts = load_approval(approval_path(project_path)).tts
    new_tts = create_tts_config(
        engine="provider",
        provider_spec=spec,
        voice="Voice A",
        options={"pitch": "high"},
    )
    assert new_tts.settings_sha256 != old_tts.settings_sha256
    approve_script(project_path, tts=new_tts)
    third = synthesize_project(project_path)
    assert third.generated == 1
    assert len(fake.calls) == 3
    assert third.segments[0]["options"] == {"pitch": "high"}
    assert third.segments[0]["settings_sha256"] == new_tts.settings_sha256

    # Voice change invalidates too.
    voice_tts = create_tts_config(
        engine="provider",
        provider_spec=spec,
        voice="Voice B",
        options={"pitch": "high"},
    )
    approve_script(project_path, tts=voice_tts)
    fourth = synthesize_project(project_path)
    assert fourth.generated == 1
    assert len(fake.calls) == 4
    assert fourth.segments[0]["voice"] == "Voice B"

    # Cached clip is reused while its hash matches...
    cached = synthesize_project(project_path)
    assert cached.reused_cache == 1
    assert len(fake.calls) == 4
    cached_path = tmp_path / cached.segments[0]["audio"]

    # ...but tampering with the cached file invalidates the cache entry.
    _write_wav(cached_path, seconds=0.4, frequency=880.0)
    tampered_bytes = cached_path.read_bytes()
    fifth = synthesize_project(project_path)
    assert fifth.generated == 1
    assert len(fake.calls) == 5
    assert fifth.segments[0]["audio"] != cached.segments[0]["audio"]
    assert cached_path.read_bytes() == tampered_bytes  # unrelated bytes preserved
    assert (tmp_path / fifth.segments[0]["audio"]).is_file()

    # Manifest missing the referenced clip also invalidates the cache.
    (tmp_path / fifth.segments[0]["audio"]).unlink()
    sixth = synthesize_project(project_path)
    assert sixth.generated == 1
    assert len(fake.calls) == 6


def test_synthesize_engine_change_uses_approved_sapi_adapter_and_invalidates_cache(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Caption.")])
    write_script(_script(["Line A."]), script_path(project_path))
    fake_provider = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_engine_provider", fake_provider)
    _approve_provider(project_path, spec)
    first = synthesize_project(project_path)
    assert first.engine == "provider"
    provider_calls = len(fake_provider.calls)
    assert provider_calls == 1

    sapi_calls = []

    class FakeSapi:
        def __init__(self, *, voice, options):
            sapi_calls.append(("init", voice, dict(options)))

        def synthesize(self, text, directory):
            sapi_calls.append(("synthesize", text, Path(directory)))
            return _write_wav(
                Path(directory) / "sapi.wav", seconds=0.15, frequency=550.0
            )

    import vouchreel.tts as tts_module

    monkeypatch.setattr(tts_module, "SapiTtsProvider", FakeSapi)
    sapi_config = create_tts_config(
        engine="sapi", voice="Fake SAPI Voice", options={"rate": 170}
    )
    approve_script(project_path, tts=sapi_config)
    # GUI-06.3.2: a different synthesis configuration does not stale approval.
    stale = check_approval(
        project_path,
        load_project(project_path),
        load_script(script_path(project_path)),
        tts=create_tts_config(engine="sapi", voice="Other Voice"),
    )
    assert stale == {"state": "approved", "reasons": []}

    second = synthesize_project(project_path)
    assert second.generated == 1
    assert second.engine == "sapi"
    assert second.voice == "Fake SAPI Voice"
    assert second.segments[0]["engine"] == "sapi"
    assert second.segments[0]["provider_spec"] is None
    assert second.segments[0]["voice"] == "Fake SAPI Voice"
    assert second.segments[0]["settings_sha256"] == sapi_config.settings_sha256
    assert len(fake_provider.calls) == provider_calls  # provider not used for sapi
    assert sapi_calls[0] == (
        "init",
        "Fake SAPI Voice",
        {"rate": 170},
    )
    assert sapi_calls[1][0] == "synthesize"
    assert sapi_calls[1][1] == "Line A."

    third = synthesize_project(project_path)
    assert third.reused_cache == 1
    assert len(sapi_calls) == 2


def test_synthesize_mixed_uploaded_and_generated_bypasses_tts_for_uploaded(
    tmp_path, monkeypatch
):
    project_path = _project(
        tmp_path,
        [Action(action="wait", caption="One."), Action(action="scroll", caption="Two.")],
    )
    write_script(_script(["One.", "Two."]), script_path(project_path))
    upload = _write_wav(tmp_path / "uploaded.wav", seconds=0.2)
    imported = import_audio(project_path, step=1, file=upload, text="Uploaded one.")
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_mixed_provider", fake)
    _approve_provider(project_path, spec)

    first = synthesize_project(project_path)
    assert (first.generated, first.uploaded, first.reused_cache) == (1, 1, 0)
    assert [text for text, _ in fake.calls] == ["Two."]
    manifest = load_audio_manifest(audio_manifest_path(project_path))
    uploaded_entry = manifest.segments["seg-001"]
    assert uploaded_entry.source == "uploaded"
    assert uploaded_entry.status == "uploaded"
    assert uploaded_entry.audio == imported.audio
    assert uploaded_entry.audio_sha256 == imported.audio_sha256
    assert uploaded_entry.duration_s == pytest.approx(0.2, abs=0.02)
    assert uploaded_entry.engine is None
    assert uploaded_entry.synthesis_key is None
    generated_entry = manifest.segments["seg-002"]
    assert generated_entry.source == "generated"
    assert generated_entry.engine == "provider"

    second = synthesize_project(project_path)
    assert (second.generated, second.uploaded, second.reused_cache) == (0, 1, 1)
    assert len(fake.calls) == 1
    loaded = load_project(project_path)
    assert Path(loaded.workflow[0].narration or "").resolve() == (
        tmp_path / imported.audio
    ).resolve()
    assert Path(loaded.workflow[1].narration or "").resolve() == (
        tmp_path / generated_entry.audio
    ).resolve()


def test_synthesize_all_uploaded_works_without_provider_even_with_broken_tts_config(
    tmp_path, monkeypatch
):
    project_path = _project(
        tmp_path,
        [Action(action="wait", caption="One."), Action(action="scroll", caption="Two.")],
    )
    write_script(_script(["One.", "Two."]), script_path(project_path))
    upload = _write_wav(tmp_path / "uploaded.wav", seconds=0.2)
    first_upload = import_audio(project_path, step=1, file=upload, text="One.")
    second_upload = import_audio(project_path, step=2, file=upload, text="Two.")

    def forbidden(*args, **kwargs):
        raise AssertionError("TTS provider must not be resolved for uploaded audio")

    monkeypatch.setattr(narration_module, "resolve_narration_provider", forbidden)
    # No TTS configuration at all is required for an all-uploaded script.
    approve_script(project_path)
    result = synthesize_project(project_path)
    assert (result.generated, result.uploaded, result.reused_cache) == (0, 2, 0)
    assert result.engine is None
    assert result.voice is None
    manifest = load_audio_manifest(audio_manifest_path(project_path))
    assert manifest.segments["seg-001"].audio == first_upload.audio
    assert manifest.segments["seg-002"].audio == second_upload.audio
    assert all(entry.source == "uploaded" for entry in manifest.segments.values())
    loaded = load_project(project_path)
    assert Path(loaded.workflow[0].narration or "").resolve() == (
        tmp_path / first_upload.audio
    ).resolve()
    assert Path(loaded.workflow[1].narration or "").resolve() == (
        tmp_path / second_upload.audio
    ).resolve()
    assert loaded.workflow[0].caption == "One."
    assert loaded.workflow[1].caption == "Two."

    # Even a configured-but-broken TTS provider is bypassed for uploaded audio.
    _approve_provider(
        project_path, "definitely_missing_narration_provider:provider"
    )
    second = synthesize_project(project_path)
    assert second.uploaded == 2
    assert second.generated == 0
    assert second.engine == "provider"


def test_synthesize_is_deterministic_with_relative_provider_paths(tmp_path, monkeypatch):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    fake = RecordingProvider(mode="relative")
    spec = _install_provider(monkeypatch, "an2_relative_provider", fake)
    _approve_provider(project_path, spec)
    result = synthesize_project(project_path)
    entry = result.segments[0]
    assert entry["audio"].endswith(".wav")
    assert (tmp_path / entry["audio"]).is_file()
    assert probe_audio(tmp_path / entry["audio"]).duration_s > 0


@pytest.mark.parametrize(
    "mode, message",
    [
        ("empty", "empty|invalid audio"),
        ("corrupt", "invalid audio|corrupt"),
        ("directory", "did not produce an audio file"),
        ("invalid-return", "invalid path"),
        ("outside", "outside its staging directory"),
    ],
)
def test_synthesize_rejects_bad_provider_output_and_cleans_staging(
    tmp_path, monkeypatch, mode, message
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    fake = RecordingProvider(mode=mode, outside_dir=tmp_path)
    spec = _install_provider(monkeypatch, f"an2_bad_provider_{mode.replace('-', '_')}", fake)
    _approve_provider(project_path, spec)
    before = project_path.read_text(encoding="utf-8")
    with pytest.raises(NarrationError, match=message):
        synthesize_project(project_path)
    assert project_path.read_text(encoding="utf-8") == before
    assert not audio_manifest_path(project_path).exists()
    assert not (tmp_path / "narration" / ".staging").exists()
    assert not (tmp_path / "narration" / "step-01").exists()
    # The provider-owned file outside staging is neither moved nor deleted.
    outside = list(tmp_path.glob("outside-*.wav"))
    if mode == "outside":
        assert len(outside) == 1
        assert outside[0].is_file()
    else:
        assert outside == []


def test_synthesize_partial_provider_failure_leaves_all_committed_state_unchanged(
    tmp_path, monkeypatch
):
    project_path = _project(
        tmp_path,
        [Action(action="wait", caption="One."), Action(action="scroll", caption="Two.")],
    )
    write_script(_script(["One.", "Two."]), script_path(project_path))
    fake = RecordingProvider(fail_at_call=2)
    spec = _install_provider(monkeypatch, "an2_partial_provider", fake)
    _approve_provider(project_path, spec)
    before = project_path.read_text(encoding="utf-8")
    approval_before = approval_path(project_path).read_bytes()

    with pytest.raises(
        NarrationError,
        match=r"Step 2: narration synthesis failed: synthetic TTS outage",
    ):
        synthesize_project(project_path)
    assert len(fake.calls) == 2
    assert project_path.read_text(encoding="utf-8") == before
    assert approval_path(project_path).read_bytes() == approval_before
    assert not audio_manifest_path(project_path).exists()
    assert not (tmp_path / "narration" / "step-01").exists()
    assert not (tmp_path / "narration" / "step-02").exists()
    assert not (tmp_path / "narration" / ".staging").exists()


def test_synthesize_commit_failure_rolls_back_manifest_and_project_yaml(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Line one."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_commit_provider", fake)
    _approve_provider(project_path, spec)
    first = synthesize_project(project_path)
    old_manifest_text = audio_manifest_path(project_path).read_text(encoding="utf-8")
    old_project_text = project_path.read_text(encoding="utf-8")
    old_audio = tmp_path / first.segments[0]["audio"]

    # Change text so a new clip and manifest entry are required.
    changed = load_script(script_path(project_path))
    changed.segments[0].text = "Line two."
    write_script(changed, script_path(project_path))
    approve_script(project_path, tts=load_approval(approval_path(project_path)).tts)

    real_atomic_write = narration_module._atomic_write_text

    def failing_project_write(path, content):
        if Path(path).resolve() == project_path.resolve():
            raise OSError("simulated project YAML commit failure")
        return real_atomic_write(path, content)

    monkeypatch.setattr(narration_module, "_atomic_write_text", failing_project_write)
    with pytest.raises(NarrationError, match="simulated project YAML commit failure"):
        synthesize_project(project_path)

    assert project_path.read_text(encoding="utf-8") == old_project_text
    assert audio_manifest_path(project_path).read_text(encoding="utf-8") == old_manifest_text
    assert old_audio.is_file()
    assert len(fake.calls) == 2
    # The new staged clip was moved then rolled back; only the old clip remains.
    step_audio = sorted(
        path.name for path in (tmp_path / "narration" / "step-01").iterdir()
    )
    assert step_audio == [old_audio.name]
    assert not (tmp_path / "narration" / ".staging").exists()

    # Failing while writing a first manifest also restores YAML and removes files.
    fresh_dir = tmp_path / "fresh"
    fresh_project = _project(fresh_dir, [Action(action="wait", caption="Fresh.")])
    write_script(_script(["Fresh."]), script_path(fresh_project))
    fresh_fake = RecordingProvider()
    fresh_spec = _install_provider(monkeypatch, "an2_fresh_provider", fresh_fake)
    _approve_provider(fresh_project, fresh_spec)
    fresh_before = fresh_project.read_text(encoding="utf-8")
    fresh_manifest = audio_manifest_path(fresh_project)

    def failing_manifest_write(path, content):
        if Path(path).resolve() == fresh_manifest.resolve():
            raise OSError("simulated manifest commit failure")
        return real_atomic_write(path, content)

    monkeypatch.setattr(narration_module, "_atomic_write_text", failing_manifest_write)
    with pytest.raises(NarrationError, match="simulated manifest commit failure"):
        synthesize_project(fresh_project)
    assert fresh_project.read_text(encoding="utf-8") == fresh_before
    assert not fresh_manifest.exists()
    assert not (fresh_dir / "narration" / "step-01").exists()
    assert not (fresh_dir / "narration" / ".staging").exists()


def test_synthesize_action_narration_updates_only_after_success_and_preserves_files(
    tmp_path, monkeypatch
):
    project_path = _project(
        tmp_path,
        [
            Action(
                action="wait",
                caption="Caption.",
                narration="preexisting/custom.wav",
                narration_offset=1.25,
                pause=3,
                chapter="CH",
            )
        ],
    )
    custom = tmp_path / "preexisting" / "custom.wav"
    custom.parent.mkdir(parents=True)
    custom.write_bytes(b"original custom audio placeholder")
    write_script(_script(["Hello."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_preserve_provider", fake)
    _approve_provider(project_path, spec)

    result = synthesize_project(project_path)
    loaded = load_project(project_path)
    assert Path(loaded.workflow[0].narration or "").resolve() == (
        tmp_path / result.segments[0]["audio"]
    ).resolve()
    assert loaded.workflow[0].narration_offset == 1.25
    assert loaded.workflow[0].pause == 3
    assert loaded.workflow[0].chapter == "CH"
    assert loaded.workflow[0].caption == "Caption."
    assert custom.read_bytes() == b"original custom audio placeholder"


def test_synthesize_corrupt_uploaded_audio_and_corrupt_manifest_fail_cleanly(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_corrupt_manifest_provider", fake)
    _approve_provider(project_path, spec)
    manifest = audio_manifest_path(project_path)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("{broken", encoding="utf-8")
    before_project = project_path.read_text(encoding="utf-8")
    with pytest.raises(NarrationError, match="cannot read narration audio manifest"):
        synthesize_project(project_path)
    assert manifest.read_text(encoding="utf-8") == "{broken"
    assert project_path.read_text(encoding="utf-8") == before_project
    assert fake.calls == []

    # Uploaded file exists but is not decodable audio: approval's readability
    # check accepts it, then synthesis rejects the corrupt audio before commit.
    corrupt_project = _project(
        tmp_path / "corrupt-upload", [Action(action="wait", caption="Hello.")]
    )
    rel = "narration/step-01/uploaded.wav"
    corrupt_file = tmp_path / "corrupt-upload" / rel
    corrupt_file.parent.mkdir(parents=True)
    corrupt_file.write_bytes(b"not decodable audio")
    write_script(
        _script(["Hello."], uploaded_audio={1: rel}),
        script_path(corrupt_project),
    )
    approve_script(corrupt_project)
    before = corrupt_project.read_text(encoding="utf-8")
    with pytest.raises(NarrationError, match="uploaded audio is invalid"):
        synthesize_project(corrupt_project)
    assert corrupt_project.read_text(encoding="utf-8") == before
    assert not audio_manifest_path(corrupt_project).exists()

    # Removing an approved upload invalidates approval before synthesis.
    corrupt_file.unlink()
    with pytest.raises(NarrationError, match="approval is stale"):
        synthesize_project(corrupt_project)


# ---------------------------------------------------------------------------
# Audio probing
# ---------------------------------------------------------------------------


def test_audio_probe_measures_valid_wav_and_rejects_bad_files(tmp_path):
    valid = _write_wav(tmp_path / "valid.wav", seconds=0.2, rate=16000)
    probe = probe_audio(valid)
    assert probe.duration_s == pytest.approx(0.2, abs=0.02)
    assert probe.codec == "pcm_s16le"
    assert probe.sample_rate == 16000
    assert probe.channels == 1
    assert probe.size_bytes == valid.stat().st_size

    with pytest.raises(AudioProbeError, match="not found"):
        probe_audio(tmp_path / "missing.wav")
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    with pytest.raises(AudioProbeError, match="empty"):
        probe_audio(empty)
    corrupt = tmp_path / "corrupt.wav"
    corrupt.write_bytes(b"not audio")
    with pytest.raises(AudioProbeError, match="corrupt|unsupported"):
        probe_audio(corrupt)
    with pytest.raises(AudioProbeError, match="not found"):
        probe_audio(tmp_path)


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------


def test_narration_cli_help_lists_an2_commands_and_options():
    result = runner.invoke(cli.app, ["narration", "--help"])
    assert result.exit_code == 0, result.output
    for command in (
        "draft",
        "review",
        "approve",
        "import-audio",
        "synthesize",
    ):
        assert command in result.output
    result = runner.invoke(cli.app, ["narration", "approve", "--help"])
    assert result.exit_code == 0, result.output
    for option in ("--engine", "--provider", "--voice", "--option"):
        assert option in result.output
    result = runner.invoke(cli.app, ["narration", "synthesize", "--help"])
    assert result.exit_code == 0, result.output
    assert "--json" in result.output
    result = runner.invoke(cli.app, ["narration", "import-audio", "--help"])
    assert result.exit_code == 0, result.output
    for option in ("--step", "--file", "--text", "--json"):
        assert option in result.output
    # Legacy narrate command remains intact.
    result = runner.invoke(cli.app, ["narrate", "--help"])
    assert result.exit_code == 0, result.output
    assert "--provider" in result.output


def test_narration_cli_approve_synthesize_outputs_and_json(tmp_path, monkeypatch):
    project_path = _project(
        tmp_path,
        [Action(action="wait", caption="One."), Action(action="scroll", caption="Two.")],
    )
    write_script(_script(["First line.", "Second line."]), script_path(project_path))
    fake = RecordingProvider()
    spec = _install_provider(monkeypatch, "an2_cli_provider", fake)

    result = runner.invoke(
        cli.app,
        [
            "narration",
            "approve",
            str(project_path),
            "--provider",
            spec,
            "--voice",
            "CLI Voice",
            "--option",
            "rate=170",
            "--option",
            "volume=0.5",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "TTS: engine=provider" in result.output
    assert "Voice: CLI Voice" in result.output
    assert "Options: rate=170, volume=0.5" in result.output
    approval = load_approval(approval_path(project_path))
    assert approval.tts is not None
    assert approval.tts.provider_spec == spec
    assert approval.tts.voice == "CLI Voice"
    assert approval.tts.options == {"rate": 170, "volume": 0.5}

    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path)]
    )
    assert result.exit_code == 0, result.output
    assert "generated=2, uploaded=0, reused-cache=0" in result.output
    assert "Engine: provider" in result.output
    assert "Voice: CLI Voice" in result.output
    assert "source=generated status=generated" in result.output
    assert "duration=" in result.output
    assert "audio=narration/step-01/" in result.output
    assert "audio=narration/step-02/" in result.output

    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path), "--json"]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["counts"] == {
        "generated": 0,
        "uploaded": 0,
        "reused_cache": 2,
        "omitted": 0,
    }
    assert payload["engine"] == "provider"
    assert payload["voice"] == "CLI Voice"
    assert payload["manifest"] == "narration/audio.json"
    assert len(payload["segments"]) == 2
    assert all(entry["status"] == "cached" for entry in payload["segments"])
    assert all(entry["duration_s"] > 0 for entry in payload["segments"])
    assert all(entry["audio"].startswith("narration/") for entry in payload["segments"])
    assert len(fake.calls) == 2


def test_narration_cli_synthesize_reports_approval_and_validation_failures(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path)]
    )
    assert result.exit_code == 1
    assert "approval is not_approved" in result.output

    approve_script(project_path)
    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path)]
    )
    assert result.exit_code == 1
    assert "does not record an explicit TTS engine" in result.output

    result = runner.invoke(
        cli.app,
        ["narration", "approve", str(project_path), "--engine", "sapi", "--voice", "X"],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path)]
    )
    assert result.exit_code == 1
    assert "SAPI5" in result.output or "SAPI" in result.output


@pytest.mark.parametrize(
    "args, message",
    [
        (["--engine", "sapi"], "--voice"),
        (
            ["--engine", "sapi", "--voice", "V", "--provider", "m:p"],
            "cannot be combined",
        ),
        (["--engine", "provider"], "--provider"),
        (["--engine", "unknown"], "unsupported TTS engine"),
        (["--voice", "V"], "require --engine sapi"),
        (["--provider", "m:p", "--option", "broken"], "key=value"),
        (["--provider", "m:p", "--option", "=value"], "key must not be empty"),
        (
            ["--provider", "m:p", "--option", "a=1", "--option", "a=2"],
            "duplicate --option",
        ),
        (["--engine", "sapi", "--voice", "V", "--option", "rate=abc"], "invalid TTS"),
    ],
)
def test_narration_cli_approve_rejects_invalid_tts_option_combinations(
    tmp_path, args, message
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    result = runner.invoke(
        cli.app, ["narration", "approve", str(project_path), *args]
    )
    assert result.exit_code == 1
    assert message in result.output
    assert not approval_path(project_path).exists()


def test_narration_cli_import_audio_and_uploaded_synthesis_without_provider(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="wait", caption="Caption one."), Action(action="scroll", caption="Caption two.")],
    )
    write_script(_script(["One.", "Two."]), script_path(project_path))
    upload = _write_wav(tmp_path / "upload.wav", seconds=0.2)

    result = runner.invoke(
        cli.app,
        [
            "narration",
            "import-audio",
            str(project_path),
            "--step",
            "1",
            "--file",
            str(upload),
            "--text",
            "Uploaded text one.",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Imported audio for step 1 [seg-001] to narration/step-01/" in result.output
    assert "SHA-256:" in result.output
    assert "Duration: 0.200s" in result.output
    assert "Properties: pcm_s16le, 16000 Hz, 1 channel(s)" in result.output
    assert "Approval: not_approved" in result.output
    script = load_script(script_path(project_path))
    assert script.segments[0].text == "Uploaded text one."
    assert script.segments[0].provenance.kind == "uploaded_audio"

    result = runner.invoke(
        cli.app,
        ["narration", "import-audio", str(project_path), "--step", "1", "--file", str(upload), "--json"],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["step"] == 1
    assert payload["audio_sha256"] == hashlib.sha256(upload.read_bytes()).hexdigest()
    assert payload["approval"]["state"] == "not_approved"
    assert payload["properties"]["codec"] == "pcm_s16le"

    # Upload the second step so the project needs no TTS provider at all.
    result = runner.invoke(
        cli.app,
        [
            "narration",
            "import-audio",
            str(project_path),
            "--step",
            "2",
            "--file",
            str(upload),
            "--text",
            "Uploaded text two.",
        ],
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(
        cli.app, ["narration", "approve", str(project_path)]
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        cli.app, ["narration", "synthesize", str(project_path)]
    )
    assert result.exit_code == 0, result.output
    assert "generated=0, uploaded=2, reused-cache=0" in result.output
    assert "Engine: none (uploaded audio only)" in result.output
    assert "source=uploaded status=uploaded" in result.output
    loaded = load_project(project_path)
    first_audio = Path(loaded.workflow[0].narration or "")
    second_audio = Path(loaded.workflow[1].narration or "")
    assert first_audio.is_absolute()
    assert second_audio.is_absolute()
    assert first_audio.parent == (tmp_path / "narration" / "step-01").resolve()
    assert second_audio.parent == (tmp_path / "narration" / "step-02").resolve()
    assert first_audio.name.startswith("uploaded-")
    assert second_audio.name.startswith("uploaded-")
    assert loaded.workflow[0].caption == "Caption one."
    assert loaded.workflow[1].caption == "Caption two."


# ---------------------------------------------------------------------------
# Optional Windows SAPI5 adapter (mocked engines)
# ---------------------------------------------------------------------------


class FakeVoice:
    def __init__(self, id: str, name: str, languages=("en-US",), gender="Male"):
        self.id = id
        self.name = name
        self.languages = list(languages)
        self.gender = gender


class FakeSapiEngine:
    def __init__(
        self,
        *,
        voices: list[FakeVoice] | None = None,
        mode: str = "wav",
        init_error: Exception | None = None,
        run_error: Exception | None = None,
    ):
        self.voices = voices if voices is not None else [
            FakeVoice("HKEY\\Voice\\One", "Fake Voice One"),
            FakeVoice("HKEY\\Voice\\Two", "Fake Voice Two"),
        ]
        self.mode = mode
        self.init_error = init_error
        self.run_error = run_error
        self.properties: list[tuple[str, object]] = []
        self.saved: list[tuple[str, str]] = []
        self.disposed: list[str] = []

    def getProperty(self, name: str):
        if name == "voices":
            return list(self.voices)
        raise KeyError(name)

    def setProperty(self, name: str, value):
        self.properties.append((name, value))

    def save_to_file(self, text: str, filename: str):
        self.saved.append((text, filename))
        path = Path(filename)
        if self.mode == "no-file":
            return
        if self.mode == "empty":
            path.write_bytes(b"")
            return
        if self.mode == "corrupt":
            path.write_bytes(b"garbage output")
            return
        _write_wav(path, seconds=0.12, frequency=520.0)

    def runAndWait(self):
        if self.run_error is not None:
            raise self.run_error

    def stop(self):
        self.disposed.append("stop")

    def endLoop(self):
        self.disposed.append("endLoop")


def test_sapi_errors_for_platform_missing_dependency_and_invalid_settings(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SapiTtsError, match="only supported on Windows"):
        list_sapi_voices()
    with pytest.raises(SapiTtsError, match="only supported on Windows"):
        SapiTtsProvider(voice="Fake Voice")
    assert "vouchreel[tts-sapi]" in SAPI_INSTALL_HINT

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "pyttsx3", None)
    with pytest.raises(SapiTtsError, match="optional pyttsx3 dependency"):
        list_sapi_voices()
    with pytest.raises(SapiTtsError, match="vouchreel\\[tts-sapi\\]"):
        SapiTtsProvider(voice="Fake Voice")

    engine = FakeSapiEngine()
    with pytest.raises(SapiTtsError, match="explicit voice"):
        SapiTtsProvider(voice="", engine_factory=lambda: engine)
    with pytest.raises(SapiTtsError, match="unsupported SAPI5 option"):
        SapiTtsProvider(
            voice="Fake Voice One",
            options={"pitch": 1},
            engine_factory=lambda: engine,
        )
    with pytest.raises(SapiTtsError, match="rate"):
        SapiTtsProvider(
            voice="Fake Voice One",
            options={"rate": 501},
            engine_factory=lambda: engine,
        )
    with pytest.raises(SapiTtsError, match="volume"):
        SapiTtsProvider(
            voice="Fake Voice One",
            options={"volume": 1.5},
            engine_factory=lambda: engine,
        )


def test_sapi_voice_enumeration_and_selection_with_fake_engine(tmp_path):
    engines: list[FakeSapiEngine] = []

    def factory():
        engine = FakeSapiEngine()
        engines.append(engine)
        return engine

    voices = list_sapi_voices(engine_factory=factory)
    assert [voice.name for voice in voices] == ["Fake Voice One", "Fake Voice Two"]
    assert voices[0].id == "HKEY\\Voice\\One"
    assert voices[0].languages == ("en-US",)
    assert engines[0].disposed == ["stop", "endLoop"]

    engine = FakeSapiEngine()
    provider = SapiTtsProvider(
        voice="Fake Voice One",
        options={"rate": 170, "volume": 0.5},
        engine_factory=lambda: engine,
    )
    assert isinstance(provider, NarrationProvider)
    output = provider.synthesize("Hello from SAPI.", tmp_path)
    assert isinstance(output, Path)
    assert output.parent == tmp_path
    assert output.is_file()
    assert probe_audio(output).duration_s == pytest.approx(0.12, abs=0.02)
    assert engine.saved == [("Hello from SAPI.", str(output))]
    assert engine.properties == [
        ("voice", "HKEY\\Voice\\One"),
        ("rate", 170),
        ("volume", 0.5),
    ]
    assert engine.disposed == ["stop", "endLoop"]

    # Selection by exact id works; ambiguous names are rejected.
    id_engine = FakeSapiEngine()
    by_id = SapiTtsProvider(
        voice="HKEY\\Voice\\Two", engine_factory=lambda: id_engine
    )
    by_id.synthesize("By id.", tmp_path / "by-id")
    assert ("voice", "HKEY\\Voice\\Two") in id_engine.properties

    duplicate = FakeSapiEngine(
        voices=[
            FakeVoice("HKEY\\A", "Duplicate"),
            FakeVoice("HKEY\\B", "Duplicate"),
        ]
    )
    ambiguous = SapiTtsProvider(
        voice="Duplicate", engine_factory=lambda: duplicate
    )
    with pytest.raises(SapiTtsError, match="ambiguous"):
        ambiguous.synthesize("Hello.", tmp_path / "ambiguous")
    assert duplicate.disposed == ["stop", "endLoop"]

    missing_engine = FakeSapiEngine()
    missing = SapiTtsProvider(
        voice="Not Installed", engine_factory=lambda: missing_engine
    )
    with pytest.raises(SapiTtsError, match="was not found.*available SAPI5 voices"):
        missing.synthesize("Hello.", tmp_path / "missing")
    assert missing_engine.disposed == ["stop", "endLoop"]
    assert not (tmp_path / "missing").exists() or not list(
        (tmp_path / "missing").glob("*.wav")
    )


@pytest.mark.parametrize(
    "mode, error_text",
    [
        ("no-file", "did not produce"),
        ("empty", "empty audio"),
        ("corrupt", "invalid or undecodable"),
    ],
)
def test_sapi_provider_rejects_bad_output_and_cleans_partial_file(
    tmp_path, mode, error_text
):
    engine = FakeSapiEngine(mode=mode)
    provider = SapiTtsProvider(
        voice="Fake Voice One", engine_factory=lambda: engine
    )
    with pytest.raises(SapiTtsError, match=error_text):
        provider.synthesize("Hello.", tmp_path)
    assert not list(tmp_path.glob("*.wav"))
    assert engine.disposed == ["stop", "endLoop"]


def test_sapi_provider_handles_run_errors_and_empty_text(tmp_path):
    engine = FakeSapiEngine(run_error=RuntimeError("COM failure"))
    provider = SapiTtsProvider(
        voice="Fake Voice One", engine_factory=lambda: engine
    )
    with pytest.raises(SapiTtsError, match="synthesis failed: COM failure"):
        provider.synthesize("Hello.", tmp_path)
    assert not list(tmp_path.glob("*.wav"))
    assert engine.disposed == ["stop", "endLoop"]
    with pytest.raises(SapiTtsError, match="empty narration text"):
        provider.synthesize("   ", tmp_path)


def test_sapi_unavailable_fails_approved_synthesis_without_fallback(
    tmp_path, monkeypatch
):
    import vouchreel.tts as tts_module

    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    approve_script(
        project_path,
        tts=create_tts_config(engine="sapi", voice="Fake Voice"),
    )

    def unavailable():
        raise SapiTtsError("Windows SAPI5 TTS requires the optional pyttsx3 dependency.")

    monkeypatch.setattr(tts_module, "_load_pyttsx3", unavailable)
    before = project_path.read_text(encoding="utf-8")
    with pytest.raises(
        NarrationError,
        match="approved Windows SAPI5 engine is unavailable.*pyttsx3",
    ):
        synthesize_project(project_path)
    assert project_path.read_text(encoding="utf-8") == before
    assert not audio_manifest_path(project_path).exists()
    assert not (tmp_path / "narration" / ".staging").exists()

    # All-uploaded audio succeeds with an approved SAPI config without loading SAPI.
    upload = _write_wav(tmp_path / "upload.wav", seconds=0.15)
    import_audio(project_path, step=1, file=upload)
    approve_script(
        project_path,
        tts=create_tts_config(engine="sapi", voice="Fake Voice"),
    )
    result = synthesize_project(project_path)
    assert result.uploaded == 1
    assert result.generated == 0


# ---------------------------------------------------------------------------
# Doctor optional TTS diagnostics
# ---------------------------------------------------------------------------


def test_doctor_tts_diagnostics_are_warnings_only_and_non_blocking(
    tmp_path, monkeypatch
):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    project = load_project(project_path)

    monkeypatch.setattr(sys, "platform", "linux")
    diagnostics = tts_diagnostics(project_path)
    assert [item.status for item in diagnostics] == [WARNING]
    assert diagnostics[0].name == "Optional SAPI5 TTS"
    assert "only supported on Windows" in diagnostics[0].message
    assert "No fallback TTS engine" in diagnostics[0].remediation

    # Existing run_checks(project) contract is unchanged (no extra TTS check).
    monkeypatch.setattr(
        doctor_module,
        "ffmpeg_checks",
        lambda: [doctor_module.Diagnostic(PASS, "FFmpeg", "ready")],
    )
    monkeypatch.setattr(
        doctor_module,
        "browser_diagnostic",
        lambda config: doctor_module.Diagnostic(PASS, "Browser", "ready"),
    )
    monkeypatch.setattr(
        doctor_module,
        "font_diagnostic",
        lambda config: doctor_module.Diagnostic(WARNING, "Font", "fallback", "fix"),
    )
    plain = run_checks(project)
    assert [item.status for item in plain] == [PASS, PASS, WARNING]
    assert [item.name for item in plain] == ["FFmpeg", "Browser", "Font"]

    with_path = run_checks(project, project_path=project_path)
    assert [item.name for item in with_path] == [
        "FFmpeg",
        "Browser",
        "Font",
        "Optional SAPI5 TTS",
    ]
    assert all(item.status != FAIL for item in with_path)


def test_doctor_tts_diagnostics_ready_missing_voice_and_missing_dependency(
    tmp_path, monkeypatch
):
    import vouchreel.tts as tts_module

    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    write_script(_script(["Hello."]), script_path(project_path))
    approve_script(
        project_path,
        tts=create_tts_config(engine="sapi", voice="Installed Voice"),
    )
    monkeypatch.setattr(sys, "platform", "win32")

    monkeypatch.setattr(
        tts_module,
        "list_sapi_voices",
        lambda: [SapiVoice(id="HKEY\\Installed", name="Installed Voice")],
    )
    diagnostics = tts_diagnostics(project_path)
    assert len(diagnostics) == 1
    assert diagnostics[0].status == PASS
    assert "Windows SAPI5 TTS ready" in diagnostics[0].message
    assert "Installed Voice" in diagnostics[0].message

    approve_script(
        project_path,
        tts=create_tts_config(engine="sapi", voice="Missing Voice"),
    )
    diagnostics = tts_diagnostics(project_path)
    assert diagnostics[0].status == WARNING
    assert "not installed" in diagnostics[0].message
    assert "Missing Voice" in diagnostics[0].message
    assert "No fallback voice" in diagnostics[0].remediation

    monkeypatch.setattr(
        tts_module,
        "list_sapi_voices",
        lambda: (_ for _ in ()).throw(SapiTtsError("pyttsx3 missing")),
    )
    diagnostics = tts_diagnostics(project_path)
    assert diagnostics[0].status == WARNING
    assert "pyttsx3 missing" in diagnostics[0].message
    assert "vouchreel[tts-sapi]" in diagnostics[0].remediation

    monkeypatch.setattr(tts_module, "list_sapi_voices", lambda: [])
    diagnostics = tts_diagnostics(project_path)
    assert diagnostics[0].status == WARNING
    assert "no Windows SAPI5 voices" in diagnostics[0].message


def test_doctor_cli_does_not_fail_on_tts_warning(tmp_path, monkeypatch):
    project_path = _project(tmp_path, [Action(action="wait", caption="Hello.")])
    monkeypatch.setattr(
        doctor_module,
        "ffmpeg_checks",
        lambda: [doctor_module.Diagnostic(PASS, "FFmpeg", "ready")],
    )
    monkeypatch.setattr(
        doctor_module,
        "browser_diagnostic",
        lambda config: doctor_module.Diagnostic(PASS, "Browser", "ready"),
    )
    monkeypatch.setattr(
        doctor_module,
        "font_diagnostic",
        lambda config: doctor_module.Diagnostic(PASS, "Font", "ready"),
    )
    monkeypatch.setattr(
        doctor_module,
        "tts_diagnostics",
        lambda project=None: [
            doctor_module.Diagnostic(
                WARNING,
                "Optional SAPI5 TTS",
                "SAPI5 unavailable.",
                "Optional: install vouchreel[tts-sapi].",
            )
        ],
    )
    result = runner.invoke(cli.app, ["doctor", "--project", str(project_path)])
    assert result.exit_code == 0, result.output
    assert "[WARNING] Optional SAPI5 TTS: SAPI5 unavailable." in result.output
    assert "vouchreel[tts-sapi]" in result.output
