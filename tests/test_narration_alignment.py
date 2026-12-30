"""Tests for AN-3: narration timeline planning, preview and render enforcement."""

from __future__ import annotations

import array
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import types
import wave

import pytest
from typer.testing import CliRunner

from vouchreel import render as render_module
from vouchreel.audio_probe import probe_audio
from vouchreel.cli import app, render_project
from vouchreel.config import Card, Project, dump_project
from vouchreel.events import Event
from vouchreel.interfaces import CaptureResult
from vouchreel.narration import (
    AudioEntry,
    AudioManifest,
    NarrationError,
    audio_manifest_path,
    write_audio_manifest,
)
from vouchreel.narration_alignment import (
    build_managed_plan,
    build_timeline,
    evaluate_narration_window,
    plan_path,
    preview_audio_path,
    preview_narration,
)
from vouchreel.narration_script import (
    ScriptSegment,
    NarrationScript,
    approval_path,
    approve_script,
    script_path,
    write_script,
)
from vouchreel.render import FFmpegRenderer, ffmpeg_path

runner = CliRunner()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_wav(
    path: Path,
    seconds: float,
    *,
    frequency: float = 440.0,
    rate: int = 16000,
    amplitude: float = 0.4,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for index in range(max(1, int(rate * seconds))):
        value = int(
            amplitude * 32767 * math.sin(2 * math.pi * frequency * index / rate)
        )
        frames += struct.pack("<h", value)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(frames))
    return path


def _write_project(
    tmp_path: Path,
    *,
    count: int = 1,
    offsets: list[float] | None = None,
    pauses: list[float] | None = None,
    opening: float = 2.0,
    closing: float = 2.0,
    name: str = "project.yaml",
) -> Path:
    offsets = offsets or [0.0] * count
    pauses = pauses or [0.0] * count
    actions = []
    for index in range(count):
        actions.append(
            {
                "action": "wait",
                "caption": f"Caption {index + 1}.",
                "cues": [
                    {"text": f"Cue {index + 1}.", "start": 0, "end": 0.5}
                ],
                "narration_offset": offsets[index],
                "pause": pauses[index],
            }
        )
    project = Project(
        url="https://example.com/",
        opening=Card(title="Open", subtitle="Open", duration=opening),
        closing=Card(title="Close", subtitle="Close", duration=closing),
        workflow=actions,
    )
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_project(project), encoding="utf-8")
    return path


def _managed_fixture(
    tmp_path: Path,
    durations: list[float],
    *,
    offsets: list[float] | None = None,
    overflow: list[str] | None = None,
    opening: float = 2.0,
    closing: float = 2.0,
    pauses: list[float] | None = None,
) -> Path:
    """Create a project with approved uploaded audio and an audio manifest."""
    count = len(durations)
    path = _write_project(
        tmp_path,
        count=count,
        offsets=offsets,
        pauses=pauses,
        opening=opening,
        closing=closing,
    )
    overflow = overflow or ["block"] * count
    segments = []
    entries = {}
    for index, duration in enumerate(durations, 1):
        relative = f"narration/step-{index:02d}.wav"
        uploaded_relative = f"uploads/step-{index:02d}.wav"
        uploaded = _write_wav(
            tmp_path / uploaded_relative, duration, frequency=440 + index * 40
        )
        audio = _write_wav(tmp_path / relative, duration, frequency=440 + index * 40)
        segments.append(
            ScriptSegment(
                id=f"seg-{index:03d}",
                step=index,
                text=f"Line {index}.",
                status="ready",
                overflow=overflow[index - 1],
                provenance={"kind": "uploaded_audio", "generator": "test"},
                uploaded_audio=uploaded_relative,
            )
        )
        probe = probe_audio(audio)
        entries[f"seg-{index:03d}"] = AudioEntry(
            step=index,
            audio=relative,
            audio_sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),
            duration_s=probe.duration_s,
            source="uploaded",
            status="uploaded",
            codec=probe.codec,
            sample_rate=probe.sample_rate,
            channels=probe.channels,
        )
    write_script(
        NarrationScript(schema_version=1, segments=segments),
        script_path(path),
    )
    approve_script(path)
    write_audio_manifest(
        AudioManifest(schema_version=1, segments=entries),
        audio_manifest_path(path),
    )
    return path


