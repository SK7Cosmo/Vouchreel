"""Tests for M2.7 Slice 6: recorder metadata and optional narration synthesis."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import vouchreel.cli as cli
from vouchreel.audio import plan_audio
from vouchreel.candidates import (
    CLICK,
    CandidateStep,
    CandidateWorkflow,
    ProjectMetadata,
    aggregate_events,
    candidate_workflow_to_project,
    to_action,
)
from vouchreel.config import (
    Action,
    Annotation,
    CaptionCue,
    Card,
    Project,
    dump_project,
    load_project,
    save_project,
)
from vouchreel.events import Event
from vouchreel.interfaces import NarrationProvider
from vouchreel.narration import (
    DEFAULT_NARRATION_DIRECTORY,
    NarrationError,
    load_narration_provider,
    narrate_project,
    narration_text,
)
from vouchreel.render import export_subtitles


runner = CliRunner()


class FakeProvider:
    """Mock NarrationProvider that writes a small deterministic file."""

    def __init__(self, fail_at_call: int | None = None):
        self.calls: list[tuple[str, Path]] = []
        self.fail_at_call = fail_at_call

    def synthesize(self, text: str, directory: Path) -> Path:
        self.calls.append((text, directory))
        if self.fail_at_call is not None and len(self.calls) == self.fail_at_call:
            raise RuntimeError("synthetic TTS outage")
        output = directory / "voice.wav"
        output.write_bytes(text.encode("utf-8"))
        return output


def _project_yaml(tmp_path: Path, workflow: list[dict], *, extra: str = "") -> Path:
    lines = [
        "url: https://example.com/",
        "opening:",
        "  title: Open",
        "  subtitle: Opening card.",
        "closing:",
        "  title: Close",
        "  subtitle: Closing card.",
        "workflow:",
    ]
    for action in workflow:
        first = True
        for key, value in action.items():
            prefix = "  - " if first else "    "
            if isinstance(value, list):
                lines.append(f"{prefix}{key}:")
                for item in value:
                    lines.append(f"      - {json.dumps(item)}")
            else:
                rendered = "null" if value is None else value
                lines.append(f"{prefix}{key}: {rendered}")
            first = False
    if extra:
        lines.append(extra)
    path = tmp_path / "project.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _metadata(url: str = "https://example.com/") -> ProjectMetadata:
    return ProjectMetadata(
        url=url,
        opening_title="Open",
        opening_subtitle="Opening card.",
        closing_title="Close",
        closing_subtitle="Closing card.",
    )


# ---------------------------------------------------------------------------
# Narration provider protocol
# ---------------------------------------------------------------------------


def test_narration_provider_protocol_conformance(tmp_path):
    provider = FakeProvider()
    assert isinstance(provider, NarrationProvider)
    result = provider.synthesize("Hello", tmp_path)
    assert isinstance(result, Path)
    assert result.read_text(encoding="utf-8") == "Hello"


def test_narration_provider_rejects_non_conforming_object():
    class Broken:
        def speak(self, text, directory):
            return directory / "x.wav"

    assert not isinstance(Broken(), NarrationProvider)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def test_narration_text_prefers_chronological_cues_then_caption():
    action = Action(
        action="wait",
        caption="Fallback caption",
        cues=[
            CaptionCue(text="Second", start=2.0, end=3.0),
            CaptionCue(text="First", start=0.5, end=1.5),
        ],
    )
    assert narration_text(action) == "First Second"
    assert narration_text(Action(action="wait", caption="  Spoken line  ")) == "Spoken line"
    assert narration_text(Action(action="wait")) == ""


def test_successful_synthesis_returns_path_and_updates_yaml(tmp_path):
    project_path = _project_yaml(tmp_path, [
        {"action": "click", "selector": "\"#save\"", "caption": "Save this item."},
    ])
    provider = FakeProvider()

    generated = narrate_project(project_path, provider)

    expected = tmp_path / DEFAULT_NARRATION_DIRECTORY / "step-01" / "voice.wav"
    assert generated == [expected]
    assert expected.read_text(encoding="utf-8") == "Save this item."
    assert provider.calls == [("Save this item.", expected.parent)]
    loaded = load_project(project_path)
    assert loaded.workflow[0].narration == str(expected)
    # YAML stores a project-relative generated path.
    raw_text = project_path.read_text(encoding="utf-8")
    assert "narration: narration/step-01/voice.wav" in raw_text


def test_multiple_narration_actions_and_existing_path_preserved(tmp_path):
    existing = tmp_path / "recorded" / "existing.wav"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"already-recorded")
    project_path = _project_yaml(tmp_path, [
        {
            "action": "click",
            "selector": "\"#one\"",
            "caption": "Existing path stays.",
            "narration": "recorded/existing.wav",
            "narration_offset": 0.5,
        },
        {
            "action": "click",
            "selector": "\"#two\"",
            "cues": [
                {"text": "First cue.", "start": 0.0, "end": 1.0},
                {"text": "Second cue.", "start": 1.2, "end": 2.0},
            ],
        },
        {"action": "wait", "caption": "Third line."},
        {"action": "hover", "selector": "\"#skip\"", "chapter": "No copy"},
    ])
    provider = FakeProvider()

    generated = narrate_project(project_path, provider)

    assert generated == [
        tmp_path / "narration" / "step-02" / "voice.wav",
        tmp_path / "narration" / "step-03" / "voice.wav",
    ]
    assert [call[0] for call in provider.calls] == [
        "First cue. Second cue.", "Third line."
    ]
    assert generated[0].parent != generated[1].parent
    raw_text = project_path.read_text(encoding="utf-8")
    # Existing relative narration path was untouched textually and provider
    # was not called for it.
    assert "narration: recorded/existing.wav" in raw_text
    assert "narration_offset: 0.5" in raw_text
    assert "narration: narration/step-02/voice.wav" in raw_text
    assert "narration: narration/step-03/voice.wav" in raw_text
    loaded = load_project(project_path)
    assert loaded.workflow[0].narration == str(existing)
    assert loaded.workflow[1].narration == str(generated[0])
    assert loaded.workflow[2].narration == str(generated[1])
    assert loaded.workflow[3].narration is None


def test_missing_provider_fails_clearly_without_touching_yaml(tmp_path):
    project_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "Needs narration."},
    ])
    before = project_path.read_text(encoding="utf-8")
    with pytest.raises(NarrationError, match="No narration provider"):
        narrate_project(project_path, None)
    assert project_path.read_text(encoding="utf-8") == before


def test_provider_failure_leaves_yaml_unchanged(tmp_path):
    project_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "First."},
        {"action": "wait", "caption": "Second."},
    ])
    before = project_path.read_text(encoding="utf-8")
    provider = FakeProvider(fail_at_call=2)
    with pytest.raises(NarrationError, match="Step 2: narration synthesis failed"):
        narrate_project(project_path, provider)
    assert len(provider.calls) == 2
    assert project_path.read_text(encoding="utf-8") == before


def test_provider_returning_missing_file_fails_clearly(tmp_path):
    class MissingFileProvider:
        def synthesize(self, text: str, directory: Path) -> Path:
            return directory / "never-created.wav"

    project_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "Said but not written."},
    ])
    before = project_path.read_text(encoding="utf-8")
    with pytest.raises(NarrationError, match="did not produce an audio file"):
        narrate_project(project_path, MissingFileProvider())
    assert project_path.read_text(encoding="utf-8") == before


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_narrate_cli_requires_explicit_provider(tmp_path):
    project_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "Needs narration."},
    ])
    result = runner.invoke(cli.app, ["narrate", str(project_path)])
    assert result.exit_code == 1
    assert "No narration provider was supplied" in result.output


def test_narrate_cli_loads_provider_and_reports_failure(tmp_path, monkeypatch):
    module_name = "fake_vouchreel_provider"
    (tmp_path / f"{module_name}.py").write_text(
        "from pathlib import Path\n"
        "class Provider:\n"
        "    def synthesize(self, text, directory):\n"
        "        path = Path(directory) / 'voice.wav'\n"
        "        path.write_bytes(text.encode())\n"
        "        return path\n"
        "provider = Provider()\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    project_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "Hello CLI."},
    ])
    result = runner.invoke(cli.app, [
        "narrate", str(project_path), "--provider", f"{module_name}:provider",
    ])
    assert result.exit_code == 0, result.output
    assert "Synthesized 1 narration file" in result.output
    loaded = load_project(project_path)
    assert loaded.workflow[0].narration == str(
        tmp_path / "narration" / "step-01" / "voice.wav"
    )

    (tmp_path / f"{module_name}_bad.py").write_text(
        "class Provider:\n"
        "    def synthesize(self, text, directory):\n"
        "        raise RuntimeError('provider exploded')\n"
        "provider = Provider()\n",
        encoding="utf-8",
    )
    failing_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "Will fail."},
    ])
    failing_path.write_text(
        failing_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    result = runner.invoke(cli.app, [
        "narrate", str(failing_path),
        "--provider", f"{module_name}_bad:provider",
    ])
    assert result.exit_code == 1
    assert "provider exploded" in result.output


def test_load_narration_provider_supports_class_and_rejects_unknown():
    with pytest.raises(NarrationError, match="cannot import"):
        load_narration_provider("definitely_missing_module:provider")


# ---------------------------------------------------------------------------
# Recorder/candidate metadata propagation
# ---------------------------------------------------------------------------


def test_candidate_metadata_propagates_to_project_and_yaml_round_trip(tmp_path):
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"audio")
    step = CandidateStep(
        id="a",
        action=CLICK,
        selector="#btn",
        caption="Click the button.",
        chapter="ACTION",
        cues=[{"text": "Cue one", "start": 0.0, "end": 1.0}],
        annotations=[Annotation(text="Callout", placement="right", start=0.2)],
        narration=str(voice),
        narration_offset=0.75,
    )
    workflow = CandidateWorkflow(session_id="s", steps=[step])

    # Candidate dictionaries remain JSON-friendly for nested config models.
    payload = workflow.to_dict()
    assert payload["steps"][0]["cues"][0]["text"] == "Cue one"
    assert payload["steps"][0]["annotations"][0]["text"] == "Callout"
    json.dumps(payload)

    project = candidate_workflow_to_project(workflow, _metadata())
    action = project.workflow[0]
    assert action.caption == "Click the button."
    assert action.chapter == "ACTION"
    assert action.cues == [CaptionCue(text="Cue one", start=0.0, end=1.0)]
    assert action.annotations == [
        Annotation(text="Callout", placement="right", start=0.2)
    ]
    assert action.narration == str(voice)
    assert action.narration_offset == 0.75

    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project


def test_recorder_conversion_defaults_unchanged_without_metadata(tmp_path):
    steps = aggregate_events(
        [Event("interaction_clicked", 1.0, None,
               {"session": "s", "selector": "#save", "tag": "button"})],
        session_id="s",
    ).list_steps()
    step = steps[0]
    assert (step.caption, step.chapter, step.cues, step.annotations,
            step.narration, step.narration_offset) == ("", "", [], [], None, 0)
    assert step.confidence == "strong"
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), _metadata()
    )
    action = project.workflow[0]
    assert action.caption == ""
    assert action.cues == []
    assert action.annotations == []
    assert action.narration is None
    assert action.narration_offset == 0

    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project
    assert "annotations: []" in path.read_text(encoding="utf-8")


def test_event_metadata_is_preserved_without_affecting_classification():
    event = Event(
        "interaction_clicked",
        1.0,
        None,
        {
            "session": "s",
            "selector": "#save",
            "tag": "button",
            "caption": "Save it.",
            "chapter": "SAVE",
            "cues": [{"text": "Click save", "start": 0.0, "end": 1.0}],
            "annotations": [{"text": "Note", "placement": "below"}],
            "narration": "narration/step-01/voice.wav",
            "narration_offset": 0.25,
        },
    )
    step = aggregate_events([event], session_id="s").list_steps()[0]
    assert step.confidence == "strong"
    assert step.reasons == []
    action = to_action(step)
    assert action.caption == "Save it."
    assert action.chapter == "SAVE"
    assert action.cues[0].text == "Click save"
    assert action.annotations[0].text == "Note"
    assert action.narration == "narration/step-01/voice.wav"
    assert action.narration_offset == 0.25


def test_invalid_candidate_metadata_is_rejected_at_conversion():
    step = CandidateStep(
        id="a",
        action=CLICK,
        selector="#btn",
        annotations=[{"text": ""}],
    )
    with pytest.raises(ValueError):
        to_action(step)


# ---------------------------------------------------------------------------
# No-provider projects and existing CLI contracts
# ---------------------------------------------------------------------------


def test_no_provider_project_rendering_planning_remains_provider_free(tmp_path):
    project_path = _project_yaml(tmp_path, [
        {"action": "wait", "caption": "Caption only.", "chapter": "ONE"},
        {"action": "wait", "cues": [{"text": "Cue copy.", "start": 0.0, "end": 1.0}]},
    ])
    project = load_project(project_path)
    # Planning and subtitle export never invoke narration synthesis.
    plan = plan_audio(project, [type("S", (), {"start": 0.0, "end": 2.0})()], 2.0)
    assert plan.cues == []
    out = tmp_path / "out"
    out.mkdir()
    export_subtitles(project, [], out)
    assert "Caption only." not in (out / "walkthrough.srt").read_text(encoding="utf-8")
    assert project.workflow[0].narration is None


def test_existing_cli_commands_remain_available():
    result = runner.invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    for command in ("record", "inspect", "generate", "render", "narrate"):
        assert command in result.output
