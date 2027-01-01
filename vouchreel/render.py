from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
import json
import math
import os
import re
import shutil
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

from .annotations import (
    ANNOTATION_SAFE_MARGIN,
    AnnotationFrame,
    annotation_track,
    annotation_windows,
)
from .audio import AudioPlan, build_audio_mux_args, plan_audio
from .camera import (  # noqa: F401  re-exported for backward compatibility
    FPS,
    Shot,
    box_center,
    camera_keyframes,
    camera_shots,
    contains,
    crop_rect,
    ease_expression,
    effective_zoom,
    fit_zoom,
    framing_box,
    union_box,
    zoom_expressions,
)
from .config import Branding, Card, Project
from .fonts import font_file_candidates
from .interfaces import CaptureResult


WIDTH, HEIGHT = 1920, 1080
BODY_TOP = 12
BODY_MAX_WIDTH = 1680
BODY_MAX_HEIGHT = 900
CAPTION_WIDTH = 1560
CAPTION_SIZE = 32
CAPTION_MIN_SIZE = 21
CHAPTER_SIZE = 24
CHAPTER_MIN_SIZE = 17
CAPTION_BOTTOM = 26
CHAPTER_GAP = 8
LINE_HEIGHT = 1.2
ANNOTATION_SIZE = 28
ANNOTATION_MIN_SIZE = 16
ANNOTATION_MAX_WIDTH = 560
ANNOTATION_PADDING = 12.0
HOLD_LIMIT = 0.75
READING_SECONDS_PER_WORD = 0.3
READING_BASE_SECONDS = 1.0


def ffmpeg_env_override() -> tuple[str, str] | None:
    # VOUCHREEL_FFMPEG is the new name; DEMOFORGE_FFMPEG is kept as a
    # backwards-compatible alias for existing environments.
    for name in ("VOUCHREEL_FFMPEG", "DEMOFORGE_FFMPEG"):
        value = os.environ.get(name)
        if value:
            return value, name
    return None


def ffmpeg_on_path() -> str | None:
    return shutil.which("ffmpeg")


def ffmpeg_from_imageio() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def ffmpeg_path() -> str:
    override = ffmpeg_env_override()
    if override:
        return override[0]
    found = ffmpeg_on_path()
    if found:
        return found
    try:
        return ffmpeg_from_imageio()
    except ImportError as error:
        raise RuntimeError("FFmpeg not found. Install FFmpeg or vouchreel[ffmpeg].") from error


def run_ffmpeg(directory: Path, arguments: list[str], log: str = "ffmpeg.log") -> str:
    process = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-nostdin", "-y", *arguments],
        cwd=directory, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    with (directory / log).open("a", encoding="utf-8") as file:
        file.write(process.stderr + "\n")
    if process.returncode:
        raise RuntimeError(f"FFmpeg exited {process.returncode}. See {directory / log}\n{process.stderr[-1800:]}")
    return process.stderr


DURATION = re.compile(r"Duration: (\d+):(\d+):([\d.]+)")


def parse_duration(text: str) -> float | None:
    match = DURATION.search(text)
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def probe_duration(path: Path) -> float | None:
    process = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return parse_duration(process.stderr)


@dataclass
class Layout:
    ratio: float
    width: int
    height: int
    x: int
    y: int
    band_top: int
    band_height: int


def layout(project: Project) -> Layout:
    ratio = min(BODY_MAX_WIDTH / project.viewport_width, BODY_MAX_HEIGHT / project.viewport_height)
    width = int(project.viewport_width * ratio) // 2 * 2
    height = int(project.viewport_height * ratio) // 2 * 2
    x = (WIDTH - width) // 2
    return Layout(ratio, width, height, x, BODY_TOP, BODY_TOP + height, HEIGHT - BODY_TOP - height)


@dataclass
class Scene:
    start: float
    end: float
    caption: str = ""
    chapter: str = ""
    box: dict | None = None
    zoom: float = 1.0
    frame: dict | None = None
    cues: list = field(default_factory=list)


def scenes_from(capture: CaptureResult) -> list[Scene]:
    starts = {e.step: e for e in capture.events if e.kind == "story_start"}
    known = {field.name for field in fields(Scene)} - {"start", "end"}
    scenes = []
    for event in capture.events:
        if event.kind == "story_end" and event.step in starts:
            begin = starts[event.step]
            data = {key: value for key, value in begin.data.items() if key in known}
            scenes.append(Scene(begin.time, event.time, **data))
    return scenes


def hold_scenes(scenes: list[Scene], limit: float | None = None) -> list[Scene]:
    """Keep a caption on screen through the short gap before the next scene."""
    held = []
    for index, scene in enumerate(scenes):
        end = scene.end
        if index + 1 < len(scenes):
            end = max(end, min(scenes[index + 1].start, scene.end + HOLD_LIMIT))
        if limit is not None:
            end = min(end, max(scene.end, limit))
        held.append(replace(scene, end=end))
    return held


