"""Tests for M2.7 Slice 3: multi-cue captions."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from vouchreel.browser import perform
from vouchreel.candidates import (
    CLICK,
    CandidateStep,
    CandidateWorkflow,
    ProjectMetadata,
    candidate_workflow_to_project,
)
from vouchreel.config import (
    Action,
    CaptionCue,
    Card,
    Project,
    dump_project,
    load_project,
    save_project,
)
from vouchreel.events import Event, EventLog, read_events
from vouchreel.interfaces import CaptureResult
from vouchreel.render import (
    CAPTION_MIN_SIZE,
    CAPTION_SIZE,
    Scene,
    diagnose,
    export_subtitles,
    plan_captions,
    scenes_from,
)


def make_project(workflow=None, opening_duration=2.0):
    return Project(
        url="file:///fixture/index.html",
        opening=Card(title="Open", subtitle="Open", duration=opening_duration),
        closing=Card(title="Close", subtitle="Close", duration=2.0),
        workflow=workflow or [Action(action="wait")],
    )


def export(project, scenes, directory):
    directory.mkdir(parents=True, exist_ok=True)
    plans = export_subtitles(project, scenes, directory)
    return (
        (directory / "captions.ass").read_text(encoding="utf-8"),
        (directory / "walkthrough.srt").read_text(encoding="utf-8"),
        plans,
    )


def ass_dialogues(text, style):
    return [line for line in text.splitlines() if f",{style}," in line]


# ---------------------------------------------------------------------------
# Schema validation and YAML
# ---------------------------------------------------------------------------

def test_caption_cue_validation():
    assert Action(action="wait").cues == []
    cue = CaptionCue(text="Hello", start=0, end=1.5)
    assert (cue.text, cue.start, cue.end) == ("Hello", 0.0, 1.5)
    assert CaptionCue(text="Hello", start=0, end=0.001).end == 0.001

    invalid = [
        {"text": "", "start": 0, "end": 1},
        {"text": "   ", "start": 0, "end": 1},
        {"text": "Hi", "start": -0.1, "end": 1},
        {"text": "Hi", "start": 1, "end": 1},
        {"text": "Hi", "start": 2, "end": 1},
    ]
    for payload in invalid:
        with pytest.raises(ValidationError):
            CaptionCue(**payload)
    with pytest.raises(ValidationError):
        Action(action="wait", cues=[{"text": "Hi", "start": 1, "end": 1}])


def test_action_cues_yaml_round_trip(tmp_path):
    project = Project(
        url="https://example.com",
        opening=Card(title="Open", subtitle="Open"),
        closing=Card(title="Close", subtitle="Close"),
        workflow=[Action(
            action="wait",
            caption="Legacy fallback",
            cues=[
                CaptionCue(text="First line", start=0.5, end=1.5),
                CaptionCue(text="Second line", start=2, end=3.5),
            ],
        )],
    )
    text = dump_project(project)
    assert "cues:" in text
    path = tmp_path / "project.yaml"
    path.write_text(text, encoding="utf-8")
    loaded = load_project(path)
    assert loaded == project
    assert [(cue.text, cue.start, cue.end) for cue in loaded.workflow[0].cues] == [
        ("First line", 0.5, 1.5),
        ("Second line", 2.0, 3.5),
    ]


def test_existing_yaml_and_recorder_projects_have_empty_cues(tmp_path):
    existing = load_project(Path("examples/workflow.yaml"))
    assert all(step.cues == [] for step in existing.workflow)

    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=CLICK, selector="#btn")],
    )
    project = candidate_workflow_to_project(
        workflow,
        ProjectMetadata(
            url="https://example.com/",
            opening_title="Open",
            opening_subtitle="Opening card.",
            closing_title="Close",
            closing_subtitle="Closing card.",
        ),
    )
    assert project.workflow[0].cues == []
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded.workflow[0].cues == []
    assert loaded == project


# ---------------------------------------------------------------------------
# Capture event propagation
# ---------------------------------------------------------------------------

def test_scenes_from_preserves_cues_and_old_events_default_empty():
    cues = [{"text": "Cue text", "start": 0.5, "end": 2.0}]
    capture = CaptureResult(Path("footage.webm"), [
        Event("story_start", 0.5, 1, {
            "caption": "", "chapter": "CH", "cues": cues,
            "box": None, "zoom": 1.0,
        }),
        Event("story_end", 3.0, 1),
        Event("story_start", 3.0, 2, {
            "caption": "Old style", "chapter": "",
            "box": None, "zoom": 1.0,
        }),
        Event("story_end", 5.0, 2),
    ], 5.0)
    scenes = scenes_from(capture)
    assert scenes[0].cues == cues
    assert (scenes[0].start, scenes[0].end) == (0.5, 3.0)
    assert scenes[1].cues == []
    assert scenes[1].caption == "Old style"


class _StubPage:
    url = "about:blank"

    def locator(self, selector):
        raise RuntimeError("no browser in unit test")

    def wait_for_timeout(self, milliseconds):
        pass


def test_browser_story_start_emits_cues(tmp_path):
    project = make_project()
    step = Action(
        action="wait", pause=0,
        cues=[
            CaptionCue(text="First", start=0.5, end=1.5),
            CaptionCue(text="Second", start=2, end=3),
        ],
    )
    log = EventLog(tmp_path / "events.jsonl")
    perform(_StubPage(), step, project, SimpleNamespace(), log, 1)

    start = next(event for event in log.events if event.kind == "story_start")
    expected = [
        {"text": "First", "start": 0.5, "end": 1.5},
        {"text": "Second", "start": 2.0, "end": 3.0},
    ]
    assert start.data["cues"] == expected
    replayed = read_events(tmp_path / "events.jsonl")
    assert next(event for event in replayed if event.kind == "story_start").data["cues"] == expected

    legacy_log = EventLog(tmp_path / "legacy.jsonl")
    perform(_StubPage(), Action(action="wait", pause=0, caption="Old"), project,
            SimpleNamespace(), legacy_log, 1)
    legacy_start = next(event for event in legacy_log.events if event.kind == "story_start")
    assert legacy_start.data["cues"] == []


# ---------------------------------------------------------------------------
# ASS and SRT generation
# ---------------------------------------------------------------------------

def test_multiple_cues_in_one_scene_ass_and_srt_timing(tmp_path):
    project = make_project(opening_duration=2.0)
    scene = Scene(
        5.0, 9.0, caption="Ignored legacy.", chapter="CHAPTER",
        cues=[
            {"text": "First cue.", "start": 1.0, "end": 2.0},
            {"text": "Second cue.", "start": 2.5, "end": 3.5},
        ],
    )
    ass, srt, plans = export(project, [scene], tmp_path)

    chapters = ass_dialogues(ass, "Chapter")
    captions = ass_dialogues(ass, "Caption")
    assert chapters == [
        "Dialogue: 0,00:00:05.00,00:00:09.00,Chapter,,0,0,63,,{\\fs24}CHAPTER"
    ]
    assert captions == [
        "Dialogue: 0,00:00:06.00,00:00:07.00,Caption,,0,0,16,,{\\fs36}First cue.",
        "Dialogue: 0,00:00:07.50,00:00:08.50,Caption,,0,0,16,,{\\fs36}Second cue.",
    ]
    # SRT includes the opening-card offset; ASS stays body-relative.
    assert srt == (
        "1\n"
        "00:00:08,000 --> 00:00:09,000\n"
        "First cue.\n"
        "\n"
        "2\n"
        "00:00:09,500 --> 00:00:10,500\n"
        "Second cue.\n"
    )
    assert "Ignored legacy." not in ass
    assert "Ignored legacy." not in srt
    assert [cue.text for cue in plans[0].cues] == ["First cue.", "Second cue."]
    assert [(cue.start, cue.end) for cue in plans[0].cues] == [(6.0, 7.0), (7.5, 8.5)]
    assert all(plan.size == CAPTION_SIZE for plan in plans[0].cues)
    assert plans[0].chapter == "CHAPTER"
    assert plans[0].chapter_margin == 63


def test_cues_across_multiple_scenes_and_chapters(tmp_path):
    project = make_project(opening_duration=2.0)
    scenes = [
        Scene(0.0, 4.0, chapter="ONE", cues=[
            {"text": "A", "start": 0.5, "end": 1.5},
        ]),
        Scene(4.0, 8.0, chapter="TWO", cues=[
            {"text": "B", "start": 1.0, "end": 2.0},
            {"text": "C", "start": 2.5, "end": 3.5},
        ]),
    ]
    ass, srt, _ = export(project, scenes, tmp_path)
    assert len(ass_dialogues(ass, "Chapter")) == 2
    assert "00:00:00.00,00:00:04.00,Chapter,,0,0,63,,{\\fs24}ONE" in ass
    assert "00:00:04.00,00:00:08.00,Chapter,,0,0,63,,{\\fs24}TWO" in ass
    captions = ass_dialogues(ass, "Caption")
    assert [line.split(",", 3)[1:3] for line in captions] == [
        ["00:00:00.50", "00:00:01.50"],
        ["00:00:05.00", "00:00:06.00"],
        ["00:00:06.50", "00:00:07.50"],
    ]
    assert srt == (
        "1\n00:00:02,500 --> 00:00:03,500\nA\n\n"
        "2\n00:00:07,000 --> 00:00:08,000\nB\n\n"
        "3\n00:00:08,500 --> 00:00:09,500\nC\n"
    )


def test_cue_ordering_is_chronological_and_deterministic(tmp_path):
    project = make_project(opening_duration=2.0)
    scene = Scene(0.0, 6.0, cues=[
        {"text": "Late", "start": 3.0, "end": 4.0},
        {"text": "Early", "start": 0.5, "end": 1.5},
        {"text": "Middle", "start": 2.0, "end": 2.5},
    ])
    first = export(project, [scene], tmp_path / "one")
    second = export(project, [scene], tmp_path / "two")
    assert first[:2] == second[:2]
    ass, srt, plans = first
    assert [line.rsplit("}", 1)[1] for line in ass_dialogues(ass, "Caption")] == [
        "Early", "Middle", "Late"]
    assert "Early" in srt.split("2\n")[0]
    assert [cue.text for cue in plans[0].cues] == ["Early", "Middle", "Late"]


def test_cue_model_objects_are_accepted_on_scenes(tmp_path):
    project = make_project(opening_duration=2.0)
    scene = Scene(1.0, 4.0, cues=[CaptionCue(text="Object cue", start=0.5, end=1.5)])
    ass, srt, _ = export(project, [scene], tmp_path)
    assert "Dialogue: 0,00:00:01.50,00:00:02.50,Caption" in ass
    assert "00:00:03,500 --> 00:00:04,500" in srt


def test_empty_cue_list_keeps_legacy_caption_output_byte_identical(tmp_path):
    project = make_project(opening_duration=2.0)
    plain = Scene(1.0, 3.0, caption="Legacy caption.", chapter="CH")
    empty = Scene(1.0, 3.0, caption="Legacy caption.", chapter="CH", cues=[])
    first = export(project, [plain], tmp_path / "plain")
    second = export(project, [empty], tmp_path / "empty")
    assert first[0] == second[0]
    assert first[1] == second[1]
    ass, srt, plans = second
    assert "Dialogue: 0,00:00:01.00,00:00:03.00,Caption,,0,0,16,,{\\fs36}Legacy caption." in ass
    assert srt == "1\n00:00:03,000 --> 00:00:05,000\nLegacy caption.\n"
    assert plans[0].cues == []


def test_cues_replace_legacy_caption_even_when_all_are_outside_scene(tmp_path):
    project = make_project(opening_duration=2.0)
    scene = Scene(0.0, 4.0, caption="Legacy must not render.", chapter="CH", cues=[
        {"text": "Too late", "start": 4.0, "end": 5.0},
    ])
    ass, srt, plans = export(project, [scene], tmp_path)
    assert "Legacy must not render." not in ass
    assert "Legacy must not render." not in srt
    assert "Too late" not in ass
    assert srt == ""
    assert plans[0].cues == []
    assert "Dialogue: 0,00:00:00.00,00:00:04.00,Chapter" in ass


def test_cues_are_clamped_to_scene_and_video_boundaries(tmp_path):
    project = make_project(opening_duration=2.0)
    scene = Scene(0.0, 4.0, cues=[
        {"text": "Inside", "start": 1.0, "end": 3.0},
        {"text": "Clamped", "start": 2.5, "end": 9.0},
        {"text": "Outside", "start": 4.0, "end": 5.0},
        {"text": "Beyond", "start": 5.0, "end": 6.0},
        {"text": "Malformed", "start": -1.0, "end": 1.0},
        {"text": "", "start": 0.0, "end": 1.0},
    ])
    ass, srt, plans = export(project, [scene], tmp_path)
    captions = ass_dialogues(ass, "Caption")
    assert [line.split(",", 3)[1:3] for line in captions] == [
        ["00:00:01.00", "00:00:03.00"],
        ["00:00:02.50", "00:00:04.00"],
    ]
    assert all(float(line.split(",")[2].split(":")[-1]) <= 4.0 for line in captions)
    assert "Outside" not in ass and "Beyond" not in ass
    assert [cue.end for cue in plans[0].cues] == [3.0, 4.0]
    assert "00:00:03,000 --> 00:00:05,000" in srt
    assert "00:00:04,500 --> 00:00:06,000" in srt
    assert "00:00:06,001" not in srt and "00:00:07,000" not in srt


def test_cue_adaptive_sizing_and_overflow_diagnostics(tmp_path):
    project = make_project(opening_duration=2.0)
    long_text = " ".join(["word"] * 120)
    scene = Scene(0.0, 5.0, chapter="CH", cues=[
        {"text": long_text, "start": 0.0, "end": 0.5},
        {"text": "Short cue.", "start": 0.5, "end": 2.0},
    ])
    ass, srt, plans = export(project, [scene], tmp_path)
    assert len(plans[0].cues) == 2
    assert plans[0].cues[0].lines >= 1
    assert CAPTION_MIN_SIZE <= plans[0].cues[0].size <= CAPTION_SIZE
    assert plans[0].cues[1].size == CAPTION_SIZE
    assert plans[0].cues[0].width > 0

    report = diagnose(project, [scene], CaptureResult(Path("x.mp4"), [], 5.0),
                      plans, {})
    entry = report["scenes"][0]
    assert len(entry["caption"]["cues"]) == 2
    assert entry["caption"]["cues"][0]["start"] == 0.0
    assert entry["caption"]["cues"][0]["end"] == 0.5
    assert any("comfortable reading pace" in warning
               for warning in report["warnings"])


def test_plan_captions_uses_cue_times_for_held_scenes(tmp_path):
    project = make_project(opening_duration=2.0)
    scene = Scene(0.0, 4.0, caption="Legacy ignored", cues=[
        {"text": "Cue", "start": 1.0, "end": 2.5},
    ])
    plans = plan_captions(project, [scene])
    assert plans[0].caption == ""
    assert plans[0].cues[0].start == 1.0
    assert plans[0].cues[0].end == 2.5
    assert plans[0].cues[0].caption == "Cue"