class FakeTimingCapture:
    def __init__(
        self,
        scenes: list[tuple[float, float]],
        footage: Path | None = None,
        duration: float | None = None,
    ):
        self.scenes = scenes
        self.footage = footage or Path("unused.mp4")
        self.duration = duration
        self.calls = 0

    def capture(self, project: Project, directory: Path) -> CaptureResult:
        self.calls += 1
        events = []
        for index, (start, end) in enumerate(self.scenes, 1):
            events.append(
                Event(
                    "story_start",
                    start,
                    index,
                    {
                        "caption": f"Caption {index}.",
                        "chapter": "",
                        "cues": [],
                        "box": None,
                        "frame": None,
                        "zoom": 1.0,
                    },
                )
            )
            events.append(Event("story_end", end, index, {}))
        duration = (
            self.duration
            if self.duration is not None
            else max((end for _, end in self.scenes), default=0.0)
        )
        return CaptureResult(self.footage, events, duration)


def _install_provider(monkeypatch, name: str, provider) -> str:
    module = types.ModuleType(name)
    module.provider = provider
    monkeypatch.setitem(sys.modules, name, module)
    return f"{name}:provider"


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


def _write_video(binary: str, path: Path, duration: float) -> Path:
    process = subprocess.run(
        [
            binary,
            "-hide_banner",
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x101C2B:s=800x450:r=30:d={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if process.returncode:
        raise RuntimeError(process.stderr)
    return path


def _decode_mono(path: Path, rate: int = 8000) -> array.array:
    process = subprocess.run(
        [
            ffmpeg_path(),
            "-hide_banner",
            "-nostdin",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            str(rate),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
    )
    assert process.returncode == 0, process.stderr[-1000:]
    samples = array.array("h")
    samples.frombytes(process.stdout[: len(process.stdout) // 2 * 2])
    return samples


def _peak(samples: array.array, rate: int, start: float, end: float) -> int:
    window = samples[int(start * rate) : int(end * rate)]
    return max((abs(value) for value in window), default=0)


# ---------------------------------------------------------------------------
# Pure timeline math and overflow policy
# ---------------------------------------------------------------------------


def test_timeline_boundaries_and_exact_scene_fit():
    project = Project(
        url="https://example.com/",
        opening=Card(title="Open", subtitle="Open", duration=2.0),
        closing=Card(title="Close", subtitle="Close", duration=2.0),
        workflow=[{"action": "wait"}],
    )
    timeline = build_timeline(
        project, [types.SimpleNamespace(start=1.5, end=4.0)]
    )
    assert timeline == {
        "opening_s": 2.0,
        "body_start_s": 2.0,
        "body_end_s": 6.0,
        "closing_s": 2.0,
        "total_s": 8.0,
    }
    window = evaluate_narration_window(
        opening_s=2.0,
        scene_start=1.5,
        scene_end=4.0,
        offset_s=0.5,
        duration_s=2.0,
        overflow_policy="block",
        total_s=8.0,
    )
    assert window["start_s"] == 4.0
    assert window["end_s"] == 6.0
    assert window["scene_start_s"] == 3.5
    assert window["scene_end_s"] == 6.0
    assert window["available_s"] == 2.0
    assert window["slack_s"] == 0.0
    assert window["overflow_s"] == 0.0
    assert window["status"] == "fits"
    assert window["overflow_allowed"] is False
    assert window["errors"] == []


def test_tiny_scene_overflow_is_blocked_by_default():
    window = evaluate_narration_window(
        opening_s=2.0,
        scene_start=1.5,
        scene_end=4.0,
        offset_s=0.5,
        duration_s=2.001,
        overflow_policy="block",
        total_s=8.0,
    )
    assert window["status"] == "overflow_blocked"
    assert window["overflow_s"] == pytest.approx(0.001)
    assert window["errors"]
    assert window["overflow_allowed"] is False


def test_offset_outside_scene_is_blocked():
    for offset in (-0.1, 3.0, 3.5):
        window = evaluate_narration_window(
            opening_s=1.0,
            scene_start=0.5,
            scene_end=3.5,
            offset_s=offset,
            duration_s=0.5,
            overflow_policy="spill",
            total_s=10.0,
        )
        assert window["status"] == "overflow_blocked"
        assert any("outside the valid scene window" in error for error in window["errors"])
        assert window["overflow_allowed"] is False


def test_spill_within_total_video_is_allowed_and_beyond_total_is_blocked():
    allowed = evaluate_narration_window(
        opening_s=1.0,
        scene_start=0.0,
        scene_end=2.0,
        offset_s=0.5,
        duration_s=2.0,
        overflow_policy="spill",
        total_s=4.0,
    )
    assert allowed["status"] == "overflow_allowed"
    assert allowed["overflow_allowed"] is True
    assert allowed["start_s"] == 1.5
    assert allowed["end_s"] == 3.5
    assert allowed["scene_end_s"] == 3.0
    assert allowed["overflow_s"] == 0.5
    assert allowed["warnings"]

    blocked = evaluate_narration_window(
        opening_s=1.0,
        scene_start=0.0,
        scene_end=2.0,
        offset_s=0.5,
        duration_s=2.0,
        overflow_policy="spill",
        total_s=3.2,
    )
    assert blocked["status"] == "overflow_blocked"
    assert blocked["overflow_allowed"] is False
    assert any("beyond total video duration" in error for error in blocked["errors"])


# ---------------------------------------------------------------------------
# Managed plan validation
# ---------------------------------------------------------------------------


def test_build_managed_plan_records_fits_and_spill(tmp_path):
    project_path = _managed_fixture(
        tmp_path, [0.5], offsets=[0.25], overflow=["spill"]
    )
    project = load_project_for_test(project_path)
    scenes = [types.SimpleNamespace(start=0.25, end=0.9)]
    plan = build_managed_plan(project_path, project, scenes)
    assert plan["blocking_errors"] == []
    assert plan["timeline"] == {
        "opening_s": 2.0,
        "body_start_s": 2.0,
        "body_end_s": 2.9,
        "closing_s": 2.0,
        "total_s": 4.9,
    }
    segment = plan["segments"][0]
    assert segment["id"] == "seg-001"
    assert segment["step"] == 1
    assert segment["duration_s"] == pytest.approx(0.5, abs=0.01)
    assert segment["offset_s"] == 0.25
    assert segment["start_s"] == 2.5
    assert segment["end_s"] == 3.0
    assert segment["scene_start_s"] == 2.25
    assert segment["scene_end_s"] == 2.9
    assert segment["overflow_s"] == pytest.approx(0.1)
    assert segment["overflow_policy"] == "spill"
    assert segment["overflow_allowed"] is True
    assert segment["status"] == "overflow_allowed"
    assert plan["warnings"]


def load_project_for_test(path: Path) -> Project:
    from vouchreel.config import load_project

    return load_project(path)


def test_build_managed_plan_strict_overflow_block(tmp_path):
    project_path = _managed_fixture(tmp_path, [0.8], offsets=[0.1])
    project = load_project_for_test(project_path)
    # Scene is 0.4s with a 0.1s offset => 0.3s available; 0.8s clip overruns 0.5s.
    scenes = [types.SimpleNamespace(start=0.1, end=0.5)]
    plan = build_managed_plan(project_path, project, scenes)
    segment = plan["segments"][0]
    assert segment["status"] == "overflow_blocked"
    assert segment["available_s"] == pytest.approx(0.3)
    assert segment["overflow_s"] == pytest.approx(0.5)
    assert segment["overflow_allowed"] is False
    assert any("exceeds the available scene window" in error for error in segment["errors"])
    assert plan["blocking_errors"]


def test_build_managed_plan_detects_missing_corrupt_and_tampered_audio(tmp_path):
    projects = []
    for name in ("missing", "corrupt", "tampered"):
        root = tmp_path / name
        project_path = _managed_fixture(root, [0.5])
        audio = root / "narration" / "step-01.wav"
        if name == "missing":
            audio.unlink()
        elif name == "corrupt":
            audio.write_bytes(b"not-real-audio")
        else:
            _write_wav(audio, 0.7, frequency=880)
        project = load_project_for_test(project_path)
        plan = build_managed_plan(
            project_path, project, [types.SimpleNamespace(start=0.0, end=2.0)]
        )
        projects.append((name, plan["segments"][0]["status"], plan["blocking_errors"]))
    statuses = {name: status for name, status, _ in projects}
    assert statuses == {
        "missing": "missing_audio",
        "corrupt": "probe_failed",
        "tampered": "stale_audio",
    }
    assert all(errors for _, _, errors in projects)


def test_build_managed_plan_detects_stale_approval(tmp_path):
    project_path = _managed_fixture(tmp_path, [0.5])
    script_file = script_path(project_path)
    script_file.write_text(
        script_file.read_text(encoding="utf-8").replace("Line 1.", "Changed line."),
        encoding="utf-8",
    )
    project = load_project_for_test(project_path)
    plan = build_managed_plan(
        project_path, project, [types.SimpleNamespace(start=0.0, end=2.0)]
    )
    assert plan["segments"][0]["status"] == "unapproved"
    assert plan["blocking_errors"]


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def test_preview_cli_no_audio_is_idempotent_and_never_calls_tts(
    tmp_path, monkeypatch
):
    project_path = _managed_fixture(tmp_path, [0.5], offsets=[0.25])
    capture = FakeTimingCapture([(0.25, 1.5)])
    spec = _install_provider(monkeypatch, "an3_preview_capture", capture)

    import vouchreel.narration as narration_module

    def forbidden(*args, **kwargs):
        raise AssertionError("preview must not invoke TTS/synthesis")

    monkeypatch.setattr(narration_module, "synthesize_project", forbidden)
    monkeypatch.setattr(
        narration_module, "load_narration_provider", forbidden
    )
    before = {
        path: path.read_bytes()
        for path in (
            project_path,
            script_path(project_path),
            approval_path(project_path),
            audio_manifest_path(project_path),
            tmp_path / "narration" / "step-01.wav",
            tmp_path / "uploads" / "step-01.wav",
        )
    }

    first = runner.invoke(
        app,
        [
            "narration",
            "preview",
            str(project_path),
            "--capture-provider",
            spec,
            "--no-audio",
        ],
    )
    assert first.exit_code == 0, first.output
    target = plan_path(project_path)
    assert target.is_file()
    plan = json.loads(target.read_text(encoding="utf-8"))
    assert plan["blocking_errors"] == []
    assert plan["segments"][0]["status"] == "fits"
    assert plan["segments"][0]["start_s"] == 2.5
    assert plan["segments"][0]["end_s"] == 3.0
    assert not preview_audio_path(project_path).exists()
    assert "Timeline:" in first.output
    assert "status=fits" in first.output
    first_plan_text = target.read_text(encoding="utf-8")

    second = runner.invoke(
        app,
        [
            "narration",
            "preview",
            str(project_path),
            "--capture-provider",
            spec,
            "--no-audio",
        ],
    )
    assert second.exit_code == 0, second.output
    assert target.read_text(encoding="utf-8") == first_plan_text
    assert capture.calls == 2
    for path, content in before.items():
        assert path.read_bytes() == content


def test_preview_cli_reports_blocked_plan_and_exits_nonzero(tmp_path, monkeypatch):
    project_path = _managed_fixture(tmp_path, [1.2], offsets=[0.0])
    capture = FakeTimingCapture([(0.0, 0.6)])
    spec = _install_provider(monkeypatch, "an3_blocked_capture", capture)
    result = runner.invoke(
        app,
        ["narration", "preview", str(project_path), "--capture-provider", spec],
    )
    assert result.exit_code != 0
    plan = json.loads(plan_path(project_path).read_text(encoding="utf-8"))
    assert plan["segments"][0]["status"] == "overflow_blocked"
    assert plan["blocking_errors"]
    assert not preview_audio_path(project_path).exists()


def test_preview_timing_edit_replans_without_resynthesis_or_reapproval(
    tmp_path, monkeypatch
):
    project_path = _managed_fixture(tmp_path, [0.5], offsets=[0.1])
    capture = FakeTimingCapture([(0.25, 1.5)])
    before = {
        path: path.read_bytes()
        for path in (
            script_path(project_path),
            approval_path(project_path),
            audio_manifest_path(project_path),
            tmp_path / "narration" / "step-01.wav",
        )
    }
    first = preview_narration(
        project_path, capture_provider=capture, render_audio=False
    )
    assert first["plan"]["segments"][0]["start_s"] == 2.35

    raw = project_path.read_text(encoding="utf-8")
    project_path.write_text(
        raw.replace("narration_offset: 0.1", "narration_offset: 0.4"),
        encoding="utf-8",
    )
    second = preview_narration(
        project_path, capture_provider=capture, render_audio=False
    )
    assert second["plan"]["segments"][0]["start_s"] == 2.65
    assert second["plan"]["blocking_errors"] == []
    for path, content in before.items():
        assert path.read_bytes() == content


# ---------------------------------------------------------------------------
# Render validation and drift enforcement
# ---------------------------------------------------------------------------


def test_render_preflight_blocks_before_capture_on_invalid_sidecars(
    tmp_path,
):
    class NoCapture:
        def __init__(self):
            self.called = False

        def capture(self, project, directory):
            self.called = True
            raise AssertionError("capture must not run when preflight fails")

    class NoRenderer:
        def render(self, *args, **kwargs):
            raise AssertionError("renderer must not run when preflight fails")

    for case in ("stale", "missing_audio", "tampered"):
        root = tmp_path / case
        project_path = _managed_fixture(root, [0.5])
        if case == "stale":
            script_file = script_path(project_path)
            script_file.write_text(
                script_file.read_text(encoding="utf-8").replace(
                    "Line 1.", "Changed line."
                ),
                encoding="utf-8",
            )
        elif case == "missing_audio":
            (root / "narration" / "step-01.wav").unlink()
        else:
            (root / "narration" / "step-01.wav").write_bytes(b"not-audio")
        capture = NoCapture()
        output = root / "out"
        with pytest.raises(NarrationError):
            render_project(
                project_path,
                output,
                capture_provider=capture,
                renderer=NoRenderer(),
            )
        assert capture.called is False


def test_render_blocks_on_fresh_capture_drift_before_muxing(
    tmp_path, monkeypatch
):
    project_path = _managed_fixture(tmp_path, [0.5], offsets=[0.1])
    # Preview/earlier timing fit, but fresh render capture is shorter.
    capture = FakeTimingCapture([(0.1, 0.45)], duration=0.8)
    monkeypatch.setattr(render_module, "probe_duration", lambda path: 1.0)
    calls = []
    monkeypatch.setattr(
        render_module,
        "run_ffmpeg",
        lambda *args, **kwargs: calls.append(args),
    )
    output = tmp_path / "out"
    with pytest.raises(NarrationError, match="blocked"):
        render_project(
            project_path,
            output,
            capture_provider=capture,
            renderer=FFmpegRenderer(),
        )
    assert calls == []
    assert capture.calls == 1
    plan = json.loads(plan_path(project_path).read_text(encoding="utf-8"))
    assert plan["segments"][0]["status"] == "overflow_blocked"
    assert plan["blocking_errors"]


# ---------------------------------------------------------------------------
# Real FFmpeg integration
# ---------------------------------------------------------------------------


def test_preview_renders_optional_audio_only_mix(
    tmp_path, ffmpeg_bin, monkeypatch
):
    project_path = _managed_fixture(tmp_path, [0.4], offsets=[0.25])
    capture = FakeTimingCapture([(0.2, 1.0)])
    spec = _install_provider(monkeypatch, "an3_audio_preview_capture", capture)
    result = runner.invoke(
        app,
        ["narration", "preview", str(project_path), "--capture-provider", spec],
    )
    assert result.exit_code == 0, result.output
    preview = preview_audio_path(project_path)
    assert preview.is_file()
    plan = json.loads(plan_path(project_path).read_text(encoding="utf-8"))
    start = plan["segments"][0]["start_s"]
    assert start == 2.45
    assert preview_audio_path(project_path).stat().st_size > 1000
    samples = _decode_mono(preview)
    assert len(samples) / 8000 == pytest.approx(plan["timeline"]["total_s"], abs=0.15)
    assert _peak(samples, 8000, max(0.0, start - 0.2), start - 0.05) < 80
    assert _peak(samples, 8000, start + 0.05, start + 0.3) > 500


def test_managed_render_plan_and_ffmpeg_output_timing_agree(
    tmp_path, ffmpeg_bin, monkeypatch
):
    project_path = _managed_fixture(tmp_path, [0.4], offsets=[0.25])
    footage = _write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.0)
    capture = FakeTimingCapture(
        [(0.2, 1.0)], footage=footage, duration=2.0
    )
    output = tmp_path / "out"
    evidence = render_project(
        project_path,
        output,
        capture_provider=capture,
        renderer=FFmpegRenderer(),
    )
    assert evidence["audio"] == {"codec": "aac", "decode": "passed"}
    plan = json.loads(plan_path(project_path).read_text(encoding="utf-8"))
    segment = plan["segments"][0]
    assert segment["status"] == "fits"
    assert segment["start_s"] == 2.45
    assert segment["end_s"] == pytest.approx(2.85, abs=0.01)
    assert plan["timeline"]["total_s"] == pytest.approx(
        evidence["duration_seconds"], abs=0.1
    )
    report = json.loads((output / "visual-report.json").read_text(encoding="utf-8"))
    assert report["narration"]["plan"] == "narration/plan.json"
    assert report["narration"]["segments"][0]["status"] == "fits"
    assert report["audio"]["enabled"] is True
    assert report["audio"]["cues"][0]["segment_id"] == "seg-001"
    assert report["audio"]["cues"][0]["overflow_allowed"] is False
    assert report["narration"]["blocking_errors"] == []

    rate = 8000
    samples = _decode_mono(output / "walkthrough.mp4", rate)
    assert abs(len(samples) / rate - evidence["duration_seconds"]) < 0.1
    start = segment["start_s"]
    assert _peak(samples, rate, max(0.0, start - 0.2), start - 0.05) < 80
    assert _peak(samples, rate, start + 0.05, start + 0.25) > 500
