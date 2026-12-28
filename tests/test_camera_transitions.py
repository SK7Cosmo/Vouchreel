"""Tests for M2.7 Slice 4: camera easing and transition polish."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from vouchreel import render as render_module
from vouchreel.camera import ease_expression
from vouchreel.config import Action, Card, Project, Visuals, load_project
from vouchreel.events import Event
from vouchreel.interfaces import CaptureResult
from vouchreel.render import (
    FFmpegRenderer,
    Scene,
    body_filter_chain,
    camera_keyframes,
    card_filter,
    ffmpeg_path,
    layout,
    validate_output,
    zoom_expressions,
)


def make_project(workflow=None, *, visuals=None, opening_duration=2.0,
                 closing_duration=2.0, viewport=(800, 450)) -> Project:
    return Project(
        url="file:///fixture/index.html",
        viewport_width=viewport[0],
        viewport_height=viewport[1],
        visuals=visuals or Visuals(),
        opening=Card(title="Open", subtitle="Open", duration=opening_duration),
        closing=Card(title="Close", subtitle="Close", duration=closing_duration),
        workflow=workflow or [Action(action="wait")],
    )


def scenes_with_zoom(count=1, duration=2.0):
    return [
        Scene(
            index * duration,
            (index + 1) * duration,
            box={"x": 200.0 + index * 100, "y": 200.0, "width": 100.0, "height": 40.0},
            zoom=1.3 + index * 0.1,
        )
        for index in range(count)
    ]


def test_cosine_easing_is_byte_identical_to_previous_expression():
    points = [(0.0, 1.0), (0.5, 1.0), (1.0, 1.4)]
    expected = (
        "if(between(on,0.00,15.00),1.00000,"
        "if(between(on,15.00,30.00),"
        "(1.00000+(0.40000)*(0.5-0.5*cos(PI*max(0,min(1,(on-15.00)/15.00))))),1.40000))"
    )
    assert ease_expression(points) == expected
    assert ease_expression(points, easing="cosine") == expected
    assert ease_expression(points, "cosine") == expected


def test_linear_easing_expression_and_calculations():
    points = [(0.0, 1.0), (0.5, 1.0), (1.0, 1.4)]
    expression = ease_expression(points, easing="linear")
    expected = (
        "if(between(on,0.00,15.00),1.00000,"
        "if(between(on,15.00,30.00),"
        "(1.00000+(0.40000)*max(0,min(1,(on-15.00)/15.00))),1.40000))"
    )
    assert expression == expected
    assert "cos(" not in expression

    # Directly evaluate the clamp/window formula for boundary and midpoint frames.
    first, second, frame_start, span = 1.0, 1.4, 15.0, 15.0
    def value(on):
        return first + (second - first) * max(0.0, min(1.0, (on - frame_start) / span))
    assert value(10.0) == pytest.approx(1.0)
    assert value(15.0) == pytest.approx(1.0)
    assert value(22.5) == pytest.approx(1.2)
    assert value(30.0) == pytest.approx(1.4)
    assert value(40.0) == pytest.approx(1.4)


@pytest.mark.parametrize("points", [
    [(0.0, 2.0)],
    [(0.0, 2.0), (1.0, 2.0)],
    [(0.0, 2.0), (1.0, 3.0)],
    [(0.0, 2.0), (0.5, 2.0), (1.0, 3.0)],
])
@pytest.mark.parametrize("easing", ["cosine", "linear"])
def test_easing_boundary_conditions(points, easing):
    expression = ease_expression(points, easing=easing)
    assert expression
    assert "nan" not in expression.lower()
    assert expression.count("if(") == max(0, len(points) - 1) or points[0][1] == points[-1][1]


def test_default_zoom_expressions_unchanged_and_linear_configured():
    project = make_project()
    scenes = scenes_with_zoom()
    cosine = zoom_expressions(project, scenes)
    assert zoom_expressions(project, scenes, easing="cosine") == cosine
    linear_project = make_project(visuals=Visuals(easing="linear"))
    linear = zoom_expressions(linear_project, scenes)
    assert "cos(" not in linear[0]
    assert linear[0] != cosine[0]
    assert linear[0].startswith("if(between(")
    assert "max(0,min(iw-iw/zoom," in linear[1]
    assert "max(0,min(ih-ih/zoom," in linear[2]
    with pytest.raises(ValueError):
        ease_expression([(0.0, 1.0), (1.0, 2.0)], easing="cubic")


def test_invalid_easing_rejected_by_config():
    with pytest.raises(ValidationError):
        Visuals(easing="cubic")
    assert Visuals().easing == "cosine"


def test_per_action_transition_override_changes_only_that_ramp():
    scenes = scenes_with_zoom(2, duration=4.0)
    global_project = make_project(workflow=[Action(action="wait"), Action(action="wait")])
    global_zoom, global_x, _ = camera_keyframes(global_project, scenes)

    override_project = make_project(workflow=[
        Action(action="wait"),
        Action(action="wait", transition=1.2),
    ])
    override_zoom, override_x, _ = camera_keyframes(override_project, scenes)
    # First shot ramp uses the global 0.5s transition.
    assert any(time == pytest.approx(0.5) and value == pytest.approx(1.3)
               for time, value in global_zoom)
    assert any(time == pytest.approx(0.5) and value == pytest.approx(1.3)
               for time, value in override_zoom)
    # Second shot (which starts at 4.0) uses its 1.2s override.
    assert any(time == pytest.approx(4.0 + 1.2) and value == pytest.approx(1.4)
               for time, value in override_zoom)
    assert not any(time == pytest.approx(4.5) and value == pytest.approx(1.4)
                   for time, value in override_zoom)
    # Point sequences are deterministic and keep scaled x values in sync.
    assert override_zoom, override_x
    assert zoom_expressions(override_project, scenes) == zoom_expressions(override_project, scenes)


def test_action_transition_falls_back_to_global():
    scenes = scenes_with_zoom()
    project = make_project(
        workflow=[Action(action="wait", transition=None)],
        visuals=Visuals(transition=0.8),
    )
    zoom, x, y = camera_keyframes(project, scenes)
    assert any(time == pytest.approx(0.8) and value == pytest.approx(1.3)
               for time, value in zoom)
    assert zoom[-1][0] == pytest.approx(2.0 + 0.8)
    assert zoom[-1][1] == pytest.approx(1.0)
    assert x and y


def test_multiple_scenes_with_different_transition_durations_stay_ordered():
    scenes = scenes_with_zoom(3, duration=2.0)
    project = make_project(workflow=[
        Action(action="wait", transition=0.2),
        Action(action="wait", transition=1.0),
        Action(action="wait", transition=0.4),
    ])
    zoom, x, y = camera_keyframes(project, scenes)
    for points in (zoom, x, y):
        times = [time for time, _ in points]
        assert times == sorted(times)
    assert any(time == pytest.approx(0.2) for time, _ in zoom)
    assert any(time == pytest.approx(3.0) for time, _ in zoom)
    assert any(time == pytest.approx(4.4) for time, _ in zoom)
    assert zoom[-1][0] == pytest.approx(6.0 + 0.4)


def test_per_action_transition_validation():
    assert Action(action="wait").transition is None
    assert Action(action="wait", transition=0.1).transition == 0.1
    assert Action(action="wait", transition=2).transition == 2.0
    for invalid in (0.09, 2.01, 0, -0.5):
        with pytest.raises(ValidationError):
            Action(action="wait", transition=invalid)


def test_transition_style_validation_and_defaults():
    assert Visuals().transition_style == "fade"
    assert Visuals(transition_style="cut").transition_style == "cut"
    with pytest.raises(ValidationError):
        Visuals(transition_style="wipe")


def test_fade_mode_preserves_existing_card_and_body_arguments():
    card = Card(title="Open", subtitle="Open", duration=2.0)
    color = "0x101c2b"
    assert card_filter(card, color, 0.5, "fade") == (
        "fade=t=in:d=0.5:color=0x101c2b,"
        "fade=t=out:st=1.5:d=0.5:color=0x101c2b"
    )
    project = make_project(visuals=Visuals(transition=0.5, transition_style="fade"))
    info = layout(project)
    filters = body_filter_chain(project, info, "1.0", "400.0", "225.0",
                                1.8, 2.3, color)
    assert "zoompan=z='1.0':x='400.0':y='225.0'" in filters
    assert ",fade=t=in:d=0.5:color=0x101c2b" in filters
    assert ",fade=t=out:st=1.800:d=0.500:color=0x101c2b" in filters
    assert filters.index("zoompan") < filters.index("ass=captions.ass") < filters.index("fade=t=in")
    assert filters.index("fade=t=in") < filters.index("fade=t=out")


def test_cut_mode_removes_fades_but_preserves_camera_and_cards():
    card = Card(title="Open", subtitle="Open", duration=2.0)
    assert card_filter(card, "0x101c2b", 0.5, "cut") is None
    project = make_project(visuals=Visuals(transition=0.5, transition_style="cut",
                                           easing="linear"))
    info = layout(project)
    filters = body_filter_chain(project, info, "1.0", "400.0", "225.0",
                                1.8, 2.3, "0x101c2b")
    assert "fade=" not in filters
    assert "zoompan=z='1.0':x='400.0':y='225.0':d=1" in filters
    assert "ass=captions.ass" in filters
    assert "fps=30" in filters


def _write_video(ffmpeg: str, path: Path, duration: float,
                 width: int = 800, height: int = 450) -> Path:
    process = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-y", "-f", "lavfi",
         "-i", f"color=c=0x101C2B:s={width}x{height}:r=30:d={duration}",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)],
        capture_output=True, text=True,
    )
    if process.returncode:
        raise RuntimeError(process.stderr)
    return path


def _capture(footage: Path, spans, duration: float) -> CaptureResult:
    events = []
    for index, (start, end) in enumerate(spans, 1):
        events.append(Event("story_start", start, index, {
            "caption": f"Step {index}", "chapter": "",
            "box": {"x": 200.0, "y": 200.0, "width": 100.0, "height": 40.0},
            "frame": None, "zoom": 1.24,
        }))
        events.append(Event("story_end", end, index, {}))
    return CaptureResult(footage, events, duration)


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


def _record_ffmpeg_calls(monkeypatch):
    calls = []
    original = render_module.run_ffmpeg

    def recording(directory, arguments, log="ffmpeg.log"):
        calls.append(list(arguments))
        return original(directory, arguments, log)

    monkeypatch.setattr(render_module, "run_ffmpeg", recording)
    return calls


@pytest.mark.parametrize("style", ["fade", "cut"])
def test_cut_and_fade_rendering_keep_card_durations_and_segment_order(
    tmp_path, ffmpeg_bin, monkeypatch, style
):
    footage = _write_video(ffmpeg_bin, tmp_path / "raw.mp4", 5.2)
    project = make_project(
        workflow=[Action(action="wait"), Action(action="wait", transition=0.8)],
        visuals=Visuals(transition=0.5, transition_style=style, easing="linear"),
        opening_duration=2.0, closing_duration=2.5,
    )
    capture = _capture(footage, [(0.2, 1.4), (1.5, 2.2)], 5.2)
    calls = _record_ffmpeg_calls(monkeypatch)
    directory = tmp_path / "out"
    directory.mkdir()

    output = FFmpegRenderer().render(project, capture, directory)

    assert len(calls) == 4
    opening, closing, body, concat = calls
    assert opening[opening.index("-t") + 1] == "2.0"
    assert closing[closing.index("-t") + 1] == "2.5"
    assert opening[opening.index("-i") + 1] == "opening.png"
    assert body[body.index("-i") + 1] == str(footage.resolve())
    assert concat[concat.index("-i") + 1] == "segments.txt"
    assert (directory / "segments.txt").read_text() == (
        "file 'opening.mp4'\nfile 'body.mp4'\nfile 'closing.mp4'\n"
    )
    body_filter = body[body.index("-vf") + 1]
    assert "zoompan=" in body_filter
    if style == "fade":
        assert "-vf" in opening and "fade=t=in" in opening[opening.index("-vf") + 1]
        assert "-vf" in closing and "fade=t=out" in closing[closing.index("-vf") + 1]
        assert "fade=t=in" in body_filter and "fade=t=out" in body_filter
    else:
        assert "-vf" not in opening and "-vf" not in closing
        assert "fade=" not in body_filter
        # Cut mode ends at the story instead of keeping the fade tail.
        assert body[body.index("-t") + 1] == "2.200"
    evidence = validate_output(output)
    assert evidence["resolution"] == [1920, 1080]
    assert evidence["fps"] == 30
    report = json.loads((directory / "visual-report.json").read_text())
    assert report["audio"]["enabled"] is False


def test_cut_mode_audio_rendering_remains_compatible(tmp_path, ffmpeg_bin, monkeypatch):
    footage = _write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.4)
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"")
    import math
    import struct
    import wave
    with wave.open(str(voice), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(48000)
        frames = bytearray()
        for index in range(int(0.5 * 48000)):
            value = int(0.4 * 32767 * math.sin(2 * math.pi * 880 * index / 48000))
            frames += struct.pack("<h", value)
        output.writeframes(bytes(frames))
    project = make_project(
        workflow=[Action(action="wait", narration=str(voice))],
        visuals=Visuals(transition_style="cut"),
    )
    capture = _capture(footage, [(0.2, 1.4)], 2.4)
    calls = _record_ffmpeg_calls(monkeypatch)
    directory = tmp_path / "out"
    directory.mkdir()

    output = FFmpegRenderer().render(project, capture, directory)

    assert len(calls) == 5
    evidence = validate_output(output)
    assert evidence["audio"] == {"codec": "aac", "decode": "passed"}
    report = json.loads((directory / "visual-report.json").read_text())
    assert report["audio"]["enabled"] is True


def test_existing_yaml_and_defaults_remain_compatible(tmp_path):
    existing = load_project(Path("examples/workflow.yaml"))
    assert existing.visuals.easing == "cosine"
    assert existing.visuals.transition_style == "fade"
    assert all(step.transition is None for step in existing.workflow)

    legacy = tmp_path / "legacy.yaml"
    legacy.write_text(
        "url: https://example.com\n"
        "visuals:\n"
        "  transition: 0.5\n"
        "opening:\n"
        "  title: Open\n"
        "  subtitle: Open\n"
        "closing:\n"
        "  title: Close\n"
        "  subtitle: Close\n"
        "workflow:\n"
        "  - action: wait\n",
        encoding="utf-8",
    )
    project = load_project(legacy)
    assert project.visuals.easing == "cosine"
    assert project.visuals.transition_style == "fade"
    assert project.workflow[0].transition is None

    new = tmp_path / "new.yaml"
    new.write_text(
        "url: https://example.com\n"
        "visuals:\n"
        "  transition: 0.5\n"
        "  transition_style: cut\n"
        "  easing: linear\n"
        "opening:\n"
        "  title: Open\n"
        "  subtitle: Open\n"
        "closing:\n"
        "  title: Close\n"
        "  subtitle: Close\n"
        "workflow:\n"
        "  - action: wait\n"
        "    transition: 0.8\n",
        encoding="utf-8",
    )
    loaded = load_project(new)
    assert loaded.visuals.transition_style == "cut"
    assert loaded.visuals.easing == "linear"
    assert loaded.workflow[0].transition == 0.8
