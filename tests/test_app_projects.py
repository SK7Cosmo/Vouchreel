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


def test_recent_removal_preserves_order_and_metadata(service, parent, recent_path):
    service.create_project("First", parent)
    middle = service.create_project("Middle", parent)
    service.create_project("Last", parent)
    entries = service.recent()
    Path(middle["path"]).unlink()
    service.forget_recent(middle["path"])
    fresh = ProjectService(recent_path=recent_path)
    assert fresh.recent() == [entries[0], entries[2]]
    fresh.forget_recent(entries[0]["path"])
    assert ProjectService(recent_path=recent_path).recent() == entries[2:]
    assert Path(entries[0]["path"]).is_file()


def test_recent_removal_reports_write_failure(service, parent, monkeypatch):
    project = service.create_project("Demo", parent)

    def fail(*args):
        raise PermissionError()

    monkeypatch.setattr("vouchreel.app.projects.atomic_write_text", fail)
    with pytest.raises(AppError, match="Could not save"):
        service.forget_recent(project["path"])
    assert service.recent()[0]["path"] == project["path"]


@pytest.mark.parametrize("error", [PermissionError(), OSError("drive busy")])
def test_stat_error_does_not_clear_session(service, parent, monkeypatch, error):
    detail = service.create_project("Demo", parent)
    path = Path(detail["path"])
    original = Path.stat

    def fail(target, **kwargs):
        if target == path:
            raise error
        return original(target, **kwargs)

    monkeypatch.setattr(Path, "stat", fail)
    assert service.current_status() == {"project": detail}


def test_malformed_yaml_is_not_deletion(service, parent):
    detail = service.create_project("Demo", parent)
    Path(detail["path"]).write_text("invalid: [", encoding="utf-8")
    with pytest.raises(AppError):
        service.open_project(detail["path"])
    assert service.current_status() == {"project": detail}


@pytest.mark.parametrize("location", ["application", "external", "Client projects with spaces"])
def test_create_uses_the_selected_parent(service, tmp_path, monkeypatch, location):
    application = tmp_path / "application"
    application.mkdir()
    monkeypatch.chdir(application)
    selected = tmp_path / location
    selected.mkdir(exist_ok=True)
    preview = service.preview_project_name("Demo project", selected)
    destination = selected.resolve() / "Demo project"
    assert preview["ok"] and Path(preview["destination"]) == destination
    assert not destination.exists()

    created = service.create_project("Demo project", selected)
    workflow = destination / "workflow.yaml"
    assert Path(created["path"]) == workflow
    assert list(destination.iterdir()) == [workflow]
    assert service.current_document()["project"]["branding"]["name"] == "Demo project"
    assert [item["path"] for item in service.recent()] == [str(workflow)]
    if selected != application:
        assert not list(application.iterdir())


def test_create_rejects_file_parent_and_preserves_existing_workflow(service, parent):
    source = parent / "file"
    source.write_text("keep", encoding="utf-8")
    with pytest.raises(ValidationError):
        service.create_project("Test", source)
    taken = parent / "Existing"
    taken.mkdir()
    workflow = taken / "workflow.yaml"
    workflow.write_bytes(b"original")
    with pytest.raises(ValidationError):
        service.create_project("Existing", parent)
    assert workflow.read_bytes() == b"original"
    assert service.recent() == []


def test_denied_workflow_write_rolls_back_only_new_folder(service, parent, monkeypatch):
    from vouchreel.app import persistence

    active = service.create_project("Keep", parent)
    before = service.recent()

    def deny_replace(*args):
        raise PermissionError("write denied")

    monkeypatch.setattr(persistence.os, "replace", deny_replace)
    with pytest.raises(AppError) as failure:
        service.create_project("Blocked", parent)
    assert failure.value.code == "project_access_denied"
    assert not (parent / "Blocked").exists()
    assert service.recent() == before
    assert service.current_detail() == active
