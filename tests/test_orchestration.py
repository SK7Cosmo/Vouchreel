"""Focused tests for the reusable ``render_project`` orchestration entry point.

These tests use lightweight stubs and mocks -- no real browser or FFmpeg
execution -- to prove that capture and renderer implementations can be
injected independently and that the CLI delegates to ``render_project``.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from vouchreel.cli import app, render_project
from vouchreel.config import Action, Branding, Card, Project, Visuals, save_project


def _make_project() -> Project:
    return Project(
        url="file:///fixture/index.html",
        branding=Branding(name="Fixture"),
        visuals=Visuals(),
        opening=Card(title="Open", subtitle="Open"),
        closing=Card(title="Close", subtitle="Close"),
        workflow=[Action(action="wait")],
    )


class StubCapture:
    """Stub capture provider implementing the CaptureProvider protocol."""

    def __init__(self):
        self.captured_with = None

    def capture(self, project, directory):
        self.captured_with = (project, directory)
        result = MagicMock()
        result.events = []
        result.duration = 0.0
        return result


class StubRenderer:
    """Stub renderer implementing the Renderer protocol."""

    def __init__(self, return_path: Path | None = None):
        self.rendered_with = None
        self.return_path = return_path

    def render(self, project, capture, directory):
        self.rendered_with = (project, capture, directory)
        # The renderer writes visual-report.json as a side effect, as the
        # real FFmpegRenderer does.
        (directory / "visual-report.json").write_text(
            json.dumps({"summary": {}, "warnings": [], "notes": []}),
            encoding="utf-8",
        )
        return self.return_path or (directory / "walkthrough.mp4")


def _validate_mock(return_path: Path) -> MagicMock:
    mock = MagicMock()
    mock.return_value = {
        "path": str(return_path),
        "duration_seconds": 10.0,
        "resolution": [1920, 1080],
        "fps": 30,
        "decode": "passed",
        "bytes": 12345,
    }
    return mock


def test_default_providers_selected_when_none_injected(tmp_path):
    """render_project instantiates PlaywrightCapture and FFmpegRenderer by default."""
    project = _make_project()
    output = tmp_path / "output"

    with patch("vouchreel.cli.PlaywrightCapture") as mock_capture_cls, \
            patch("vouchreel.cli.FFmpegRenderer") as mock_render_cls, \
            patch("vouchreel.cli.validate_output") as mock_validate:
        mock_capture = MagicMock()
        mock_capture.capture.return_value = MagicMock(events=[], duration=0.0)
        mock_capture_cls.return_value = mock_capture

        mock_renderer = MagicMock()
        mock_renderer.render.return_value = output / "walkthrough.mp4"
        # The mocked renderer still needs to leave visual-report.json behind.
        def _fake_render(project, capture, directory):
            (directory / "visual-report.json").write_text(
                json.dumps({"summary": {}, "warnings": [], "notes": []}),
                encoding="utf-8",
            )
            return directory / "walkthrough.mp4"
        mock_renderer.render.side_effect = _fake_render
        mock_render_cls.return_value = mock_renderer

        mock_validate.return_value = {"path": str(output / "walkthrough.mp4"), "decode": "passed"}

        render_project(project, output)

        mock_capture_cls.assert_called_once_with()
        mock_render_cls.assert_called_once_with()
        mock_capture.capture.assert_called_once_with(project, output)
        mock_renderer.render.assert_called_once()


def test_custom_capture_provider_is_used(tmp_path):
    """An injected capture provider replaces the default PlaywrightCapture."""
    project = _make_project()
    output = tmp_path / "output"

    stub_capture = StubCapture()
    stub_renderer = StubRenderer()

    with patch("vouchreel.cli.validate_output", _validate_mock(output / "walkthrough.mp4")):
        render_project(project, output, capture_provider=stub_capture, renderer=stub_renderer)

        assert stub_capture.captured_with is not None
        assert stub_capture.captured_with[0] is project
        assert stub_capture.captured_with[1] == output


def test_custom_renderer_is_used(tmp_path):
    """An injected renderer replaces the default FFmpegRenderer."""
    project = _make_project()
    output = tmp_path / "output"

    stub_capture = StubCapture()
    stub_renderer = StubRenderer(return_path=output / "custom.mp4")

    with patch("vouchreel.cli.validate_output", _validate_mock(output / "custom.mp4")):
        render_project(project, output, capture_provider=stub_capture, renderer=stub_renderer)

        assert stub_renderer.rendered_with is not None
        assert stub_renderer.rendered_with[0] is project
        assert stub_renderer.rendered_with[2] == output


def test_injected_providers_are_actually_invoked(tmp_path):
    """The injected providers' methods are called, not the defaults."""
    project = _make_project()
    output = tmp_path / "output"

    stub_capture = StubCapture()
    stub_renderer = StubRenderer()

    with patch("vouchreel.cli.validate_output", _validate_mock(output / "walkthrough.mp4")):
        render_project(project, output, capture_provider=stub_capture, renderer=stub_renderer)

        assert stub_capture.captured_with is not None
        assert stub_renderer.rendered_with is not None


