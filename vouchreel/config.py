import math
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .app.file_policy import resolve_project_reference


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Branding(StrictModel):
    name: str = "Vouchreel"
    accent: str = Field(default="#40D6A4", pattern=r"^#[0-9a-fA-F]{6}$")
    background: str = Field(default="#101C2B", pattern=r"^#[0-9a-fA-F]{6}$")
    foreground: str = Field(default="#FFFFFF", pattern=r"^#[0-9a-fA-F]{6}$")
    font: str = "Arial"
    font_file: str | None = None


class Card(StrictModel):
    eyebrow: str = ""
    title: str
    subtitle: str
    duration: float = Field(default=4, ge=2, le=20)


class Assertion(StrictModel):
    kind: Literal["visible", "hidden", "text", "value", "url"]
    selector: str | None = None
    expected: str | None = None

    @model_validator(mode="after")
    def validate_assertion(self):
        if self.kind != "url" and not self.selector:
            raise ValueError("selector is required for this assertion")
        if self.kind in {"text", "value", "url"} and self.expected is None:
            raise ValueError("expected is required for this assertion")
        return self


class CaptionCue(StrictModel):
    """One timed caption inside a scene; times are scene-relative seconds."""

    text: str
    start: float
    end: float

    @model_validator(mode="after")
    def validate_cue(self):
        if not self.text.strip():
            raise ValueError("text must not be empty")
        if not math.isfinite(self.start) or not math.isfinite(self.end):
            raise ValueError("start and end must be finite")
        if self.start < 0:
            raise ValueError("start must be non-negative")
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class Annotation(StrictModel):
    """Element-anchored explanatory label with scene-relative timing."""

    text: str
    placement: Literal["above", "below", "left", "right"] = "above"
    start: float = 0
    end: float | None = None
    offset: float = 0

    @model_validator(mode="after")
    def validate_annotation(self):
        if not self.text.strip():
            raise ValueError("text must not be empty")
        if not math.isfinite(self.start):
            raise ValueError("start must be finite")
        if self.end is not None and not math.isfinite(self.end):
            raise ValueError("end must be finite")
        if not math.isfinite(self.offset):
            raise ValueError("offset must be finite")
        if self.start < 0:
            raise ValueError("start must be non-negative")
        if self.end is not None and self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class Action(StrictModel):
    action: Literal["navigate", "click", "type", "scroll", "hover", "wait", "select"]
    selector: str | None = None
    text: str | None = None
    url: str | None = None
    scroll_y: int = 500
    caption: str = ""
    chapter: str = ""
    # Timed cues replace ``caption`` for this action when non-empty.
    cues: list[CaptionCue] = Field(default_factory=list)
    annotations: list[Annotation] = Field(default_factory=list)
    pause: float = Field(default=3, ge=0, le=90)
    zoom: float = Field(default=1.0, ge=1.0, le=1.65)
    # Optional per-action camera ramp duration overriding ``Visuals.transition``.
    transition: float | None = Field(default=None, ge=0.1, le=2)
    highlight: bool = True
    assertions: list[Assertion] = Field(default_factory=list)
    keyframe: bool = False
    # Extra selectors whose descriptors are observed around this step.
    observe: list[str] = Field(default_factory=list)
    # Optional recorded narration and its delay after the scene starts.
    narration: str | None = None
    narration_offset: float = Field(default=0, ge=0, le=30)

    @model_validator(mode="after")
    def validate_action(self):
        if self.action in {"click", "type", "hover", "select"} and not self.selector:
            raise ValueError("selector is required for click, type, hover and select")
        if self.action in {"type", "select"} and self.text is None:
            raise ValueError("text is required for type and select")
        return self


class Visuals(StrictModel):
    cursor: bool = True
    click_indicator: bool = True
    highlight: bool = True
    cursor_duration: float = Field(default=0.65, ge=0.1, le=3)
    transition: float = Field(default=0.5, ge=0.1, le=2)
    transition_style: Literal["fade", "cut"] = "fade"
    easing: Literal["cosine", "linear"] = "cosine"
    camera_margin: float = Field(default=0.08, ge=0, le=0.4)
    camera_min_ratio: float = Field(default=0.32, ge=0.1, le=1.0)
    caption_max_lines: int = Field(default=2, ge=1, le=4)