def timestamp(seconds: float, ass: bool = False) -> str:
    units = 100 if ass else 1000
    ticks = max(0, round(seconds * units))
    whole, fraction = divmod(ticks, units)
    hours, remainder = divmod(whole, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{'.' if ass else ','}{fraction:0{2 if ass else 3}d}"


def ass_color(hex_color: str) -> str:
    value = hex_color.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
        raise ValueError(f"Expected #RRGGBB color, got {hex_color}")
    return f"&H00{value[4:6]}{value[2:4]}{value[:2]}"


def ass_text(value: str) -> str:
    return value.replace("\\", "／").replace("{", "｛").replace("}", "｝")


def ass_block(value: str) -> str:
    return r"\N".join(ass_text(line) for line in value.splitlines())


def font(branding: Branding, size: int, bold: bool = False):
    candidates = [branding.font_file,
                  *font_file_candidates(branding.font, bold),
                  f"{branding.font}{' Bold' if bold else ''}.ttf",
                  str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / ("arialbd.ttf" if bold else "arial.ttf")),
                  "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    for candidate in candidates:
        if candidate:
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                pass
    return ImageFont.load_default(size=size)


def wrap(draw, value, face, width):
    lines = []
    for paragraph in value.splitlines():
        line = ""
        for word in paragraph.split():
            test = f"{line} {word}".strip()
            if line and draw.textlength(test, font=face) > width:
                lines.append(line)
                line = word
            else:
                line = test
        lines.append(line)
    return "\n".join(lines)


def fit_text(draw, value: str, brand: Branding, width: float, max_lines: int,
             max_height: float, start: int, minimum: int):
    """Largest font size that keeps the wrapped text inside its box."""
    if not value.strip():
        return start, "", 0, 0.0, True
    chosen = (minimum, value, 1, minimum * LINE_HEIGHT)
    for size in range(start, minimum - 1, -1):
        face = font(brand, size)
        wrapped = wrap(draw, value, face, width)
        lines = wrapped.splitlines() or [""]
        height = len(lines) * size * LINE_HEIGHT
        chosen = (size, wrapped, len(lines), height)
        if len(lines) <= max_lines and height <= max_height:
            return size, wrapped, len(lines), height, True
    size, wrapped, lines, height = chosen
    return size, wrapped, lines, height, False


@dataclass
class CaptionCuePlan:
    """One fitted cue on the body-relative ASS timeline."""

    text: str
    start: float
    end: float
    caption: str
    size: int
    lines: int
    height: float
    width: float
    overflow: bool


@dataclass
class CaptionPlan:
    step: int
    chapter: str
    chapter_size: int
    chapter_margin: int
    caption: str
    caption_size: int
    caption_lines: int
    caption_height: float
    caption_width: float
    overflow: bool
    cues: list[CaptionCuePlan] = field(default_factory=list)


def _cue_fields(raw) -> tuple[str, float, float] | None:
    """Read a cue whether it is a mapping (events/JSON) or a model/object."""
    if isinstance(raw, Mapping):
        text, start, end = raw.get("text"), raw.get("start"), raw.get("end")
    else:
        text = getattr(raw, "text", None)
        start = getattr(raw, "start", None)
        end = getattr(raw, "end", None)
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(start) and math.isfinite(end)):
        return None
    if start < 0 or end <= start:
        return None
    return text, start, end


def scene_cues(scene: Scene) -> list[tuple[str, float, float]]:
    """Scene cues as ordered ``(text, absolute_start, absolute_end)`` windows.

    Cue times are relative to the beginning of the scene. Absolute timestamps
    are body-relative, stay inside the scene's rendered interval, and are
    sorted chronologically for deterministic subtitle output.
    """
    windows = []
    for raw in scene.cues:
        fields_ = _cue_fields(raw)
        if fields_ is None:
            continue
        text, start, end = fields_
        absolute_start = scene.start + start
        absolute_end = min(scene.start + end, scene.end)
        if absolute_start >= scene.end or absolute_end <= absolute_start:
            continue
        windows.append((text, absolute_start, absolute_end))
    windows.sort(key=lambda item: (item[1], item[2], item[0]))
    return windows


def _fitted_cue(draw, project: Project, available: float, text: str,
                start: float, end: float) -> CaptionCuePlan:
    size, caption, lines, height, fits = fit_text(
        draw, text, project.branding, CAPTION_WIDTH,
        project.visuals.caption_max_lines, available, CAPTION_SIZE, CAPTION_MIN_SIZE)
    face = font(project.branding, size)
    width = max((draw.textlength(line, font=face) for line in caption.splitlines()), default=0.0)
    return CaptionCuePlan(
        text=text, start=start, end=end, caption=caption, size=size,
        lines=lines, height=height, width=width, overflow=not fits,
    )


