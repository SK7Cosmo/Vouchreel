from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from vouchreel.config import Action, Card, Project, dump_project, load_project
from vouchreel.narration_script import (
    DISPOSITION_OMITTED,
    NarrationScript,
    ScriptSegment,
    approve_script,
    check_approval,
    dump_script,
    effective_audio_mode,
    load_script,
    script_path,
    script_speech_sha256,
    write_script,
)


def _segment_dict(**overrides):
    base = {
        "id": "seg-001",
        "step": 1,
        "text": "Hello.",
        "status": "ready",
        "overflow": "block",
        "provenance": {"kind": "user", "generator": "test"},
    }
    base.update(overrides)
    return base


def _script_dict(segments):
    return {"schema_version": 1, "segments": segments}


def _project_path(tmp_path: Path) -> Path:
    project = Project(
        url="https://example.com/",
        opening=Card(title="Open", subtitle="Opening."),
        closing=Card(title="Close", subtitle="Closing."),
        workflow=[Action(action="wait")],
    )
    path = tmp_path / "project.yaml"
    path.write_text(dump_project(project), encoding="utf-8")
    return path


def test_effective_audio_mode_infers_legacy_signals():
    generated = ScriptSegment(step=1, text="Hello.")
    assert effective_audio_mode(generated) == "generated"

    omitted = ScriptSegment(
        step=1,
        text="Hello.",
        disposition=DISPOSITION_OMITTED,
        omission_reason="other",
    )
    assert effective_audio_mode(omitted) == "omitted"

    imported = ScriptSegment(
        step=1,
        text="Hello.",
        uploaded_audio="narration/step-01/a.wav",
        provenance={"kind": "uploaded_audio", "generator": "test"},
    )
    assert effective_audio_mode(imported) == "imported"


def test_explicit_audio_modes_are_consistent():
    generated = ScriptSegment(step=1, text="Hello.", audio_mode="generated")
    assert effective_audio_mode(generated) == "generated"

    imported = ScriptSegment(
        step=1,
        text="Hello.",
        audio_mode="imported",
        uploaded_audio="narration/step-01/a.wav",
        provenance={"kind": "uploaded_audio", "generator": "test"},
    )
    assert effective_audio_mode(imported) == "imported"

    omitted = ScriptSegment(
        step=1,
        text="Hello.",
        audio_mode="omitted",
        disposition=DISPOSITION_OMITTED,
        omission_reason="other",
    )
    assert effective_audio_mode(omitted) == "omitted"


def test_contradictory_audio_mode_combinations_are_rejected():
    cases = [
        dict(audio_mode="omitted"),
        dict(
            audio_mode="omitted",
            disposition=DISPOSITION_OMITTED,
            uploaded_audio="narration/step-01/a.wav",
            provenance={"kind": "uploaded_audio", "generator": "test"},
        ),
        dict(audio_mode="imported"),
        dict(
            audio_mode="imported",
            disposition=DISPOSITION_OMITTED,
            uploaded_audio="narration/step-01/a.wav",
            provenance={"kind": "uploaded_audio", "generator": "test"},
        ),
        dict(
            audio_mode="generated",
            uploaded_audio="narration/step-01/a.wav",
            provenance={"kind": "uploaded_audio", "generator": "test"},
        ),
        dict(
            audio_mode="generated",
            disposition=DISPOSITION_OMITTED,
            omission_reason="other",
        ),
    ]
    for overrides in cases:
        with pytest.raises(ValidationError):
            ScriptSegment(step=1, text="Hello.", **overrides)


def test_legacy_yaml_round_trip_omits_audio_mode(tmp_path):
    data = _script_dict([_segment_dict()])
    script = NarrationScript.model_validate(data)
    text = dump_script(script)
    assert "audio_mode" not in text

    path = tmp_path / "script.yaml"
    path.write_text(text, encoding="utf-8")
    loaded = load_script(path)
    assert loaded.segments[0].audio_mode is None


def test_explicit_audio_mode_survives_round_trip(tmp_path):
    data = _script_dict([_segment_dict(audio_mode="generated")])
    text = dump_script(NarrationScript.model_validate(data))
    assert "audio_mode: generated" in text

    path = tmp_path / "script.yaml"
    path.write_text(text, encoding="utf-8")
    loaded = load_script(path)
    assert loaded.segments[0].audio_mode == "generated"


def test_explicit_audio_mode_participates_in_script_speech_hash():
    base = _segment_dict()
    script_a = NarrationScript.model_validate(_script_dict([base]))
    script_b = NarrationScript.model_validate(
        _script_dict([_segment_dict(audio_mode="generated")])
    )
    hash_a = script_speech_sha256(script_a, Path("."))
    hash_b = script_speech_sha256(script_b, Path("."))
    assert hash_a != hash_b


def _approved_script_path(tmp_path: Path) -> Path:
    project_path = _project_path(tmp_path)
    data = _script_dict([_segment_dict()])
    script = NarrationScript.model_validate(data)
    path = script_path(project_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_script(script, path)
    approve_script(project_path)
    return project_path


def test_explicit_audio_mode_invalidates_approval(tmp_path):
    project_path = _approved_script_path(tmp_path)
    project = load_project(project_path)
    script = load_script(script_path(project_path))
    result = check_approval(project_path, project, script)
    assert result["state"] == "approved"

    for segment in script.segments:
        segment.audio_mode = "generated"
    write_script(script, script_path(project_path))

    script2 = load_script(script_path(project_path))
    result2 = check_approval(project_path, load_project(project_path), script2)
    assert result2["state"] == "stale"


def test_existing_omission_and_inference_behaviour_are_preserved():
    omitted = ScriptSegment(
        step=1,
        text="",
        status="ready",
        disposition=DISPOSITION_OMITTED,
        omission_reason="other",
    )
    assert effective_audio_mode(omitted) == "omitted"
    # Omitted segments remain complete (status ready, no review reasons).
    assert omitted.status == "ready"
    assert omitted.review_reasons == []

    imported = ScriptSegment(
        step=1,
        text="Hello.",
        uploaded_audio="narration/step-01/a.wav",
        provenance={"kind": "uploaded_audio", "generator": "test"},
    )
    assert effective_audio_mode(imported) == "imported"
