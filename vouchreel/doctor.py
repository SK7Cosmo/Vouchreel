"""Environment preflight diagnostics for Vouchreel."""

from __future__ import annotations

from dataclasses import dataclass, field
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
                "Correct branding.font_file to point to a readable .ttf file, or "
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
                "Use a valid .ttf font file in branding.font_file, or remove it to "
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
            "branding.font_file to a readable .ttf file; default Arial is available "
            "on Windows 10/11.",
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
        "Install the configured font or set branding.font_file to a readable .ttf "
        "file; default Arial is available on Windows 10/11.",
    )


def tts_diagnostics(project_path: str | Path | None = None) -> list[Diagnostic]:
    """Report optional Windows SAPI5 TTS readiness as warnings/pass only.

    This check never emits ``FAIL``: local TTS is optional, and projects that
    do not use managed narration must continue to pass ``doctor`` without it.
    """
    configured_voice: str | None = None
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
                    if approval.tts is not None and approval.tts.engine == "sapi":
                        configured_voice = approval.tts.voice
                        needs_tts = True
                except Exception:
                    pass
        except Exception:
            # Doctor must never turn a broken optional sidecar into a TTS failure.
            pass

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
                    f"Approved SAPI5 voice {configured_voice!r} is not installed; "
                    f"available voices: {available}.",
                    "Install the approved voice or re-approve the narration with "
                    "one of the available voices. No fallback voice is used.",
                )
            ]
    return [
        Diagnostic(
            PASS,
            "Optional SAPI5 TTS",
            f"Windows SAPI5 TTS ready ({len(voices)} voice(s): {available}). {context}",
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
