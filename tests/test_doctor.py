"""Preflight diagnostics tests for M2.10 Slice 2."""

from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

import vouchreel.browser as browser_module
import vouchreel.doctor as diagnostics
import vouchreel.render as render
from vouchreel.cli import app
from vouchreel.config import Action, Branding, Card, Project
from vouchreel.doctor import (
    FAIL,
    PASS,
    WARNING,
    Diagnostic,
    FFmpegProbe,
    browser_diagnostic,
    ffmpeg_checks,
    font_diagnostic,
    format_diagnostic,
    probe_ffmpeg,
    run_checks,
)


runner = CliRunner()


def _project(**overrides) -> Project:
    data = {
        "url": "about:blank",
        "opening": Card(title="Test", subtitle="Test"),
        "closing": Card(title="Test", subtitle="Test"),
        "workflow": [Action(action="wait")],
    }
    data.update(overrides)
    return Project(**data)


def _probe(
    path: str = "C:/tools/ffmpeg.exe",
    source: str = "PATH",
    *,
    version: str = "ffmpeg version 7.1-test",
    filters=("zoompan", "ass", "subtitles"),
    encoders=("libx264", "aac"),
    error: str | None = None,
) -> FFmpegProbe:
    return FFmpegProbe(
        source=source,
        path=path,
        version=version,
        filters=frozenset(filters),
        encoders=frozenset(encoders),
        error=error,
    )


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _patch_discovery(monkeypatch, *, override=None, on_path=None, imageio=(None, "not installed")):
    monkeypatch.setattr(render, "ffmpeg_env_override", lambda: override)
    monkeypatch.setattr(render, "ffmpeg_on_path", lambda: on_path)
    monkeypatch.setattr(diagnostics, "_imageio_ffmpeg", lambda: imageio)


