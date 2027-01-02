"""Environment preflight diagnostics for Vouchreel."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys

from PIL import ImageFont

from . import render
from .config import Branding, Project


PASS = "PASS"
WARNING = "WARNING"
FAIL = "FAIL"
INFO = "INFO"

SUBTITLE_FILTERS = ("ass", "subtitles")
REQUIRED_FILTERS = ("zoompan",)
REQUIRED_ENCODERS = ("libx264", "aac")

FFMPEG_REMEDIATION = (
    'Install a full FFmpeg build with zoompan, ass/libass subtitles, libx264 '
    'and AAC, and add its bin directory to PATH; or install the optional '
    'fallback with python -m pip install "imageio-ffmpeg>=0.5" (the '
    'vouchreel[ffmpeg] extra).'
)


@dataclass(frozen=True)
class Diagnostic:
    status: str
    name: str
    message: str
    remediation: str | None = None


def format_diagnostic(diagnostic: Diagnostic) -> str:
    text = f"[{diagnostic.status}] {diagnostic.name}: {diagnostic.message}"
    if diagnostic.remediation:
        text += f"\n  Remediation: {diagnostic.remediation}"
    return text


@dataclass(frozen=True)
class FFmpegProbe:
    source: str
    path: str
    version: str | None = None
    filters: frozenset[str] = field(default_factory=frozenset)
    encoders: frozenset[str] = field(default_factory=frozenset)
    error: str | None = None

    @property
    def available_filters(self) -> tuple[str, ...]:
        return tuple(name for name in REQUIRED_FILTERS if name in self.filters) + tuple(
            name for name in SUBTITLE_FILTERS if name in self.filters
        )

    @property
    def available_encoders(self) -> tuple[str, ...]:
        return tuple(name for name in REQUIRED_ENCODERS if name in self.encoders)

    @property
    def missing_filters(self) -> tuple[str, ...]:
        missing = [name for name in REQUIRED_FILTERS if name not in self.filters]
        if not any(name in self.filters for name in SUBTITLE_FILTERS):
            missing.append("/".join(SUBTITLE_FILTERS))
        return tuple(missing)

    @property
    def missing_encoders(self) -> tuple[str, ...]:
        return tuple(name for name in REQUIRED_ENCODERS if name not in self.encoders)


def _run_probe_command(path: str, arguments: list[str]):
    return subprocess.run(
        [path, *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )


def _parse_names(output: str) -> frozenset[str]:
    names = set()
    for line in output.splitlines():
        match = re.match(r"^\s*[A-Z.]{2,}\s+(\S+)\s+", line)
        if match:
            names.add(match.group(1))
    return frozenset(names)


def _probe_error_detail(result) -> str:
    detail = (result.stderr or result.stdout or "").strip()
    last_line = detail.splitlines()[-1] if detail else "no output"
    return f"exited with status {result.returncode}: {last_line}"


def probe_ffmpeg(path: str, source: str) -> FFmpegProbe:
    try:
        version_result = _run_probe_command(path, ["-version"])
    except (OSError, subprocess.SubprocessError) as error:
        return FFmpegProbe(source, path, error=f"could not run executable: {error}")
    if version_result.returncode != 0:
        return FFmpegProbe(
            source, path, error=f"could not run -version ({_probe_error_detail(version_result)})"
        )
    version = next(
        (line.strip() for line in version_result.stdout.splitlines() if line.strip()),
        "unknown version",
    )
    try:
        filters_result = _run_probe_command(path, ["-hide_banner", "-filters"])
        encoders_result = _run_probe_command(path, ["-hide_banner", "-encoders"])
    except (OSError, subprocess.SubprocessError) as error:
        return FFmpegProbe(
            source, path, version=version, error=f"could not query capabilities: {error}"
        )
    if filters_result.returncode != 0:
        return FFmpegProbe(
            source,
            path,
            version=version,
            error=f"could not list filters ({_probe_error_detail(filters_result)})",
        )
    if encoders_result.returncode != 0:
        return FFmpegProbe(
            source,
            path,
            version=version,
            error=f"could not list encoders ({_probe_error_detail(encoders_result)})",
        )
    filters_output = f"{filters_result.stdout}\n{filters_result.stderr}"
    encoders_output = f"{encoders_result.stdout}\n{encoders_result.stderr}"
    return FFmpegProbe(
        source,
        path,
        version=version,
        filters=_parse_names(filters_output),
        encoders=_parse_names(encoders_output),
    )


def _failure_detail(probe: FFmpegProbe) -> str | None:
    if probe.error:
        return probe.error
    parts = []
    if probe.missing_filters:
        parts.append("missing required filter(s): " + ", ".join(probe.missing_filters))
    if probe.missing_encoders:
        parts.append("missing required encoder(s): " + ", ".join(probe.missing_encoders))
    return "; ".join(parts) if parts else None


def _imageio_ffmpeg() -> tuple[str | None, str | None]:
    try:
        import imageio_ffmpeg
    except ImportError:
        return None, "not installed"
    except Exception as error:  # pragma: no cover - defensive import handling
        return None, f"import failed: {error}"
    try:
        executable = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as error:
        return None, f"executable discovery failed: {error}"
    if not executable:
        return None, "did not return an executable path"
    return str(executable), None


def ffmpeg_checks() -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    override = render.ffmpeg_env_override()
    path_executable = render.ffmpeg_on_path()
    imageio_executable, imageio_note = _imageio_ffmpeg()

    if override:
        selected_path, selected_source = override
    elif path_executable:
        selected_source, selected_path = "PATH", path_executable
    elif imageio_executable:
        selected_source, selected_path = "imageio-ffmpeg", imageio_executable
    else:
        diagnostics.append(Diagnostic(
            FAIL,
            "FFmpeg",
            "No FFmpeg executable was found via VOUCHREEL_FFMPEG/DEMOFORGE_FFMPEG, "
            "PATH, or optional imageio-ffmpeg.",
            FFMPEG_REMEDIATION,
        ))
        return diagnostics

    probes: dict[tuple[str, str], FFmpegProbe] = {}

    def probe(source: str, path: str) -> FFmpegProbe:
        key = (source, path)
        if key not in probes:
            probes[key] = probe_ffmpeg(path, source)
        return probes[key]

    selected_probe = probe(selected_source, selected_path)
    failure = _failure_detail(selected_probe)
    if failure:
        if selected_source in {"VOUCHREEL_FFMPEG", "DEMOFORGE_FFMPEG"}:
            remediation = (
                f"Fix or unset {selected_source} so it points to a capable ffmpeg executable. "
                + FFMPEG_REMEDIATION
            )
        elif selected_source == "PATH":
            remediation = (
                "The ffmpeg found on PATH is not usable. " + FFMPEG_REMEDIATION
                + " If PATH cannot be changed, set VOUCHREEL_FFMPEG to a capable executable."
            )
        else:
            remediation = (
                'Reinstall the optional fallback: python -m pip install --force-reinstall '
                '"imageio-ffmpeg>=0.5".'
            )
        diagnostics.append(Diagnostic(
            FAIL,
            f"FFmpeg ({selected_source})",
            f"{selected_path}: {failure}",
            remediation,
        ))
    else:
        diagnostics.append(Diagnostic(
            PASS,
            f"FFmpeg ({selected_source})",
            f"{selected_probe.version} at {selected_path}; required capabilities "
            "available: filters "
            + ", ".join(selected_probe.available_filters)
            + "; encoders "
            + ", ".join(selected_probe.available_encoders)
            + ".",
        ))

    if selected_source != "PATH":
        if path_executable:
            path_probe = probe("PATH", path_executable)
            path_failure = _failure_detail(path_probe)
            if path_failure:
                diagnostics.append(Diagnostic(
                    WARNING,
                    "FFmpeg (PATH)",
                    f"{path_executable}: {path_failure} (not selected because "
                    f"{selected_source} takes precedence).",
                    "Replace the PATH FFmpeg with a full build or keep the explicit selection.",
                ))
            else:
                diagnostics.append(Diagnostic(
                    PASS,
                    "FFmpeg (PATH)",
                    f"{path_probe.version} at {path_executable}; required capabilities "
                    f"are available (not selected because {selected_source} takes precedence).",
                ))
        else:
            if selected_source == "imageio-ffmpeg":
                message = (
                    "No ffmpeg executable was found on PATH; using the optional "
                    "imageio-ffmpeg fallback."
                )
            else:
                message = (
                    "No ffmpeg executable was found on PATH; using the explicit "
                    "environment override."
                )
            diagnostics.append(Diagnostic(
                WARNING,
                "FFmpeg (PATH)",
                message,
                "Optional: install FFmpeg and add its bin directory to PATH to avoid "
                "depending on the fallback or override.",
            ))

    if selected_source != "imageio-ffmpeg":
        if imageio_executable:
            imageio_probe = probe("imageio-ffmpeg", imageio_executable)
            imageio_failure = _failure_detail(imageio_probe)
            if imageio_failure:
                diagnostics.append(Diagnostic(
                    WARNING,
                    "Optional imageio-ffmpeg",
                    f"{imageio_executable}: {imageio_failure} (fallback not required "
                    f"because {selected_source} is selected).",
                    'Reinstall the optional fallback with python -m pip install '
                    '--force-reinstall "imageio-ffmpeg>=0.5".',
                ))
            else:
                diagnostics.append(Diagnostic(
                    PASS,
                    "Optional imageio-ffmpeg",
                    f"{imageio_probe.version} at {imageio_executable}; fallback "
                    "available (not selected).",
                ))
        else:
            diagnostics.append(Diagnostic(
                WARNING,
                "Optional imageio-ffmpeg",
                f"Optional fallback unavailable ({imageio_note or 'not installed'}); "
                f"{selected_source} FFmpeg is used.",
                'Optional: install the fallback with python -m pip install '
                '"imageio-ffmpeg>=0.5" (or the vouchreel[ffmpeg] extra).',
            ))
    return diagnostics


def _probe_browser(project: Project) -> str:
    from playwright.sync_api import sync_playwright
    from .browser import launch

    with sync_playwright() as playwright:
        browser = launch(playwright, project)
        try:
            version = str(browser.version)
        finally:
            browser.close()
    return version


def browser_diagnostic(project: Project, probe=None) -> Diagnostic:
    channel = project.browser_channel
    if channel == "chrome":
        label = "Google Chrome (channel 'chrome')"
    elif channel:
        label = f"browser channel '{channel}'"
    else:
        label = "Playwright-managed Chromium"
    try:
        version = (probe or _probe_browser)(project)
    except Exception as error:
        message = " ".join(str(error).split()) or type(error).__name__
        if isinstance(error, ImportError) and "playwright" in message.lower():
            return Diagnostic(
                FAIL,
                "Browser",
                f"Playwright is not available: {message}",
                "Install Playwright with python -m pip install playwright, then "
                "install a browser with python -m playwright install chromium.",
            )
        if channel:
            remediation = (
                f"Install the browser for channel '{channel}' (for Google Chrome, "
                "install Google Chrome), or remove/clear browser_channel in the "
                "project YAML and run python -m playwright install chromium with "
                "any PLAYWRIGHT_BROWSERS_PATH setting kept consistent."
            )
        else:
            remediation = (
                "Run python -m playwright install chromium, keeping any "
                "PLAYWRIGHT_BROWSERS_PATH setting consistent, then rerun "
                "vouchreel doctor."
            )
        return Diagnostic(
            FAIL,
            "Browser",
            f"{label} failed to launch: {message}",
            remediation,
        )
    return Diagnostic(
        PASS,
        "Browser",
        f"{label} launched successfully (version {version}) and closed cleanly.",
    )


def _render_font(branding: Branding, size: int = 20):
    return render.font(branding, size)


def _normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def font_diagnostic(project: Project) -> Diagnostic:
    brand = project.branding
    if brand.font_file:
        path = Path(brand.font_file)
        if not path.is_file():
            return Diagnostic(
                WARNING,
                "Font",
                f"Configured font file was not found: {path}; Pillow falls back to "
                f"default metrics and libass uses the '{brand.font}' family, which "
                "may be substituted.",
                "Correct branding.font_file to point to a readable .ttf/.otf file, or "
                "remove it to use the default Arial family.",
            )
        try:
            ImageFont.truetype(str(path), 20)
        except OSError as error:
            return Diagnostic(
                WARNING,
                "Font",
                f"Configured font file could not be loaded ({path}): {error}; Pillow "
                "falls back to default metrics and libass may substitute the "
                f"'{brand.font}' family.",
                "Use a valid .ttf/.otf font file in branding.font_file, or remove it to "
                "use the default Arial family.",
            )
        return Diagnostic(
            PASS,
            "Font",
            f"Configured font file loaded: {path} (Pillow metrics for cards/captions; "
            f"ASS subtitles use family '{brand.font}').",
        )

    try:
        face = _render_font(brand, 20)
    except Exception:
        face = None
    resolved = getattr(face, "path", None) if face is not None else None
    if not isinstance(resolved, (str, os.PathLike)):
        return Diagnostic(
            WARNING,
            "Font",
            f"No TrueType font was resolved for configured family '{brand.font}'; "
            "Pillow uses its built-in default metrics and libass may substitute a "
            "system font.",
            "Install the configured font (Windows looks in %WINDIR%\\Fonts) or set "
            "branding.font_file to a readable .ttf/.otf file; default Arial is "
            "available on Windows 10/11.",
        )
    resolved_path = Path(resolved)
    configured = _normalized(brand.font)
    resolved_name = _normalized(resolved_path.stem)
    if configured and (configured in resolved_name or resolved_name in configured):
        return Diagnostic(
            PASS,
            "Font",
            f"Font family '{brand.font}' resolved to {resolved_path} for Pillow "
            f"metrics; ASS subtitles request '{brand.font}'.",
        )
    return Diagnostic(
        WARNING,
        "Font",
        f"Configured font family '{brand.font}' was not resolved; Pillow falls back "
        f"to '{resolved_path.name}' for metrics and libass may substitute a "
        "different system font.",
        "Install the configured font or set branding.font_file to a readable "
        ".ttf/.otf file; default Arial is available on Windows 10/11.",
    )


SHERPA_DIAGNOSTIC_NAME = "Optional Kokoro (sherpa-onnx) TTS"


def _tts_context(needs_tts: bool) -> str:
    return (
        "Required for the current generated-narration workflow."
        if needs_tts
        else "Not required for projects that use uploaded audio or no managed narration."
    )


def _sherpa_dependency_available() -> bool:
    """Check for the optional runtime without importing its native libraries."""
    try:
        return importlib.util.find_spec("sherpa_onnx") is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _sherpa_tts_diagnostics(
    project_path: str | Path,
    tts,
    *,
    needs_tts: bool,
) -> list[Diagnostic]:
    """Check configured Kokoro/sherpa-onnx assets without loading the engine."""
    from .tts_sherpa import (
        SHERPA_INSTALL_HINT,
        SherpaTtsError,
        _MODEL_FILENAMES,
        _REQUIRED_FILES,
        _is_readable_file,
        _resolve_lexicon_path,
        _resolve_project_relative,
    )

    context = _tts_context(needs_tts)
    diagnostics: list[Diagnostic] = []

    if _sherpa_dependency_available():
        diagnostics.append(Diagnostic(
            PASS,
            SHERPA_DIAGNOSTIC_NAME,
            "Kokoro/sherpa-onnx dependency is installed (sherpa_onnx module "
            "found). Runtime and model compatibility are not verified by "
            f"doctor; {context[0].lower() + context[1:]}",
        ))
    else:
        diagnostics.append(Diagnostic(
            WARNING,
            SHERPA_DIAGNOSTIC_NAME,
            "Kokoro/sherpa-onnx TTS is configured but the optional sherpa-onnx "
            f"dependency is not installed. {context}",
            SHERPA_INSTALL_HINT,
        ))

    project_dir = Path(project_path).resolve().parent
    raw_model_dir = getattr(tts, "model_dir", None)
    resolved_model_dir: Path | None = None

    if not raw_model_dir:
        diagnostics.append(Diagnostic(
            WARNING,
            SHERPA_DIAGNOSTIC_NAME,
            "Kokoro model directory is not configured.",
            "Re-approve the narration with --engine sherpa --model-dir <path> "
            "pointing to an extracted Kokoro model directory. No model is "
            "downloaded automatically.",
        ))
    else:
        resolved_model_dir = _resolve_project_relative(project_dir, raw_model_dir)
        if not resolved_model_dir.exists():
            diagnostics.append(Diagnostic(
                WARNING,
                SHERPA_DIAGNOSTIC_NAME,
                f"Kokoro model directory not found: {resolved_model_dir}.",
                "Extract a compatible Kokoro model archive manually (for "
                "example kokoro-int8-multi-lang-v1_1) and update the approved "
                "model directory with --model-dir <path>. No model is "
                "downloaded automatically.",
            ))
            resolved_model_dir = None
        elif not resolved_model_dir.is_dir():
            diagnostics.append(Diagnostic(
                WARNING,
                SHERPA_DIAGNOSTIC_NAME,
                f"Kokoro model path is not a directory: {resolved_model_dir}.",
                "Point --model-dir at the extracted Kokoro model directory.",
            ))
            resolved_model_dir = None
        elif not os.access(resolved_model_dir, os.R_OK):
            diagnostics.append(Diagnostic(
                WARNING,
                SHERPA_DIAGNOSTIC_NAME,
                f"Kokoro model directory is not readable: {resolved_model_dir}.",
                "Check filesystem permissions for the model directory, or "
                "move it to a location readable by the current user.",
            ))
            resolved_model_dir = None
        else:
            diagnostics.append(Diagnostic(
                PASS,
                SHERPA_DIAGNOSTIC_NAME,
                f"Kokoro model directory is accessible: {resolved_model_dir}.",
            ))

    if resolved_model_dir is not None:
        model_candidates = [
            resolved_model_dir / name
            for name in _MODEL_FILENAMES
            if (resolved_model_dir / name).exists()
        ]
        model_problems: list[str] = []
        model_file: Path | None = None
        if not model_candidates:
            model_problems.append(
                f"missing an ONNX model file (expected {' or '.join(_MODEL_FILENAMES)})"
            )
        elif len(model_candidates) > 1:
            names = ", ".join(path.name for path in model_candidates)
            model_problems.append(
                f"contains multiple ONNX model files ({names}); keep exactly one"
            )
        else:
            model_file = model_candidates[0]
            if not _is_readable_file(model_file):
                model_problems.append(
                    f"model file is empty or unreadable: {model_file}"
                )
        for name in _REQUIRED_FILES:
            path = resolved_model_dir / name
            if not _is_readable_file(path):
                state = "missing" if not path.exists() else "empty or unreadable"
                model_problems.append(f"{name} is {state}")

        if model_problems:
            diagnostics.append(Diagnostic(
                WARNING,
                SHERPA_DIAGNOSTIC_NAME,
                "Kokoro model assets are incomplete in "
                f"{resolved_model_dir}: " + "; ".join(model_problems) + ".",
                "Extract a complete Kokoro model archive into the configured "
                "model directory (expected one ONNX model plus voices.bin and "
                "tokens.txt), or update --model-dir. No model is downloaded "
                "automatically.",
            ))
        else:
            diagnostics.append(Diagnostic(
                PASS,
                SHERPA_DIAGNOSTIC_NAME,
                "Kokoro model assets are present: "
                f"{model_file.name}, {', '.join(_REQUIRED_FILES)} in "
                f"{resolved_model_dir}. File contents were not loaded or "
                "executed by doctor.",
            ))

    raw_lexicon = getattr(tts, "lexicon", None)
    if not raw_lexicon:
        diagnostics.append(Diagnostic(
            WARNING,
            SHERPA_DIAGNOSTIC_NAME,
            "No Kokoro lexicon file is configured.",
            "Re-approve the narration with --lexicon <path> for at least one "
            "readable lexicon file (relative to the model directory or "
            "absolute). sherpa-onnx Kokoro requires a lexicon for text input.",
        ))
    elif resolved_model_dir is None:
        diagnostics.append(Diagnostic(
            WARNING,
            SHERPA_DIAGNOSTIC_NAME,
            "Configured Kokoro lexicon file(s) could not be checked because "
            "the model directory is unavailable.",
            "Fix the model directory configuration and rerun doctor.",
        ))
    else:
        lexicon_problems: list[str] = []
        lexicon_files: list[Path] = []
        for entry in raw_lexicon:
            try:
                path = _resolve_lexicon_path(resolved_model_dir, entry)
            except SherpaTtsError as error:
                lexicon_problems.append(str(error))
                continue
            if not _is_readable_file(path):
                state = "not found" if not path.exists() else "empty or unreadable"
                lexicon_problems.append(f"{entry} ({state}: {path})")
            else:
                lexicon_files.append(path)
        if lexicon_problems:
            diagnostics.append(Diagnostic(
                WARNING,
                SHERPA_DIAGNOSTIC_NAME,
                "Kokoro lexicon configuration is incomplete: "
                + "; ".join(lexicon_problems) + ".",
                "Provide readable lexicon file(s) inside the model directory "
                "(or absolute paths) with --lexicon <path>. Relative lexicon "
                "paths must stay inside the model directory.",
            ))
        else:
            names = ", ".join(path.name for path in lexicon_files)
            diagnostics.append(Diagnostic(
                PASS,
                SHERPA_DIAGNOSTIC_NAME,
                f"Kokoro lexicon file(s) are readable: {names}.",
            ))

    speaker_id = getattr(tts, "speaker_id", None)
    if speaker_id is None or isinstance(speaker_id, bool) or not isinstance(speaker_id, int) or speaker_id < 0:
        diagnostics.append(Diagnostic(
            WARNING,
            SHERPA_DIAGNOSTIC_NAME,
            "No valid Kokoro speaker ID is configured.",
            "Re-approve the narration with --speaker-id <id> using a "
            "non-negative integer speaker ID for the selected Kokoro model. "
            "No fallback voice is used.",
        ))
    else:
        diagnostics.append(Diagnostic(
            PASS,
            SHERPA_DIAGNOSTIC_NAME,
            f"Kokoro speaker ID is configured: {speaker_id}. Speaker range "
            "compatibility is checked only when the engine is loaded.",
        ))

    return diagnostics


def tts_diagnostics(project_path: str | Path | None = None) -> list[Diagnostic]:
    """Report optional narration engine readiness as warnings/pass only.

    This check never emits ``FAIL``: local TTS is optional, and projects that
    do not use managed narration must continue to pass ``doctor`` without it.
    """
    configured_voice: str | None = None
    sherpa_tts = None
    needs_tts = False
    if project_path is not None:
        try:
            from .narration_script import (
                approval_path,
                load_approval,
                load_script,
                script_path,
            )

            script_file = script_path(project_path)
            if script_file.is_file():
                script = load_script(script_file)
                needs_tts = any(
                    not segment.uploaded_audio for segment in script.segments
                )
            approval_file = approval_path(project_path)
            if approval_file.is_file():
                try:
                    approval = load_approval(approval_file)
                    # Diagnostics reflect the synthesis configuration in
                    # effect now (project document first, legacy approval
                    # snapshot as fallback), matching synthesis resolution.
                    from .config import load_project as _load_project
                    from .narration_script import resolve_synthesis_tts

                    try:
                        _project = _load_project(Path(project_path))
                        _tts = resolve_synthesis_tts(
                            _project,
                            approval,
                            Path(project_path).resolve().parent,
                        )
                    except Exception:
                        _tts = approval.tts
                    if _tts is not None and _tts.engine == "sapi":
                        configured_voice = _tts.voice
                        needs_tts = True
                    elif _tts is not None and _tts.engine == "sherpa":
                        sherpa_tts = _tts
                        needs_tts = True
                except Exception:
                    pass
        except Exception:
            # Doctor must never turn a broken optional sidecar into a TTS failure.
            pass

    if sherpa_tts is not None and project_path is not None:
        return _sherpa_tts_diagnostics(
            project_path, sherpa_tts, needs_tts=needs_tts
        )

    context = (
        "Required for the current generated-narration workflow."
        if needs_tts
        else "Not required for projects that use uploaded audio or no managed narration."
    )
    if sys.platform != "win32":
        return [
            Diagnostic(
                WARNING,
                "Optional SAPI5 TTS",
                "Windows SAPI5 TTS is only supported on Windows; unavailable on "
                f"platform {sys.platform}. {context}",
                "Use an explicit --provider implementation on this platform, or "
                "upload prerecorded audio. No fallback TTS engine is selected.",
            )
        ]
    try:
        from .tts import SAPI_INSTALL_HINT, list_sapi_voices

        voices = list_sapi_voices()
    except Exception as error:
        remediation = (
            "Optional: " + SAPI_INSTALL_HINT
            if "SAPI_INSTALL_HINT" in locals()
            else 'Optional: install the Windows SAPI5 adapter with python -m pip '
            'install "vouchreel[tts-sapi]" (pyttsx3>=2.99,<3).'
        )
        return [
            Diagnostic(
                WARNING,
                "Optional SAPI5 TTS",
                f"Windows SAPI5 TTS is unavailable: {error}. {context}",
                remediation,
            )
        ]
    if not voices:
        return [
            Diagnostic(
                WARNING,
                "Optional SAPI5 TTS",
                f"pyttsx3 loaded but no Windows SAPI5 voices are installed. {context}",
                "Install at least one Windows speech voice in Windows Settings, "
                "or use an explicit provider or uploaded audio.",
            )
        ]
    available = ", ".join(
        f"{voice.name or '<unnamed>'} ({voice.id or 'no-id'})" for voice in voices
    )
    if configured_voice:
        folded = configured_voice.casefold()
        matched = any(
            folded in {voice.id.casefold(), voice.name.casefold()} for voice in voices
        )
        if not matched:
            return [
                Diagnostic(
                    WARNING,
                    "Optional SAPI5 TTS",
                    f"Configured SAPI5 voice {configured_voice!r} is not installed; "
                    f"available voices: {available}.",
                    "Install the configured voice or select one of the available "
                    "voices in the narration configuration. No fallback voice is used.",
                )
            ]
    return [
        Diagnostic(
            PASS,
            "Optional SAPI5 TTS",
            f"Windows SAPI5 TTS ready ({len(voices)} voice(s): {available}). {context}",
        )
    ]


def optional_engine_diagnostics(
    project_path: str | Path | None = None,
) -> list[Diagnostic]:
    """Describe optional narration engines when the default SAPI engine is used.

    This is informational only: it is never an installation failure and does
    not import or probe the optional sherpa runtime.
    """
    engine: str | None = None
    if project_path is not None:
        try:
            from .narration_script import approval_path, load_approval

            approval_file = approval_path(project_path)
            if approval_file.is_file():
                approval = load_approval(approval_file)
                if approval.tts is not None:
                    engine = approval.tts.engine
        except Exception:
            pass
    if engine not in (None, "sapi"):
        return []
    return [
        Diagnostic(
            INFO,
            "Optional engine: Kokoro + sherpa-onnx",
            "Not configured.\n"
            "         To enable neural narration:\n"
            '         1. Install: pip install "vouchreel[tts-sherpa]"\n'
            "         2. Obtain a compatible Kokoro model.\n"
            "         3. Configure model directory, lexicon and speaker ID.\n"
            "\n"
            "         See: Kokoro setup guide.",
        )
    ]


def run_checks(
    project: Project, *, project_path: str | Path | None = None
) -> list[Diagnostic]:
    diagnostics = ffmpeg_checks()
    diagnostics.append(browser_diagnostic(project))
    diagnostics.append(font_diagnostic(project))
    if project_path is not None:
        diagnostics.extend(tts_diagnostics(project_path))
    return diagnostics
