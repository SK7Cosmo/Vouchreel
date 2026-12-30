"""Canonical example delivery tests for M2.10 Slice 2."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from vouchreel import example as example_module
from vouchreel.cli import app
from vouchreel.config import load_project
from vouchreel.example import (
    REQUIRED_EXAMPLE_FILES,
    example_directory,
    export_example,
)


ROOT = Path(__file__).resolve().parents[1]
SOURCE_EXAMPLE = ROOT / "examples"
runner = CliRunner()


def _relative_files(directory: Path) -> list[str]:
    return sorted(
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
    )


def test_source_example_contains_only_canonical_files():
    assert sorted(REQUIRED_EXAMPLE_FILES) == [
        "branding.yaml",
        "sample/index.html",
        "workflow.yaml",
    ]
    assert _relative_files(SOURCE_EXAMPLE) == sorted(REQUIRED_EXAMPLE_FILES)


def test_example_directory_locates_source_checkout_example():
    assert example_directory().resolve() == SOURCE_EXAMPLE.resolve()


def test_export_example_preserves_layout_content_and_validation(tmp_path):
    destination = tmp_path / "exported-example"

    exported = export_example(destination)

    assert exported == destination
    assert _relative_files(destination) == sorted(REQUIRED_EXAMPLE_FILES)
    for relative in REQUIRED_EXAMPLE_FILES:
        assert (destination / relative).read_bytes() == (SOURCE_EXAMPLE / relative).read_bytes()

    config = load_project(destination / "workflow.yaml")
    assert config.url.startswith("file:///")
    assert config.url.endswith("/sample/index.html")
    assert config.branding.name == "Relay"
    assert config.browser_channel == "chrome"
    assert len(config.workflow) == 11

    result = runner.invoke(app, ["validate", str(destination / "workflow.yaml")])
    assert result.exit_code == 0, result.output
    assert "Valid project: 11 workflow steps" in result.output


def test_export_example_copies_only_canonical_files(tmp_path, monkeypatch):
    fake_source = tmp_path / "fake-source"
    (fake_source / "sample").mkdir(parents=True)
    (fake_source / "workflow.yaml").write_text("url: sample/index.html\n", encoding="utf-8")
    (fake_source / "branding.yaml").write_text("name: Test\n", encoding="utf-8")
    (fake_source / "sample" / "index.html").write_text("<html></html>", encoding="utf-8")
    (fake_source / "sample" / "walkthrough.mp4").write_bytes(b"generated video")
    monkeypatch.setattr(example_module, "example_directory", lambda: fake_source)

    destination = tmp_path / "exported"
    export_example(destination)

    assert _relative_files(destination) == sorted(REQUIRED_EXAMPLE_FILES)
    assert not (destination / "sample" / "walkthrough.mp4").exists()


def test_export_example_refuses_existing_directory_and_file(tmp_path):
    existing_directory = tmp_path / "existing"
    existing_directory.mkdir()
    sentinel = existing_directory / "keep.txt"
    sentinel.write_text("user content", encoding="utf-8")

    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        export_example(existing_directory)
    assert sentinel.read_text(encoding="utf-8") == "user content"
    assert _relative_files(existing_directory) == ["keep.txt"]

    existing_file = tmp_path / "existing.yaml"
    existing_file.write_text("original", encoding="utf-8")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        export_example(existing_file)
    assert existing_file.read_text(encoding="utf-8") == "original"


def test_export_example_reports_incomplete_bundle(tmp_path, monkeypatch):
    incomplete = tmp_path / "incomplete"
    incomplete.mkdir()
    (incomplete / "workflow.yaml").write_text("url: about:blank\n", encoding="utf-8")
    (incomplete / "branding.yaml").write_text("name: Test\n", encoding="utf-8")
    monkeypatch.setattr(example_module, "example_directory", lambda: incomplete)

    with pytest.raises(RuntimeError, match="incomplete"):
        export_example(tmp_path / "destination")


def test_example_command_exports_and_refuses_collision(tmp_path):
    destination = tmp_path / "cli-example"

    result = runner.invoke(app, ["example", "--destination", str(destination)])
    assert result.exit_code == 0, result.output
    assert "Example written to" in result.output
    assert "vouchreel validate" in result.output
    assert _relative_files(destination) == sorted(REQUIRED_EXAMPLE_FILES)

    again = runner.invoke(app, ["example", "--destination", str(destination)])
    assert again.exit_code == 1
    assert "refusing to overwrite" in again.output
    assert _relative_files(destination) == sorted(REQUIRED_EXAMPLE_FILES)


def test_help_lists_example_command():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "example" in result.output
