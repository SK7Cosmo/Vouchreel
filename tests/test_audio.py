"""Unit tests for M2.7 Slice 1: audio configuration and pure audio planning."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from vouchreel.audio import AudioCue, AudioPlan, plan_audio
from vouchreel.config import Action, AudioOptions, Card, Project, load_project


def make_project(workflow, audio=None, opening_duration=5.0):
    return Project(
        url="file:///fixture/index.html",
        opening=Card(title="Open", subtitle="Open", duration=opening_duration),
        closing=Card(title="Close", subtitle="Close"),
        audio=audio or AudioOptions(),
        workflow=workflow,
    )


def scene(start, end):
    return SimpleNamespace(start=start, end=end)


def audio_file(tmp_path, name):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not-real-audio")
    return str(path)


# 1. AudioOptions defaults ---------------------------------------------------

def test_audio_options_defaults():
    options = AudioOptions()
    assert options.background is None
    assert options.background_volume == 0.15
    assert options.narration_volume == 1.0


def test_project_audio_defaults_are_independent():
    first = make_project([Action(action="wait")])
    second = make_project([Action(action="wait")])
    first.audio.background_volume = 0.5
    assert second.audio.background_volume == 0.15


# 2. Volume validation ------------------------------------------------------

def test_volume_validation_accepts_bounds_and_rejects_out_of_range():
    assert AudioOptions(background_volume=0, narration_volume=0).narration_volume == 0
    assert AudioOptions(background_volume=1, narration_volume=1).background_volume == 1
    for field in ("background_volume", "narration_volume"):
        with pytest.raises(ValidationError):
            AudioOptions(**{field: -0.01})
        with pytest.raises(ValidationError):
            AudioOptions(**{field: 1.01})


# 3. Narration offset validation -------------------------------------------

def test_narration_offset_validation():
    assert Action(action="wait").narration is None
    assert Action(action="wait").narration_offset == 0
    assert Action(action="wait", narration_offset=0).narration_offset == 0
    assert Action(action="wait", narration_offset=30).narration_offset == 30
    with pytest.raises(ValidationError):
        Action(action="wait", narration_offset=-0.1)
    with pytest.raises(ValidationError):
        Action(action="wait", narration_offset=30.1)


# 4. Existing YAML compatibility -------------------------------------------

def test_existing_yaml_loads_with_audio_defaults():
    project = load_project(Path("examples/workflow.yaml"))
    assert project.audio == AudioOptions()
    assert all(step.narration is None for step in project.workflow)
    assert all(step.narration_offset == 0 for step in project.workflow)


def test_audio_fields_load_from_yaml(tmp_path):
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "intro.wav").write_bytes(b"x")
    (tmp_path / "music.mp3").write_bytes(b"x")
    path = tmp_path / "project.yaml"
    path.write_text(
        """url: https://example.com
audio:
  background: music.mp3
  background_volume: 0.25
  narration_volume: 0.8
opening:
  title: Open
  subtitle: Open
closing:
  title: Close
  subtitle: Close
workflow:
  - action: wait
    narration: voice/intro.wav
    narration_offset: 1.5
    assertions:
      - kind: visible
        selector: body
""",
        encoding="utf-8",
    )
    project = load_project(path)
    assert project.audio.background == str(tmp_path / "music.mp3")
    assert project.audio.background_volume == 0.25
    assert project.audio.narration_volume == 0.8
    assert project.workflow[0].narration == str(tmp_path / "voice" / "intro.wav")
    assert project.workflow[0].narration_offset == 1.5


# 5. Relative narration path resolution ------------------------------------

def test_relative_narration_path_resolves_against_yaml_directory(tmp_path):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "step.wav").write_bytes(b"x")
    path = tmp_path / "project.yaml"
    path.write_text(
        """url: https://example.com
opening: {title: Open, subtitle: Open}
closing: {title: Close, subtitle: Close}
workflow:
  - action: wait
    narration: audio/step.wav
