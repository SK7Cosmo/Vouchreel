import json
import sys
from pathlib import Path
import subprocess
from typing import Annotated

import typer

from .browser import PlaywrightCapture, explore as explore_page, launch
from .candidates import (
    CandidateStep,
    CLICK,
    NAVIGATE,
    ProjectMetadata,
    RESOLVED,
    aggregate_log,
    candidate_workflow_to_project,
)
from .config import Project, load_project, save_project
from .interfaces import (
    CaptureProvider,
    NarrationProvider,
    Renderer,
    VerificationCapture,
)
from .narration import (
    DEFAULT_NARRATION_DIRECTORY,
    load_narration_provider,
    narrate_project,
)
from .providers import (
    resolve_capture_provider,
    resolve_renderer,
    resolve_verification_capture_provider,
)
from .recording import RecordingSession
from .render import FFmpegRenderer, ffmpeg_path, validate_output
from .verification import build_verification_report, write_verification_report

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)


def render_project(
    project: Project | Path,
    output: Path,
    capture_provider: CaptureProvider | None = None,
    renderer: Renderer | None = None,
    *,
    write_resolved_project: bool = False,
) -> dict:
    """Execute the capture -> render -> validate pipeline.

    Accepts a project as a ``Path`` (YAML file) or an already-loaded
    ``Project`` object. When no capture provider or renderer is supplied,
    the existing ``PlaywrightCapture`` and ``FFmpegRenderer`` implementations
    are used as defaults.

    Returns the render evidence dictionary (validation result plus
    step/assertion counts and visual diagnostics) that the CLI writes to
    ``report.json``.
    """
    if isinstance(project, Path):
        project = load_project(project)

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Each run owns a fresh directory to avoid stale evidence.
    if any(output.iterdir()):
        raise ValueError(f"Output directory must be empty: {output}")

    if write_resolved_project:
        with (output / "resolved-project.json").open("x", encoding="utf-8") as snapshot:
            snapshot.write(project.model_dump_json(indent=2))

    if capture_provider is None:
        capture_provider = PlaywrightCapture()
    if renderer is None:
        renderer = FFmpegRenderer()

    captured = capture_provider.capture(project, output)
    path = renderer.render(project, captured, output)
    evidence = validate_output(path)
    evidence["steps_passed"] = sum(e.kind == "step_passed" for e in captured.events)
    evidence["assertions_passed"] = sum(e.kind == "assertion_passed" for e in captured.events)
    visual = json.loads((output / "visual-report.json").read_text(encoding="utf-8"))
    evidence["visual"] = {**visual["summary"], "warnings": visual["warnings"],
                          "notes": visual["notes"], "report": "visual-report.json"}
    return evidence


def verify_project(
    project: Project | Path,
    output: Path,
    capture_provider: VerificationCapture | None = None,
    *,
    source=None,
) -> dict:
    """Execute a standalone workflow verification without rendering.

    Runs the project in a browser verification pass that continues after
    definitive assertion failures when the page remains usable, builds the
    report with the pure builder in :mod:`vouchreel.verification` and writes
    ``verification-report.json`` into the (initially empty) output directory.
    No renderer, video output or FFmpeg process is involved.
    """
    if isinstance(project, Path):
        if source is None:
            source = project
        project = load_project(project)

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"Output directory must be empty: {output}")

    if capture_provider is None:
        capture_provider = PlaywrightCapture(verification=True)
    result = capture_provider.capture(project, output)
    report = build_verification_report(
        project, result.events, source=str(source) if source is not None else None,
    )
    write_verification_report(report, output / "verification-report.json")
    return report


def _events_path(path: Path) -> Path:
    """Resolve a recording argument to its events.jsonl file.

    A directory argument (for example ``recordings/session-001``) is treated as
    a recording directory and resolved to ``events.jsonl`` inside it.
    """
    path = Path(path)
    if path.is_dir():
        return path / "events.jsonl"
    return path


def _value_summary(step: CandidateStep) -> str:
    """A safe, secret-free summary of a candidate step's value for display.

    Only type/select steps carry a text value; a None value there means it was
    redacted and is shown as ``[redacted]``. Click and navigate steps have no
    text value, so ``--`` is shown. No secret value is ever echoed.
    """
    if step.action in {CLICK, NAVIGATE}:
        return "--"
    if step.text is None:
        return "[redacted]"
    return step.text


def _collect_metadata(
    *,
    url: str | None,
    opening_title: str | None,
    opening_subtitle: str | None,
    closing_title: str | None,
    closing_subtitle: str | None,
    branding_name: str | None,
    interactive: bool,
) -> ProjectMetadata | None:
    """Collect project metadata, prompting interactively for missing fields.

    Returns ``None`` when running non-interactively and required fields are
    missing; the caller must report that as a clear error. Required fields are
    never fabricated.
    """
    required = [
        ("url", url, "Starting URL"),
        ("opening_title", opening_title, "Opening title"),
        ("opening_subtitle", opening_subtitle, "Opening subtitle"),
        ("closing_title", closing_title, "Closing title"),
        ("closing_subtitle", closing_subtitle, "Closing subtitle"),
    ]
    values: dict[str, str] = {}
    missing: list[str] = []
    for name, current, label in required:
        if current:
            values[name] = current
        elif interactive:
            values[name] = typer.prompt(label)
        else:
            missing.append(name)
            values[name] = ""
    if missing and not interactive:
        return None
    return ProjectMetadata(
        url=values["url"],
        opening_title=values["opening_title"],
        opening_subtitle=values["opening_subtitle"],
        closing_title=values["closing_title"],
        closing_subtitle=values["closing_subtitle"],
        branding_name=branding_name,
    )


