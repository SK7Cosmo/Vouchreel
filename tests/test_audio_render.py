"""Tests for M2.7 Slice 2: FFmpeg audio composition."""

from __future__ import annotations

import array
import json
import math
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from vouchreel import render as render_module
from vouchreel.audio import (
    AudioCue,
    AudioPlan,
    build_audio_filter,
    build_audio_mux_args,
)
from vouchreel.config import Action, AudioOptions, Card, Project
from vouchreel.events import Event
from vouchreel.interfaces import CaptureResult
from vouchreel.render import FFmpegRenderer, ffmpeg_path, plan_render_audio, validate_output
from vouchreel.render import Scene


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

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


def write_tone(path: Path, duration: float, frequency: float = 440.0,
               amplitude: float = 0.4, rate: int = 48000) -> str:
    path.write_bytes(b"")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        frames = bytearray()
        for index in range(int(duration * rate)):
            value = int(amplitude * 32767 * math.sin(2 * math.pi * frequency * index / rate))
            frames += struct.pack("<h", value)
        output.writeframes(bytes(frames))
    return str(path)


def write_video(ffmpeg: str, path: Path, duration: float,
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


def decode_mono(path: Path, rate: int = 8000) -> array.array:
    process = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-nostdin", "-i", str(path),
         "-map", "0:a:0", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
        capture_output=True,
    )
    assert process.returncode == 0, process.stderr[-1000:]
    samples = array.array("h")
    samples.frombytes(process.stdout[:len(process.stdout) // 2 * 2])
    return samples


def peak(samples: array.array, rate: int, start: float, end: float) -> int:
    window = samples[int(start * rate):int(end * rate)]
    return max((abs(value) for value in window), default=0)


def make_project(workflow, *, audio=None, opening_duration=2.0,
                 viewport=(800, 450)) -> Project:
    return Project(
        url="file:///fixture/index.html",
        viewport_width=viewport[0],
        viewport_height=viewport[1],
        opening=Card(title="Open", subtitle="Open", duration=opening_duration),
        closing=Card(title="Close", subtitle="Close", duration=2.0),
        audio=audio or AudioOptions(),
        workflow=workflow,
    )


def capture_with_scenes(footage: Path, spans: list[tuple[float, float]],
                        duration: float) -> CaptureResult:
    events = []
    for index, (start, end) in enumerate(spans, 1):
        events.append(Event("story_start", start, index, {
            "caption": f"Step {index}", "chapter": "",
            "box": None, "frame": None, "zoom": 1.0,
        }))
        events.append(Event("story_end", end, index, {}))
    return CaptureResult(footage, events, duration)


def count_ffmpeg_calls(monkeypatch) -> list[list[str]]:
    calls: list[list[str]] = []
    original = render_module.run_ffmpeg

    def recording(directory, arguments, log="ffmpeg.log"):
        calls.append(list(arguments))
        return original(directory, arguments, log)

    monkeypatch.setattr(render_module, "run_ffmpeg", recording)
    return calls


# ---------------------------------------------------------------------------
# Pure filter and argument construction
# ---------------------------------------------------------------------------

def test_filter_for_single_narration_cue_has_no_mix():
    plan = AudioPlan(cues=[AudioCue("narration", "voice.wav", 0.0, 0.8)])
    graph = build_audio_filter(plan, 12.0)
    assert "[1:a]" in graph
    assert "volume=0.800" in graph
    assert "atrim=duration=12.000" in graph
    assert "adelay" not in graph
    assert "amix" not in graph
    assert graph.endswith("[aout]")


def test_filter_delays_multiple_cues_and_mixes_without_normalisation():
    plan = AudioPlan(cues=[
        AudioCue("narration", "one.wav", 2.5, 1.0),
        AudioCue("narration", "two.wav", 4.0, 0.5),
        AudioCue("background", "bed.mp3", 0.0, 0.15),
    ])
    graph = build_audio_filter(plan, 30.0)
    assert "adelay=2500:all=1" in graph
    assert "adelay=4000:all=1" in graph
    assert "amix=inputs=3:duration=longest:dropout_transition=0:normalize=0" in graph
    assert "alimiter=limit=0.95:level=0:latency=1" in graph
    assert "volume=0.150" in graph
    assert "volume=0.500" in graph


def test_mux_args_loop_background_only_and_encode_aac():
    plan = AudioPlan(cues=[
        AudioCue("background", "bed.mp3", 0.0, 0.2),
        AudioCue("narration", "voice.wav", 1.0, 1.0),
    ])
    args = build_audio_mux_args(plan, "silent.mp4", 8.0, "mixed.mp4")
    assert args[:2] == ["-i", "silent.mp4"]
    assert args.count("-stream_loop") == 1
    background_at = args.index("-stream_loop")
    assert args[background_at:background_at + 4] == [
        "-stream_loop", "-1", "-i", "bed.mp3"]
    assert "voice.wav" in args
    first_map = args.index("-map")
    assert args[first_map:first_map + 2] == ["-map", "0:v:0"]
    second_map = args.index("-map", first_map + 1)
    assert args[second_map:second_map + 2] == ["-map", "[aout]"]
    assert args[args.index("-c:v") + 1] == "copy"
    assert args[args.index("-c:a") + 1] == "aac"
    assert args[args.index("-t") + 1] == "8.000"
    assert args[-1] == "mixed.mp4"


def test_cue_starting_after_video_end_is_dropped_and_empty_raises():
    plan = AudioPlan(cues=[AudioCue("narration", "late.wav", 9.0, 1.0)])
    with pytest.raises(ValueError):
        build_audio_filter(plan, 5.0)
    with pytest.raises(ValueError):
        build_audio_mux_args(plan, "silent.mp4", 5.0, "out.mp4")

    mixed = AudioPlan(cues=[
        AudioCue("narration", "late.wav", 9.0, 1.0),
        AudioCue("background", "bed.mp3", 0.0, 0.2),
    ])
    args = build_audio_mux_args(mixed, "silent.mp4", 5.0, "out.mp4")
    assert "late.wav" not in args
    assert "bed.mp3" in args


def test_plan_render_audio_probes_only_when_cues_exist(tmp_path, monkeypatch):
    def fail(_path):
        raise AssertionError("probe_duration should not be called")

    monkeypatch.setattr(render_module, "probe_duration", fail)
    silent = make_project([Action(action="wait")])
    assert plan_render_audio(silent, [Scene(0.0, 2.0)]).cues == []

    missing = make_project([Action(action="wait", narration=str(tmp_path / "nope.wav"))])
    plan = plan_render_audio(missing, [Scene(0.0, 2.0)])
    assert plan.cues == []
    assert any("not found" in warning for warning in plan.warnings)


def test_plan_render_audio_injects_probed_durations(tmp_path, monkeypatch):
    asset = write_tone(tmp_path / "voice.wav", 1.0)
    monkeypatch.setattr(
        "vouchreel.audio_probe.probe_audio",
        lambda path: type("Probe", (), {"duration_s": 3.0})(),
    )
    project = make_project([Action(action="wait", narration=asset)])
    plan = plan_render_audio(project, [Scene(0.0, 2.0)])
    assert len(plan.cues) == 1
    assert any("longer than its scene" in warning for warning in plan.warnings)
    assert plan.errors


def test_mux_audio_uses_temporary_file_and_replaces_atomically(tmp_path, monkeypatch):
    video = tmp_path / "walkthrough.mp4"
    video.write_bytes(b"original")
    plan = AudioPlan(cues=[AudioCue("narration", "voice.wav", 0.0, 1.0)])
    seen = {}

    def fake_run(directory, arguments, log="ffmpeg.log"):
        seen["directory"] = directory
        seen["arguments"] = arguments
        output = Path(arguments[-1])
        assert output != video
        assert output.name.startswith("walkthrough-audio-")
        output.write_bytes(b"muxed")

    monkeypatch.setattr(render_module, "run_ffmpeg", fake_run)
    render_module.mux_audio(plan, video, 5.0)
    assert video.read_bytes() == b"muxed"
    assert seen["directory"] == tmp_path
    assert seen["arguments"][-1].endswith(".mp4")
    assert not any(tmp_path.glob("walkthrough-audio-*"))


def test_mux_audio_cleans_up_temporary_file_on_failure(tmp_path, monkeypatch):
    video = tmp_path / "walkthrough.mp4"
    video.write_bytes(b"original")
    plan = AudioPlan(cues=[AudioCue("narration", "voice.wav", 0.0, 1.0)])

    def failing_run(directory, arguments, log="ffmpeg.log"):
        Path(arguments[-1]).write_bytes(b"partial")
        raise RuntimeError("boom")

    monkeypatch.setattr(render_module, "run_ffmpeg", failing_run)
    with pytest.raises(RuntimeError, match="boom"):
        render_module.mux_audio(plan, video, 5.0)
    assert video.read_bytes() == b"original"
    assert not any(tmp_path.glob("walkthrough-audio-*"))


def test_mux_audio_skips_when_no_cue_starts_within_video(tmp_path, monkeypatch):
    video = tmp_path / "walkthrough.mp4"
    video.write_bytes(b"original")
    plan = AudioPlan(cues=[AudioCue("narration", "late.wav", 9.0, 1.0)])
    monkeypatch.setattr(render_module, "run_ffmpeg", lambda *a, **k: pytest.fail("called"))
    render_module.mux_audio(plan, video, 5.0)
    assert video.read_bytes() == b"original"


# ---------------------------------------------------------------------------
# FFmpeg integration
# ---------------------------------------------------------------------------

def test_silent_project_keeps_existing_render_path(tmp_path, ffmpeg_bin, monkeypatch):
    footage = write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.4)
    project = make_project([Action(action="wait")])
    capture = capture_with_scenes(footage, [(0.2, 1.8)], 2.4)
    calls = count_ffmpeg_calls(monkeypatch)
    directory = tmp_path / "out"; directory.mkdir()

    output = FFmpegRenderer().render(project, capture, directory)

    # opening card, body, closing card, concat. No audio mux invocation.
    assert len(calls) == 4
    assert all("-stream_loop" not in call for call in calls)
    evidence = validate_output(output)
    assert "audio" not in evidence
    assert evidence["duration_seconds"] > 5.5
    report = json.loads((directory / "visual-report.json").read_text())
    assert report["audio"] == {"enabled": False, "cues": [], "warnings": []}


def test_narrated_project_has_aac_audio_synced_to_scene_start(
    tmp_path, ffmpeg_bin, monkeypatch
):
    footage = write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.4)
    voice = write_tone(tmp_path / "voice.wav", 0.5, 880.0)
    project = make_project(
        [Action(action="wait", narration=voice, narration_offset=0.1)],
        audio=AudioOptions(narration_volume=0.5),
    )
    capture = capture_with_scenes(footage, [(0.25, 1.2)], 2.4)
    calls = count_ffmpeg_calls(monkeypatch)
    directory = tmp_path / "out"; directory.mkdir()

    output = FFmpegRenderer().render(project, capture, directory)

    assert len(calls) == 5
    evidence = validate_output(output)
    assert evidence["audio"] == {"codec": "aac", "decode": "passed"}
    report = json.loads((directory / "visual-report.json").read_text())
    assert report["audio"]["enabled"] is True
    assert report["audio"]["warnings"] == []
    cue = report["audio"]["cues"][0]
    expected = 2.0 + 0.25 + 0.1
    assert cue["start"] == pytest.approx(expected)
    assert cue["volume"] == 0.5

    rate = 8000
    samples = decode_mono(output, rate)
    assert abs(len(samples) / rate - evidence["duration_seconds"]) < 0.1
    assert peak(samples, rate, 0.2, expected - 0.15) < 80
    assert peak(samples, rate, expected + 0.15, expected + 0.4) > 1500
    assert peak(samples, rate, expected + 0.8, expected + 1.0) < 80