""",
        encoding="utf-8",
    )
    project = load_project(path)
    assert project.workflow[0].narration == str(tmp_path / "audio" / "step.wav")


def test_absolute_narration_path_is_preserved(tmp_path):
    asset = audio_file(tmp_path, "absolute.wav")
    path = tmp_path / "project.yaml"
    path.write_text(
        f"""url: https://example.com
opening: {{title: Open, subtitle: Open}}
closing: {{title: Close, subtitle: Close}}
workflow:
  - action: wait
    narration: {asset}
""",
        encoding="utf-8",
    )
    assert load_project(path).workflow[0].narration == asset


def test_existing_url_and_font_resolution_is_preserved(tmp_path):
    (tmp_path / "sample.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "font.ttf").write_bytes(b"x")
    path = tmp_path / "project.yaml"
    path.write_text(
        """url: sample.html
branding:
  font_file: font.ttf
opening: {title: Open, subtitle: Open}
closing: {title: Close, subtitle: Close}
workflow:
  - action: wait
""",
        encoding="utf-8",
    )
    project = load_project(path)
    assert project.url == (tmp_path / "sample.html").resolve().as_uri()
    assert project.branding.font_file == str(tmp_path / "font.ttf")


# 6. Relative background path resolution -----------------------------------

def test_relative_background_path_resolves_against_yaml_directory(tmp_path):
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "bed.mp3").write_bytes(b"x")
    path = tmp_path / "project.yaml"
    path.write_text(
        """url: https://example.com
audio:
  background: media/bed.mp3
opening: {title: Open, subtitle: Open}
closing: {title: Close, subtitle: Close}
workflow:
  - action: wait
