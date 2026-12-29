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
    """Capture provider for the render pipeline.

    ``capture(project, directory)`` executes the workflow and returns a
    :class:`CaptureResult` containing the footage ``Path``, structured events
    and elapsed duration. The default ``PlaywrightCapture()`` writes its raw
    recording, ``events.jsonl`` and requested keyframes under ``directory``.
    Custom providers own any capture artifacts and event log they require
    when that evidence is expected. Explicit CLI selection:
    ``render --capture-provider``.
    """

    def capture(self, project: Project, directory: Path) -> CaptureResult: ...


class VerificationCapture(Protocol):
    """Render-free capture provider for standalone verification.

    ``capture(project, directory)`` returns a
    :class:`VerificationResult`-compatible object whose ``events`` are
    consumed by ``verify_project`` / ``build_verification_report``. The
    default ``PlaywrightCapture(verification=True)`` writes ``events.jsonl``
    under ``directory``; ``verify_project`` itself writes only
    ``verification-report.json`` and never synthesizes ``events.jsonl``.
    Custom providers are responsible for writing ``events.jsonl`` when that
    evidence artifact is required. Explicit CLI selection:
    ``verify --capture-provider``.
    """

    def capture(self, project: Project, directory: Path) -> VerificationResult: ...


class Renderer(Protocol):
    """Final artifact renderer for ``render_project``.

    ``render(project, capture, directory)`` receives the validated project,
    the captured :class:`CaptureResult` and the output directory. It must
    return the rendered artifact ``Path`` and create ``visual-report.json``
    in ``directory`` as a JSON object with at least ``summary``, ``warnings``
    and ``notes``; ``render_project`` fails if that diagnostics file is
    missing, malformed or incomplete. The returned artifact is validated with
    the current FFmpeg-based ``validate_output()``: it must be a decodable
    1920x1080, 30 FPS MP4 (any audio stream must be AAC). There is no
    validator injection seam. Default: ``FFmpegRenderer()``. Explicit CLI
    selection: ``render --renderer``.
    """

    def render(self, project: Project, capture: CaptureResult, directory: Path) -> Path: ...


@runtime_checkable
class NarrationProvider(Protocol):
    """Optional, provider-neutral narration synthesis interface.

    Implementations receive the narration script text and a destination
    directory, synthesize an audio file inside that directory, and return the
    path to the generated audio file. Implementations must raise an error with
    a clear message when synthesis fails; Vouchreel reports the failure to the
    caller and never falls back to an implicit provider. No concrete provider
    is bundled and rendering never depends on one. Explicit selection is by
    Python injection or import specification; import specifications execute
    trusted code and are not sandboxed. Explicit CLI selection:
    ``narrate --provider``.
    """

    def synthesize(self, text: str, directory: Path) -> Path: ...


class BrowserEffects(Protocol):
    """Browser-side visual effects used during render capture.

    ``install(context, project)`` attaches effects to a Playwright browser
    context; ``move(page, x, y)``, ``highlight(page, box)`` and
    ``click(page)`` update them during actions. The default ``DOMEffects``
    draws the in-page pointer, target highlight and click ripple. Effects are
    installed only by render capture and are skipped by verification. Inject
    via ``PlaywrightCapture(effects=...)``; there is no dedicated CLI option,
    though a configured capture provider can be supplied explicitly through
    ``render --capture-provider``.
    """

    def install(self, context, project: Project) -> None: ...
    def move(self, page, x: float, y: float) -> None: ...
    def highlight(self, page, box: dict) -> None: ...
    def click(self, page) -> None: ...