def test_background_overlapping_narration_is_mixed(
    tmp_path, ffmpeg_bin, monkeypatch
):
    footage = write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.4)
    music = write_tone(tmp_path / "music.wav", 0.7, 220.0)
    first = write_tone(tmp_path / "first.wav", 0.7, 440.0)
    second = write_tone(tmp_path / "second.wav", 0.8, 660.0)
    project = make_project(
        [
            Action(action="wait", narration=first),
            Action(action="wait", narration=second),
        ],
        audio=AudioOptions(background=music, background_volume=0.25,
                           narration_volume=0.8),
    )
    capture = capture_with_scenes(footage, [(0.2, 1.0), (1.0, 1.9)], 2.4)
    calls = count_ffmpeg_calls(monkeypatch)
    directory = tmp_path / "out"; directory.mkdir()

    output = FFmpegRenderer().render(project, capture, directory)

    assert len(calls) == 5
    mux = calls[-1]
    assert mux.count("-stream_loop") == 1
    assert "amix=inputs=3" in mux[mux.index("-filter_complex") + 1]
    evidence = validate_output(output)
    assert evidence["audio"]["codec"] == "aac"

    report = json.loads((directory / "visual-report.json").read_text())
    audio = report["audio"]
    assert len(audio["cues"]) == 3
    assert [cue["kind"] for cue in audio["cues"]].count("background") == 1
    assert not any("truncated" in warning for warning in audio["warnings"])
    starts = {cue["path"]: cue["start"] for cue in audio["cues"]}
    assert starts[first] == pytest.approx(2.0 + 0.2)
    assert starts[second] == pytest.approx(2.0 + 1.0)

    rate = 8000
    samples = decode_mono(output, rate)
    duration = evidence["duration_seconds"]
    assert abs(len(samples) / rate - duration) < 0.1
    # Background is shorter than the video but loops to cover opening and closing.
    assert peak(samples, rate, 0.0, 0.5) > 500
    assert peak(samples, rate, duration - 0.6, duration - 0.1) > 500
    # Narration is audible while the looped background plays underneath.
    assert peak(samples, rate, 2.3, 3.0) > 2000
    assert max(abs(value) for value in samples) <= 32767