class CaptureOptions(StrictModel):
    """Privacy-bounded semantic capture. Geometry is always recorded."""

    semantics: Literal["none", "labels", "text"] = "none"
    max_text: int = Field(default=120, ge=0, le=1000)


class AudioOptions(StrictModel):
    background: str | None = None
    background_volume: float = Field(default=0.15, ge=0, le=1)
    narration_volume: float = Field(default=1.0, ge=0, le=1)


class NarrationTtsConfig(StrictModel):
    """Persisted text-to-speech engine configuration for narration.

    Stored as a top-level ``tts`` mapping in the project YAML document.
    Validation of engine-specific constraints (for example sherpa requiring
    model directory, speaker ID and lexicon) is performed by
    ``vouchreel.narration_script.create_tts_config`` at approval time;
    this model only enforces field types and the settings digest format.
    """

    engine: Literal["sapi", "sherpa", "provider"] = "sapi"
    provider_spec: str | None = None
    voice: str | None = None
    model_dir: str | None = None
    speaker_id: int | None = None
    lexicon: list[str] | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    settings_sha256: str | None = None


class Project(StrictModel):
    url: str
    browser_channel: str | None = None
    headless: bool = True
    viewport_width: int = Field(default=1600, ge=800, le=1920)
    viewport_height: int = Field(default=900, ge=450, le=1080)
    timeout_ms: int = Field(default=10000, ge=1000)
    branding: Branding = Field(default_factory=Branding)
    visuals: Visuals = Field(default_factory=Visuals)
    audio: AudioOptions = Field(default_factory=AudioOptions)
    tts: NarrationTtsConfig | None = None
    # Element that represents application context (a modal or other layer).
    context_selector: str = "dialog:modal"
    capture: CaptureOptions = Field(default_factory=CaptureOptions)
    opening: Card
    closing: Card
    workflow: list[Action] = Field(min_length=1)


def load_project(path: Path) -> Project:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Project YAML must contain a mapping")
    if isinstance(data.get("url"), str) and not urlparse(data["url"]).scheme:
        data["url"] = (path.parent / data["url"]).resolve().as_uri()
    if isinstance(data.get("branding"), str):
        sidecar_path = resolve_project_reference(
            path.parent,
            data["branding"],
            label="branding sidecar reference",
        )
        data["branding"] = yaml.safe_load(
            sidecar_path.read_text(encoding="utf-8")
        )
    project = Project.model_validate(data)
    if project.branding.font_file:
        font_path = resolve_project_reference(
            path.parent,
            project.branding.font_file,
            label="branding.font_file",
        )
        project.branding.font_file = str(font_path)
    if project.audio.background:
        project.audio.background = str(path.parent / project.audio.background)
    for action in project.workflow:
        if action.narration:
            action.narration = str(path.parent / action.narration)
    # Keep the source YAML location available to sidecar-aware stages without
    # adding a serialized model field.  Storing it directly in __dict__ keeps
    # Project equality, model_dump() and YAML serialization unchanged.
    project.__dict__["_source_path"] = path.resolve()
    return project


def project_source_path(project: Project) -> Path | None:
    """Return the YAML path a Project was loaded from, when known."""
    value = project.__dict__.get("_source_path")
    return Path(value) if value is not None else None


def dump_project(project: Project) -> str:
    """Serialize a validated Project to deterministic YAML.

    The Project is re-validated before writing so only a valid configuration
    can be serialized. Serialization preserves model field order
    (``sort_keys=False``) and is deterministic for a given project, so the
    output round-trips through :func:`load_project`.
    """
    validated = Project.model_validate(project.model_dump())
    return yaml.safe_dump(
        validated.model_dump(),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )


def save_project(project: Project, path: str | Path) -> Path:
    """Write a Project to YAML at ``path`` without silently overwriting.

    Raises :class:`FileExistsError` if ``path`` already exists.
    """
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"refusing to overwrite existing project file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_project(project), encoding="utf-8")
    return path
