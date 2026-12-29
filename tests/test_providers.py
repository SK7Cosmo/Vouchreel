"""Focused tests for M2.9 Slice 2: explicit provider resolution and CLI flags.

These tests use in-process stubs and temporary modules only; no browser or
FFmpeg execution is involved.
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

import vouchreel.cli as cli
from vouchreel.cli import app
from vouchreel.config import Action, Card, Project, save_project
from vouchreel.narration import NarrationError, load_narration_provider
from vouchreel.providers import (
    ProviderError,
    resolve_capture_provider,
    resolve_narration_provider,
    resolve_renderer,
    resolve_verification_capture_provider,
)


runner = CliRunner()


@pytest.fixture
def write_module(tmp_path, monkeypatch):
    created: list[str] = []

    def write(name: str, source: str) -> str:
        (tmp_path / f"{name}.py").write_text(
            textwrap.dedent(source), encoding="utf-8"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        sys.modules.pop(name, None)
        created.append(name)
        return name

    yield write
    for name in created:
        sys.modules.pop(name, None)


def _project_file(tmp_path: Path, *, caption: str | None = None) -> Path:
    project = Project(
        url="https://example.test/app",
        opening=Card(title="Open", subtitle="Start"),
        closing=Card(title="Close", subtitle="Done"),
        workflow=[Action(action="wait", caption=caption or "")],
    )
    path = tmp_path / "project.yaml"
    save_project(project, path)
    return path


# ---------------------------------------------------------------------------
# Resolver: direct objects, classes, factories, import specs
# ---------------------------------------------------------------------------


class _Capture:
    def capture(self, project, directory):
        return None


class _Renderer:
    def render(self, project, capture, directory):
        return directory / "walkthrough.mp4"


class _Narration:
    def synthesize(self, text, directory):
        path = directory / "voice.wav"
        path.write_bytes(text.encode("utf-8"))
        return path


def test_resolver_accepts_existing_instances():
    capture = _Capture()
    renderer = _Renderer()
    narration = _Narration()

    assert resolve_capture_provider(capture) is capture
    assert resolve_verification_capture_provider(capture) is capture
    assert resolve_renderer(renderer) is renderer
    assert resolve_narration_provider(narration) is narration


def test_resolver_instantiates_no_argument_classes():
    assert isinstance(resolve_capture_provider(_Capture), _Capture)
    assert isinstance(
        resolve_verification_capture_provider(_Capture), _Capture
    )
    assert isinstance(resolve_renderer(_Renderer), _Renderer)
    assert isinstance(resolve_narration_provider(_Narration), _Narration)


def test_resolver_calls_callable_factories():
    def capture_factory():
        return _Capture()

    def renderer_factory():
        return _Renderer()

    def narration_factory():
        return _Narration()

    assert isinstance(resolve_capture_provider(capture_factory), _Capture)
    assert isinstance(resolve_renderer(renderer_factory), _Renderer)
    assert isinstance(resolve_narration_provider(narration_factory), _Narration)


def test_resolver_handles_constructor_and_factory_failures():
    class BrokenClass:
        def __init__(self):
            raise RuntimeError("needs arguments")

    def broken_factory():
        raise RuntimeError("factory exploded")

    with pytest.raises(ProviderError, match="constructor failed: needs arguments"):
        resolve_renderer(BrokenClass)
    with pytest.raises(ProviderError, match="factory failed: factory exploded"):
        resolve_capture_provider(broken_factory)


def test_resolver_rejects_non_conforming_direct_objects():
    with pytest.raises(
        ProviderError,
        match=(
            "invalid renderer object: object does not implement required "
            "callable method 'render'"
        ),
    ):
        resolve_renderer(object())


def test_resolver_supports_module_specs_for_instances_classes_and_factories(
    write_module,
):
    module_name = write_module(
        "vouchreel_test_render_providers",
        """
        from pathlib import Path
        from vouchreel.interfaces import CaptureResult

        class Capture:
            def capture(self, project, directory):
                return CaptureResult(Path(directory) / "capture.mp4", [], 0.0)

        class Renderer:
            def render(self, project, capture, directory):
                return Path(directory) / "walkthrough.mp4"

        capture_instance = Capture()
        renderer_instance = Renderer()

        def capture_factory():
            return Capture()

        def renderer_factory():
            return Renderer()
        """,
    )
    capture_specs = [
        f"{module_name}:capture_instance",
        f"{module_name}.capture_instance",
        f"{module_name}:Capture",
        f"{module_name}.Capture",
        f"{module_name}:capture_factory",
        f"{module_name}.capture_factory",
    ]
    renderer_specs = [
        f"{module_name}:renderer_instance",
        f"{module_name}.renderer_instance",
        f"{module_name}:Renderer",
        f"{module_name}.Renderer",
        f"{module_name}:renderer_factory",
        f"{module_name}.renderer_factory",
    ]

    for spec in capture_specs:
        provider = resolve_capture_provider(spec)
        assert not isinstance(provider, type)
        assert callable(provider.capture)
    for spec in renderer_specs:
        provider = resolve_renderer(spec)
        assert not isinstance(provider, type)
        assert callable(provider.render)


def test_resolver_validates_required_method_for_each_provider_kind(
    write_module,
):
    module_name = write_module(
        "vouchreel_test_invalid_provider",
        """
        not_a_provider = object()
        """,
    )
    spec = f"{module_name}:not_a_provider"

    with pytest.raises(
        ProviderError,
        match=(
            f"capture provider {spec!r} does not implement required "
            "callable method 'capture'"
        ),
    ):
        resolve_capture_provider(spec)
    with pytest.raises(
        ProviderError,
        match=(
            f"verification capture provider {spec!r} does not implement "
            "required callable method 'capture'"
        ),
    ):
        resolve_verification_capture_provider(spec)
    with pytest.raises(
        ProviderError,
        match=f"renderer {spec!r} does not implement required callable method 'render'",
    ):
        resolve_renderer(spec)
    with pytest.raises(
        ProviderError,
        match=(
            f"narration provider {spec!r} does not implement required "
            "callable method 'synthesize'"
        ),
    ):
        resolve_narration_provider(spec)


@pytest.mark.parametrize(
    "spec",
    ["", "   ", "bad spec", "module:", ":Provider", "a:b:c", "module..Provider"],
)
def test_resolver_rejects_invalid_import_specs(spec):
    with pytest.raises(ProviderError, match="import specification|import path is required"):
        resolve_capture_provider(spec)


def test_resolver_reports_missing_module_and_attribute(write_module):
    module_name = write_module(
        "vouchreel_test_missing_attribute",
        """
        class Present:
            def render(self, project, capture, directory):
                return directory / "out.mp4"
        """,
    )

    with pytest.raises(
        ProviderError,
        match="cannot import renderer module 'definitely_missing_vouchreel_mod'",
    ):
        resolve_renderer("definitely_missing_vouchreel_mod:Renderer")
    with pytest.raises(
        ProviderError,
        match=f"renderer '{module_name}:Missing' was not found",
    ):
        resolve_renderer(f"{module_name}:Missing")


# ---------------------------------------------------------------------------
# Narration loader compatibility and class handling
# ---------------------------------------------------------------------------


def test_load_narration_provider_instantiates_provider_classes(write_module):
    module_name = write_module(
        "vouchreel_test_narration_class",
        """
        from pathlib import Path

        class Provider:
            def synthesize(self, text, directory):
                path = Path(directory) / "voice.wav"
                path.write_bytes(text.encode("utf-8"))
                return path
        """,
    )

    provider = load_narration_provider(f"{module_name}:Provider")

    assert not isinstance(provider, type)
    assert callable(provider.synthesize)


def test_load_narration_provider_supports_module_level_provider_fallback(
    write_module,
):
    module_name = write_module(
        "vouchreel_test_narration_fallback",
        """
        class Provider:
            def synthesize(self, text, directory):
                return directory / "voice.wav"

        provider = Provider()
        """,
    )

    provider = load_narration_provider(module_name)

    assert not isinstance(provider, type)
    assert callable(provider.synthesize)


def test_load_narration_provider_maps_resolver_errors_to_narration_error(
    write_module,
):
    module_name = write_module(
        "vouchreel_test_narration_errors",
        """
        class BrokenConstructor:
            def __init__(self):
                raise RuntimeError("constructor boom")

        def broken_factory():
            raise RuntimeError("factory boom")

        not_a_provider = object()
        """,
    )

    with pytest.raises(
        NarrationError, match="A narration provider import path is required."
    ):
        load_narration_provider("")
    with pytest.raises(NarrationError, match="cannot import"):
        load_narration_provider("definitely_missing_vouchreel_mod:Provider")
    with pytest.raises(NarrationError, match="was not found"):
        load_narration_provider(f"{module_name}:Missing")
    with pytest.raises(NarrationError, match="constructor failed: constructor boom"):
        load_narration_provider(f"{module_name}:BrokenConstructor")
    with pytest.raises(NarrationError, match="factory failed: factory boom"):
        load_narration_provider(f"{module_name}:broken_factory")
    with pytest.raises(
        NarrationError, match="does not implement required callable method 'synthesize'"
    ):
        load_narration_provider(f"{module_name}:not_a_provider")


def test_narrate_cli_accepts_provider_class(write_module, tmp_path):
    module_name = write_module(
        "vouchreel_test_narrate_cli_class",
        """
        from pathlib import Path

        class Provider:
            def synthesize(self, text, directory):
                path = Path(directory) / "voice.wav"
                path.write_bytes(text.encode("utf-8"))
                return path
        """,
    )
    project_path = _project_file(tmp_path, caption="Speak this line.")

    result = runner.invoke(
        app,
        [
            "narrate",
            str(project_path),
            "--provider",
            f"{module_name}:Provider",
        ],
    )

    assert result.exit_code == 0, result.output
    assert (
        tmp_path / "narration" / "step-01" / "voice.wav"
    ).read_bytes() == b"Speak this line."


# ---------------------------------------------------------------------------
# CLI render and verify provider flags
# ---------------------------------------------------------------------------


def _render_provider_module(write_module, name: str) -> str:
    return write_module(
        name,
        """
        from pathlib import Path
        from vouchreel.interfaces import CaptureResult

        class Capture:
            def capture(self, project, directory):
                Path(__file__).with_name("capture.marker").write_text(
                    str(directory), encoding="utf-8"
                )
                return CaptureResult(
                    footage=Path(directory) / "capture.mp4",
                    events=[],
                    duration=0.0,
                )

        class Renderer:
            def render(self, project, capture, directory):
                Path(__file__).with_name("renderer.marker").write_text(
                    str(directory), encoding="utf-8"
                )
                (Path(directory) / "visual-report.json").write_text(
                    '{"summary": {}, "warnings": [], "notes": []}',
                    encoding="utf-8",
                )
                return Path(directory) / "walkthrough.mp4"

        capture_instance = Capture()
        renderer_instance = Renderer()

        def capture_factory():
            return Capture()

        def renderer_factory():
            return Renderer()
        """,
    )


def _fake_validate(path):
    return {
        "path": str(path),
        "duration_seconds": 1.0,
        "resolution": [1920, 1080],
        "fps": 30,
        "decode": "passed",
        "bytes": 123,
    }


def test_render_cli_uses_explicit_capture_and_renderer_specs(
    write_module, tmp_path
):
    module_name = _render_provider_module(
        write_module, "vouchreel_test_render_cli_instance"
    )
    project_path = _project_file(tmp_path)
    output = tmp_path / "output"

    with patch("vouchreel.cli.validate_output", side_effect=_fake_validate), \
            patch("vouchreel.cli.PlaywrightCapture") as default_capture, \
            patch("vouchreel.cli.FFmpegRenderer") as default_renderer:
        result = runner.invoke(
            app,
            [
                "render",
                str(project_path),
                "--output",
                str(output),
                "--capture-provider",
                f"{module_name}:capture_instance",
                "--renderer",
                f"{module_name}:Renderer",
            ],
        )

    assert result.exit_code == 0, result.output
    assert (tmp_path / "capture.marker").read_text(encoding="utf-8") == str(
        output.resolve()
    )
    assert (tmp_path / "renderer.marker").read_text(encoding="utf-8") == str(
        output.resolve()
    )
    assert json.loads((output / "report.json").read_text(encoding="utf-8"))[
        "decode"
    ] == "passed"
    default_capture.assert_not_called()
    default_renderer.assert_not_called()


def test_render_cli_accepts_factory_specs_with_dotted_syntax(
    write_module, tmp_path
):
    module_name = _render_provider_module(
        write_module, "vouchreel_test_render_cli_factory"
    )
    project_path = _project_file(tmp_path)
    output = tmp_path / "output"

    with patch("vouchreel.cli.validate_output", side_effect=_fake_validate):
        result = runner.invoke(
            app,
            [
                "render",
                str(project_path),
                "--output",
                str(output),
                "--capture-provider",
                f"{module_name}.capture_factory",
                "--renderer",
                f"{module_name}.renderer_factory",
            ],
        )

    assert result.exit_code == 0, result.output
    assert (tmp_path / "capture.marker").exists()
    assert (tmp_path / "renderer.marker").exists()
    assert (output / "report.json").exists()


@pytest.mark.parametrize("flag", ["--capture-provider", "--renderer"])
def test_render_cli_invalid_spec_fails_before_output_creation(
    flag, write_module, tmp_path
):
    module_name = write_module(
        "vouchreel_test_render_invalid",
        """
        not_a_provider = object()
        """,
    )
    project_path = _project_file(tmp_path)
    output = tmp_path / "output"
    spec = (
        "definitely_missing_vouchreel_mod:Provider"
        if flag == "--capture-provider"
        else f"{module_name}:not_a_provider"
    )

    result = runner.invoke(
        app,
        [
            "render",
            str(project_path),
            "--output",
            str(output),
            flag,
            spec,
        ],
    )

    assert result.exit_code == 1
    assert "Vouchreel:" in result.output
    assert "import" in result.output or "does not implement" in result.output
    assert not output.exists()


def test_render_cli_exposes_provider_options_in_help():
    result = runner.invoke(app, ["render", "--help"])
    assert result.exit_code == 0, result.output
    assert "--capture-provider" in result.output
    assert "--renderer" in result.output


def test_verify_cli_uses_explicit_capture_provider_spec(write_module, tmp_path):
    module_name = write_module(
        "vouchreel_test_verify_cli_provider",
        """
        from pathlib import Path
        from vouchreel.interfaces import VerificationResult

        class Capture:
            def capture(self, project, directory):
                Path(__file__).with_name("verify.marker").write_text(
                    str(directory), encoding="utf-8"
                )
                return VerificationResult(events=[], duration=0.0)
        """,
    )
    project_path = _project_file(tmp_path)
    output = tmp_path / "verify-output"

    with patch("vouchreel.cli.PlaywrightCapture") as default_capture:
        result = runner.invoke(
            app,
            [
                "verify",
                str(project_path),
                "--output",
                str(output),
                "--capture-provider",
                f"{module_name}:Capture",
            ],
        )

    assert result.exit_code == 1, result.output
    assert (tmp_path / "verify.marker").read_text(encoding="utf-8") == str(
        output.resolve()
    )
    report = json.loads(
        (output / "verification-report.json").read_text(encoding="utf-8")
    )
    assert report["summary"]["status"] == "UNVERIFIED"
    assert json.loads(result.output) == report
    default_capture.assert_not_called()


def test_verify_cli_invalid_spec_fails_before_output_creation(
    write_module, tmp_path
):
    module_name = write_module(
        "vouchreel_test_verify_invalid",
        """
        not_a_provider = object()
        """,
    )
    project_path = _project_file(tmp_path)
    output = tmp_path / "verify-output"

    result = runner.invoke(
        app,
        [
            "verify",
            str(project_path),
            "--output",
            str(output),
            "--capture-provider",
            f"{module_name}:not_a_provider",
        ],
    )

    assert result.exit_code == 1
    assert "Vouchreel:" in result.output
    assert "does not implement required callable method 'capture'" in result.output
    assert not output.exists()


def test_verify_cli_exposes_capture_provider_option_in_help():
    result = runner.invoke(app, ["verify", "--help"])
    assert result.exit_code == 0, result.output
    assert "--capture-provider" in result.output