def test_legacy_overflow_blocks_before_rendering(
    tmp_path, ffmpeg_bin, monkeypatch
):
    footage = write_video(ffmpeg_bin, tmp_path / "raw.mp4", 2.4)
    voice = write_tone(tmp_path / "voice.wav", 2.5, 440.0)
    project = make_project([Action(action="wait", narration=voice)])
    capture = capture_with_scenes(footage, [(0.2, 1.0)], 2.4)
    calls = count_ffmpeg_calls(monkeypatch)
    directory = tmp_path / "out"; directory.mkdir()

    with pytest.raises(Exception, match="blocks rendering"):
        FFmpegRenderer().render(project, capture, directory)
    assert calls == []


def test_validate_output_requires_aac_when_audio_present(
    tmp_path, ffmpeg_bin
):
    # Build a 1920x1080/30fps file with a non-AAC audio stream using the real
    # ffmpeg, then check validate_output rejects the codec.
    video = write_video(ffmpeg_bin, tmp_path / "base.mp4", 1.0, 1920, 1080)
    tone = write_tone(tmp_path / "tone.wav", 1.0)
    target = tmp_path / "bad-audio.mp4"
    process = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-nostdin", "-y", "-i", str(video), "-i", tone,
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "pcm_s16le",
         "-shortest", str(target)],
        capture_output=True, text=True,
    )
    assert process.returncode == 0, process.stderr[-1000:]
    with pytest.raises(RuntimeError, match="not AAC"):
        validate_output(target)
