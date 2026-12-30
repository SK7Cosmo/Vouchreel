"""Pure audio planning and FFmpeg mix construction.

This module turns optional audio configuration into an absolute output
timeline and builds the FFmpeg filter graph used to mix it. It executes no
processes and imports no rendering code: callers inject clip durations, scene
intervals and the final video duration so planning and argument construction
are deterministic and unit-testable.

Timeline convention
-------------------
Scene timestamps are body-relative (``scene.start`` is measured from the first
body frame). The opening card precedes the body, so a narration clip attached
to a workflow step starts at::

    opening_duration + scene.start + narration_offset

The opening-card offset is applied only here, never to the scenes themselves.
Background audio starts at the full-video origin (``0.0``), covering the
opening card. Narration is anchored to its scene's original start time, not
to any extended caption-hold interval, and belongs to the body segment, so a
clip running past the last scene's end will be truncated at the end of the
body.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Mapping, Protocol, Sequence

from .config import Project


AudioKind = Literal["narration", "background"]


class SceneTiming(Protocol):
    """Minimum scene interface required for planning (body-relative seconds)."""

    start: float
    end: float


@dataclass(frozen=True)
class AudioCue:
    """One planned audio placement on the absolute output timeline."""

    kind: AudioKind
    path: str
    start: float
    volume: float


@dataclass
class AudioPlan:
    """Deterministically ordered cues, warnings and blocking errors."""

    cues: list[AudioCue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _duration_for(
    durations: Mapping[str | Path, float | None], path: str
) -> float | None:
    if path in durations:
        return durations[path]
    return durations.get(Path(path))


def plan_audio(
    project: Project,
    scenes: Sequence[SceneTiming],
    opening_duration: float,
    durations: Mapping[str | Path, float | None] | None = None,
    *,
    total_duration: float | None = None,
) -> AudioPlan:
    """Plan narration and background cues on the full-video timeline.

    ``scenes`` are the rendered scenes in workflow order; narration is paired
    with ``project.workflow`` by step position. ``durations`` maps an audio
    asset path to its measured length in seconds. Missing durations are
    allowed: the cue is still planned, only the length checks are skipped.

    Missing files are reported as warnings. Overflow beyond a scene's allowed
    window (or beyond the narrative body / total video duration) adds a
    blocking error as well as a warning; never silently truncates or extends
    the video. Cues are sorted by start time, then kind (narration first) and
    path so the result is deterministic.
    """
    durations = durations or {}
    cues: list[AudioCue] = []
    warnings: list[str] = []
    errors: list[str] = []
    epsilon = 1e-6

    background = project.audio.background
    if background:
        if not Path(background).is_file():
            warnings.append(f"Background audio not found: {background}")
        else:
            cues.append(AudioCue(
                kind="background",
                path=background,
                start=0.0,
                volume=project.audio.background_volume,
            ))

    body_end = opening_duration + max((scene.end for scene in scenes), default=0.0)
    for index, action in enumerate(project.workflow, 1):
        narration = action.narration
        if not narration:
            continue
        if index > len(scenes):
            warnings.append(
                f"Step {index}: narration skipped because no rendered scene "
                "exists for this step."
            )
            continue
        if not Path(narration).is_file():
            warnings.append(f"Step {index}: narration audio not found: {narration}")
            continue

        scene = scenes[index - 1]
        start = round(opening_duration + scene.start + action.narration_offset, 3)
        cues.append(AudioCue(
            kind="narration",
            path=narration,
            start=start,
            volume=project.audio.narration_volume,
        ))

        duration = _duration_for(durations, narration)
        if duration is None:
            continue
        scene_length = scene.end - scene.start
        offset = action.narration_offset
        available = max(0.0, scene_length - offset)
        if offset < -epsilon or offset >= scene_length - epsilon:
            message = (
                f"Step {index}: narration offset {offset:.3f}s is outside the "
                f"scene window 0.000..{scene_length:.3f}s "
                f"(available {available:.3f}s, duration {duration:.3f}s, "
                f"overrun {max(0.0, offset + duration - scene_length):.3f}s). "
                "Rendering blocked."
            )
            warnings.append(message)
            errors.append(message)
        elif offset + duration > scene_length + epsilon:
            overrun = offset + duration - scene_length
            message = (
                f"Step {index}: narration ({duration:.3f}s at offset "
                f"{offset:.3f}s) is longer than its scene ({scene_length:.3f}s) "
                f"by {overrun:.3f}s (available {available:.3f}s). "
                "Rendering blocked."
            )
            warnings.append(message)
            errors.append(message)
        overflow = start + duration - body_end
        if overflow > epsilon:
            message = (
                f"Step {index}: narration extends {overflow:.3f}s beyond the "
                "end of the narrative body. Rendering blocked."
            )
            warnings.append(message)
            errors.append(message)
        if total_duration is not None:
            total_overflow = start + duration - float(total_duration)
            if total_overflow > epsilon:
                message = (
                    f"Step {index}: narration extends {total_overflow:.3f}s "
                    f"beyond the total video duration {float(total_duration):.3f}s. "
                    "Rendering blocked."
                )
                warnings.append(message)
                errors.append(message)

    cues.sort(key=lambda cue: (cue.start, 0 if cue.kind == "narration" else 1, cue.path))
    return AudioPlan(cues=cues, warnings=warnings, errors=errors)


AUDIO_SAMPLE_RATE = 48_000
AUDIO_BITRATE = "192k"
AUDIO_LIMIT = 0.95


def _active_cues(plan: AudioPlan, duration: float) -> list[AudioCue]:
    """Cues that start before the end of the video."""
    return [cue for cue in plan.cues if cue.start < duration]


def build_audio_filter(plan: AudioPlan, duration: float) -> str:
    """Build the ``filter_complex`` graph that mixes a plan into one track.

    Input 0 is the silent composed video. Cue ``i`` is read from input
    ``i + 1`` (background inputs are looped by the caller so short tracks
    cover the whole video; every input is trimmed to ``duration``). Each cue
    is resampled to 48 kHz stereo, delayed to its absolute start time and
    scaled by its configured volume. Cues are mixed without FFmpeg's automatic
    1/N normalisation, then passed through a limiter so overlapping narration
    does not clip.
    """
    cues = _active_cues(plan, duration)
    if not cues:
        raise ValueError("no audio cues start within the video duration")
    chains: list[str] = []
    labels: list[str] = []
    for index, cue in enumerate(cues):
        chain = (
            f"[{index + 1}:a]aresample={AUDIO_SAMPLE_RATE},"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS,atrim=duration={duration:.3f},"
            f"volume={cue.volume:.3f}"
        )
        if cue.start > 0:
            chain += f",adelay={round(cue.start * 1000)}:all=1"
        chain += f"[a{index}]"
        chains.append(chain)
        labels.append(f"[a{index}]")
    pad = f"apad=whole_dur={duration:.3f},atrim=duration={duration:.3f},asetpts=PTS-STARTPTS[aout]"
    if len(labels) == 1:
        tail = f"{labels[0]}{pad}"
    else:
        tail = (
            f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:"
            "dropout_transition=0:normalize=0,"
            f"alimiter=limit={AUDIO_LIMIT}:level=0:latency=1,{pad}"
        )
    return ";".join([*chains, tail])


def build_audio_mux_args(
    plan: AudioPlan,
    video: str,
    duration: float,
    output: str,
) -> list[str]:
    """Build FFmpeg arguments that copy the silent video and add mixed AAC.

    ``plan.cues`` must be in the same order as the filter graph inputs: each
    background cue is opened with ``-stream_loop -1`` and trimmed by the
    filter graph, so a background track shorter than the video repeats instead
    of leaving silence at the end. Narration cues are not looped. The caller
    is responsible for resolving asset paths.
    """
    cues = _active_cues(plan, duration)
    if not cues:
        raise ValueError("no audio cues start within the video duration")
    arguments = ["-i", str(video)]
    for cue in cues:
        if cue.kind == "background":
            arguments += ["-stream_loop", "-1"]
        arguments += ["-i", cue.path]
    arguments += [
        "-filter_complex", build_audio_filter(plan, duration),
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", AUDIO_BITRATE,
        "-ar", str(AUDIO_SAMPLE_RATE),
        "-ac", "2",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(output),
    ]
    return arguments