def fail(error: Exception):
    typer.echo(f"Vouchreel: {error}", err=True)
    raise typer.Exit(1) from error


@app.command()
def init(path: Path = Path("vouchreel.yaml")):
    """Create a starter workflow configuration."""
    if path.exists():
        fail(FileExistsError(path))
    path.write_text("""url: https://example.com
browser_channel: chrome
branding:
  name: My product
opening:
  title: Meet My product
  subtitle: See how it helps you get things done.
closing:
  title: Ready to get started?
  subtitle: Explore My product today.
workflow:
  - action: wait
    caption: Start with a clear view of the application.
    pause: 5
    assertions:
      - kind: visible
        selector: body
""", encoding="utf-8")
    typer.echo(str(path.resolve()))


@app.command()
def validate(project: Path):
    """Validate project YAML and workflow action definitions."""
    try:
        config = load_project(project)
        typer.echo(f"Valid project: {len(config.workflow)} workflow steps; URL {config.url}")
    except Exception as error:
        fail(error)


@app.command()
def explore(project: Path, output: Path = Path("exploration.json")):
    """Inspect interactive elements and the accessibility tree."""
    try:
        result = explore_page(load_project(project))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        typer.echo(f"Discovered {len(result['elements'])} elements: {output.resolve()}")
    except Exception as error:
        fail(error)


