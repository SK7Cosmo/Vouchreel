"""Tests for M2.7 Slice 5: element-anchored annotations."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import wave
from pathlib import Path

import pytest
from pydantic import ValidationError

from vouchreel import render as render_module
from vouchreel.annotations import (
    ANNOTATION_GAP,
    ANNOTATION_SAFE_MARGIN,
    annotation_track,
    annotation_windows,
    camera_state_at,
    crop_at,
    evaluate_keyframes,
    map_box_to_output,
    place_annotation,
    viewport_to_output,
)
from vouchreel.config import (
    Action,
    Annotation,
    Card,
    Project,
    Visuals,
    dump_project,
    load_project,
)
from vouchreel.events import Event
from vouchreel.interfaces import CaptureResult
from vouchreel.render import (
    FFmpegRenderer,
    Scene,
    camera_keyframes,
    diagnose,
    export_subtitles,
    ffmpeg_path,
    layout,
    plan_annotations,
    plan_captions,
    validate_output,
)


def make_project(workflow=None, *, viewport=(800, 450), opening_duration=2.0,
                 visuals=None) -> Project:
    return Project(
        url="file:///fixture/index.html",
        viewport_width=viewport[0],
        viewport_height=viewport[1],
        visuals=visuals or Visuals(),
        opening=Card(title="Open", subtitle="Open", duration=opening_duration),
        closing=Card(title="Close", subtitle="Close", duration=2.0),
        workflow=workflow or [Action(action="wait")],
    )


BOX = {"x": 300.0, "y": 150.0, "width": 100.0, "height": 50.0}


def export(project, scenes, directory):
    directory.mkdir(parents=True, exist_ok=True)
    plans = export_subtitles(project, scenes, directory)
    return (
        (directory / "captions.ass").read_text(encoding="utf-8"),
        (directory / "walkthrough.srt").read_text(encoding="utf-8"),
        plans,
    )


def annotation_dialogues(ass_text):
    return [line for line in ass_text.splitlines() if ",Annotation," in line]


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

def test_annotation_defaults_and_validation():
    annotation = Annotation(text="Save this item")
    assert (annotation.placement, annotation.start, annotation.end, annotation.offset) == (
        "above", 0.0, None, 0.0
    )
    assert Annotation(text="x", placement="right", start=0, end=1.5, offset=12.5).end == 1.5
    assert Action(action="wait").annotations == []

    invalid = [
        {"text": ""},
        {"text": "   "},
        {"text": "x", "start": -0.1},
        {"text": "x", "start": 1, "end": 1},
        {"text": "x", "start": 1, "end": 0.5},
        {"text": "x", "start": float("nan")},
        {"text": "x", "end": float("inf")},
        {"text": "x", "offset": float("nan")},
        {"text": "x", "offset": float("inf")},
        {"text": "x", "placement": "center"},
    ]
    for payload in invalid:
        with pytest.raises(ValidationError):
            Annotation(**payload)
    with pytest.raises(ValidationError):
        Action(action="wait", annotations=[{"text": ""}])


def test_annotations_yaml_round_trip_and_legacy_compatibility(tmp_path):
    project = Project(
        url="https://example.com",
        opening=Card(title="Open", subtitle="Open"),
        closing=Card(title="Close", subtitle="Close"),
        workflow=[Action(
            action="wait",
            annotations=[
                Annotation(text="Important metric", placement="right", start=0.5,
                           end=2.0, offset=8),
                Annotation(text="Follow-up", placement="below"),
            ],
        )],
    )
    text = dump_project(project)
    assert "annotations:" in text
    path = tmp_path / "project.yaml"
    path.write_text(text, encoding="utf-8")
    loaded = load_project(path)
    assert loaded == project
    assert loaded.workflow[0].annotations[0].text == "Important metric"

    legacy = tmp_path / "legacy.yaml"
    legacy.write_text(
        "url: https://example.com\n"
        "opening:\n  title: Open\n  subtitle: Open\n"
        "closing:\n  title: Close\n  subtitle: Close\n"
        "workflow:\n  - action: wait\n",
        encoding="utf-8",
    )
    assert load_project(legacy).workflow[0].annotations == []
    existing = load_project(Path("examples/workflow.yaml"))
    assert all(step.annotations == [] for step in existing.workflow)


# ---------------------------------------------------------------------------
# Timing and coordinate mapping
# ---------------------------------------------------------------------------

def test_annotation_windows_are_scene_relative_and_clamped_to_scene():
    project = make_project(workflow=[Action(action="wait", annotations=[
        Annotation(text="Windowed", start=0.5, end=1.5),
        Annotation(text="Until scene end", start=0.25),
        Annotation(text="Clamped", start=1.0, end=20.0),
        Annotation(text="Starts too late", start=5.0),
    ])])
    scenes = [Scene(2.0, 5.0)]
    windows = annotation_windows(project, scenes)
    intervals = [(w.annotation.text, w.start, w.end) for w in windows]
    assert intervals == [
        ("Windowed", 2.5, 3.5),
        ("Until scene end", 2.25, 5.0),
        ("Clamped", 3.0, 5.0),
    ]


def test_all_four_placements_map_around_target():
    project = make_project()
    info = layout(project)
    crop = crop_at(project, 1.0, 400.0, 225.0)
    # Layout is 1600x900 at (160, 12), so viewport scale is 2x.
    mapped = map_box_to_output(project, info, crop, BOX)
    assert mapped == {"x": 749.0, "y": 324.6666666666667, "width": 211.0, "height": 105.55555555555554}
    width, height = 80.0, 30.0
    expected = {
        "above": (814.5, 324.6666666666667 - ANNOTATION_GAP - height),
        "below": (814.5, 430.22222222222223 + ANNOTATION_GAP),
        "left": (749.0 - ANNOTATION_GAP - width, 362.4444444444444),
        "right": (960.0 + ANNOTATION_GAP, 362.4444444444444),
    }
    for placement, (x, y) in expected.items():
        placed = place_annotation(project, info, crop, BOX, placement, width, height)
        assert (placed.x, placed.y) == pytest.approx((x, y))
        assert placed.placement == placement
        assert not placed.missing_target
        assert not placed.clamped
        assert not placed.overflow

    offset = place_annotation(project, info, crop, BOX, "right", width, height, offset=10)
    assert offset.x == pytest.approx(expected["right"][0] + 10)


def test_camera_zoom_and_pan_mapping():
    project = make_project()
    info = layout(project)
    center_crop = crop_at(project, 1.0, 400.0, 225.0)
    zoom_crop = crop_at(project, 2.0, 400.0, 225.0)
    assert zoom_crop == {"x": 200.0, "y": 112.5, "width": 400.0, "height": 225.0}
    zoomed = map_box_to_output(project, info, zoom_crop, BOX)
    assert zoomed == {"x": 538.0, "y": 166.33333333333334, "width": 422.0, "height": 211.11111111111111}

    pan_crop = crop_at(project, 2.0, 300.0, 180.0)
    assert pan_crop["x"] == 100.0
    assert pan_crop["y"] == pytest.approx(67.5)
    panned = map_box_to_output(project, info, pan_crop, BOX)
    assert panned["x"] != zoomed["x"]
    assert panned["y"] != zoomed["y"]

    # Output padding and scale are included: viewport origin maps to body offset.
    assert viewport_to_output(project, info, center_crop, 0.0, 0.0) == (116.0, 8.0)


def test_focal_point_and_crop_boundaries_are_honoured():
    project = make_project()
    assert crop_at(project, 2.0, 0.0, 0.0) == {
        "x": 0.0, "y": 0.0, "width": 400.0, "height": 225.0
    }
    assert crop_at(project, 2.0, 800.0, 450.0) == {
        "x": 400.0, "y": 225.0, "width": 400.0, "height": 225.0
    }


def test_placement_clamps_to_frame_and_avoids_caption_band():
    project = make_project()
    info = layout(project)
    crop = crop_at(project, 1.0, 400.0, 225.0)
    # Left edge target: a left label would leave the frame and must be clamped.
    edge_box = {"x": 0.0, "y": 0.0, "width": 20.0, "height": 20.0}
    placed = place_annotation(project, info, crop, edge_box, "left", 160.0, 36.0)
    assert placed.x == pytest.approx(ANNOTATION_SAFE_MARGIN)
    assert placed.y == pytest.approx(ANNOTATION_SAFE_MARGIN)
    assert placed.clamped

    # Bottom target: a below label must not enter the caption band.
    low_box = {"x": 400.0, "y": 420.0, "width": 20.0, "height": 30.0}
    below = place_annotation(project, info, crop, low_box, "below", 120.0, 36.0)
    assert below.y + below.height <= info.band_top - ANNOTATION_SAFE_MARGIN
    assert below.clamped


def test_very_large_annotation_reports_overflow():
    project = make_project()
    info = layout(project)
    crop = crop_at(project, 1.0, 400.0, 225.0)
    placed = place_annotation(project, info, crop, BOX, "above", 3000.0, 36.0)
    assert placed.overflow
    assert placed.x == pytest.approx(ANNOTATION_SAFE_MARGIN)


def test_missing_target_uses_safe_fallback_and_marks_missing():
    project = make_project()
    info = layout(project)
    placed = place_annotation(project, info, None, None, "above", 100.0, 30.0)
    assert placed.missing_target
    assert (placed.x, placed.y) == (
        info.x + 24.0, info.y + 24.0
    )


def test_camera_state_and_track_follow_moving_camera():
    project = make_project(visuals=Visuals(easing="linear"))
    scenes = [Scene(0.0, 2.0, box=BOX, zoom=1.5)]
    keyframes = camera_keyframes(project, scenes)
    start_state = camera_state_at(project, scenes, 0.0, keyframes=keyframes)
    end_state = camera_state_at(project, scenes, 1.0, keyframes=keyframes)
    assert start_state[0] == pytest.approx(1.0)
    assert end_state[0] == pytest.approx(1.5)
    assert evaluate_keyframes(keyframes[0], 0.25, "linear") == pytest.approx(
        1.0 + 0.5 * 0.5
    )

    workflow = [Action(action="wait", zoom=1.5, annotations=[
        Annotation(text="Follow me", placement="right", start=0.0, end=1.5),
    ])]
    project = make_project(workflow=workflow, visuals=Visuals(easing="linear"))
    info = layout(project)
    windows = annotation_windows(project, scenes)
    track = annotation_track(project, scenes, windows[0], info, 100.0, 30.0)
    assert len(track) > 1
    assert track[0].x != track[-1].x or track[0].y != track[-1].y
    times = [segment.start for segment in track]
    assert times == sorted(times)
    assert track[0].start == 0.0
    assert track[-1].end == 1.5


# ---------------------------------------------------------------------------
# ASS, timing and diagnostics
# ---------------------------------------------------------------------------

def test_ass_annotation_events_placement_and_no_srt(tmp_path):
    project = make_project(workflow=[Action(action="wait", annotations=[
        Annotation(text="Save this row", placement="right", start=0.5, end=1.25),
        Annotation(text="Persistent note", placement="above", start=0.25),
    ])])
    scenes = [Scene(2.0, 5.0, caption="Caption text.", chapter="CH",
                    box=BOX, zoom=1.0)]
    ass, srt, plans = export(project, scenes, tmp_path)
    assert "Style: Annotation," in ass
    assert "Style: Caption," in ass
    dialogues = annotation_dialogues(ass)
    assert dialogues
    assert any("Save this row" in line for line in dialogues)
    assert any("Persistent note" in line for line in dialogues)
    assert all("\\an7" in line and "\\pos(" in line for line in dialogues)
    assert any("00:00:02.50,00:00:03.25,Annotation" in line for line in dialogues)
    # The second annotation has no end, so it spans to the scene end.
    persistent = [line for line in dialogues if "Persistent note" in line]
    assert any("00:00:02.25,00:00:05.00" in line for line in persistent)
    assert "Save this row" not in srt
    assert "Persistent note" not in srt
    assert "Caption text." in srt
    assert "Caption text." in ass
    # Existing caption planning return contract is unchanged.
    assert len(plans) == 1 and plans[0].caption == "Caption text."


def test_empty_annotations_preserve_existing_ass_and_srt(tmp_path):
    project = make_project(workflow=[Action(action="wait")])
    scene = Scene(0.0, 3.0, caption="Caption.", chapter="CH", box=BOX)
    ass, srt, _ = export(project, [scene], tmp_path)
    assert "Annotation" not in ass
    assert "\\pos(" not in ass
    assert srt == "1\n00:00:02,000 --> 00:00:05,000\nCaption.\n"


def test_annotation_diagnostics_and_missing_geometry_warning(tmp_path):
    project = make_project(workflow=[Action(action="wait", annotations=[
        Annotation(text="Anchored", placement="below", start=0.5, end=1.5),
    ])])
    scenes = [Scene(0.0, 3.0, box=BOX, zoom=1.0)]
    info = layout(project)
    plans = plan_annotations(project, scenes)
    caption_plans = plan_captions(project, scenes)
    cards = {
        "opening": {"title_size": 88, "subtitle_size": 45, "bottom": 700.0, "overflow": False},
        "closing": {"title_size": 88, "subtitle_size": 45, "bottom": 700.0, "overflow": False},
    }
    capture = CaptureResult(Path("fixture.webm"), [], 3.0)
    report = diagnose(project, scenes, capture, caption_plans, cards)
    assert "annotations" in report
    entry = report["annotations"][0]
    assert entry["text"] == "Anchored"
    assert entry["placement"] == "below"
    assert entry["start"] == 0.5 and entry["end"] == 1.5
    assert set(entry["position"]) == {"x", "y"}
    assert entry["missing_target"] is False
    assert set(entry["size"]) == {"width", "height"}
    assert report["summary"]["warnings"] == len(report["warnings"])

    missing_project = make_project(workflow=[Action(action="wait", annotations=[
        Annotation(text="No target", placement="above"),
    ])])
    missing_scenes = [Scene(0.0, 3.0, box=None)]
    missing_report = diagnose(
        missing_project, missing_scenes, capture,
        plan_captions(missing_project, missing_scenes), cards,
    )
    missing_entry = missing_report["annotations"][0]
    assert missing_entry["missing_target"] is True
    assert any("no target geometry" in warning
               for warning in missing_report["warnings"])
    assert missing_report["summary"]["warnings"] == len(missing_report["warnings"])

    plain = make_project(workflow=[Action(action="wait")])
    plain_report = diagnose(plain, scenes, capture, caption_plans, cards)
    assert "annotations" not in plain_report
    assert plain_report["warnings"] == []


# ---------------------------------------------------------------------------
# Rendering integration and audio compatibility
# ---------------------------------------------------------------------------

def _write_video(ffmpeg: str, path: Path, duration: float) -> Path:
    process = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-y", "-f", "lavfi",
         "-i", f"color=c=0x101C2B:s=800x450:r=30:d={duration}",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)],
        capture_output=True, text=True,
    )
    if process.returncode:
        raise RuntimeError(process.stderr)
    return path


def _write_tone(path: Path, duration: float = 0.4) -> str:
    path.write_bytes(b"")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(48000)
        frames = bytearray()
        for index in range(int(duration * 48000)):
            value = int(0.4 * 32767 * math.sin(2 * math.pi * 880 * index / 48000))
            frames += struct.pack("<h", value)
        output.writeframes(bytes(frames))
    return str(path)


@pytest.fixture(scope="module")
def ffmpeg_bin():
    try:
        binary = ffmpeg_path()
    except RuntimeError as error:  # pragma: no cover - environment dependent
        pytest.skip(f"FFmpeg unavailable: {error}")
    probe = subprocess.run([binary, "-version"], capture_output=True)
    if probe.returncode:
        pytest.skip("FFmpeg binary not runnable")
    return binary


def test_annotated_audio_enabled_render_remains_compatible(
    tmp_path, ffmpeg_bin, monkeypatch
):
    footage = _write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.4)
    voice = _write_tone(tmp_path / "voice.wav")
    project = make_project(workflow=[Action(
        action="wait", narration=voice, zoom=1.2,
        annotations=[Annotation(text="Highlighted control", placement="above",
                                start=0.2, end=1.0)],
    )])
    capture = CaptureResult(footage, [
        Event("story_start", 0.2, 1, {
            "caption": "Step one", "chapter": "", "box": BOX,
            "frame": None, "zoom": 1.2,
        }),
        Event("story_end", 1.8, 1, {}),
    ], 2.4)
    calls = []
    original = render_module.run_ffmpeg

    def recording(directory, arguments, log="ffmpeg.log"):
        calls.append(list(arguments))
        return original(directory, arguments, log)

    monkeypatch.setattr(render_module, "run_ffmpeg", recording)
    directory = tmp_path / "out"
    directory.mkdir()
    output = FFmpegRenderer().render(project, capture, directory)

    # opening, closing, body, concat, audio mux
    assert len(calls) == 5
    evidence = validate_output(output)
    assert evidence["audio"] == {"codec": "aac", "decode": "passed"}
    assert "Annotation" in (directory / "captions.ass").read_text(encoding="utf-8")
    report = json.loads((directory / "visual-report.json").read_text(encoding="utf-8"))
    assert report["audio"]["enabled"] is True
    assert report["annotations"][0]["text"] == "Highlighted control"
    # SRT remains caption-only.
    srt = (directory / "walkthrough.srt").read_text(encoding="utf-8")
    assert "Highlighted control" not in srt
    assert "Step one" in srt