""",
        encoding="utf-8",
    )
    project = load_project(path)
    assert project.audio.background == str(tmp_path / "media" / "bed.mp3")


# 7. Absolute narration start time -----------------------------------------

def test_narration_start_time_uses_opening_scene_and_offset(tmp_path):
    asset = audio_file(tmp_path, "n.wav")
    project = make_project(
        [Action(action="wait", narration=asset, narration_offset=1.25)],
        opening_duration=5.0,
    )
    plan = plan_audio(project, [scene(10.0, 14.0)], opening_duration=5.0)
    assert isinstance(plan, AudioPlan)
    assert plan.cues == [AudioCue("narration", asset, 16.25, 1.0)]
    assert plan.warnings == []


# 8. Opening-card offset ----------------------------------------------------

def test_opening_card_offset_applied_only_to_audio_plan(tmp_path):
    asset = audio_file(tmp_path, "n.wav")
    project = make_project([Action(action="wait", narration=asset)])
    scenes = [scene(2.0, 6.0)]
    plan = plan_audio(project, scenes, opening_duration=7.5)
    assert plan.cues[0].start == 9.5
    assert (scenes[0].start, scenes[0].end) == (2.0, 6.0)


def test_audio_volume_comes_from_project_options(tmp_path):
    asset = audio_file(tmp_path, "n.wav")
    project = make_project(
        [Action(action="wait", narration=asset)],
        audio=AudioOptions(narration_volume=0.6),
    )
    plan = plan_audio(project, [scene(0.0, 4.0)], opening_duration=0.0)
    assert plan.cues[0].volume == 0.6


# 9. Multiple narration cues ------------------------------------------------

def test_multiple_narration_cues_are_planned_in_scene_order(tmp_path):
    first = audio_file(tmp_path, "one.wav")
    second = audio_file(tmp_path, "two.wav")
    project = make_project([
        Action(action="wait", narration=first),
        Action(action="wait"),
        Action(action="wait", narration=second, narration_offset=0.5),
    ])
    plan = plan_audio(
        project,
        [scene(1.0, 3.0), scene(4.0, 6.0), scene(8.0, 11.0)],
        opening_duration=5.0,
    )
    assert [(cue.path, cue.start) for cue in plan.cues] == [
        (first, 6.0),
        (second, 13.5),
    ]
    assert plan.warnings == []


def test_cue_ordering_is_deterministic_and_breaks_start_ties(tmp_path):
    asset = audio_file(tmp_path, "n.wav")
    music = audio_file(tmp_path, "m.mp3")
    project = make_project(
        [Action(action="wait", narration=asset)],
        audio=AudioOptions(background=music),
    )
    plan = plan_audio(project, [scene(0.0, 3.0)], opening_duration=5.0)
    assert [cue.kind for cue in plan.cues] == ["background", "narration"]
    assert plan == plan_audio(project, [scene(0.0, 3.0)], opening_duration=5.0)
    tied = plan_audio(project, [scene(0.0, 3.0)], opening_duration=0.0)
    assert [cue.kind for cue in tied.cues] == ["narration", "background"]


# 10. Background audio planning --------------------------------------------

def test_background_audio_starts_at_full_video_origin(tmp_path):
    music = audio_file(tmp_path, "music.mp3")
    project = make_project(
        [Action(action="wait")],
        audio=AudioOptions(background=music, background_volume=0.3),
    )
    plan = plan_audio(project, [scene(2.0, 5.0)], opening_duration=4.0)
    assert plan.cues == [AudioCue("background", music, 0.0, 0.3)]
    assert plan.warnings == []


# 11. Missing audio warnings -----------------------------------------------

def test_missing_narration_and_background_produce_warnings(tmp_path):
    missing_narration = str(tmp_path / "missing.wav")
    missing_background = str(tmp_path / "missing.mp3")
    project = make_project(
        [Action(action="wait", narration=missing_narration)],
        audio=AudioOptions(background=missing_background),
    )
    plan = plan_audio(project, [scene(0.0, 3.0)], opening_duration=5.0)
    assert plan.cues == []
    assert len(plan.warnings) == 2
    assert any("Step 1: narration audio not found" in warning
               for warning in plan.warnings)
    assert any("Background audio not found" in warning
               for warning in plan.warnings)


def test_narration_without_rendered_scene_is_skipped_with_warning(tmp_path):
    asset = audio_file(tmp_path, "n.wav")
    project = make_project([
        Action(action="wait"),
        Action(action="wait", narration=asset),
    ])
    plan = plan_audio(project, [scene(0.0, 3.0)], opening_duration=5.0)
    assert plan.cues == []
    assert any("Step 2" in warning and "no rendered scene" in warning
               for warning in plan.warnings)


# 12. Overlong narration warnings ------------------------------------------

def test_overlong_narration_warns_but_still_plans(tmp_path):
    asset = audio_file(tmp_path, "long.wav")
    project = make_project([Action(action="wait", narration=asset)])
    plan = plan_audio(
        project,
        [scene(2.0, 4.0)],
        opening_duration=5.0,
        durations={asset: 3.5},
    )
    assert len(plan.cues) == 1
    assert any("longer than its scene" in warning for warning in plan.warnings)


def test_unknown_duration_skips_length_warnings(tmp_path):
    asset = audio_file(tmp_path, "n.wav")
    project = make_project([Action(action="wait", narration=asset)])
    plan = plan_audio(
        project, [scene(0.0, 1.0)], opening_duration=5.0, durations={}
    )
    assert len(plan.cues) == 1
    assert plan.warnings == []


# 13. Narration extending beyond video duration ----------------------------

def test_narration_beyond_body_end_warns(tmp_path):
    asset = audio_file(tmp_path, "tail.wav")
    project = make_project([Action(action="wait", narration=asset)])
    plan = plan_audio(
        project,
        [scene(0.0, 2.0)],
        opening_duration=5.0,
        durations={asset: 4.0},
    )
    assert len(plan.cues) == 1
    assert any("beyond the end of the narrative body" in warning
               for warning in plan.warnings)


# 14. Empty audio plan -----------------------------------------------------

def test_no_audio_requested_produces_empty_plan():
    project = make_project([Action(action="wait"), Action(action="click",
                                                          selector="#go")])
    plan = plan_audio(project, [scene(0.0, 2.0), scene(2.0, 4.0)], 5.0)
    assert plan == AudioPlan(cues=[], warnings=[])


def test_empty_scene_list_without_audio_is_empty_plan():
    project = make_project([Action(action="wait")])
    assert plan_audio(project, [], 5.0) == AudioPlan()
