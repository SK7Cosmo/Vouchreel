from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from .config import Project
from .events import Event


@dataclass
class CaptureResult:
    footage: Path
    events: list[Event]
    duration: float


@dataclass
class VerificationResult:
    """Browser-verification output: events, with no video/render artifacts."""

    events: list[Event]
    stopped: bool = False
    duration: float = 0.0


class CaptureProvider(Protocol):
    def capture(self, project: Project, directory: Path) -> CaptureResult: ...


class VerificationCapture(Protocol):
    def capture(self, project: Project, directory: Path) -> VerificationResult: ...


class Renderer(Protocol):
    def render(self, project: Project, capture: CaptureResult, directory: Path) -> Path: ...


@runtime_checkable
class NarrationProvider(Protocol):
    """Optional, provider-neutral narration synthesis interface.

    Implementations receive the narration script text and a destination
    directory, synthesize an audio file inside that directory, and return the
    path to the generated audio file. Implementations must raise an error with
    a clear message when synthesis fails; Vouchreel reports the failure to the
    caller and never falls back to an implicit provider. No concrete provider
    is bundled and rendering never depends on one.
    """

    def synthesize(self, text: str, directory: Path) -> Path: ...


class BrowserEffects(Protocol):
    def install(self, context, project: Project) -> None: ...
    def move(self, page, x: float, y: float) -> None: ...
    def highlight(self, page, box: dict) -> None: ...
    def click(self, page) -> None: ...
