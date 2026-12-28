"""Pure annotation timing, camera mapping and placement mathematics.

Annotations are anchored to a browser element box. Because the rendered body
uses a moving ``zoompan`` crop, positions are mapped from viewport coordinates
through the camera crop and output composition rather than using raw browser
coordinates. This module has no FFmpeg or Pillow dependency.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .camera import FPS, EASINGS, camera_keyframes, crop_rect

if TYPE_CHECKING:
    from .config import Annotation, Project
    from .render import Layout, Scene


OUTPUT_WIDTH = 1920
OUTPUT_HEIGHT = 1080
ANNOTATION_GAP = 14.0
ANNOTATION_SAFE_MARGIN = 16.0
FALLBACK_MARGIN = 24.0


@dataclass(frozen=True)
class AnnotationWindow:
    scene_index: int
    step: int
    annotation_index: int
    annotation: "Annotation"
    start: float
    end: float


@dataclass(frozen=True)
class AnnotationPlacement:
    x: float
    y: float
    width: float
    height: float
    placement: str
    clamped: bool
    overflow: bool
    missing_target: bool


@dataclass(frozen=True)
class AnnotationFrame:
    start: float
    end: float
    x: float
    y: float
    width: float
    height: float
    placement: str
    clamped: bool
    overflow: bool
    missing_target: bool


def annotation_windows(project: "Project", scenes: list["Scene"]) -> list[AnnotationWindow]:
    """Scene-relative annotation intervals as absolute body-relative windows."""
    windows: list[AnnotationWindow] = []
    for scene_index, scene in enumerate(scenes):
        if scene_index >= len(project.workflow):
            continue
        action = project.workflow[scene_index]
        for annotation_index, annotation in enumerate(action.annotations):
            absolute_start = scene.start + annotation.start
            absolute_end = (scene.end if annotation.end is None
                            else min(scene.start + annotation.end, scene.end))
            if absolute_start >= scene.end or absolute_end <= absolute_start:
                continue
            windows.append(AnnotationWindow(
                scene_index=scene_index,
                step=scene_index + 1,
                annotation_index=annotation_index,
                annotation=annotation,
                start=absolute_start,
                end=absolute_end,
            ))
    return windows


def evaluate_keyframes(points: list[tuple[float, float]], time: float,
                       easing: str = "cosine") -> float:
    """Evaluate cleaned camera keyframes with the same semantics as the ASS/FFmpeg expression."""
    if easing not in EASINGS:
        raise ValueError(f"Unsupported camera easing: {easing!r}")
    if not points:
        return 0.0
    if len(points) == 1:
        return points[0][1]
    segments = []
    for (start, first), (end, second) in zip(points, points[1:]):
        if (end - start) * FPS < 0.5:
            continue
        segments.append((start, first, end, second))
    for start, first, end, second in segments:
        if start <= time <= end:
            ratio = max(0.0, min(1.0, (time - start) / (end - start)))
            if easing == "linear":
                eased = ratio
            else:
                eased = 0.5 - 0.5 * math.cos(math.pi * ratio)
            return first + (second - first) * eased
    return points[-1][1]


def camera_state_at(project: "Project", scenes: list["Scene"], time: float, *,
                    keyframes=None, easing: str | None = None
                    ) -> tuple[float, float, float]:
    """Return ``(zoom, focal_x, focal_y)`` at an absolute body-relative time."""
    zoom_points, x_points, y_points = (
        camera_keyframes(project, scenes) if keyframes is None else keyframes
    )
    easing = project.visuals.easing if easing is None else easing
    return (
        evaluate_keyframes(zoom_points, time, easing),
        evaluate_keyframes(x_points, time, easing),
        evaluate_keyframes(y_points, time, easing),
    )


def crop_at(project: "Project", zoom: float, focal_x: float, focal_y: float) -> dict:
    """Camera crop for a zoom and focal point, using the existing crop formula."""
    viewport_width, viewport_height = project.viewport_width, project.viewport_height
    frame = {
        "x": focal_x - viewport_width / 2,
        "y": focal_y - viewport_height / 2,
        "width": viewport_width,
        "height": viewport_height,
    }
    return crop_rect(project, frame, zoom)


def viewport_to_output(project: "Project", info: "Layout", crop: dict,
                       x: float, y: float) -> tuple[float, float]:
    """Map a viewport point through the camera crop and body padding/scale."""
    scale_x = info.width / crop["width"]
    scale_y = info.height / crop["height"]
    return (
        info.x + (x - crop["x"]) * scale_x,
        info.y + (y - crop["y"]) * scale_y,
    )


def map_box_to_output(project: "Project", info: "Layout", crop: dict,
                      box: dict) -> dict:
    """Map a browser viewport box into composed output coordinates."""
    left, top = viewport_to_output(project, info, crop, box["x"], box["y"])
    right, bottom = viewport_to_output(
        project, info, crop, box["x"] + box["width"], box["y"] + box["height"]
    )
    return {
        "x": left,
        "y": top,
        "width": right - left,
        "height": bottom - top,
    }


def _safe_bounds(info: "Layout", label_width: float, label_height: float):
    safe_left = ANNOTATION_SAFE_MARGIN
    safe_top = max(ANNOTATION_SAFE_MARGIN, info.y + 4.0)
    safe_right = OUTPUT_WIDTH - ANNOTATION_SAFE_MARGIN
    safe_bottom = max(safe_top, info.band_top - ANNOTATION_SAFE_MARGIN)
    overflow = (label_width > safe_right - safe_left
                or label_height > safe_bottom - safe_top)
    max_x = max(safe_left, safe_right - label_width)
    max_y = max(safe_top, safe_bottom - label_height)
    return safe_left, safe_top, max_x, max_y, overflow


def place_annotation(project: "Project", info: "Layout", crop: dict | None,
                     box: dict | None, placement: str, label_width: float,
                     label_height: float, offset: float = 0.0) -> AnnotationPlacement:
    """Place a label beside its mapped target box, clamped inside the body frame."""
    safe_left, safe_top, max_x, max_y, overflow = _safe_bounds(
        info, label_width, label_height
    )
    missing = crop is None or box is None or box.get("width", 0) <= 0 or box.get("height", 0) <= 0
    if missing:
        x = info.x + FALLBACK_MARGIN
        y = info.y + FALLBACK_MARGIN
    else:
        mapped = map_box_to_output(project, info, crop, box)
        left, top = mapped["x"], mapped["y"]
        right = left + mapped["width"]
        bottom = top + mapped["height"]
        center_x = (left + right) / 2
        center_y = (top + bottom) / 2
        distance = ANNOTATION_GAP + offset
        if placement == "above":
            x = center_x - label_width / 2
            y = top - distance - label_height
        elif placement == "below":
            x = center_x - label_width / 2
            y = bottom + distance
        elif placement == "left":
            x = left - distance - label_width
            y = center_y - label_height / 2
        else:
            x = right + distance
            y = center_y - label_height / 2
    clamped_x = min(max(x, safe_left), max_x)
    clamped_y = min(max(y, safe_top), max_y)
    clamped = abs(clamped_x - x) > 0.5 or abs(clamped_y - y) > 0.5
    return AnnotationPlacement(
        x=clamped_x,
        y=clamped_y,
        width=label_width,
        height=label_height,
        placement=placement,
        clamped=clamped,
        overflow=overflow,
        missing_target=bool(missing),
    )


def annotation_track(project: "Project", scenes: list["Scene"], window: AnnotationWindow,
                     info: "Layout", label_width: float, label_height: float, *,
                     keyframes=None, easing: str | None = None) -> list[AnnotationFrame]:
    """Sample a label's mapped position per output frame and merge static runs."""
    scene = scenes[window.scene_index]
    box = scene.box if isinstance(scene.box, dict) else None
    if box is not None:
        try:
            if float(box.get("width", 0)) <= 0 or float(box.get("height", 0)) <= 0:
                box = None
        except (TypeError, ValueError):
            box = None
    keyframes = camera_keyframes(project, scenes) if keyframes is None else keyframes
    easing = project.visuals.easing if easing is None else easing
    raw: list[dict] = []

    def append_segment(start: float, end: float, placed: AnnotationPlacement):
        key = (round(placed.x, 1), round(placed.y, 1), placed.missing_target)
        if (raw and raw[-1]["key"] == key
                and abs(raw[-1]["end"] - start) < 1e-6):
            raw[-1]["end"] = end
            raw[-1]["clamped"] = raw[-1]["clamped"] or placed.clamped
            raw[-1]["overflow"] = raw[-1]["overflow"] or placed.overflow
            return
        raw.append({
            "key": key, "start": start, "end": end,
            "x": key[0], "y": key[1],
            "clamped": placed.clamped, "overflow": placed.overflow,
            "missing_target": placed.missing_target,
        })

    if box is None:
        placed = place_annotation(
            project, info, None, None, window.annotation.placement,
            label_width, label_height, window.annotation.offset,
        )
        append_segment(window.start, window.end, placed)
    else:
        first_frame = math.floor(window.start * FPS + 1e-9)
        last_frame = math.ceil(window.end * FPS - 1e-9)
        for frame_index in range(first_frame, last_frame):
            segment_start = max(window.start, frame_index / FPS)
            segment_end = min(window.end, (frame_index + 1) / FPS)
            if segment_end - segment_start <= 1e-9:
                continue
            middle = (segment_start + segment_end) / 2
            zoom, focal_x, focal_y = camera_state_at(
                project, scenes, middle, keyframes=keyframes, easing=easing
            )
            crop = crop_at(project, zoom, focal_x, focal_y)
            placed = place_annotation(
                project, info, crop, box, window.annotation.placement,
                label_width, label_height, window.annotation.offset,
            )
            append_segment(segment_start, segment_end, placed)

    return [
        AnnotationFrame(
            start=item["start"], end=item["end"], x=item["x"], y=item["y"],
            width=label_width, height=label_height,
            placement=window.annotation.placement,
            clamped=item["clamped"], overflow=item["overflow"],
            missing_target=item["missing_target"],
        )
        for item in raw
    ]