def plan_captions(project: Project, scenes: list[Scene]) -> list[CaptionPlan]:
    info = layout(project)
    draw = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    chapter_room = CHAPTER_SIZE * LINE_HEIGHT
    available = max(40, info.band_height - CAPTION_BOTTOM - chapter_room - CHAPTER_GAP)
    plans = []
    for index, scene in enumerate(scenes, 1):
        chapter_size, chapter, _, _, _ = fit_text(
            draw, scene.chapter, project.branding, CAPTION_WIDTH, 1, chapter_room * 1.6,
            CHAPTER_SIZE, CHAPTER_MIN_SIZE)
        if scene.cues:
            cue_plans = [
                _fitted_cue(draw, project, available, text, start, end)
                for text, start, end in scene_cues(scene)
            ]
            if cue_plans:
                height = max(cue.height for cue in cue_plans)
                width = max(cue.width for cue in cue_plans)
                lines = max(cue.lines for cue in cue_plans)
                size = min(cue.size for cue in cue_plans)
                overflow = any(cue.overflow for cue in cue_plans)
            else:
                height, width, lines, size, overflow = 0.0, 0.0, 0, CAPTION_SIZE, False
            plans.append(CaptionPlan(
                step=index, chapter=chapter, chapter_size=chapter_size,
                chapter_margin=int(round(CAPTION_BOTTOM + height + CHAPTER_GAP)),
                caption="", caption_size=size, caption_lines=lines,
                caption_height=height, caption_width=width, overflow=overflow,
                cues=cue_plans,
            ))
            continue
        size, caption, lines, height, fits = fit_text(
            draw, scene.caption, project.branding, CAPTION_WIDTH,
            project.visuals.caption_max_lines, available, CAPTION_SIZE, CAPTION_MIN_SIZE)
        face = font(project.branding, size)
        width = max((draw.textlength(line, font=face) for line in caption.splitlines()), default=0.0)
        plans.append(CaptionPlan(
            step=index, chapter=chapter, chapter_size=chapter_size,
            chapter_margin=int(round(CAPTION_BOTTOM + height + CHAPTER_GAP)),
            caption=caption, caption_size=size, caption_lines=lines,
            caption_height=height, caption_width=width, overflow=not fits,
        ))
    return plans


@dataclass
class AnnotationPlan:
    step: int
    index: int
    text: str
    placement: str
    start: float
    end: float
    x: float
    y: float
    width: float
    height: float
    wrapped: str
    font_size: int
    segments: list[AnnotationFrame] = field(default_factory=list)
    missing_target: bool = False
    clamped: bool = False
    overflow: bool = False
    warnings: list[str] = field(default_factory=list)


def _measure_annotation(draw, project: Project, info: Layout, text: str):
    max_height = max(40.0, info.band_top - info.y - 2 * ANNOTATION_SAFE_MARGIN)
    max_width = WIDTH - 2 * ANNOTATION_SAFE_MARGIN
    chosen = None
    for size in range(ANNOTATION_SIZE, ANNOTATION_MIN_SIZE - 1, -2):
        face = font(project.branding, size)
        wrapped = wrap(draw, text, face, ANNOTATION_MAX_WIDTH)
        lines = wrapped.splitlines() or [""]
        text_width = max((draw.textlength(line, font=face) for line in lines), default=0.0)
        width = text_width + 2 * ANNOTATION_PADDING
        height = len(lines) * size * LINE_HEIGHT + 2 * ANNOTATION_PADDING
        chosen = (wrapped, width, height, size)
        if width <= max_width and height <= max_height:
            return chosen
    return chosen


def plan_annotations(project: Project, scenes: list[Scene]) -> list[AnnotationPlan]:
    windows = annotation_windows(project, scenes)
    if not windows:
        return []
    info = layout(project)
    draw = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    keyframes = camera_keyframes(project, scenes)
    plans: list[AnnotationPlan] = []
    for window in windows:
        wrapped, width, height, size = _measure_annotation(
            draw, project, info, window.annotation.text)
        segments = annotation_track(
            project, scenes, window, info, width, height, keyframes=keyframes)
        missing = any(segment.missing_target for segment in segments)
        clamped = any(segment.clamped for segment in segments)
        overflow = any(segment.overflow for segment in segments)
        label = window.annotation_index + 1
        warnings = []
        if missing:
            warnings.append(
                f"Step {window.step}: annotation {label} has no target geometry; "
                "using fallback placement."
            )
        if overflow:
            warnings.append(
                f"Step {window.step}: annotation {label} is too large for the safe area."
            )
        elif clamped:
            warnings.append(
                f"Step {window.step}: annotation {label} was shifted to stay inside the frame."
            )
        first = segments[0]
        plans.append(AnnotationPlan(
            step=window.step,
            index=label,
            text=window.annotation.text,
            placement=window.annotation.placement,
            start=window.start,
            end=window.end,
            x=first.x,
            y=first.y,
            width=width,
            height=height,
            wrapped=wrapped,
            font_size=size,
            segments=segments,
            missing_target=missing,
            clamped=clamped,
            overflow=overflow,
            warnings=warnings,
        ))
    return plans