def test_render_project_accepts_project_path(tmp_path):
    """render_project accepts a project YAML path and loads it internally."""
    project_path = tmp_path / "project.yaml"
    project_path.write_text(
        "url: file:///fixture/index.html\n"
        "opening:\n  title: Open\n  subtitle: Open\n"
        "closing:\n  title: Close\n  subtitle: Close\n"
        "workflow:\n  - action: wait\n",
        encoding="utf-8",
    )
    output = tmp_path / "output"

    stub_capture = StubCapture()
    stub_renderer = StubRenderer()

    with patch("vouchreel.cli.validate_output", _validate_mock(output / "walkthrough.mp4")):
        render_project(project_path, output, capture_provider=stub_capture, renderer=stub_renderer)

        assert stub_capture.captured_with is not None
        # The stub received a loaded Project, not the raw path.
        assert not isinstance(stub_capture.captured_with[0], Path)


def test_cli_delegates_to_render_project(tmp_path):
    """The CLI render command delegates to render_project."""
    project = _make_project()
    output = tmp_path / "output"
    output.mkdir(parents=True, exist_ok=True)

    with patch("vouchreel.cli.load_project", return_value=project), \
            patch("vouchreel.cli.render_project") as mock_render_project:
        mock_render_project.return_value = {
            "path": str(output / "walkthrough.mp4"),
            "decode": "passed",
            "steps_passed": 1,
            "assertions_passed": 1,
            "visual": {},
        }

        from vouchreel.cli import render as cli_render
        cli_render(project=tmp_path / "workflow.yaml", output=output)

        mock_render_project.assert_called_once()
        # The CLI passes the loaded project and output directory.
        args = mock_render_project.call_args[0]
        assert args[0] is project
        assert args[1] == output


@pytest.mark.parametrize("existing_empty", [False, True], ids=["fresh", "empty"])
def test_render_cli_accepts_empty_destination(tmp_path, existing_empty):
    project = _make_project()
    config = tmp_path / "project.yaml"
    save_project(project, config)
    output = tmp_path / "output"
    if existing_empty:
        output.mkdir()

    capture = StubCapture()
    renderer = StubRenderer()
    with patch("vouchreel.cli.PlaywrightCapture", return_value=capture), \
            patch("vouchreel.cli.FFmpegRenderer", return_value=renderer), \
            patch("vouchreel.cli.validate_output", _validate_mock(output / "walkthrough.mp4")):
        result = CliRunner().invoke(app, ["render", str(config), "--output", str(output)])

    assert result.exit_code == 0, result.output
    assert capture.captured_with == (project, output)
    assert renderer.rendered_with[2] == output
    snapshot = (output / "resolved-project.json").read_text(encoding="utf-8")
    assert json.loads(snapshot) == project.model_dump(mode="json")
    report = (output / "report.json").read_text(encoding="utf-8")
    assert json.loads(report)["decode"] == "passed"


@pytest.mark.parametrize("existing_file", ["user.txt", "resolved-project.json"])
def test_render_cli_preserves_nonempty_destination(tmp_path, existing_file):
    config = tmp_path / "project.yaml"
    save_project(_make_project(), config)
    output = tmp_path / "output"
    output.mkdir()
    (output / existing_file).write_bytes(b"original")

    with patch("vouchreel.cli.PlaywrightCapture") as capture, \
            patch("vouchreel.cli.FFmpegRenderer") as renderer:
        result = CliRunner().invoke(app, ["render", str(config), "--output", str(output)])

    assert result.exit_code == 1
    assert "Output directory must be empty" in result.output
    assert list(output.iterdir()) == [output / existing_file]
    assert (output / existing_file).read_bytes() == b"original"
    capture.assert_not_called()
    renderer.assert_not_called()


def test_render_project_returns_evidence_dict(tmp_path):
    """render_project returns a stable evidence dictionary."""
    project = _make_project()
    output = tmp_path / "output"

    stub_capture = StubCapture()
    stub_renderer = StubRenderer()

    with patch("vouchreel.cli.validate_output", _validate_mock(output / "walkthrough.mp4")):
        evidence = render_project(project, output, capture_provider=stub_capture, renderer=stub_renderer)

        assert "path" in evidence
        assert "decode" in evidence
        assert evidence["decode"] == "passed"
        assert "steps_passed" in evidence
        assert "assertions_passed" in evidence
        assert "visual" in evidence
