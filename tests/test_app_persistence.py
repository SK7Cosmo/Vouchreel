"""GUI-1 project persistence and path-preservation tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from vouchreel.app import persistence
from vouchreel.app.errors import AppError, ConflictError
from vouchreel.config import load_project


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _project_with_relative_assets(root: Path) -> Path:
    _write(
        root / "branding.yaml",
        "name: Studio\naccent: \"#22CCAA\"\n",
    )
    _write(root / "sample" / "index.html", "<!doctype html><html><body>ok</body></html>")
    workflow = root / "workflow.yaml"
    workflow.write_text(
        """
url: sample/index.html
browser_channel: chrome
branding: branding.yaml
opening:
  title: Hello
  subtitle: World
closing:
  title: Bye
  subtitle: Now
workflow:
  - action: wait
    caption: Look around
    pause: 3
""".lstrip(),
        encoding="utf-8",
    )
    return workflow


def test_atomic_write_replaces_existing_file(tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("old", encoding="utf-8")
    persistence.atomic_write_text(target, "new")
    assert target.read_text(encoding="utf-8") == "new"
    assert not list(tmp_path.glob(".file.txt.*"))


def test_update_preserves_relative_paths_and_unrelated_fields(tmp_path):
    workflow = _project_with_relative_assets(tmp_path)
    before = workflow.read_text(encoding="utf-8")
    loaded = load_project(workflow)
    # The engine resolves relative paths in memory; that must not leak to disk.
    assert Path(loaded.branding.font_file or "x").is_absolute() is False
    assert loaded.audio.background is None

    updated = persistence.update_project_document(
        workflow,
        {"opening": {"title": "Changed title"}},
    )
    assert updated["branding"] == "branding.yaml"
    assert updated["url"] == "sample/index.html"
    text = workflow.read_text(encoding="utf-8")
    assert "branding: branding.yaml" in text
    assert "url: sample/index.html" in text
    assert "title: Changed title" in text
    assert "subtitle: World" in text
    assert text != before

    # The CLI loader still reads the updated file.
    project = load_project(workflow)
    assert project.opening.title == "Changed title"
    assert project.branding.name == "Studio"


def test_invalid_update_leaves_file_untouched(tmp_path):
    workflow = _project_with_relative_assets(tmp_path)
    original = workflow.read_text(encoding="utf-8")
    with pytest.raises(AppError):
        persistence.update_project_document(workflow, {"unknown_field": 1})
    assert workflow.read_text(encoding="utf-8") == original


def test_write_failure_leaves_file_untouched(tmp_path, monkeypatch):
    workflow = _project_with_relative_assets(tmp_path)
    original = workflow.read_text(encoding="utf-8")

    def explode(path, content):
        raise OSError("disk full")

    monkeypatch.setattr(persistence, "atomic_write_text", explode)
    with pytest.raises(AppError):
        persistence.update_project_document(workflow, {"opening": {"title": "Changed"}})
    assert workflow.read_text(encoding="utf-8") == original


def test_create_project_file_validates_and_refuses_existing_destination(tmp_path):
    destination = tmp_path / "My Project"
    yaml_path = persistence.create_project_file(destination, "My Project")
    assert yaml_path == destination / "workflow.yaml"
    project = load_project(yaml_path)
    assert project.branding.name == "My Project"
    assert len(project.workflow) == 1

    with pytest.raises(ConflictError):
        persistence.create_project_file(destination, "My Project")


def test_resolve_project_file_accepts_directory_and_rejects_missing(tmp_path):
    _project_with_relative_assets(tmp_path)
    assert persistence.resolve_project_file(tmp_path) == (tmp_path / "workflow.yaml").resolve()
    assert persistence.resolve_project_file(tmp_path / "workflow.yaml") == (
        tmp_path / "workflow.yaml"
    ).resolve()
    with pytest.raises(AppError):
        persistence.resolve_project_file(tmp_path / "missing")


def test_create_does_not_recreate_a_disappeared_parent(tmp_path):
    parent = tmp_path / "disconnected"
    with pytest.raises(AppError):
        persistence.create_project_file(parent / "Demo", "Demo")
    assert not parent.exists()
