"""Read model for the Workflow Editor (GUI-02).

The Workflow Editor needs more of the project than the thin ``ProjectDetail``
used by the dashboard and the workspace overview. This module builds a typed,
JSON-ready *effective* view (defaults applied, model validated) plus the raw
YAML document the editor round-trips untouched fields from.

Nothing here writes to disk. Edits go through the existing path-preserving
``persistence.update_project_document`` primitive.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import Action, Annotation, Assertion, CaptionCue, Project
from ..fonts import SUPPORTED_FONTS, SYSTEM_DEFAULT_FONT


def _cue(value: CaptionCue) -> dict[str, Any]:
    return {"text": value.text, "start": value.start, "end": value.end}


def _annotation(value: Annotation) -> dict[str, Any]:
    return {
        "text": value.text,
        "placement": value.placement,
        "start": value.start,
        "end": value.end,
        "offset": value.offset,
    }


def _assertion(value: Assertion) -> dict[str, Any]:
    return {
        "kind": value.kind,
        "selector": value.selector,
        "expected": value.expected,
    }


def _step(index: int, action: Action) -> dict[str, Any]:
    return {
        "index": index,
        "action": action.action,
        "selector": action.selector,
        "text": action.text,
        "url": action.url,
        "scrollY": action.scroll_y,
        "caption": action.caption,
        "chapter": action.chapter,
        "cues": [_cue(item) for item in action.cues],
        "annotations": [_annotation(item) for item in action.annotations],
        "pause": action.pause,
        "zoom": action.zoom,
        "transition": action.transition,
        "highlight": action.highlight,
        "keyframe": action.keyframe,
        "observe": list(action.observe),
        "assertions": [_assertion(item) for item in action.assertions],
        "narrationOffset": action.narration_offset,
        # The resolved narration path is absolute; only its presence is
        # meaningful to the editor, which never rewrites the path itself.
        "hasNarration": bool(action.narration),
    }


def _project(
    project: Project, branding_raw: dict[str, Any] | None = None
) -> dict[str, Any]:
    raw_branding = branding_raw if isinstance(branding_raw, dict) else {}
    return {
        "url": project.url,
        "browserChannel": project.browser_channel,
        "headless": project.headless,
        "viewportWidth": project.viewport_width,
        "viewportHeight": project.viewport_height,
        "timeoutMs": project.timeout_ms,
        "contextSelector": project.context_selector,
        "capture": {
            "semantics": project.capture.semantics,
            "maxText": project.capture.max_text,
        },
        "visuals": {
            "cursor": project.visuals.cursor,
            "clickIndicator": project.visuals.click_indicator,
            "highlight": project.visuals.highlight,
            "cursorDuration": project.visuals.cursor_duration,
            "transition": project.visuals.transition,
            "transitionStyle": project.visuals.transition_style,
            "easing": project.visuals.easing,
            "cameraMargin": project.visuals.camera_margin,
            "cameraMinRatio": project.visuals.camera_min_ratio,
            "captionMaxLines": project.visuals.caption_max_lines,
        },
        "audio": {
            "hasBackground": bool(project.audio.background),
            "backgroundVolume": project.audio.background_volume,
            "narrationVolume": project.audio.narration_volume,
        },
        "branding": {
            "name": project.branding.name,
            "accent": project.branding.accent,
            "background": project.branding.background,
            "foreground": project.branding.foreground,
            "font": project.branding.font,
            # The raw configured path (relative for sidecars); the resolved
            # absolute path is intentionally not exposed to the editor.
            "fontFile": raw_branding.get("font_file")
            if isinstance(raw_branding.get("font_file"), str)
            else "",
            "hasFontFile": bool(project.branding.font_file),
            "supportedFonts": list(SUPPORTED_FONTS),
            "systemDefaultFont": SYSTEM_DEFAULT_FONT,
        },
        "opening": {
            "eyebrow": project.opening.eyebrow,
            "title": project.opening.title,
            "subtitle": project.opening.subtitle,
            "duration": project.opening.duration,
        },
        "closing": {
            "eyebrow": project.closing.eyebrow,
            "title": project.closing.title,
            "subtitle": project.closing.subtitle,
            "duration": project.closing.duration,
        },
    }


def build_workflow_document(
    *,
    path: Path,
    name: str,
    project: Project,
    source: dict[str, Any],
    sha256: str,
    branding_raw: dict[str, Any] | None = None,
    branding_source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the typed Workflow Editor read model for one project.

    ``project`` is the validated project (effective values, defaults applied)
    and ``source`` is the raw YAML mapping as written on disk. The editor
    displays ``project``/``workflow`` and edits a copy of ``source`` so that
    fields it does not understand are returned to the file verbatim.
    """
    return {
        "name": name,
        "path": str(path),
        "directory": str(path.parent),
        "yamlName": path.name,
        "sha256": sha256,
        "project": _project(project, branding_raw),
        "brandingSource": branding_source
        or {"kind": "inline", "file": None, "sha256": None},
        "workflow": [_step(index, action) for index, action in enumerate(project.workflow, 1)],
        "source": source,
    }