def export_subtitles(project: Project, scenes: list[Scene], directory: Path) -> list[CaptionPlan]:
    brand = project.branding
    foreground, accent, background = map(ass_color, [brand.foreground, brand.accent, brand.background])
    annotation_plans = plan_annotations(project, scenes)
    annotation_style = ""
    if annotation_plans:
        annotation_style = (
            f"Style: Annotation,{brand.font},{ANNOTATION_SIZE},{foreground},{foreground},"
            f"{background},{background},0,0,0,0,100,100,0,0,3,{int(ANNOTATION_PADDING)},0,7,0,0,0,1\n"
        )
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Chapter,{brand.font},{CHAPTER_SIZE},{accent},{accent},{background},{background},-1,0,0,0,100,100,1,0,1,0,0,2,120,120,120,1
Style: Caption,{brand.font},{CAPTION_SIZE},{foreground},{foreground},{background},{background},0,0,0,0,100,100,0,0,1,0,0,2,120,120,{CAPTION_BOTTOM},1
{annotation_style}[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    plans = plan_captions(project, scenes)
    ass = [header]
    srt = []
    for step, (plan, scene) in enumerate(zip(plans, scenes), 1):
        start, end = timestamp(scene.start, True), timestamp(scene.end, True)
        if plan.chapter:
            ass.append(f"Dialogue: 0,{start},{end},Chapter,,0,0,{plan.chapter_margin},,"
                       f"{{\\fs{plan.chapter_size}}}{ass_block(plan.chapter)}\n")
        if scene.cues:
            for cue in plan.cues:
                ass.append(
                    f"Dialogue: 0,{timestamp(cue.start, True)},{timestamp(cue.end, True)},"
                    f"Caption,,0,0,{CAPTION_BOTTOM},,{{\\fs{cue.size}}}{ass_block(cue.caption)}\n"
                )
                srt.append(
                    f"{len(srt)+1}\n"
                    f"{timestamp(cue.start + project.opening.duration)} --> "
                    f"{timestamp(cue.end + project.opening.duration)}\n{cue.text}\n"
                )
        else:
            if plan.caption:
                ass.append(f"Dialogue: 0,{start},{end},Caption,,0,0,{CAPTION_BOTTOM},,"
                           f"{{\\fs{plan.caption_size}}}{ass_block(plan.caption)}\n")
            if scene.caption:
                srt.append(f"{len(srt)+1}\n"
                           f"{timestamp(scene.start + project.opening.duration)} --> "
                           f"{timestamp(scene.end + project.opening.duration)}\n{scene.caption}\n")
        for annotation in annotation_plans:
            if annotation.step != step:
                continue
            for segment in annotation.segments:
                ass.append(
                    f"Dialogue: 0,{timestamp(segment.start, True)},"
                    f"{timestamp(segment.end, True)},Annotation,,0,0,0,,"
                    f"{{\\an7\\fs{annotation.font_size}\\pos({segment.x:.1f},{segment.y:.1f})}}"
                    f"{ass_block(annotation.wrapped)}\n"
                )
    (directory / "captions.ass").write_text("".join(ass), encoding="utf-8")
    (directory / "walkthrough.srt").write_text("\n".join(srt), encoding="utf-8")
    return plans


def card_layout(draw, card: Card, brand: Branding):
    title = card.title
    title_size, title_bottom = 88, 360.0
    subtitle, body_size, bottom = card.subtitle, 45, 360.0
    for size in range(88, 55, -4):
        face = font(brand, size, True)
        title = wrap(draw, card.title, face, 1690)
        title_bottom = draw.multiline_textbbox((100, 360), title, font=face, spacing=12)[3]
        for body in range(45, 29, -3):
            body_face = font(brand, body)
            subtitle = wrap(draw, card.subtitle, body_face, 1570)
            bottom = draw.multiline_textbbox((100, title_bottom + 38), subtitle,
                                             font=body_face, spacing=12)[3]
            if bottom <= 900:
                return size, title, title_bottom, body, subtitle, bottom
    return title_size, title, title_bottom, body_size, subtitle, bottom


def make_card(card: Card, brand: Branding, path: Path) -> dict:
    image = Image.new("RGB", (WIDTH, HEIGHT), brand.background)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((100, 92, 156, 148), radius=16, fill=brand.accent)
    draw.line((116, 121, 127, 132, 143, 110), fill=brand.background, width=6, joint="curve")
    draw.text((175, 102), brand.name, font=font(brand, 34, True), fill=brand.foreground)
    draw.line((100, 188, 1820, 188), fill=brand.accent, width=2)
    draw.text((100, 300), card.eyebrow.upper(), font=font(brand, 30, True), fill=brand.accent)
    title_size, title, title_bottom, body_size, subtitle, bottom = card_layout(draw, card, brand)
    draw.multiline_text((100, 360), title, font=font(brand, title_size, True),
                        fill=brand.foreground, spacing=12)
    draw.multiline_text((100, title_bottom + 38), subtitle, font=font(brand, body_size),
                        fill=brand.foreground, spacing=12)
    draw.rounded_rectangle((100, 945, 420, 955), radius=5, fill=brand.accent)
    image.save(path)
    return {"title_size": title_size, "subtitle_size": body_size,
            "bottom": round(bottom, 1), "overflow": bottom > 900}


def _annotation_diagnostics(plan: AnnotationPlan) -> dict:
    return {
        "step": plan.step,
        "index": plan.index,
        "text": plan.text,
        "placement": plan.placement,
        "start": round(plan.start, 3),
        "end": round(plan.end, 3),
        "position": {"x": round(plan.x, 1), "y": round(plan.y, 1)},
        "size": {"width": round(plan.width, 1), "height": round(plan.height, 1)},
        "missing_target": plan.missing_target,
        "clamped": plan.clamped,
        "overflow": plan.overflow,
        "warnings": list(plan.warnings),
    }


def diagnose(project: Project, scenes: list[Scene], capture: CaptureResult,
             plans: list[CaptionPlan], cards: dict,
             annotation_plans: list[AnnotationPlan] | None = None) -> dict:
    info = layout(project)
    warnings: list[str] = []
    notes: list[str] = []
    entries = []
    previous_end = None
    idle = 0.0
    for index, (scene, plan) in enumerate(zip(scenes, plans), 1):
        duration = scene.end - scene.start
        entry = {"step": index, "start": round(scene.start, 3), "end": round(scene.end, 3),
                 "duration": round(duration, 3)}
        if scene.box:
            frame = framing_box(project, scene.frame or scene.box)
            zoom = effective_zoom(project, scene)
            crop = crop_rect(project, frame, zoom)
            entry["camera"] = {
                "requested_zoom": scene.zoom,
                "effective_zoom": round(zoom, 3),
                "frame": {key: round(value, 2) for key, value in frame.items()},
                "crop": crop,
                "frame_visible": contains(crop, frame),
                "target_visible": contains(crop, scene.box),
            }
            if scene.zoom > zoom + 1e-3:
                notes.append(f"Step {index}: requested zoom {scene.zoom:.2f} limited to {zoom:.2f} "
                             "to keep the framed target in view.")
            if not contains(crop, scene.box):
                warnings.append(f"Step {index}: target box falls outside the camera crop.")
        entry["caption"] = {"size": plan.caption_size, "lines": plan.caption_lines,
                            "width": round(plan.caption_width, 1),
                            "chapter_size": plan.chapter_size, "overflow": plan.overflow}
        if plan.overflow:
            warnings.append(f"Step {index}: caption needs more room than the caption band "
                            f"provides at {plan.caption_size}px.")
        if scene.cues:
            entry["caption"]["cues"] = [
                {"start": round(cue.start, 3), "end": round(cue.end, 3),
                 "size": cue.size, "lines": cue.lines, "overflow": cue.overflow}
                for cue in plan.cues
            ]
            for cue in plan.cues:
                words = len(cue.text.split())
                needed = READING_BASE_SECONDS + READING_SECONDS_PER_WORD * words
                span = cue.end - cue.start
                if words and span + 0.05 < needed:
                    warnings.append(
                        f"Step {index}: caption cue ({span:.2f}s) may be too short for "
                        f"{words} words (about {needed:.1f}s at a comfortable reading pace)."
                    )
        else:
            words = len(scene.caption.split())
            needed = READING_BASE_SECONDS + READING_SECONDS_PER_WORD * words
            if scene.caption and duration + 0.05 < needed:
                warnings.append(f"Step {index}: {duration:.2f}s may be too short for {words} words "
                                f"(about {needed:.1f}s at a comfortable reading pace).")
        if previous_end is not None:
            gap = max(0.0, scene.start - previous_end)
            entry["gap"] = round(gap, 3)
            idle += gap
            if gap > 1.0:
                notes.append(f"Step {index}: {gap:.2f}s of idle time before this scene.")
        previous_end = scene.end
        entries.append(entry)
    for name, report in cards.items():
        if report["overflow"]:
            warnings.append(f"The {name} card text overflows its safe area "
                            f"({report['bottom']:.0f}px).")
    annotations_requested = any(action.annotations for action in project.workflow)
    if annotation_plans is None and annotations_requested:
        annotation_plans = plan_annotations(project, scenes)
    report = {
        "viewport": [project.viewport_width, project.viewport_height],
        "composition": {"body": [info.width, info.height], "offset": [info.x, info.y],
                        "scale": round(info.ratio, 4), "caption_band": info.band_height},
        "story_seconds": round(scenes[-1].end if scenes else 0.0, 3),
        "capture_seconds": round(capture.duration, 3),
        "idle_seconds": round(idle, 3),
        "cards": cards,
        "scenes": entries,
    }
    if annotations_requested:
        annotation_plans = annotation_plans or []
        report["annotations"] = [_annotation_diagnostics(plan) for plan in annotation_plans]
        for plan in annotation_plans:
            warnings.extend(plan.warnings)
    report["warnings"] = warnings
    report["notes"] = notes
    report["summary"] = {
        "scenes": len(entries),
        "zoomed": sum(1 for entry in entries
                      if entry.get("camera", {}).get("effective_zoom", 1) > 1.0),
        "camera_limited": sum(1 for entry in entries
                              if entry.get("camera", {}).get("requested_zoom", 1)
                              > entry.get("camera", {}).get("effective_zoom", 1) + 1e-3),
        "caption_overflow": sum(1 for plan in plans if plan.overflow),
        "warnings": len(warnings),
    }
    return report


ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS), "-an", "-threads", "4"]


