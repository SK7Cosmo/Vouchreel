"""FFmpeg-backed audio probing for Assisted Narration (AN-2).

This module only inspects audio files. It reuses Vouchreel's existing FFmpeg
discovery (``render.ffmpeg_path``) and never synthesizes, trims or modifies
audio.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
import subprocess

from .render import ffmpeg_path


class AudioProbeError(RuntimeError):
    """Raised when an audio file is missing, empty, corrupt or undecodable."""


@dataclass(frozen=True)
class AudioProbe:
    """Validated audio metadata measured from the actual file."""

    duration_s: float
    codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    size_bytes: int = 0


_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")
_AUDIO_LINE = re.compile(r"Stream #\d+:\d+(?:\[[^\]]*\])?(?:\([^)]*\))?:\s*Audio:\s*([^,\s]+)")
_SAMPLE_RATE = re.compile(r"(\d+)\s*Hz")
_CHANNELS = re.compile(r"(\d+)\s*channels")


def _audio_properties(line: str | None) -> tuple[str | None, int | None, int | None]:
    if not line:
        return None, None, None
    codec_match = _AUDIO_LINE.search(line)
    codec = codec_match.group(1).rstrip(",") if codec_match else None
    sample_match = _SAMPLE_RATE.search(line)
    sample_rate = int(sample_match.group(1)) if sample_match else None
    if "mono" in line.lower():
        channels = 1
    elif "stereo" in line.lower():
        channels = 2
    else:
        channel_match = _CHANNELS.search(line.lower())
        channels = int(channel_match.group(1)) if channel_match else None
    return codec, sample_rate, channels


def _run(executable: str, arguments: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [executable, "-hide_banner", "-nostdin", *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise AudioProbeError(f"could not run FFmpeg for audio probing: {error}") from error


def probe_audio(path: str | Path) -> AudioProbe:
    """Validate that ``path`` is decodable audio and measure its duration.

    Raises :class:`AudioProbeError` for missing, empty, unsupported, corrupt
    or duration-less files. FFmpeg is discovered through the existing
    Vouchreel FFmpeg infrastructure.
    """
    audio_path = Path(path)
    if not audio_path.is_file():
        raise AudioProbeError(f"audio file not found: {audio_path}")
    try:
        size = audio_path.stat().st_size
    except OSError as error:
        raise AudioProbeError(f"cannot read audio file {audio_path}: {error}") from error
    if size <= 0:
        raise AudioProbeError(f"audio file is empty: {audio_path}")

    try:
        executable = ffmpeg_path()
    except Exception as error:
        raise AudioProbeError(f"FFmpeg is required to probe audio: {error}") from error

    info = _run(executable, ["-i", str(audio_path)])
    output = f"{info.stderr}\n{info.stdout}"
    duration_match = _DURATION.search(output)
    audio_line = next(
        (
            line.strip()
            for line in output.splitlines()
            if "Stream #" in line and "Audio:" in line
        ),
        None,
    )
    if not duration_match:
        detail = output.strip().splitlines()[-1] if output.strip() else "no output"
        raise AudioProbeError(
            f"unsupported or corrupt audio file {audio_path}: {detail}"
        )
    if not audio_line:
        raise AudioProbeError(f"audio file contains no audio stream: {audio_path}")
    hours, minutes, seconds = duration_match.groups()
    try:
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except ValueError as error:
        raise AudioProbeError(
            f"could not determine audio duration for {audio_path}"
        ) from error
    if not math.isfinite(duration) or duration <= 0:
        raise AudioProbeError(
            f"audio file has no usable duration: {audio_path} (duration {duration!r}s)"
        )

    decode = _run(
        executable,
        ["-v", "error", "-xerror", "-i", str(audio_path), "-map", "0:a:0", "-f", "null", "-"],
    )
    if decode.returncode != 0:
        detail = (decode.stderr or decode.stdout or "").strip()
        last_line = detail.splitlines()[-1] if detail else f"FFmpeg exited {decode.returncode}"
        raise AudioProbeError(
            f"audio file could not be decoded ({audio_path}): {last_line}"
        )
    codec, sample_rate, channels = _audio_properties(audio_line)
    return AudioProbe(
        duration_s=round(duration, 6),
        codec=codec,
        sample_rate=sample_rate,
        channels=channels,
        size_bytes=size,
    )
