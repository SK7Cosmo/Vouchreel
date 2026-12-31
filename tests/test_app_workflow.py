"""GUI-02 project-document read model and update tests."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from vouchreel.app.errors import ConflictError, NotFoundError, ValidationError
from vouchreel.app.persistence import document_sha256
from vouchreel.app.projects import ProjectService

PROJECT_YAML = """\
url: sample/index.html
browser_channel: chrome
viewport_width: 1440
viewport_height: 900
context_selector: "dialog:modal"
capture:
  semantics: labels
  max_text: 80
visuals:
  transition: 0.7
  transition_style: cut
audio:
  background: music/theme.mp3
  background_volume: 0.25
  narration_volume: 0.9
branding:
  name: Studio
  accent: "#22CCAA"
opening:
  title: Hello
  subtitle: World
  duration: 4
closing:
  title: Bye
  subtitle: Now
workflow:
  - action: click
    selector: "#start"
    caption: Start the tour
    chapter: Getting started
    pause: 4
    zoom: 1.2
    assertions:
      - kind: visible
        selector: "#welcome"
  - action: wait
    caption: Wait for the page
"""


@pytest.fixture
def project_dir(tmp_path):
    root = tmp_path / "Studio Demo"
    root.mkdir()
    (root / "workflow.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    return root


@pytest.fixture
def service(tmp_path, project_dir):
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(project_dir)
    return service


def test_document_read_model_exposes_effective_workflow_and_raw_source(service, project_dir):
    document = service.current_document()

    assert document["name"] == "Studio Demo"
    assert document["yamlName"] == "workflow.yaml"
    assert document["sha256"] == document_sha256(project_dir / "workflow.yaml")

    first = document["workflow"][0]
    assert first["index"] == 1
    assert first["action"] == "click"
    assert first["selector"] == "#start"
    assert first["caption"] == "Start the tour"
    assert first["chapter"] == "Getting started"
    assert first["pause"] == 4
    assert first["zoom"] == 1.2
    assert first["assertions"] == [
        {"kind": "visible", "selector": "#welcome", "expected": None}
    ]
    # Model defaults are filled for display.
    assert first["keyframe"] is False
    assert first["highlight"] is True
    assert first["observe"] == []
    assert first["scrollY"] == 500
    assert first["transition"] is None
    assert first["hasNarration"] is False

    assert document["workflow"][1]["pause"] == 3  # omitted in YAML -> model default
    assert document["project"]["visuals"]["transitionStyle"] == "cut"
    assert document["project"]["capture"]["semantics"] == "labels"
    assert document["project"]["branding"]["accent"] == "#22CCAA"
    assert document["project"]["audio"]["hasBackground"] is True
    assert document["project"]["opening"]["duration"] == 4

    # The raw source keeps the document-relative values the model resolved away.
    source = document["source"]
    assert source["url"] == "sample/index.html"
    assert source["audio"]["background"] == "music/theme.mp3"
    assert source["workflow"][0]["selector"] == "#start"


def test_update_document_persists_edits_and_preserves_untouched_fields(service, project_dir):
    document = service.current_document()
    workflow = document["source"]["workflow"]
    workflow[0] = {**workflow[0], "caption": "Edited caption"}
    workflow.append({"action": "wait", "caption": "New final step"})

    updated = service.update_document({"workflow": workflow}, document["sha256"])

    assert updated["workflow"][0]["caption"] == "Edited caption"
    assert updated["workflow"][2]["caption"] == "New final step"
    assert updated["sha256"] != document["sha256"]

    raw = yaml.safe_load((project_dir / "workflow.yaml").read_text(encoding="utf-8"))
    assert raw["url"] == "sample/index.html"
    assert raw["audio"]["background"] == "music/theme.mp3"
    assert raw["visuals"]["transition_style"] == "cut"
    assert raw["capture"]["semantics"] == "labels"
    assert raw["context_selector"] == "dialog:modal"
    # The untouched second step is written back exactly as it was supplied.
    assert raw["workflow"][1] == {"action": "wait", "caption": "Wait for the page"}
    assert raw["workflow"][0]["selector"] == "#start"
    assert raw["workflow"][0]["assertions"] == [
        {"kind": "visible", "selector": "#welcome"}
    ]

    # Reopen from disk and confirm the change survived the round trip.
    service.close_project()
    service.open_project(project_dir)
    assert service.current_document()["workflow"][0]["caption"] == "Edited caption"


def test_update_document_rejects_a_stale_document_token(service, project_dir):
    document = service.current_document()
    target = project_dir / "workflow.yaml"
    target.write_text(target.read_text(encoding="utf-8") + "\n# changed on disk\n", encoding="utf-8")
    before = target.read_text(encoding="utf-8")

    with pytest.raises(ConflictError) as error:
        service.update_document({"workflow": document["source"]["workflow"]}, document["sha256"])
    assert error.value.code == "stale_document"
    assert target.read_text(encoding="utf-8") == before


def test_update_document_requires_an_open_project(tmp_path):
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    assert service.current_document() is None
    with pytest.raises(ConflictError) as error:
        service.update_document({"workflow": []})
    assert error.value.code == "no_project"


def test_update_document_rejects_invalid_edits_with_field_details(service, project_dir):
    document = service.current_document()
    original = (project_dir / "workflow.yaml").read_text(encoding="utf-8")

    bad = [*document["source"]["workflow"]]
    bad[0] = {**bad[0], "pause": 999}
    with pytest.raises(ValidationError) as error:
        service.update_document({"workflow": bad}, document["sha256"])
    assert error.value.code == "invalid_project"
    errors = error.value.details["errors"]
    assert any(entry["loc"][-1] == "pause" for entry in errors)
    assert (project_dir / "workflow.yaml").read_text(encoding="utf-8") == original

    with pytest.raises(ValidationError) as error:
        service.update_document({"workflow": [{"action": "teleport"}]}, document["sha256"])
    assert error.value.code == "invalid_project"
    assert (project_dir / "workflow.yaml").read_text(encoding="utf-8") == original

    with pytest.raises(ValidationError) as error:
        service.update_document("not-a-mapping")  # type: ignore[arg-type]
    assert error.value.code == "invalid_update"


def test_update_document_reports_a_missing_file(service, project_dir):
    (project_dir / "workflow.yaml").unlink()
    with pytest.raises(NotFoundError):
        service.update_document({"workflow": []})

def test_update_document_preserves_empty_string_versus_null_text(service, project_dir):
    """GUI-02.4.1: an intentional empty string must never become null."""
    document = service.current_document()
    workflow = [dict(entry) for entry in document["source"]["workflow"]]
    workflow.append({"action": "type", "selector": "#q", "text": ""})
    workflow.append({"action": "select", "selector": "#s", "text": ""})
    workflow.append({"action": "wait", "caption": "Null text", "text": None})

    updated = service.update_document({"workflow": workflow}, document["sha256"])
    raw = yaml.safe_load((project_dir / "workflow.yaml").read_text(encoding="utf-8"))

    assert raw["workflow"][2]["text"] == ""
    assert raw["workflow"][3]["text"] == ""
    assert raw["workflow"][4]["text"] is None
    assert updated["workflow"][2]["text"] == ""
    assert updated["workflow"][3]["text"] == ""
    assert updated["workflow"][4]["text"] is None

    service.close_project()
    service.open_project(project_dir)
    reloaded = service.current_document()
    assert reloaded["source"]["workflow"][2]["text"] == ""
    assert reloaded["source"]["workflow"][3]["text"] == ""
    assert reloaded["source"]["workflow"][4]["text"] is None
