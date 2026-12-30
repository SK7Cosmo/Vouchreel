"""GUI-1 project service tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vouchreel.app.errors import AppError, ConflictError, NotFoundError, ValidationError
from vouchreel.app.projects import ProjectService


@pytest.fixture
def parent(tmp_path):
    folder = tmp_path / "Projects"
    folder.mkdir()
    return folder


@pytest.fixture
def recent_path(tmp_path):
    return tmp_path / "state" / "recent-projects.json"


@pytest.fixture
def service(recent_path):
    return ProjectService(recent_path=recent_path)


def test_create_project_creates_folder_and_opens_it(service, parent):
    detail = service.create_project("Client Demo", parent)
    assert detail["name"] == "Client Demo"
    assert detail["stepCount"] == 1
    assert detail["validation"]["valid"] is True
    assert Path(detail["path"]).is_file()
    assert Path(detail["directory"]) == (parent / "Client Demo").resolve()
    assert service.has_project is True
    assert service.current_detail()["name"] == "Client Demo"


def test_create_project_rejects_invalid_names(service, parent):
    for name in ("", "   ", "a/b", "a:b", "CON", "trailing. ", "x" * 70):
        with pytest.raises(ValidationError):
            service.create_project(name, parent)

    with pytest.raises(ValidationError):
        service.create_project("Demo", parent / "missing")


def test_create_project_rejects_existing_destination(service, parent):
    service.create_project("Demo", parent)
    with pytest.raises(ValidationError):
        service.create_project("Demo", parent)
    assert not list(parent.glob("Demo*/*.tmp"))


def test_preview_reports_destination_and_problems(service, parent):
    preview = service.preview_project_name("Demo", parent)
    assert preview["ok"] is True
    assert preview["destination"] == str((parent / "Demo").resolve())

    bad = service.preview_project_name("Bad/Name", parent)
    assert bad["ok"] is False
    assert bad["problems"]

    (parent / "Taken").mkdir()
    taken = service.preview_project_name("Taken", parent)
    assert taken["ok"] is False
    assert any("already exists" in problem for problem in taken["problems"])


def test_open_project_from_directory_and_file(service, parent):
    created = service.create_project("Demo", parent)
    service.close_project()
    assert service.current() is None

    reopened = service.open_project(created["directory"])
    assert reopened["name"] == "Demo"
    service.close_project()

    reopened_file = service.open_project(created["path"])
    assert reopened_file["path"] == created["path"]


def test_open_project_errors_are_structured(service, tmp_path):
    with pytest.raises(NotFoundError):
        service.open_project(tmp_path / "missing")

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "workflow.yaml").write_text("url: 123\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        service.open_project(broken)
    assert service.current() is None


def test_recent_projects_persist_across_service_instances(service, parent, recent_path):
    created = service.create_project("Demo", parent)
    assert recent_path.is_file()
    data = json.loads(recent_path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["projects"][0]["path"] == created["path"]

    fresh = ProjectService(recent_path=recent_path)
    recent = fresh.recent()
    assert len(recent) == 1
    assert recent[0]["name"] == "Demo"
    assert recent[0]["exists"] is True

    Path(created["path"]).unlink()
    assert fresh.recent()[0]["exists"] is False
    fresh.forget_recent(created["path"])
    assert fresh.recent() == []


def test_recent_store_tolerates_corrupt_history(recent_path):
    recent_path.parent.mkdir(parents=True, exist_ok=True)
    recent_path.write_text("{not json", encoding="utf-8")
    service = ProjectService(recent_path=recent_path)
    assert service.recent() == []
    assert AppError  # imported contract remains present
