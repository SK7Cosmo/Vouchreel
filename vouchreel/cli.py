import json
import re
import sys
from pathlib import Path
from typing import Annotated

import typer

from . import __version__
from .browser import PlaywrightCapture, explore as explore_page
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
from .example import export_example
from .interfaces import (
    CaptureProvider,
    NarrationProvider,
    Renderer,
    VerificationCapture,
)
from .narration import (
    DEFAULT_NARRATION_DIRECTORY,
    import_audio,
    load_narration_provider,
    narrate_project,
    synthesize_project,
)
from .narration_script import (
    approval_path,
    approve_script,
    create_tts_config,
    draft_project_script,
    import_user_script,
    review_script,
    script_path,
    write_script,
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
narration_app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    help=(
        "Draft, review, approve, synthesize and import Assisted Narration audio."
    ),
)
app.add_typer(narration_app, name="narration")


def _show_version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_show_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Vouchreel Community Edition command line interface."""


def render_project(
    project: Project | Path,
    output: Path,
    capture_provider: CaptureProvider | None = None,
    renderer: Renderer | None = None,
    *,
    write_resolved_project: bool = False,
    on_stage=None,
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

    def emit_stage(stage: str) -> None:
        if on_stage is not None:
            on_stage(stage)

    emit_stage("preflight")

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Each run owns a fresh directory to avoid stale evidence.
    if any(output.iterdir()):
        raise ValueError(f"Output directory must be empty: {output}")

    from .narration_alignment import (
        is_managed_project,
        preflight_managed_narration,
    )

    managed_source = is_managed_project(project)
    if managed_source is not None:
        preflight_managed_narration(managed_source, project)

    if write_resolved_project:
        with (output / "resolved-project.json").open("x", encoding="utf-8") as snapshot:
            snapshot.write(project.model_dump_json(indent=2))

    if capture_provider is None:
        capture_provider = PlaywrightCapture()
    if renderer is None:
        renderer = FFmpegRenderer() if on_stage is None else FFmpegRenderer(on_stage=on_stage)

    emit_stage("capture")
    captured = capture_provider.capture(project, output)
    path = renderer.render(project, captured, output)
    emit_stage("validate")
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
def example(
    destination: Annotated[
        Path,
        typer.Option(
            "--destination",
            "-d",
            help="Directory to create for the copied example project.",
        ),
    ] = Path("vouchreel-example"),
) -> None:
    """Copy the bundled example project to a directory."""
    try:
        written = export_example(destination)
    except Exception as error:
        fail(error)
    typer.echo(f"Example written to {written.resolve()}")
    typer.echo(f"Validate it with: vouchreel validate {written / 'workflow.yaml'}")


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
    """Check local FFmpeg, browser, font and optional TTS prerequisites."""
    from .config import Action, Card, Project, load_project
    from .doctor import (
        FAIL,
        format_diagnostic,
        optional_engine_diagnostics,
        run_checks,
        tts_diagnostics,
    )

    try:
        config = load_project(project) if project else Project(
            url="about:blank", browser_channel="chrome",
            opening=Card(title="Test", subtitle="Test"),
            closing=Card(title="Test", subtitle="Test"), workflow=[Action(action="wait")],
        )
    except Exception as error:
        fail(error)
    try:
        diagnostics = run_checks(config)
        diagnostics.extend(tts_diagnostics(project))
        diagnostics.extend(optional_engine_diagnostics(project))
    except Exception as error:
        fail(error)
    for diagnostic in diagnostics:
        typer.echo(format_diagnostic(diagnostic))
    if any(diagnostic.status == FAIL for diagnostic in diagnostics):
        raise typer.Exit(code=1)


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


@narration_app.command("draft")
def narration_draft(
    project: Path,
    events: Annotated[
        Path | None,
        typer.Option(
            "--events",
            help=(
                "Recording events.jsonl (or recording directory) used as "
                "evidence for deterministic drafting."
            ),
        ),
    ] = None,
    from_script: Annotated[
        Path | None,
        typer.Option(
            "--from-script",
            help=(
                "Import a user-authored plain-text ('## Step N') or strict "
                "YAML script instead of drafting from evidence."
            ),
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Replace an existing narration/script.yaml sidecar.",
        ),
    ] = False,
) -> None:
    """Create narration/script.yaml from evidence or a user script."""
    target = script_path(project)
    try:
        if events is not None and from_script is not None:
            raise ValueError("--events and --from-script cannot be used together")
        if target.exists() and not force:
            raise FileExistsError(
                f"refusing to overwrite existing narration script: {target} "
                "(use --force to replace it)"
            )
        if from_script is not None:
            script = import_user_script(project, from_script)
        else:
            events_path = _events_path(events) if events is not None else None
            script = draft_project_script(project, events_path=events_path)
        write_script(script, target)
    except Exception as error:
        fail(error)
    ready = sum(segment.status == "ready" for segment in script.segments)
    needs_review = len(script.segments) - ready
    typer.echo(f"Narration script written to {target}")
    typer.echo(
        f"Segments: {len(script.segments)} "
        f"(ready: {ready}, needs_review: {needs_review})"
    )


@narration_app.command("review")
def narration_review(
    project: Path,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print the review payload as JSON."),
    ] = False,
) -> None:
    """Display segment text, mapping, provenance, status and approval state."""
    try:
        payload = review_script(project)
    except Exception as error:
        fail(error)
    if as_json:
        typer.echo(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    typer.echo(f"Project: {payload['project']}")
    typer.echo(f"Script: {payload['script']}")
    generator = payload["generator"]
    typer.echo(f"Generator: {generator['mode']} ({generator['name']})")
    approval = payload["approval"]
    typer.echo(f"Approval: {approval['state']}")
    for reason in approval["reasons"]:
        typer.echo(f"  - {reason}")
    if payload["validation_errors"]:
        typer.echo("Mapping errors:")
        for error in payload["validation_errors"]:
            typer.echo(f"  - {error}")
    summary = payload["summary"]
    typer.echo(
        f"Segments: {summary['segments']} "
        f"(ready: {summary['ready']}, needs_review: {summary['needs_review']})"
    )
    for segment in payload["segments"]:
        provenance = segment["provenance"]
        provenance_label = provenance["kind"]
        if provenance.get("generator"):
            provenance_label += f" generator={provenance['generator']}"
        if provenance.get("evidence"):
            provenance_label += f" evidence={len(provenance['evidence'])}"
        typer.echo()
        typer.echo(
            f"Step {segment['step']} [{segment['id']}] "
            f"action={segment['action'] or 'out-of-range'} "
            f"status={segment['status']} overflow={segment['overflow']} "
            f"provenance={provenance_label}"
        )
        typer.echo(f"  text: {segment['text'] or '<empty>'}")
        if segment["review_reasons"]:
            typer.echo(
                "  reasons: " + ", ".join(segment["review_reasons"])
            )


def _parse_option_value(raw: str):
    value = raw.strip()
    if not value:
        raise ValueError("option value must not be empty")
    lowered = value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    try:
        number = float(value)
    except ValueError:
        return value
    if number == number and number not in (float("inf"), float("-inf")):
        return number
    return value


def _parse_cli_lexicon(lexicon: list[str] | None) -> list[str]:
    parsed: list[str] = []
    for item in lexicon or []:
        for part in item.split(","):
            value = part.strip()
            if not value:
                raise ValueError("--lexicon path must not be empty")
            parsed.append(value)
    return parsed


def _parse_cli_tts(
    *,
    engine: str | None,
    provider: str | None,
    voice: str | None,
    model_dir: str | None = None,
    speaker_id: int | None = None,
    lexicon: list[str] | None = None,
    options: list[str] | None,
    project_dir: Path | None = None,
):
    parsed_options: dict[str, object] = {}
    for item in options or []:
        if "=" not in item:
            raise ValueError(f"--option must use key=value syntax: {item!r}")
        key, raw = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"--option key must not be empty: {item!r}")
        if key in parsed_options:
            raise ValueError(f"duplicate --option key: {key}")
        parsed_options[key] = _parse_option_value(raw)
    parsed_lexicon = _parse_cli_lexicon(lexicon)
    has_sherpa_options = (
        model_dir is not None or speaker_id is not None or bool(parsed_lexicon)
    )
    if engine is None:
        if provider is not None:
            engine = "provider"
        elif has_sherpa_options:
            raise ValueError(
                "--model-dir, --speaker-id and --lexicon require --engine sherpa"
            )
        elif voice is not None or parsed_options:
            raise ValueError(
                "--voice and --option require --engine sapi or --provider module:attribute"
            )
        else:
            return None
    engine = engine.strip().lower()
    if engine == "sapi":
        if provider is not None:
            raise ValueError("--provider cannot be combined with --engine sapi")
        if has_sherpa_options:
            raise ValueError(
                "--model-dir, --speaker-id and --lexicon are only valid with "
                "--engine sherpa"
            )
        if not voice:
            raise ValueError(
                "--engine sapi requires --voice <installed Windows SAPI5 voice>"
            )
        provider_spec = None
    elif engine == "sherpa":
        if provider is not None:
            raise ValueError("--provider cannot be combined with --engine sherpa")
        if voice is not None:
            raise ValueError(
                "--voice is for --engine sapi; use --speaker-id for --engine sherpa"
            )
        if parsed_options:
            raise ValueError(
                "--engine sherpa does not accept --option in this release; "
                "use --model-dir, --speaker-id and --lexicon"
            )
        if not model_dir or not model_dir.strip():
            raise ValueError(
                "--engine sherpa requires --model-dir <Kokoro model directory>"
            )
        if speaker_id is None:
            raise ValueError(
                "--engine sherpa requires --speaker-id <numeric speaker ID>"
            )
        if not parsed_lexicon:
            raise ValueError(
                "--engine sherpa requires at least one --lexicon <path> "
                "(repeat or comma-separate for multiple files)"
            )
        provider_spec = None
    elif engine == "provider":
        if not provider:
            raise ValueError(
                "--engine provider requires --provider module:attribute"
            )
        if has_sherpa_options:
            raise ValueError(
                "--model-dir, --speaker-id and --lexicon are only valid with "
                "--engine sherpa"
            )
        provider_spec = provider
    else:
        raise ValueError(
            f"unsupported TTS engine {engine!r}; supported engines: "
            "sapi, sherpa, provider"
        )
    try:
        return create_tts_config(
            engine=engine,
            provider_spec=provider_spec,
            voice=voice,
            model_dir=model_dir if engine == "sherpa" else None,
            speaker_id=speaker_id if engine == "sherpa" else None,
            lexicon=parsed_lexicon if engine == "sherpa" else None,
            options=parsed_options,
            project_dir=project_dir,
        )
    except Exception as error:
        raise ValueError(f"invalid TTS settings: {error}") from error


@narration_app.command("approve")
def narration_approve(
    project: Path,
    engine: Annotated[
        str | None,
        typer.Option(
            "--engine",
            help=(
                "Explicit TTS engine to approve: 'sapi' (Windows built-in speech "
                "synthesis; default), 'sherpa' (optional local neural TTS using "
                "Kokoro + sherpa-onnx), or 'provider' with --provider. Omit only "
                "for uploaded-audio-only or legacy approval compatibility."
            ),
        ),
    ] = None,
    provider: Annotated[
        str | None,
        typer.Option(
            "--provider",
            help="Explicit narration provider import spec (module:attribute).",
        ),
    ] = None,
    voice: Annotated[
        str | None,
        typer.Option(
            "--voice",
            help="Explicit voice identity (required for --engine sapi).",
        ),
    ] = None,
    model_dir: Annotated[
        str | None,
        typer.Option(
            "--model-dir",
            help=(
                "User-supplied Kokoro model directory (required for --engine "
                "sherpa; relative paths resolve from the project directory). "
                "Model files are never downloaded automatically."
            ),
        ),
    ] = None,
    speaker_id: Annotated[
        int | None,
        typer.Option(
            "--speaker-id",
            help=(
                "Explicit numeric Kokoro speaker ID (required for --engine "
                "sherpa)."
            ),
        ),
    ] = None,
    lexicon: Annotated[
        list[str] | None,
        typer.Option(
            "--lexicon",
            help=(
                "Explicit lexicon file path for --engine sherpa; repeat or "
                "comma-separate for multiple files. Relative paths resolve "
                "inside --model-dir."
            ),
        ),
    ] = None,
    options: Annotated[
        list[str] | None,
        typer.Option(
            "--option",
            help=(
                "Repeatable key=value synthesis option recorded in approval "
                "(for sapi/provider, for example --option rate=170 "
                "--option volume=1.0)."
            ),
        ),
    ] = None,
) -> None:
    """Validate the complete script and write hash-bound approval.json."""
    try:
        project_dir = Path(project).resolve().parent
        tts = _parse_cli_tts(
            engine=engine,
            provider=provider,
            voice=voice,
            model_dir=model_dir,
            speaker_id=speaker_id,
            lexicon=lexicon,
            options=options,
            project_dir=project_dir,
        )
        approval = approve_script(project, tts=tts)
    except Exception as error:
        fail(error)
    typer.echo(f"Approval written to {approval_path(project)}")
    typer.echo(f"Script SHA-256: {approval.script_sha256}")
    typer.echo(f"Workflow SHA-256: {approval.workflow_sha256}")
    if approval.tts is not None:
        engine_label = approval.tts.engine
        if approval.tts.provider_spec:
            engine_label += f" ({approval.tts.provider_spec})"
        typer.echo(f"TTS: engine={engine_label}")
        if approval.tts.engine == "sherpa":
            typer.echo(f"Speaker ID: {approval.tts.speaker_id}")
            typer.echo(f"Model directory: {approval.tts.model_dir}")
            typer.echo(
                "Lexicon: " + ", ".join(approval.tts.lexicon or [])
            )
        else:
            typer.echo(f"Voice: {approval.tts.voice or '<provider default>'}")
        if approval.tts.options:
            typer.echo(
                "Options: "
                + ", ".join(
                    f"{key}={value}"
                    for key, value in sorted(approval.tts.options.items())
                )
            )
        typer.echo(f"TTS settings SHA-256: {approval.tts.settings_sha256}")


@narration_app.command("import-audio")
def narration_import_audio(
    project: Path,
    step: Annotated[
        int,
        typer.Option("--step", help="1-based workflow step to associate."),
    ],
    file: Annotated[
        Path,
        typer.Option("--file", help="Audio file to copy into the project."),
    ],
    text: Annotated[
        str | None,
        typer.Option(
            "--text",
            help="Optional transcript/text to store for the segment.",
        ),
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print the import result as JSON."),
    ] = False,
) -> None:
    """Copy uploaded audio into a project and bind it to one script step."""
    try:
        result = import_audio(project, step=step, file=file, text=text)
    except Exception as error:
        fail(error)
    if as_json:
        typer.echo(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
        return
    typer.echo(
        f"Imported audio for step {result.step} [{result.segment_id}] to "
        f"{result.audio}"
    )
    typer.echo(f"SHA-256: {result.audio_sha256}")
    typer.echo(f"Duration: {result.duration_s:.3f}s")
    if result.codec:
        details = result.codec
        if result.sample_rate:
            details += f", {result.sample_rate} Hz"
        if result.channels:
            details += f", {result.channels} channel(s)"
        typer.echo(f"Properties: {details}")
    typer.echo(f"Approval: {result.approval_state}")
    for reason in result.approval_reasons:
        typer.echo(f"  - {reason}")


@narration_app.command("synthesize")
def narration_synthesize(
    project: Path,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print the synthesis result as JSON."),
    ] = False,
) -> None:
    """Synthesize approved narration segments or materialize uploaded audio."""
    try:
        result = synthesize_project(project)
    except Exception as error:
        fail(error)
    if as_json:
        typer.echo(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
        return
    typer.echo(
        "Synthesis complete: "
        f"generated={result.generated}, uploaded={result.uploaded}, "
        f"reused-cache={result.reused_cache}"
    )
    typer.echo(f"Engine: {result.engine or 'none (uploaded audio only)'}")
    if result.engine == "sherpa":
        speaker_id = None
        try:
            from .narration_script import approval_path, load_approval

            approval = load_approval(approval_path(project))
            if approval.tts is not None and approval.tts.engine == "sherpa":
                speaker_id = approval.tts.speaker_id
        except Exception:
            pass
        typer.echo(f"Speaker ID: {speaker_id if speaker_id is not None else 'none'}")
    else:
        typer.echo(f"Voice: {result.voice or 'none'}")
    for entry in result.segments:
        typer.echo(
            f"Step {entry['step']} [{entry['segment_id']}] "
            f"source={entry['source']} status={entry['status']} "
            f"duration={entry['duration_s']:.3f}s audio={entry['audio']}"
        )


@narration_app.command("preview")
def narration_preview(
    project: Path,
    capture_provider: Annotated[
        str | None,
        typer.Option(
            "--capture-provider",
            help=(
                "Explicit capture provider import spec (module:attribute or "
                "module.attribute) used for timing-only capture."
            ),
        ),
    ] = None,
    no_audio: Annotated[
        bool,
        typer.Option(
            "--no-audio",
            help="Write the timing plan without rendering narration/preview.m4a.",
        ),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print the preview result as JSON."),
    ] = False,
) -> None:
    """Plan narration timing and optionally render an audio-only preview."""
    from .narration_alignment import preview_narration

    try:
        resolved_capture = (
            resolve_capture_provider(capture_provider)
            if capture_provider is not None
            else None
        )
        result = preview_narration(
            project,
            capture_provider=resolved_capture,
            render_audio=not no_audio,
        )
    except Exception as error:
        fail(error)
    plan = result["plan"]
    if as_json:
        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        timeline = plan["timeline"]
        typer.echo(
            "Timeline: "
            f"opening={timeline['opening_s']:.3f}s "
            f"body={timeline['body_start_s']:.3f}..{timeline['body_end_s']:.3f}s "
            f"closing={timeline['closing_s']:.3f}s "
            f"total={timeline['total_s']:.3f}s"
        )
        for segment in plan["segments"]:
            text = result.get("texts", {}).get(segment["id"], "")
            typer.echo(
                f"Step {segment['step']} [{segment['id']}] "
                f"status={segment['status']} "
                f"offset={segment['offset_s']:.3f}s "
                f"duration={segment['duration_s']:.3f}s "
                f"start={segment['start_s']:.3f}s end={segment['end_s']:.3f}s "
                f"window={segment['scene_start_s']:.3f}..{segment['scene_end_s']:.3f}s "
                f"available={segment['available_s']:.3f}s "
                f"slack={segment['slack_s']:.3f}s "
                f"overflow={segment['overflow_s']:.3f}s "
                f"policy={segment['overflow_policy']}"
                + (f" text={text}" if text else "")
            )
        for warning in plan["warnings"]:
            typer.echo(f"Warning: {warning}")
        typer.echo(f"Plan: {result['plan_path']}")
        if result.get("preview_audio"):
            typer.echo(f"Preview audio: {result['preview_audio']}")
        elif no_audio:
            typer.echo("Preview audio: skipped (--no-audio)")
        else:
            typer.echo("Preview audio: skipped (no active cues)")
    if result["blocking_errors"]:
        if not as_json:
            for error in result["blocking_errors"]:
                typer.echo(f"Blocked: {error}", err=True)
        raise typer.Exit(code=1)
