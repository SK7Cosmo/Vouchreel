"""GUI-05.3 renderer stage instrumentation tests (no real FFmpeg)."""

from __future__ import annotations

import json

from vouchreel import render as render_module
from vouchreel import cli
from vouchreel.config import Action, Card, Project, Visuals
from vouchreel.events import Event
from vouchreel.interfaces import CaptureResult
from vouchreel.render import FFmpegRenderer


def make_project() -> Project:
    return Project(
        url="file:///fixture/index.html",
        viewport_width=800,
        viewport_height=450,
        visuals=Visuals(),
        opening=Card(title="Open", subtitle="Open", duration=2.0),
        closing=Card(title="Close", subtitle="Close", duration=2.0),
        workflow=[Action(action="wait")],
    )


def make_capture(tmp_path) -> CaptureResult:
    events = [
        Event(
            "story_start",
            0.2,
            1,
            {
                "caption": "Step 1",
                "chapter": "",
                "box": {"x": 200.0, "y": 200.0, "width": 100.0, "height": 40.0},
                "frame": None,
                "zoom": 1.2,
            },
        ),
        Event("story_end", 1.4, 1, {}),
    ]
    return CaptureResult(tmp_path / "raw.mp4", events, 2.0)


def _patch_ffmpeg(monkeypatch, events):
    def fake_run_ffmpeg(directory, arguments, log="ffmpeg.log"):
        events.append(("ffmpeg", arguments[-1]))
        return ""

    monkeypatch.setattr(render_module, "run_ffmpeg", fake_run_ffmpeg)
    monkeypatch.setattr(render_module, "probe_duration", lambda path: None)


def test_existing_no_callback_usage_remains_compatible(tmp_path, monkeypatch):
    events = []
    _patch_ffmpeg(monkeypatch, events)
    directory = tmp_path / "out"
    directory.mkdir()

    output = FFmpegRenderer().render(make_project(), make_capture(tmp_path), directory)

    assert output == directory / "walkthrough.mp4"
    assert events[0] == ("ffmpeg", "opening.mp4")


def test_compose_and_encode_callbacks_emitted_at_correct_boundaries(
    tmp_path, monkeypatch
):
    log = []

    def on_stage(stage):
        log.append(("stage", stage))

    _patch_ffmpeg(monkeypatch, log)
    directory = tmp_path / "out"
    directory.mkdir()

    output = FFmpegRenderer(on_stage=on_stage).render(
        make_project(), make_capture(tmp_path), directory
    )

    assert output == directory / "walkthrough.mp4"
    assert log[:2] == [("stage", "compose"), ("stage", "encode")]
    assert log[2] == ("ffmpeg", "opening.mp4")
    # Encode is announced exactly once, before the first encoding operation.
    assert [entry for entry in log if entry == ("stage", "encode")] == [
        ("stage", "encode")
    ]
    assert [entry for entry in log if entry == ("stage", "compose")] == [
        ("stage", "compose")
    ]


class _StubCapture:
    def __init__(self, log):
        self.log = log
        self.captured = None

    def capture(self, project, directory):
        self.log.append("capture")
        self.captured = True
        return CaptureResult(directory / "raw.mp4", [], 0.0)


class _StubRenderer:
    def __init__(self, log, on_stage=None):
        self.log = log
        self.on_stage = on_stage

    def render(self, project, capture, directory):
        self.log.append("render")
        if self.on_stage is not None:
            self.on_stage("compose")
            self.on_stage("encode")
        (directory / "visual-report.json").write_text(
            json.dumps({"summary": {}, "warnings": [], "notes": []}),
            encoding="utf-8",
        )
        return directory / "walkthrough.mp4"


def test_render_project_emits_pipeline_stages_before_validation_executes(
    tmp_path, monkeypatch
):
    log = []
    stages = []

    def on_stage(stage):
        stages.append(stage)
        log.append(("stage", stage))

    def fake_validate(path):
        log.append(("validate", "executed"))
        return {"path": str(path), "decode": "passed"}

    monkeypatch.setattr(cli, "validate_output", fake_validate)
    output = tmp_path / "output"
    output.mkdir()

    cli.render_project(
        make_project(),
        output,
        capture_provider=_StubCapture(log),
        renderer=_StubRenderer(log),
        on_stage=on_stage,
    )

    assert stages == ["preflight", "capture", "validate"]
    assert log.index(("stage", "preflight")) < log.index("capture")
    assert log.index("capture") < log.index("render")
    assert log.index(("stage", "validate")) < log.index(("validate", "executed"))


def test_render_project_forwards_stage_callback_to_default_renderer(
    tmp_path, monkeypatch
):
    log = []
    stages = []
    created = {}

    def on_stage(stage):
        stages.append(stage)

    def factory(*args, **kwargs):
        created["args"] = args
        created["kwargs"] = kwargs
        return _StubRenderer(log, on_stage=kwargs.get("on_stage"))

    monkeypatch.setattr(cli, "FFmpegRenderer", factory)
    monkeypatch.setattr(
        cli,
        "validate_output",
        lambda path: {"path": str(path), "decode": "passed"},
    )
    output = tmp_path / "output"
    output.mkdir()

    cli.render_project(
        make_project(),
        output,
        capture_provider=_StubCapture(log),
        on_stage=on_stage,
    )

    assert created["args"] == ()
    assert created["kwargs"] == {"on_stage": on_stage}
    assert stages == ["preflight", "capture", "compose", "encode", "validate"]
