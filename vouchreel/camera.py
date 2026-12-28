"""Camera mathematics: framing, zoom, keyframes and FFmpeg expressions.

Extracted from ``vouchreel/render.py`` per AD-011 / M2.5 Slice 1.
This module is independent of rendering orchestration: it knows about
``Project`` and ``Scene`` data only, never about FFmpeg subprocesses,
cards, captions or diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Project


FPS = 30


@dataclass
class Shot:
    start: float
    end: float
    zoom: float
    x: float
    y: float


def box_center(box: dict) -> tuple[float, float]:
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def union_box(first: dict, second: dict) -> dict:
    x0 = min(first["x"], second["x"])
    y0 = min(first["y"], second["y"])
    x1 = max(first["x"] + first["width"], second["x"] + second["width"])
    y1 = max(first["y"] + first["height"], second["y"] + second["height"])
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def framing_box(project: Project, box: dict) -> dict:
    """Target box with a minimum context size and padding, kept inside the viewport."""
    viewport_width, viewport_height = project.viewport_width, project.viewport_height
    margin = project.visuals.camera_margin * min(viewport_width, viewport_height)
    center_x, center_y = box_center(box)
    width = min(max(box["width"], project.visuals.camera_min_ratio * viewport_width) + 2 * margin,
                viewport_width)
    height = min(max(box["height"], project.visuals.camera_min_ratio * viewport_height) + 2 * margin,
                 viewport_height)
    x = min(max(center_x - width / 2, 0), viewport_width - width)
    y = min(max(center_y - height / 2, 0), viewport_height - height)
    return {"x": round(x, 2), "y": round(y, 2), "width": round(width, 2), "height": round(height, 2)}


def fit_zoom(project: Project, frame: dict) -> float:
    return max(1.0, min(project.viewport_width / frame["width"], project.viewport_height / frame["height"]))


def effective_zoom(project: Project, scene: "Scene") -> float:
    if scene.zoom <= 1 or not scene.box:
        return 1.0
    frame = framing_box(project, scene.frame or scene.box)
    return max(1.0, min(scene.zoom, fit_zoom(project, frame)))


def crop_rect(project: Project, frame: dict, zoom: float) -> dict:
    viewport_width, viewport_height = project.viewport_width, project.viewport_height
    width, height = viewport_width / zoom, viewport_height / zoom
    center_x, center_y = box_center(frame)
    x = min(max(center_x - width / 2, 0), viewport_width - width)
    y = min(max(center_y - height / 2, 0), viewport_height - height)
    return {"x": round(x, 2), "y": round(y, 2), "width": round(width, 2), "height": round(height, 2)}


def contains(outer: dict, inner: dict, tolerance: float = 0.5) -> bool:
    return (inner["x"] >= outer["x"] - tolerance
            and inner["y"] >= outer["y"] - tolerance
            and inner["x"] + inner["width"] <= outer["x"] + outer["width"] + tolerance
            and inner["y"] + inner["height"] <= outer["y"] + outer["height"] + tolerance)


def camera_shots(project: Project, scenes: list["Scene"]) -> list[Shot]:
    shots = []
    for scene in scenes:
        zoom = effective_zoom(project, scene)
        x, y = project.viewport_width / 2, project.viewport_height / 2
        if zoom > 1.0001 and scene.box:
            frame = framing_box(project, scene.frame or scene.box)
            x, y = box_center(frame)
        shots.append(Shot(scene.start, scene.end, zoom, x, y))
    return shots


def _clean(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    cleaned = []
    for time, value in sorted(points, key=lambda point: point[0]):
        if cleaned and abs(time - cleaned[-1][0]) < 1e-6:
            cleaned[-1] = (time, value)
        else:
            cleaned.append((time, value))
    return cleaned


def _action_transition(project: Project, index: int) -> float:
    """Camera ramp duration for a scene, using its action override when set."""
    if 0 <= index < len(project.workflow):
        override = project.workflow[index].transition
        if override is not None:
            return override
    return project.visuals.transition


def camera_keyframes(project: Project, scenes: list["Scene"]):
    """Zoom and focal-point keyframes. Adjacent shots hold the zoom instead of dipping to 1."""
    shots = camera_shots(project, scenes)
    zoom = [(0.0, 1.0)]
    x = [(0.0, project.viewport_width / 2)]
    y = [(0.0, project.viewport_height / 2)]
    for index, shot in enumerate(shots):
        transition = _action_transition(project, index)
        ramp = min(transition, max(0.05, (shot.end - shot.start) / 2))
        zoom.append((shot.start, zoom[-1][1]))
        zoom.append((shot.start + ramp, shot.zoom))
        x.append((shot.start, x[-1][1]))
        y.append((shot.start, y[-1][1]))
        x.append((shot.start + ramp, shot.x))
        y.append((shot.start + ramp, shot.y))
    if zoom[-1][1] > 1.0001:
        transition = _action_transition(project, len(shots) - 1)
        end = shots[-1].end
        ramp = min(transition, max(0.05, shots[-1].end - shots[-1].start))
        zoom.append((end, zoom[-1][1]))
        zoom.append((end + ramp, 1.0))
    return _clean(zoom), _clean(x), _clean(y)


EASINGS = ("cosine", "linear")


def ease_expression(points: list[tuple[float, float]], easing: str = "cosine") -> str:
    if easing not in EASINGS:
        raise ValueError(f"Unsupported camera easing: {easing!r}")
    points = _clean(points)
    if len(points) < 2:
        return f"{points[0][1]:.5f}"
    expression = f"{points[-1][1]:.5f}"
    for (start, first), (end, second) in reversed(list(zip(points, points[1:]))):
        frame_start, frame_end = start * FPS, end * FPS
        span = frame_end - frame_start
        if span < 0.5:
            continue
        if abs(second - first) < 1e-6:
            value = f"{first:.5f}"
        elif easing == "linear":
            value = (f"({first:.5f}+({second - first:.5f})*"
                     f"max(0,min(1,(on-{frame_start:.2f})/{span:.2f})))")
        else:
            value = (f"({first:.5f}+({second - first:.5f})*(0.5-0.5*cos(PI*"
                     f"max(0,min(1,(on-{frame_start:.2f})/{span:.2f})))))")
        expression = f"if(between(on,{frame_start:.2f},{frame_end:.2f}),{value},{expression})"
    return expression


def zoom_expressions(project: Project, scenes: list["Scene"], easing: str | None = None):
    zoom, x, y = camera_keyframes(project, scenes)
    easing = project.visuals.easing if easing is None else easing
    z_expression = ease_expression(zoom, easing=easing)
    x_expression = ease_expression(x, easing=easing)
    y_expression = ease_expression(y, easing=easing)
    # Clamp the focal point to an in-bounds crop throughout the zoom.
    return (z_expression,
            f"max(0,min(iw-iw/zoom,({x_expression})-iw/(2*zoom)))",
            f"max(0,min(ih-ih/zoom,({y_expression})-ih/(2*zoom)))")