def card_filter(card: Card, color: str, transition: float, style: str) -> str | None:
    """Visual fade filter for a card, or ``None`` for cut transitions."""
    if style == "cut":
        return None
    fade = min(transition, card.duration / 3)
    return (f"fade=t=in:d={fade}:color={color},"
            f"fade=t=out:st={card.duration-fade}:d={fade}:color={color}")


def body_filter_chain(project: Project, info: Layout, z: str, x: str, y: str,
                      fade_start: float, body_end: float, color: str) -> str:
    """Body FFmpeg filter chain; cut style removes only the visual fades."""
    transition = project.visuals.transition
    filters = (
        f"fps={FPS},zoompan=z='{z}':x='{x}':y='{y}':d=1:s={info.width}x{info.height}:fps={FPS},"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:{info.y}:color={color},ass=captions.ass"
    )
    if project.visuals.transition_style == "cut":
        return filters
    fade = max(0.1, body_end - fade_start)
    filters += f",fade=t=in:d={transition}:color={color}"
    filters += f",fade=t=out:st={fade_start:.3f}:d={fade:.3f}:color={color}"
    return filters


def plan_render_audio(
    project: Project,
    scenes: list[Scene],
    *,
    total_duration: float | None = None,
) -> AudioPlan:
    """Plan legacy audio and measure narration clips only when cues exist."""
    plan = plan_audio(
        project, scenes, project.opening.duration, total_duration=total_duration
    )
    if not plan.cues:
        return plan
    from .audio_probe import AudioProbeError, probe_audio

    durations: dict[str, float | None] = {}
    probe_errors: list[str] = []
    for index, action in enumerate(project.workflow, 1):
        narration = action.narration
        if not narration or narration in durations:
            continue
        if not Path(narration).is_file():
            continue
        try:
            durations[narration] = probe_audio(narration).duration_s
        except AudioProbeError as error:
            durations[narration] = None
            probe_errors.append(
                f"Step {index}: narration audio could not be probed: {error}. "
                "Rendering blocked."
            )
    plan = plan_audio(
        project,
        scenes,
        project.opening.duration,
        durations,
        total_duration=total_duration,
    )
    if probe_errors:
        plan.errors.extend(probe_errors)
        plan.warnings.extend(probe_errors)
    return plan