def _write_project(path: Path, browser_channel: str | None = "chrome") -> Path:
    channel_line = f"browser_channel: {browser_channel}\n" if browser_channel else ""
    path.write_text(
        "url: about:blank\n"
        + channel_line
        + "opening:\n  title: Test\n  subtitle: Test\n"
        "closing:\n  title: Test\n  subtitle: Test\n"
        "workflow:\n  - action: wait\n",
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------------
# FFmpeg probing and discovery
# ---------------------------------------------------------------------------


def test_probe_ffmpeg_reports_version_and_required_capabilities(monkeypatch):
    calls = []

    def fake_run(path, arguments):
        calls.append((path, arguments))
        if arguments == ["-version"]:
            return _completed("ffmpeg version 7.1-test Copyright\nbuilt with libass\n")
        if arguments == ["-hide_banner", "-filters"]:
            return _completed(
                "Filters:\n"
                " ... zoompan          V->V       Zoom & Pan\n"
                " ... ass               V->V       Render ASS subtitles\n"
                " ... subtitles         V->V       Render text subtitles\n"
            )
        if arguments == ["-hide_banner", "-encoders"]:
            return _completed(
                "Encoders:\n"
                " V....D libx264        libx264 H.264 / AVC\n"
                " A....D aac            AAC audio\n"
            )
        raise AssertionError(arguments)

    monkeypatch.setattr(diagnostics, "_run_probe_command", fake_run)

    probe = probe_ffmpeg("C:/tools/ffmpeg.exe", "PATH")

    assert probe.error is None
    assert probe.version == "ffmpeg version 7.1-test Copyright"
    assert probe.available_filters == ("zoompan", "ass", "subtitles")
    assert probe.available_encoders == ("libx264", "aac")
    assert probe.missing_filters == ()
    assert probe.missing_encoders == ()
    assert calls == [
        ("C:/tools/ffmpeg.exe", ["-version"]),
        ("C:/tools/ffmpeg.exe", ["-hide_banner", "-filters"]),
        ("C:/tools/ffmpeg.exe", ["-hide_banner", "-encoders"]),
    ]


def test_probe_ffmpeg_accepts_subtitles_as_alternate_subtitle_filter(monkeypatch):
    def fake_run(path, arguments):
        if arguments == ["-version"]:
            return _completed("ffmpeg version test\n")
        if arguments == ["-hide_banner", "-filters"]:
            return _completed(" ... zoompan V->V Zoom\n ... subtitles V->V Subtitles\n")
        return _completed(" A....D aac AAC\n V....D libx264 H264\n")

    monkeypatch.setattr(diagnostics, "_run_probe_command", fake_run)

    probe = probe_ffmpeg("ffmpeg", "PATH")

    assert probe.missing_filters == ()
    assert probe.available_filters == ("zoompan", "subtitles")


def test_probe_ffmpeg_reports_missing_filters_and_encoders(monkeypatch):
    def fake_run(path, arguments):
        if arguments == ["-version"]:
            return _completed("ffmpeg version test\n")
        if arguments == ["-hide_banner", "-filters"]:
            return _completed(" ... zoompan V->V Zoom\n")
        return _completed(" V....D libx264 H264\n")

    monkeypatch.setattr(diagnostics, "_run_probe_command", fake_run)

    probe = probe_ffmpeg("ffmpeg", "PATH")

    assert probe.missing_filters == ("ass/subtitles",)
    assert probe.missing_encoders == ("aac",)


def test_probe_ffmpeg_handles_launch_and_command_failures(monkeypatch):
    def raise_os_error(path, arguments):
        raise OSError("executable not found")

    monkeypatch.setattr(diagnostics, "_run_probe_command", raise_os_error)
    probe = probe_ffmpeg("missing-ffmpeg", "VOUCHREEL_FFMPEG")
    assert probe.error is not None
    assert "could not run executable" in probe.error

    def failed_version(path, arguments):
        return _completed(stderr="permission denied", returncode=1)

    monkeypatch.setattr(diagnostics, "_run_probe_command", failed_version)
    probe = probe_ffmpeg("bad-ffmpeg", "PATH")
    assert probe.error is not None
    assert "could not run -version" in probe.error
    assert "permission denied" in probe.error


def test_ffmpeg_env_override_prefers_vouchreel_then_demoforge(monkeypatch):
    monkeypatch.delenv("VOUCHREEL_FFMPEG", raising=False)
    monkeypatch.setenv("DEMOFORGE_FFMPEG", "legacy.exe")
    assert render.ffmpeg_env_override() == ("legacy.exe", "DEMOFORGE_FFMPEG")

    monkeypatch.setenv("VOUCHREEL_FFMPEG", "current.exe")
    assert render.ffmpeg_env_override() == ("current.exe", "VOUCHREEL_FFMPEG")


def test_ffmpeg_path_resolution_order(monkeypatch):
    for name in ("VOUCHREEL_FFMPEG", "DEMOFORGE_FFMPEG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(render.shutil, "which", lambda name: "path-ffmpeg.exe")
    monkeypatch.setattr(render, "ffmpeg_from_imageio", lambda: "imageio-ffmpeg.exe")

    assert render.ffmpeg_path() == "path-ffmpeg.exe"

    monkeypatch.setenv("DEMOFORGE_FFMPEG", "legacy.exe")
    assert render.ffmpeg_path() == "legacy.exe"

    monkeypatch.setenv("VOUCHREEL_FFMPEG", "current.exe")
    assert render.ffmpeg_path() == "current.exe"

    monkeypatch.delenv("VOUCHREEL_FFMPEG")
    monkeypatch.delenv("DEMOFORGE_FFMPEG")
    monkeypatch.setattr(render.shutil, "which", lambda name: None)
    assert render.ffmpeg_path() == "imageio-ffmpeg.exe"

    def missing_imageio():
        raise ImportError("No module named 'imageio_ffmpeg'")

    monkeypatch.setattr(render, "ffmpeg_from_imageio", missing_imageio)
    try:
        render.ffmpeg_path()
    except RuntimeError as error:
        assert "vouchreel[ffmpeg]" in str(error)
    else:
        raise AssertionError("expected RuntimeError when no FFmpeg is available")


def test_ffmpeg_checks_selects_path_and_warns_for_optional_fallback(monkeypatch):
    _patch_discovery(monkeypatch, on_path="C:/tools/ffmpeg.exe")
    monkeypatch.setattr(
        diagnostics,
        "probe_ffmpeg",
        lambda path, source: _probe(path=path, source=source),
    )

    result = ffmpeg_checks()

    assert [item.status for item in result] == [PASS, WARNING]
    assert result[0].name == "FFmpeg (PATH)"
    assert "C:/tools/ffmpeg.exe" in result[0].message
    assert "ffmpeg version 7.1-test" in result[0].message
    assert "filters zoompan, ass, subtitles" in result[0].message
    assert "encoders libx264, aac" in result[0].message
    assert "imageio-ffmpeg" in result[1].name
    assert "vouchreel[ffmpeg]" in result[1].remediation


def test_ffmpeg_checks_reports_missing_ffmpeg(monkeypatch):
    _patch_discovery(monkeypatch)

    result = ffmpeg_checks()

    assert len(result) == 1
    assert result[0].status == FAIL
    assert result[0].name == "FFmpeg"
    assert "No FFmpeg executable" in result[0].message
    assert "VOUCHREEL_FFMPEG" in result[0].message
    assert "PATH" in result[0].message
    assert "imageio-ffmpeg" in result[0].message
    assert "vouchreel[ffmpeg]" in result[0].remediation


def test_ffmpeg_checks_reports_missing_filters_and_codecs(monkeypatch):
    _patch_discovery(monkeypatch, on_path="C:/broken/ffmpeg.exe")
    monkeypatch.setattr(
        diagnostics,
        "probe_ffmpeg",
        lambda path, source: _probe(
            path=path,
            source=source,
            filters=("fps",),
            encoders=("libx264",),
        ),
    )

    result = ffmpeg_checks()

    assert result[0].status == FAIL
    assert "C:/broken/ffmpeg.exe" in result[0].message
    assert "missing required filter(s): zoompan, ass/subtitles" in result[0].message
    assert "missing required encoder(s): aac" in result[0].message
    assert "PATH" in result[0].remediation
    assert "VOUCHREEL_FFMPEG" in result[0].remediation


def test_ffmpeg_checks_reports_override_failure_and_variants(monkeypatch):
    _patch_discovery(
        monkeypatch,
        override=("D:/override/ffmpeg.exe", "DEMOFORGE_FFMPEG"),
        on_path="C:/path/ffmpeg.exe",
        imageio=("C:/imageio/ffmpeg.exe", None),
    )

    def fake_probe(path, source):
        if source == "DEMOFORGE_FFMPEG":
            return _probe(path=path, source=source, error="could not run executable")
        return _probe(path=path, source=source)

    monkeypatch.setattr(diagnostics, "probe_ffmpeg", fake_probe)

    result = ffmpeg_checks()

    assert result[0].status == FAIL
    assert result[0].name == "FFmpeg (DEMOFORGE_FFMPEG)"
    assert "D:/override/ffmpeg.exe" in result[0].message
    assert "DEMOFORGE_FFMPEG" in result[0].remediation
    path_result = next(item for item in result if item.name == "FFmpeg (PATH)")
    assert path_result.status == PASS
    assert "C:/path/ffmpeg.exe" in path_result.message
    imageio_result = next(item for item in result if "imageio-ffmpeg" in item.name)
    assert imageio_result.status == PASS
    assert "C:/imageio/ffmpeg.exe" in imageio_result.message


def test_ffmpeg_checks_uses_imageio_fallback_without_path(monkeypatch):
    _patch_discovery(monkeypatch, imageio=("C:/imageio/ffmpeg.exe", None))
    monkeypatch.setattr(
        diagnostics,
        "probe_ffmpeg",
        lambda path, source: _probe(path=path, source=source),
    )

    result = ffmpeg_checks()

    assert result[0].status == PASS
    assert result[0].name == "FFmpeg (imageio-ffmpeg)"
    assert "C:/imageio/ffmpeg.exe" in result[0].message
    assert result[1].status == WARNING
    assert result[1].name == "FFmpeg (PATH)"
    assert all(item.status != FAIL for item in result)
    assert not any(
        item.name == "Optional imageio-ffmpeg" for item in result
    )


# ---------------------------------------------------------------------------
# Browser launch/close diagnostics
# ---------------------------------------------------------------------------


def test_browser_diagnostic_reports_managed_chromium_success():
    project = _project(browser_channel=None)
    seen = []

    def probe(config):
        seen.append(config)
        return "130.0.1"

    result = browser_diagnostic(project, probe=probe)

    assert result.status == PASS
    assert "Playwright-managed Chromium" in result.message
    assert "130.0.1" in result.message
    assert "closed cleanly" in result.message
    assert seen == [project]


def test_browser_diagnostic_reports_channel_chrome_success():
    project = _project(browser_channel="chrome")

    result = browser_diagnostic(project, probe=lambda config: "159.0")

    assert result.status == PASS
    assert "Google Chrome (channel 'chrome')" in result.message
    assert "159.0" in result.message


def test_browser_diagnostic_reports_launch_failures_with_remediation():
    managed_failure = browser_diagnostic(
        _project(browser_channel=None),
        probe=lambda config: (_ for _ in ()).throw(RuntimeError("browser executable missing")),
    )
    assert managed_failure.status == FAIL
    assert "Playwright-managed Chromium failed to launch" in managed_failure.message
    assert "browser executable missing" in managed_failure.message
    assert "playwright install chromium" in managed_failure.remediation

    channel_failure = browser_diagnostic(
        _project(browser_channel="chrome"),
        probe=lambda config: (_ for _ in ()).throw(RuntimeError("Chromium distribution not found")),
    )
    assert channel_failure.status == FAIL
    assert "Google Chrome (channel 'chrome') failed to launch" in channel_failure.message
    assert "channel 'chrome'" in channel_failure.remediation
    assert "Google Chrome" in channel_failure.remediation

    missing_playwright = browser_diagnostic(
        _project(browser_channel=None),
        probe=lambda config: (_ for _ in ()).throw(
            ImportError("No module named 'playwright'")
        ),
    )
    assert missing_playwright.status == FAIL
    assert "Playwright is not available" in missing_playwright.message
    assert "pip install playwright" in missing_playwright.remediation


def test_browser_diagnostic_launches_and_closes_with_stubs(monkeypatch):
    events = []
    project = _project(browser_channel=None)

    class FakeBrowser:
        version = "999.0"

        def close(self):
            events.append("close")

    class FakePlaywrightContext:
        def __enter__(self):
            events.append("enter")
            return object()

        def __exit__(self, *exc):
            events.append("exit")
            return False

    def fake_launch(playwright, config):
        events.append(("launch", config))
        return FakeBrowser()

    monkeypatch.setattr(
        "playwright.sync_api.sync_playwright", lambda: FakePlaywrightContext()
    )
    monkeypatch.setattr(browser_module, "launch", fake_launch)

    result = browser_diagnostic(project)

    assert result.status == PASS
    assert "999.0" in result.message
    assert events[0] == "enter"
    assert events[1] == ("launch", project)
    assert events[2:] == ["close", "exit"]


def test_browser_diagnostic_closes_browser_when_reading_version_fails(monkeypatch):
    events = []

    class BrokenBrowser:
        @property
        def version(self):
            raise RuntimeError("version unavailable")

        def close(self):
            events.append("close")

    class FakePlaywrightContext:
        def __enter__(self):
            return object()

        def __exit__(self, *exc):
            events.append("exit")
            return False

    monkeypatch.setattr(
        "playwright.sync_api.sync_playwright", lambda: FakePlaywrightContext()
    )
    monkeypatch.setattr(browser_module, "launch", lambda p, c: BrokenBrowser())

    result = browser_diagnostic(_project(browser_channel=None))

    assert result.status == FAIL
    assert "version unavailable" in result.message
    assert events == ["close", "exit"]


# ---------------------------------------------------------------------------
# Font diagnostics
# ---------------------------------------------------------------------------


def test_font_diagnostic_passes_when_family_resolves(monkeypatch):
    monkeypatch.setattr(
        diagnostics,
        "_render_font",
        lambda branding, size: SimpleNamespace(path=Path("C:/Windows/Fonts/arial.ttf")),
    )

    result = font_diagnostic(_project(branding=Branding(font="Arial")))

    assert result.status == PASS
    assert "Arial" in result.message
    assert "arial.ttf" in result.message


def test_font_diagnostic_warns_when_family_falls_back(monkeypatch):
    monkeypatch.setattr(
        diagnostics,
        "_render_font",
        lambda branding, size: SimpleNamespace(path=Path("C:/Windows/Fonts/arial.ttf")),
    )

    result = font_diagnostic(_project(branding=Branding(font="Missing Brand Font")))

    assert result.status == WARNING
    assert "Missing Brand Font" in result.message
    assert "falls back" in result.message
    assert "arial.ttf" in result.message
    assert "font_file" in result.remediation


def test_font_diagnostic_warns_when_no_truetype_font_resolves(monkeypatch):
    monkeypatch.setattr(
        diagnostics,
        "_render_font",
        lambda branding, size: SimpleNamespace(path=None),
    )

    result = font_diagnostic(_project())

    assert result.status == WARNING
    assert "built-in default" in result.message
    assert "font_file" in result.remediation


def test_font_diagnostic_warns_for_missing_and_invalid_font_file(tmp_path, monkeypatch):
    missing = tmp_path / "missing.ttf"
    missing_result = font_diagnostic(
        _project(branding=Branding(font="Arial", font_file=str(missing)))
    )
    assert missing_result.status == WARNING
    assert "not found" in missing_result.message
    assert str(missing) in missing_result.message

    invalid = tmp_path / "invalid.ttf"
    invalid.write_bytes(b"not a real font")

    def raise_oserror(path, size):
        raise OSError("unknown file format")

    monkeypatch.setattr(diagnostics.ImageFont, "truetype", raise_oserror)
    invalid_result = font_diagnostic(
        _project(branding=Branding(font="Arial", font_file=str(invalid)))
    )
    assert invalid_result.status == WARNING
    assert "could not be loaded" in invalid_result.message
    assert "unknown file format" in invalid_result.message


def test_font_diagnostic_passes_for_configured_font_file(tmp_path, monkeypatch):
    font_file = tmp_path / "brand.ttf"
    font_file.write_bytes(b"placeholder")
    monkeypatch.setattr(diagnostics.ImageFont, "truetype", lambda path, size: object())

    result = font_diagnostic(
        _project(branding=Branding(font="Brand", font_file=str(font_file)))
    )

    assert result.status == PASS
    assert str(font_file) in result.message
    assert "ASS subtitles use family 'Brand'" in result.message


# ---------------------------------------------------------------------------
# Output formatting, combined checks and CLI exit codes
# ---------------------------------------------------------------------------


def test_format_diagnostic_includes_status_message_and_remediation():
    text = format_diagnostic(
        Diagnostic(WARNING, "Font", "fallback in use", "Install the font.")
    )
    assert text == (
        "[WARNING] Font: fallback in use\n"
        "  Remediation: Install the font."
    )
    assert format_diagnostic(Diagnostic(PASS, "FFmpeg", "ok")) == "[PASS] FFmpeg: ok"


def test_run_checks_combines_ffmpeg_browser_and_font(monkeypatch):
    project = _project()
    monkeypatch.setattr(
        diagnostics, "ffmpeg_checks", lambda: [Diagnostic(PASS, "FFmpeg", "ok")]
    )
    monkeypatch.setattr(
        diagnostics,
        "browser_diagnostic",
        lambda config: Diagnostic(PASS, "Browser", "ok", None)
        if config is project
        else Diagnostic(FAIL, "Browser", "wrong project"),
    )
    monkeypatch.setattr(
        diagnostics,
        "font_diagnostic",
        lambda config: Diagnostic(WARNING, "Font", "fallback", "fix")
        if config is project
        else Diagnostic(FAIL, "Font", "wrong project"),
    )

    result = run_checks(project)

    assert [item.status for item in result] == [PASS, PASS, WARNING]
    assert [item.name for item in result] == ["FFmpeg", "Browser", "Font"]


def test_doctor_cli_uses_project_configuration_and_exits_zero_with_warnings(
    monkeypatch, tmp_path
):
    project_file = _write_project(tmp_path / "workflow.yaml", browser_channel="msedge")
    captured = {}

    def fake_run_checks(config):
        captured["config"] = config
        return [
            Diagnostic(PASS, "FFmpeg (PATH)", "ffmpeg ready"),
            Diagnostic(PASS, "Browser", "browser ready"),
            Diagnostic(WARNING, "Font", "fallback", "Install the font."),
        ]

    monkeypatch.setattr(diagnostics, "run_checks", fake_run_checks)

    result = runner.invoke(app, ["doctor", "--project", str(project_file)])

    assert result.exit_code == 0, result.output
    assert captured["config"].browser_channel == "msedge"
    assert "[PASS] FFmpeg (PATH)" in result.output
    assert "[PASS] Browser" in result.output
    assert "[WARNING] Font: fallback" in result.output
    assert "Remediation: Install the font." in result.output


def test_doctor_cli_exits_nonzero_when_required_check_fails(monkeypatch):
    captured = {}

    def fake_run_checks(config):
        captured["config"] = config
        return [Diagnostic(FAIL, "FFmpeg", "missing", "Install FFmpeg.")]

    monkeypatch.setattr(diagnostics, "run_checks", fake_run_checks)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "[FAIL] FFmpeg: missing" in result.output
    assert "Remediation: Install FFmpeg." in result.output
    assert captured["config"].browser_channel == "chrome"


def test_doctor_cli_reports_project_load_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(
        diagnostics,
        "run_checks",
        lambda config: (_ for _ in ()).throw(AssertionError("should not run")),
    )

    result = runner.invoke(
        app, ["doctor", "--project", str(tmp_path / "missing.yaml")]
    )

    assert result.exit_code == 1
    assert "Vouchreel:" in result.output


def test_doctor_cli_reports_unexpected_diagnostic_errors(monkeypatch):
    def broken_run_checks(config):
        raise RuntimeError("unexpected probe error")

    monkeypatch.setattr(diagnostics, "run_checks", broken_run_checks)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "Vouchreel: unexpected probe error" in result.output