@app.command()
def render(
    project: Path,
    output: Path = Path("output/demo"),
    capture_provider: Annotated[
        str | None,
        typer.Option(
            "--capture-provider",
            help=(
                "Explicit capture provider import spec (module:attribute or "
                "module.attribute). Defaults to PlaywrightCapture()."
            ),
        ),
    ] = None,
    renderer: Annotated[
        str | None,
        typer.Option(
            "--renderer",
            help=(
                "Explicit renderer import spec (module:attribute or "
                "module.attribute). Defaults to FFmpegRenderer()."
            ),
        ),
    ] = None,
) -> None:
    """Execute, capture, compose and validate a walkthrough."""
    try:
        config = load_project(project)
        resolved_capture = (
            resolve_capture_provider(capture_provider)
            if capture_provider is not None
            else None
        )
        resolved_renderer = (
            resolve_renderer(renderer) if renderer is not None else None
        )
        output = output.resolve()
        evidence = render_project(
            config,
            output,
            capture_provider=resolved_capture,
            renderer=resolved_renderer,
            write_resolved_project=True,
        )
        (output / "report.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        typer.echo(json.dumps(evidence, indent=2))
    except Exception as error:
        fail(error)


@app.command()
def verify(
    project: Path,
    output: Path = Path("output/verification"),
    capture_provider: Annotated[
        str | None,
        typer.Option(
            "--capture-provider",
            help=(
                "Explicit verification capture provider import spec "
                "(module:attribute or module.attribute). Defaults to "
                "PlaywrightCapture(verification=True)."
            ),
        ),
    ] = None,
) -> None:
    """Execute workflow verification without rendering and write a report."""
    try:
        config = load_project(project)
        resolved_capture = (
            resolve_verification_capture_provider(capture_provider)
            if capture_provider is not None
            else None
        )
        report = verify_project(
            config,
            output.resolve(),
            capture_provider=resolved_capture,
            source=project,
        )
    except Exception as error:
        fail(error)
    typer.echo(json.dumps(report, indent=2, ensure_ascii=False))
    if report["summary"]["status"] != "PASS":
        raise typer.Exit(code=1)


@app.command()
def doctor(project: Path | None = None):
    """Check local encoder and browser availability."""
    from playwright.sync_api import sync_playwright
    from .config import Card, Project, Action

    try:
        encoder = ffmpeg_path()
        version = subprocess.run([encoder, "-version"], check=True, capture_output=True, text=True)
        typer.echo(version.stdout.splitlines()[0])
        config = load_project(project) if project else Project(
            url="about:blank", browser_channel="chrome",
            opening=Card(title="Test", subtitle="Test"),
            closing=Card(title="Test", subtitle="Test"), workflow=[Action(action="wait")],
        )
        with sync_playwright() as playwright:
            browser = launch(playwright, config)
            typer.echo(f"Chromium {browser.version}: launched successfully")
            browser.close()
    except Exception as error:
        fail(error)


@app.command()
def record(
    url: str,
    output: Path = Path("recordings/session-001"),
) -> None:
    """Record an interactive browser session to ``events.jsonl``.

    Launches a visible browser at ``URL``. Interact with the application
    normally, then press Ctrl+C to stop and finalize the recording.
    """
    output = Path(output)
    if output.exists():
        fail(FileExistsError(f"recording directory already exists: {output}"))

    session = RecordingSession(directory=output, start_url=url)
    try:
        with session:
            typer.echo(f"Recording {url}")
            typer.echo(f"Output directory: {output.resolve()}")
            typer.echo("Interact with the browser, then press Ctrl+C to stop.")
            try:
                while True:
                    session.wait_for_interactions()
            except KeyboardInterrupt:
                typer.echo("\nStopping recording...")
    except Exception as error:
        fail(error)

    typer.echo(f"Recording finalized: {output / 'events.jsonl'}")
    typer.echo(f"Events captured: {len(session.events)}")


@app.command()
def inspect(path: Path) -> None:
    """Display the candidate workflow aggregated from a recording.

    Read-only: lists each candidate step in order with its action, selector,
    safe value summary, confidence, review status, and unresolved reasons.
    Redacted values are shown as ``[redacted]``; no secret is displayed.
    """
    events_file = _events_path(path)
    try:
        workflow = aggregate_log(events_file)
    except Exception as error:
        fail(error)

    steps = workflow.list_steps()
    executable = sum(1 for step in steps if step.is_executable())
    unresolved = len(steps) - executable

    typer.echo(f"Recording: {events_file}")
    typer.echo(f"Session: {workflow.session_id}")
    typer.echo(
        f"Candidates: {len(steps)} "
        f"(executable: {executable}, unresolved: {unresolved})"
    )
    typer.echo()
    for index, step in enumerate(steps, 1):
        review = "resolved" if step.status == RESOLVED else "pending"
        readiness = "executable" if step.is_executable() else "not executable"
        typer.echo(
            f"{index}. {step.action:8} "
            f"selector={step.selector!r} "
            f"value={_value_summary(step)!r} "
            f"url={step.url!r} "
            f"confidence={step.confidence} "
            f"status={review} [{readiness}]"
        )
        if step.reasons:
            typer.echo(f"         reasons: {', '.join(step.reasons)}")


@app.command()
def generate(
    path: Path,
    output: Path = Path("project.yaml"),
    url: str | None = None,
    opening_title: str | None = None,
    opening_subtitle: str | None = None,
    closing_title: str | None = None,
    closing_subtitle: str | None = None,
    branding_name: str | None = None,
) -> None:
    """Generate a validated Project YAML from a recording.

    Aggregates the recording, converts the reviewed candidates into a
    :class:`vouchreel.config.Project`, and serializes it to YAML.

    Project metadata (URL plus opening/closing title and subtitle) is required
    and is never fabricated. Supply it with the ``--url``/``--opening-*``/
    ``--closing-*`` options. When a field is missing and the terminal is
    interactive, the CLI prompts for it; in non-interactive execution a clear
    error is shown instead.

    Incomplete or unresolved candidates prevent generation. Use the existing
    Python review API to edit or resolve candidates before generating.
    """
    events_file = _events_path(path)
    try:
        workflow = aggregate_log(events_file)
    except Exception as error:
        fail(error)

    metadata = _collect_metadata(
        url=url,
        opening_title=opening_title,
        opening_subtitle=opening_subtitle,
        closing_title=closing_title,
        closing_subtitle=closing_subtitle,
        branding_name=branding_name,
        interactive=sys.stdin.isatty(),
    )
    if metadata is None:
        missing = (
            "--url, --opening-title, --opening-subtitle, "
            "--closing-title and --closing-subtitle"
        )
        fail(ValueError(
            "project metadata is required but was not provided; "
            f"supply {missing} (or run in a terminal to be prompted)"
        ))

    try:
        project = candidate_workflow_to_project(workflow, metadata)
    except ValueError as error:
        fail(error)

    try:
        save_project(project, output)
    except Exception as error:
        fail(error)

    typer.echo(f"Project written to {output.resolve()}")
    typer.echo(f"Workflow steps: {len(project.workflow)}")


@app.command()
def narrate(
    project: Path,
    provider: str | None = typer.Option(
        None,
        "--provider",
        help=(
            "Explicit narration provider import spec (module:attribute). "
            "No provider is bundled; normal rendering never needs one."
        ),
    ),
    directory: Path = typer.Option(
        Path(DEFAULT_NARRATION_DIRECTORY),
        "--directory",
        help="Project-relative directory for generated narration files.",
    ),
) -> None:
    """Synthesize missing narration audio with an explicitly supplied provider.

    Actions with caption/cue text and no ``narration`` path are synthesized
    through the explicitly supplied provider and the project YAML is updated
    with project-relative audio paths. Existing narration paths and unrelated
    configuration are preserved. No provider is bundled, and this command is
    never invoked implicitly by ``render`` or ``generate``.
    """
    try:
        resolved = (
            load_narration_provider(provider)
            if isinstance(provider, str)
            else provider
        )
        generated = narrate_project(
            project, resolved, directory=directory,
        )
    except Exception as error:
        fail(error)

    if generated:
        typer.echo(f"Synthesized {len(generated)} narration file(s)")
        for audio in generated:
            typer.echo(f"  {audio}")
    else:
        typer.echo("No narration actions required synthesis.")