def mux_audio(plan: AudioPlan, video: Path, duration: float) -> None:
    """Mux a planned audio mix into an already silent video, preserving video."""
    resolved = AudioPlan(
        cues=[replace(cue, path=str(Path(cue.path).resolve())) for cue in plan.cues],
        warnings=plan.warnings,
    )
    if not any(cue.start < duration for cue in resolved.cues):
        return
    handle = tempfile.NamedTemporaryFile(
        dir=video.parent, prefix="walkthrough-audio-", suffix=".mp4", delete=False
    )
    temporary = Path(handle.name)
    handle.close()
    temporary.unlink(missing_ok=True)
    try:
        run_ffmpeg(
            video.parent,
            build_audio_mux_args(resolved, str(video.resolve()), duration, str(temporary)),
        )
        os.replace(temporary, video)
    finally:
        temporary.unlink(missing_ok=True)


class FFmpegRenderer:
    """Compose and encode a walkthrough.

    ``on_stage`` is an optional callback receiving truthful stage names:
    ``"compose"`` when composition begins and ``"encode"`` immediately before
    the first FFmpeg encoding operation. Callers that omit it keep the
    previous behaviour.
    """

    def __init__(self, on_stage=None):
        self._on_stage = on_stage

    def _emit_stage(self, stage: str) -> None:
        callback = self._on_stage
        if callback is not None:
            callback(stage)

    def render(self, project: Project, capture: CaptureResult, directory: Path) -> Path:
        directory = directory.resolve()
        self._emit_stage("compose")
        encode_started = False

        def emit_encode() -> None:
            nonlocal encode_started
            if encode_started:
                return
            encode_started = True
            self._emit_stage("encode")

        raw = scenes_from(capture)
        scenes = hold_scenes(raw, capture.duration)
        style = project.visuals.transition_style
        transition = project.visuals.transition

        # End the body after the final reading pause, fading over the recorder tail
        # instead of cutting into the last scene. Recorder padding is never shown.
        story_end = max((scene.end for scene in scenes), default=capture.duration)
        recording = probe_duration(capture.footage)
        if recording and recording > story_end + 0.1:
            if style == "cut":
                body_end = story_end
            else:
                body_end = min(story_end + transition, recording)
            fade_start = story_end
        else:
            body_end = capture.duration
            fade_start = max(0.0, body_end - transition)
        total_duration = (
            float(project.opening.duration)
            + float(body_end)
            + float(project.closing.duration)
        )

        managed_plan = None
        managed_source = None
        audio_plan: AudioPlan
        from .narration_alignment import (
            PLAN_FILENAME,
            audio_plan_from_managed_plan,
            build_managed_plan,
            is_managed_project,
            plan_path,
            write_plan,
        )

        managed_source = is_managed_project(project)
        if managed_source is not None:
            from .narration import NarrationError

            managed_plan = build_managed_plan(
                managed_source, project, raw, body_duration=body_end
            )
            write_plan(managed_plan, plan_path(managed_source))
            if managed_plan["blocking_errors"]:
                raise NarrationError(
                    "managed narration plan is blocked: "
                    + "; ".join(managed_plan["blocking_errors"])
                )
            audio_plan = audio_plan_from_managed_plan(
                project, managed_plan, managed_source.parent
            )
        else:
            from .narration import NarrationError

            audio_plan = plan_render_audio(
                project, raw, total_duration=total_duration
            )
            if audio_plan.errors:
                raise NarrationError(
                    "narration overflow blocks rendering: "
                    + "; ".join(audio_plan.errors)
                )

        plans = export_subtitles(project, scenes, directory)
        annotation_plans = plan_annotations(project, scenes)
        bg = project.branding.background
        color = "0x" + bg.lstrip("#")
        cards = {}
        for name, card in [("opening", project.opening), ("closing", project.closing)]:
            cards[name] = make_card(card, project.branding, directory / f"{name}.png")
            arguments = ["-loop", "1", "-framerate", str(FPS), "-i", f"{name}.png",
                         "-t", str(card.duration)]
            card_vf = card_filter(card, color, transition, style)
            if card_vf is not None:
                arguments += ["-vf", card_vf]
            emit_encode()
            run_ffmpeg(directory, [*arguments, *ENCODE, f"{name}.mp4"])
        info = layout(project)
        visual = diagnose(project, raw, capture, plans, cards,
                          annotation_plans=annotation_plans)
        visual["caption_hold_seconds"] = round(sum(held.end - scene.end
                                                  for held, scene in zip(scenes, raw)), 3)
        active_cues = [cue for cue in audio_plan.cues if cue.start < total_duration]
        plan_segments_by_key: dict[tuple[str, float], dict] = {}
        if managed_plan is not None and managed_source is not None:
            for segment in managed_plan.get("segments", []):
                if segment.get("audio"):
                    key = (
                        str((managed_source.parent / segment["audio"]).resolve()),
                        round(float(segment["start_s"]), 6),
                    )
                    plan_segments_by_key[key] = segment
        cues_payload = []
        for cue in audio_plan.cues:
            entry = {
                "kind": cue.kind,
                "path": cue.path,
                "start": cue.start,
                "volume": cue.volume,
            }
            segment = plan_segments_by_key.get(
                (str(Path(cue.path).resolve()), round(float(cue.start), 6))
            )
            if segment is not None:
                entry.update(
                    {
                        "end": segment["end_s"],
                        "segment_id": segment["id"],
                        "step": segment["step"],
                        "status": segment["status"],
                        "overflow_allowed": segment["overflow_allowed"],
                    }
                )
            elif cue.kind == "background":
                entry["end"] = round(total_duration, 3)
            cues_payload.append(entry)
        audio_report = {
            "enabled": bool(active_cues),
            "cues": cues_payload,
            "warnings": list(audio_plan.warnings),
        }
        if audio_plan.cues and not active_cues:
            audio_report["skipped"] = True
        visual["audio"] = audio_report
        if managed_plan is not None:
            visual["narration"] = {
                "plan": f"{Path('narration') / PLAN_FILENAME}".replace("\\", "/"),
                "approval_sha256": managed_plan.get("approval_sha256"),
                "timeline": managed_plan["timeline"],
                "segments": managed_plan["segments"],
                "warnings": list(managed_plan["warnings"]),
                "blocking_errors": list(managed_plan["blocking_errors"]),
            }
            for warning in list(managed_plan["warnings"]) + list(audio_plan.warnings):
                if warning not in visual["warnings"]:
                    visual["warnings"].append(warning)
            visual["summary"]["warnings"] = len(visual["warnings"])

        def write_visual_report() -> None:
            (directory / "visual-report.json").write_text(
                json.dumps(visual, indent=2), encoding="utf-8"
            )

        write_visual_report()
        z, x, y = zoom_expressions(project, scenes)
        filters = body_filter_chain(
            project, info, z, x, y, fade_start, body_end, color)
        emit_encode()
        run_ffmpeg(directory, ["-i", str(capture.footage.resolve()), "-filter_threads", "4",
            "-vf", filters, "-t", f"{body_end:.3f}", *ENCODE, "body.mp4"])
        (directory / "segments.txt").write_text("file 'opening.mp4'\nfile 'body.mp4'\nfile 'closing.mp4'\n")
        walkthrough = directory / "walkthrough.mp4"
        run_ffmpeg(directory, ["-f", "concat", "-safe", "0", "-i", "segments.txt",
            "-c", "copy", "-movflags", "+faststart", "walkthrough.mp4"])
        duration = probe_duration(walkthrough)
        if managed_plan is not None:
            from .narration import NarrationError

            if duration and abs(
                float(duration) - float(managed_plan["timeline"]["total_s"])
            ) > 0.001 and managed_source is not None:
                actual_body = max(
                    0.0,
                    float(duration)
                    - float(project.opening.duration)
                    - float(project.closing.duration),
                )
                refreshed = build_managed_plan(
                    managed_source, project, raw, body_duration=actual_body
                )
                write_plan(refreshed, plan_path(managed_source))
                if refreshed["blocking_errors"]:
                    raise NarrationError(
                        "managed narration plan is blocked after encoding: "
                        + "; ".join(refreshed["blocking_errors"])
                    )
                managed_plan = refreshed
                audio_plan = audio_plan_from_managed_plan(
                    project, managed_plan, managed_source.parent
                )
                visual["narration"]["timeline"] = managed_plan["timeline"]
                visual["narration"]["segments"] = managed_plan["segments"]
                visual["audio"]["enabled"] = any(
                    cue.start < float(duration) for cue in audio_plan.cues
                )
                write_visual_report()
        if audio_plan.cues:
            if not duration:
                raise RuntimeError(
                    f"Could not determine the duration of {walkthrough} for audio composition; "
                    "see ffmpeg.log"
                )
            if any(cue.start < float(duration) for cue in audio_plan.cues):
                mux_audio(audio_plan, walkthrough, float(duration))
        return walkthrough


def validate_output(path: Path) -> dict:
    path = path.resolve()
    result = run_ffmpeg(path.parent, ["-i", str(path), "-map", "0:v:0", "-map", "0:a:0?",
                                      "-f", "null", "-"], log="validation.log")
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", result)
    video_line = next((line for line in result.splitlines() if "Stream #" in line and "Video:" in line), "")
    if not duration or not re.search(r"1920x1080", video_line) or not re.search(r"\b30 fps", video_line):
        raise RuntimeError(f"Output does not match 1920x1080 at 30 FPS: {video_line}")
    audio_line = next((line for line in result.splitlines() if "Stream #" in line and "Audio:" in line), "")
    evidence = {}
    if audio_line:
        if not re.search(r"\baac\b", audio_line, re.IGNORECASE):
            raise RuntimeError(f"Output audio stream is not AAC: {audio_line}")
        evidence["audio"] = {"codec": "aac", "decode": "passed"}
    hours, minutes, seconds = map(float, duration.groups())
    return {"path": str(path), "duration_seconds": hours*3600+minutes*60+seconds,
            "resolution": [WIDTH, HEIGHT], "fps": FPS, "decode": "passed",
            **evidence, "bytes": path.stat().st_size}
