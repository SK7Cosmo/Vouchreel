"""GUI-03 Presentation Editor document round-trip, preservation and validation tests."""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from vouchreel.annotations import annotation_windows
from vouchreel.app.errors import ConflictError, NotFoundError, ValidationError
from vouchreel.app.projects import ProjectService
from vouchreel.config import load_project
from vouchreel.fonts import SUPPORTED_FONTS, font_file_candidates
from vouchreel.render import font as render_font


def _system_font() -> Path:
    """Return an installed TTF/OTF font for upload/validation tests."""
    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/georgia.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    roots = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts")]
    for root in roots:
        if root.is_dir():
            for pattern in ("*.ttf", "*.otf"):
                for match in sorted(root.rglob(pattern)):
                    if match.is_file():
                        return match
    pytest.skip("no system TTF/OTF font available for font upload tests")

PROJECT_YAML = """\
url: sample/index.html
browser_channel: chrome
capture:
  semantics: labels
  max_text: 80
visuals:
  transition: 0.7
  transition_style: fade
  easing: cosine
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
  duration: 5
workflow:
  - action: click
    selector: "#start"
    caption: Start the tour
    chapter: Getting started
    cues:
      - text: First
        start: 0
        end: 1.5
    annotations:
      - text: Note
        placement: above
        start: 0
        offset: 0
    pause: 4
    zoom: 1.2
    highlight: true
    assertions:
      - kind: visible
        selector: "#welcome"
    observe:
      - "#later"
    narration: voice/step1.wav
    narration_offset: 0.5
    keyframe: true
  - action: wait
    caption: Wait for the page
    transition: 0.7
    highlight: false
  - action: type
    selector: "#q"
    text: hello
    pause: 2
    zoom: 1.1
"""


@pytest.fixture
def project_dir(tmp_path):
    root = tmp_path / "Studio Demo"
    root.mkdir()
    (root / "workflow.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    return root


@pytest.fixture
def service(tmp_path, project_dir):
    instance = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    instance.open_project(project_dir)
    return instance


def _raw(project_dir: Path) -> dict:
    return yaml.safe_load((project_dir / "workflow.yaml").read_text(encoding="utf-8"))


def test_presentation_read_model_and_scene_edits_persist(service, project_dir):
    document = service.current_document()
    first = document["workflow"][0]
    assert first["cues"] == [{"text": "First", "start": 0.0, "end": 1.5}]
    assert first["annotations"] == [
        {"text": "Note", "placement": "above", "start": 0.0, "end": None, "offset": 0.0}
    ]
    assert first["transition"] is None
    assert first["highlight"] is True
    assert first["keyframe"] is True
    assert first["hasNarration"] is True
    assert document["project"]["visuals"]["easing"] == "cosine"
    assert document["project"]["visuals"]["transitionStyle"] == "fade"
    assert document["project"]["audio"]["backgroundVolume"] == 0.25

    workflow = copy.deepcopy(document["source"]["workflow"])
    workflow[0]["caption"] = "Start now"
    workflow[0]["chapter"] = "Opening"
    workflow[0]["pause"] = 5.5
    workflow[0]["zoom"] = 1.3
    workflow[0]["transition"] = 0.4
    workflow[0]["highlight"] = False
    workflow[0]["cues"][0]["text"] = "First cue updated"
    workflow[0]["cues"].append({"text": "Second cue", "start": 1.5, "end": 3})
    workflow[0]["annotations"][0]["text"] = "Tip"
    workflow[0]["annotations"][0]["placement"] = "right"
    workflow[0]["annotations"][0]["offset"] = 12
    workflow[0]["annotations"].append(
        {"text": "Hold", "placement": "below", "start": 0.5, "end": None, "offset": 0}
    )
    workflow[1]["transition"] = None

    updated = service.update_document({"workflow": workflow}, document["sha256"])

    edited = updated["workflow"][0]
    assert edited["caption"] == "Start now"
    assert edited["chapter"] == "Opening"
    assert edited["pause"] == 5.5
    assert edited["zoom"] == 1.3
    assert edited["transition"] == 0.4
    assert edited["highlight"] is False
    assert edited["cues"] == [
        {"text": "First cue updated", "start": 0.0, "end": 1.5},
        {"text": "Second cue", "start": 1.5, "end": 3.0},
    ]
    assert edited["annotations"] == [
        {"text": "Tip", "placement": "right", "start": 0.0, "end": None, "offset": 12.0},
        {"text": "Hold", "placement": "below", "start": 0.5, "end": None, "offset": 0.0},
    ]
    # Fields the Presentation Editor does not edit must survive untouched.
    assert edited["assertions"] == [
        {"kind": "visible", "selector": "#welcome", "expected": None}
    ]
    assert edited["observe"] == ["#later"]
    assert edited["keyframe"] is True
    assert edited["hasNarration"] is True
    assert edited["narrationOffset"] == 0.5
    assert updated["workflow"][1]["transition"] is None
    assert updated["workflow"][1]["highlight"] is False

    raw = _raw(project_dir)
    raw_first = raw["workflow"][0]
    assert raw_first["selector"] == "#start"
    assert raw_first["assertions"] == [{"kind": "visible", "selector": "#welcome"}]
    assert raw_first["observe"] == ["#later"]
    assert raw_first["narration"] == "voice/step1.wav"
    assert raw_first["narration_offset"] == 0.5
    assert raw_first["keyframe"] is True
    assert raw["workflow"][1]["transition"] is None
    assert raw["workflow"][1]["caption"] == "Wait for the page"
    assert raw["workflow"][2] == {
        "action": "type",
        "selector": "#q",
        "text": "hello",
        "pause": 2,
        "zoom": 1.1,
    }
    # Unrelated project sections stay byte-for-value preserved.
    assert raw["url"] == "sample/index.html"
    assert raw["browser_channel"] == "chrome"
    assert raw["capture"] == {"semantics": "labels", "max_text": 80}
    assert raw["audio"] == {
        "background": "music/theme.mp3",
        "background_volume": 0.25,
        "narration_volume": 0.9,
    }
    assert raw["branding"] == {"name": "Studio", "accent": "#22CCAA"}

    # Reopening from disk restores the saved presentation settings.
    service.close_project()
    service.open_project(project_dir)
    reloaded = service.current_document()
    assert reloaded["workflow"][0]["caption"] == "Start now"
    assert reloaded["workflow"][0]["cues"][1]["text"] == "Second cue"
    assert reloaded["source"]["workflow"][1]["transition"] is None


def test_presentation_scene_reorder_preserves_whole_steps(service, project_dir):
    document = service.current_document()
    workflow = copy.deepcopy(document["source"]["workflow"])
    reordered = [copy.deepcopy(workflow[1]), copy.deepcopy(workflow[2]), copy.deepcopy(workflow[0])]
    reordered[2]["caption"] = "Start later"

    updated = service.update_document({"workflow": reordered}, document["sha256"])

    raw = _raw(project_dir)
    assert raw["workflow"] == reordered
    assert [step["action"] for step in raw["workflow"]] == ["wait", "type", "click"]
    moved = raw["workflow"][2]
    assert moved["caption"] == "Start later"
    assert moved["selector"] == "#start"
    assert moved["chapter"] == "Getting started"
    assert moved["cues"] == [{"text": "First", "start": 0, "end": 1.5}]
    assert moved["annotations"] == [{"text": "Note", "placement": "above", "start": 0, "offset": 0}]
    assert moved["assertions"] == [{"kind": "visible", "selector": "#welcome"}]
    assert moved["observe"] == ["#later"]
    assert moved["narration"] == "voice/step1.wav"
    assert moved["narration_offset"] == 0.5
    assert moved["keyframe"] is True
    assert raw["workflow"][1]["text"] == "hello"
    assert raw["opening"] == {"title": "Hello", "subtitle": "World", "duration": 4}

    assert [step["index"] for step in updated["workflow"]] == [1, 2, 3]
    assert [step["action"] for step in updated["workflow"]] == ["wait", "type", "click"]
    assert updated["workflow"][2]["caption"] == "Start later"
    assert updated["workflow"][2]["assertions"] == [
        {"kind": "visible", "selector": "#welcome", "expected": None}
    ]


def test_presentation_project_settings_persist_and_remain_cli_compatible(service, project_dir):
    document = service.current_document()
    source = copy.deepcopy(document["source"])
    source["visuals"].update(
        {
            "cursor": False,
            "click_indicator": False,
            "highlight": False,
            "cursor_duration": 0.8,
            "transition": 0.6,
            "transition_style": "cut",
            "easing": "linear",
            "camera_margin": 0.12,
            "camera_min_ratio": 0.4,
            "caption_max_lines": 3,
        }
    )
    source["audio"]["background_volume"] = 0.4
    source["audio"]["narration_volume"] = 0.75
    source["opening"].update({"eyebrow": "Launch", "title": "Welcome", "duration": 6})
    source["closing"].update({"subtitle": "Thanks", "duration": 8})
    source["branding"].update(
        {
            "name": "Studio Two",
            "accent": "#112233",
            "background": "#000000",
            "foreground": "#FAFAFA",
            "font": "Inter",
        }
    )

    updated = service.update_document(
        {
            "visuals": source["visuals"],
            "audio": source["audio"],
            "opening": source["opening"],
            "closing": source["closing"],
            "branding": source["branding"],
        },
        document["sha256"],
    )

    raw = _raw(project_dir)
    assert raw["url"] == "sample/index.html"
    assert raw["browser_channel"] == "chrome"
    assert raw["capture"] == {"semantics": "labels", "max_text": 80}
    # The raw audio path stays relative and is never replaced with the resolved path.
    assert raw["audio"] == {
        "background": "music/theme.mp3",
        "background_volume": 0.4,
        "narration_volume": 0.75,
    }
    assert raw["visuals"] == {
        "transition": 0.6,
        "transition_style": "cut",
        "easing": "linear",
        "cursor": False,
        "click_indicator": False,
        "highlight": False,
        "cursor_duration": 0.8,
        "camera_margin": 0.12,
        "camera_min_ratio": 0.4,
        "caption_max_lines": 3,
    }
    assert raw["opening"] == {
        "title": "Welcome",
        "subtitle": "World",
        "duration": 6,
        "eyebrow": "Launch",
    }
    assert raw["closing"] == {"title": "Bye", "subtitle": "Thanks", "duration": 8}
    assert raw["branding"] == {
        "name": "Studio Two",
        "accent": "#112233",
        "background": "#000000",
        "foreground": "#FAFAFA",
        "font": "Inter",
    }
    assert updated["project"]["visuals"]["transitionStyle"] == "cut"
    assert updated["project"]["visuals"]["captionMaxLines"] == 3
    assert updated["project"]["audio"]["hasBackground"] is True
    assert updated["project"]["branding"]["font"] == "Inter"
    assert updated["project"]["opening"]["eyebrow"] == "Launch"

    # The existing CLI loader reads the updated project unchanged.
    project = load_project(project_dir / "workflow.yaml")
    assert project.visuals.cursor is False
    assert project.visuals.click_indicator is False
    assert project.visuals.cursor_duration == 0.8
    assert project.visuals.camera_margin == 0.12
    assert project.visuals.camera_min_ratio == 0.4
    assert project.visuals.caption_max_lines == 3
    assert project.audio.background is not None
    assert Path(project.audio.background).name == "theme.mp3"
    assert project.audio.background_volume == 0.4
    assert project.branding.accent == "#112233"
    assert project.opening.duration == 6
    assert project.closing.subtitle == "Thanks"


def test_presentation_sidecar_branding_reference_is_preserved(tmp_path):
    root = tmp_path / "Sidecar Studio"
    root.mkdir()
    sidecar = root / "branding.yaml"
    sidecar.write_text('name: Sidecar Studio\naccent: "#ABCDEF"\n', encoding="utf-8")
    (root / "workflow.yaml").write_text(
        """\
url: sample/index.html
branding: branding.yaml
visuals:
  easing: cosine
opening:
  title: Hello
  subtitle: World
  duration: 4
closing:
  title: Bye
  subtitle: Now
  duration: 5
workflow:
  - action: wait
    caption: Wait
""",
        encoding="utf-8",
    )
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)

    document = service.current_document()
    assert document["source"]["branding"] == "branding.yaml"
    assert document["project"]["branding"]["name"] == "Sidecar Studio"
    assert document["project"]["branding"]["accent"] == "#ABCDEF"
    sidecar_before = sidecar.read_text(encoding="utf-8")

    updated = service.update_document(
        {"opening": {"title": "Changed"}, "visuals": {"transition_style": "cut"}},
        document["sha256"],
    )

    raw = _raw(root)
    assert raw["branding"] == "branding.yaml"
    assert raw["opening"]["title"] == "Changed"
    assert raw["opening"]["subtitle"] == "World"
    assert raw["visuals"] == {"easing": "cosine", "transition_style": "cut"}
    assert sidecar.read_text(encoding="utf-8") == sidecar_before
    assert updated["source"]["branding"] == "branding.yaml"
    assert updated["project"]["branding"]["accent"] == "#ABCDEF"
    assert updated["project"]["visuals"]["transitionStyle"] == "cut"

    project = load_project(root / "workflow.yaml")
    assert project.branding.name == "Sidecar Studio"
    assert project.opening.title == "Changed"


def test_sidecar_branding_is_editable_without_touching_project_yaml(tmp_path):
    root = tmp_path / "Sidecar Studio"
    root.mkdir()
    sidecar = root / "branding.yaml"
    sidecar.write_text(
        'name: Sidecar Studio\naccent: "#ABCDEF"\nbackground: "#101010"\n'
        'foreground: "#FAFAFA"\nfont: Georgia\nfont_file: fonts/brand.ttf\n',
        encoding="utf-8",
    )
    (root / "workflow.yaml").write_text(
        """\
url: sample/index.html
branding: branding.yaml
opening:
  title: Hello
  subtitle: World
  duration: 4
closing:
  title: Bye
  subtitle: Now
  duration: 5
workflow:
  - action: wait
    caption: Wait
""",
        encoding="utf-8",
    )
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    project_before = (root / "workflow.yaml").read_text(encoding="utf-8")
    document = service.current_document()
    assert document["brandingSource"]["kind"] == "sidecar"
    assert document["brandingSource"]["file"] == "branding.yaml"
    assert document["brandingSource"]["sha256"]
    assert document["project"]["branding"]["fontFile"] == "fonts/brand.ttf"
    assert document["source"]["branding"] == "branding.yaml"
    sidecar_sha = document["brandingSource"]["sha256"]

    updated = service.update_branding(
        {"accent": "#112233", "name": "Edited Studio"},
        document["sha256"],
        sidecar_sha,
    )

    raw_sidecar = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    assert raw_sidecar == {
        "name": "Edited Studio",
        "accent": "#112233",
        "background": "#101010",
        "foreground": "#FAFAFA",
        "font": "Georgia",
        "font_file": "fonts/brand.ttf",
    }
    # The project YAML - including its sidecar reference - is untouched.
    assert (root / "workflow.yaml").read_text(encoding="utf-8") == project_before
    assert updated["source"]["branding"] == "branding.yaml"
    assert updated["project"]["branding"]["accent"] == "#112233"
    assert updated["project"]["branding"]["background"] == "#101010"
    assert updated["project"]["branding"]["font"] == "Georgia"
    assert updated["project"]["branding"]["fontFile"] == "fonts/brand.ttf"
    assert updated["brandingSource"]["sha256"] != sidecar_sha

    # No-op saves validate but do not need to rewrite the sidecar.
    before_noop = sidecar.read_text(encoding="utf-8")
    service.update_branding(
        {"accent": "#112233"},
        updated["sha256"],
        updated["brandingSource"]["sha256"],
    )
    assert sidecar.read_text(encoding="utf-8") == before_noop

    # Invalid branding is rejected and leaves both files untouched.
    with pytest.raises(ValidationError) as error:
        service.update_branding(
            {"accent": "red"},
            updated["sha256"],
            updated["brandingSource"]["sha256"],
        )
    assert error.value.code == "invalid_project"
    assert sidecar.read_text(encoding="utf-8") == before_noop
    assert (root / "workflow.yaml").read_text(encoding="utf-8") == project_before

    # A stale sidecar hash is rejected without overwriting.
    with pytest.raises(ConflictError) as stale:
        service.update_branding(
            {"accent": "#445566"},
            updated["sha256"],
            sidecar_sha,
        )
    assert stale.value.code == "stale_document"
    assert sidecar.read_text(encoding="utf-8") == before_noop

    # The CLI loader reads the edited sidecar unchanged.
    project = load_project(root / "workflow.yaml")
    assert project.branding.name == "Edited Studio"
    assert project.branding.accent == "#112233"
    assert project.branding.font == "Georgia"
    assert Path(project.branding.font_file).name == "brand.ttf"


def test_sidecar_branding_persists_when_document_update_fails(tmp_path):
    """CD-01: sidecar branding write succeeds, document write fails.

    The sidecar changes must persist even when the subsequent project-document
    update is refused as stale. Retrying with the current sidecar sha must
    succeed, and a subsequent document update with the current sha must also
    succeed.
    """
    root = tmp_path / "Sidecar Studio"
    root.mkdir()
    sidecar = root / "branding.yaml"
    sidecar.write_text(
        'name: Sidecar Studio\naccent: "#ABCDEF"\n',
        encoding="utf-8",
    )
    (root / "workflow.yaml").write_text(
        """\
url: sample/index.html
branding: branding.yaml
opening:
  title: Hello
  subtitle: World
  duration: 4
closing:
  title: Bye
  subtitle: Now
  duration: 5
workflow:
  - action: wait
    caption: Wait
""",
        encoding="utf-8",
    )
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    document = service.current_document()
    sidecar_sha = document["brandingSource"]["sha256"]
    doc_sha = document["sha256"]

    # Branding write succeeds; sidecar is persisted.
    updated = service.update_branding(
        {"accent": "#112233", "name": "Edited Studio"},
        doc_sha,
        sidecar_sha,
    )
    assert updated["brandingSource"]["sha256"] != sidecar_sha
    raw_sidecar = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    assert raw_sidecar["accent"] == "#112233"
    assert raw_sidecar["name"] == "Edited Studio"

    # Modify the project YAML on disk so the document update goes stale.
    project_yaml_before = (root / "workflow.yaml").read_text(encoding="utf-8")
    import copy as _copy
    source = _copy.deepcopy(document["source"])
    source["opening"] = {**source.get("opening", {}), "title": "Changed"}
    (root / "workflow.yaml").write_text(
        yaml.safe_dump(source, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    try:
        service.update_document({"opening": {"title": "Changed"}}, doc_sha)
        raise AssertionError("expected stale_document conflict")
    except ConflictError as error:
        assert error.code == "stale_document"

    # Sidecar changes persist despite the document update failure.
    raw_sidecar_after = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    assert raw_sidecar_after["accent"] == "#112233"
    assert raw_sidecar_after["name"] == "Edited Studio"

    # Project YAML still reflects the external modification; the failed
    # update_document did not roll it back or write anything.
    assert (root / "workflow.yaml").read_text(encoding="utf-8") != project_yaml_before

    # Retry branding with the new (current) sidecar sha: idempotent, succeeds.
    current = service.current_document()
    updated_again = service.update_branding(
        {"accent": "#112233", "name": "Edited Studio"},
        current["sha256"],
        current["brandingSource"]["sha256"],
    )
    assert updated_again["brandingSource"]["sha256"] == current["brandingSource"]["sha256"]

    # Document update with the current sha now succeeds.
    updated_doc = service.update_document(
        {"opening": {"title": "Changed"}},
        current["sha256"],
    )
    assert updated_doc["sha256"] != current["sha256"]
    assert (root / "workflow.yaml").read_text(encoding="utf-8") != project_yaml_before


def test_callout_persistence_is_consumed_by_annotation_timing(service, project_dir):
    document = service.current_document()
    workflow = copy.deepcopy(document["source"]["workflow"])
    workflow[0]["annotations"] = [
        {"text": "Try this", "placement": "below", "start": 0.5, "end": 2, "offset": 6}
    ]
    workflow[0]["highlight"] = True
    service.update_document({"workflow": workflow}, document["sha256"])

    project = load_project(project_dir / "workflow.yaml")
    callout = project.workflow[0].annotations[0]
    assert callout.text == "Try this"
    assert callout.placement == "below"
    assert callout.start == 0.5
    assert callout.end == 2
    assert callout.offset == 6
    assert project.workflow[0].highlight is True
    assert project.visuals.highlight is True

    # The existing annotation engine consumes the saved config directly.
    scenes = [
        SimpleNamespace(start=0.0, end=5.0),
        SimpleNamespace(start=5.0, end=9.0),
        SimpleNamespace(start=9.0, end=12.0),
    ]
    windows = annotation_windows(project, scenes)
    assert len(windows) == 1
    window = windows[0]
    assert window.step == 1
    assert window.annotation.text == "Try this"
    assert window.start == 0.5
    assert window.end == 2.0


def test_presentation_validation_errors_reject_without_writing(service, project_dir):
    document = service.current_document()
    original = (project_dir / "workflow.yaml").read_text(encoding="utf-8")
    sha = document["sha256"]
    base_workflow = document["source"]["workflow"]

    def expect_invalid(patch, predicate, label):
        with pytest.raises(ValidationError) as error:
            service.update_document(patch, sha)
        assert error.value.code == "invalid_project", label
        errors = error.value.details["errors"]
        assert any(predicate(entry) for entry in errors), (label, errors)
        assert (project_dir / "workflow.yaml").read_text(encoding="utf-8") == original

    workflow = copy.deepcopy(base_workflow)
    workflow[0]["pause"] = 95
    expect_invalid(
        {"workflow": workflow},
        lambda entry: entry["loc"] == ["workflow", 0, "pause"],
        "pause out of range",
    )

    workflow = copy.deepcopy(base_workflow)
    workflow[0]["zoom"] = 1.7
    expect_invalid(
        {"workflow": workflow},
        lambda entry: entry["loc"] == ["workflow", 0, "zoom"],
        "zoom out of range",
    )

    workflow = copy.deepcopy(base_workflow)
    workflow[0]["transition"] = 0.05
    expect_invalid(
        {"workflow": workflow},
        lambda entry: entry["loc"] == ["workflow", 0, "transition"],
        "scene transition out of range",
    )

    workflow = copy.deepcopy(base_workflow)
    workflow[0]["cues"][0]["end"] = 0
    expect_invalid(
        {"workflow": workflow},
        lambda entry: entry["loc"][:3] == ["workflow", 0, "cues"],
        "cue end must be greater than start",
    )

    workflow = copy.deepcopy(base_workflow)
    workflow[0]["annotations"][0]["text"] = "   "
    expect_invalid(
        {"workflow": workflow},
        lambda entry: entry["loc"][:3] == ["workflow", 0, "annotations"],
        "annotation text must not be empty",
    )

    workflow = copy.deepcopy(base_workflow)
    workflow[0]["annotations"][0]["placement"] = "middle"
    expect_invalid(
        {"workflow": workflow},
        lambda entry: entry["loc"][:3] == ["workflow", 0, "annotations"],
        "annotation placement must be valid",
    )

    expect_invalid(
        {"visuals": {"caption_max_lines": 5}},
        lambda entry: entry["loc"] == ["visuals", "caption_max_lines"],
        "caption max lines out of range",
    )
    expect_invalid(
        {"visuals": {"camera_margin": 0.5}},
        lambda entry: entry["loc"] == ["visuals", "camera_margin"],
        "camera margin out of range",
    )
    expect_invalid(
        {"branding": {"accent": "red"}},
        lambda entry: entry["loc"] == ["branding", "accent"],
        "branding accent must be hex",
    )
    expect_invalid(
        {"opening": {"duration": 1}},
        lambda entry: entry["loc"] == ["opening", "duration"],
        "opening card duration out of range",
    )
    expect_invalid(
        {"closing": {"duration": 25}},
        lambda entry: entry["loc"] == ["closing", "duration"],
        "closing card duration out of range",
    )
    expect_invalid(
        {"audio": {"narration_volume": 1.2}},
        lambda entry: entry["loc"] == ["audio", "narration_volume"],
        "narration volume out of range",
    )

    # A successful save updates the SHA; a subsequent save with the old token is
    # rejected as stale and leaves the newly saved file untouched.
    updated = service.update_document({"opening": {"title": "Saved"}}, sha)
    assert updated["project"]["opening"]["title"] == "Saved"
    saved = (project_dir / "workflow.yaml").read_text(encoding="utf-8")
    with pytest.raises(ConflictError) as error:
        service.update_document({"opening": {"title": "Stale"}}, sha)
    assert error.value.code == "stale_document"
    assert (project_dir / "workflow.yaml").read_text(encoding="utf-8") == saved


def test_supported_fonts_are_real_renderer_families():
    assert "Arial" in SUPPORTED_FONTS
    assert "Georgia" in SUPPORTED_FONTS
    assert "Segoe UI" in SUPPORTED_FONTS
    assert "Inter" not in SUPPORTED_FONTS
    assert font_file_candidates("Georgia", False) == ["georgia.ttf"]
    assert font_file_candidates("Georgia", True) == ["georgiab.ttf"]
    assert font_file_candidates("Inter", False) == []


def test_font_upload_copies_valid_font_and_avoids_duplicate_names(service, project_dir):
    source = _system_font()
    original = source.read_bytes()

    stored = service.store_font_file(str(source))
    relative = stored["path"]
    assert relative == f"fonts/{stored['name']}"
    assert not Path(relative).is_absolute()
    assert "\\" not in relative
    copied = project_dir / "fonts" / stored["name"]
    assert copied.is_file()
    assert copied.read_bytes() == original
    assert source.read_bytes() == original

    duplicate = service.store_font_file(str(source))
    assert duplicate["path"] != stored["path"]
    assert duplicate["path"] == f"fonts/{Path(stored['name']).stem}-2{Path(stored['name']).suffix}"
    assert (project_dir / duplicate["path"]).read_bytes() == original
    assert copied.read_bytes() == original

    # A file already inside the managed fonts directory is reused as-is.
    inside = service.store_font_file(str(copied))
    assert inside["path"] == stored["path"]
    assert sorted(p.name for p in (project_dir / "fonts").iterdir()) == sorted(
        {stored["name"], duplicate["name"]}
    )

    document = service.current_document()
    updated = service.update_branding(
        {"font": "Arial", "font_file": stored["path"]},
        document["sha256"],
    )
    raw = _raw(project_dir)
    assert raw["branding"]["font_file"] == stored["path"]
    assert updated["project"]["branding"]["fontFile"] == stored["path"]
    assert updated["project"]["branding"]["hasFontFile"] is True

    # The CLI loader resolves the stored relative reference to the project copy.
    project = load_project(project_dir / "workflow.yaml")
    assert Path(project.branding.font_file).resolve() == copied.resolve()
    assert Path(project.branding.font_file).is_absolute()
    for bold in (False, True):
        assert Path(render_font(project.branding, 20, bold).path) == copied.resolve()

    service.close_project()
    service.open_project(project_dir)
    reopened = service.current_document()
    assert reopened["project"]["branding"]["fontFile"] == relative
    replaced = service.update_branding({"font_file": duplicate["path"]}, reopened["sha256"])
    assert replaced["project"]["branding"]["fontFile"] == duplicate["path"]
    assert copied.read_bytes() == original
    assert Path(render_font(load_project(project_dir / "workflow.yaml").branding, 20).path) == (
        project_dir / duplicate["path"]
    ).resolve()


def test_font_upload_rejects_invalid_files_and_missing_project(service, project_dir, tmp_path):
    source = _system_font()
    document = service.current_document()

    wrong_extension = tmp_path / "font.txt"
    wrong_extension.write_bytes(source.read_bytes())
    with pytest.raises(ValidationError) as error:
        service.store_font_file(str(wrong_extension))
    assert error.value.code == "unsupported_font_format"

    invalid_font = tmp_path / "broken.ttf"
    invalid_font.write_bytes(b"not a real font")
    with pytest.raises(ValidationError) as error:
        service.store_font_file(str(invalid_font))
    assert error.value.code == "invalid_font"

    empty_font = tmp_path / "empty.ttf"
    empty_font.write_bytes(b"")
    with pytest.raises(ValidationError) as error:
        service.store_font_file(str(empty_font))
    assert error.value.code == "invalid_font"

    with pytest.raises(NotFoundError) as error:
        service.store_font_file(str(tmp_path / "missing.ttf"))
    assert error.value.code == "font_not_found"

    with pytest.raises(ValidationError) as error:
        service.update_branding({"font": "Inter"}, document["sha256"])
    assert error.value.code == "invalid_update"
    assert not (project_dir / "fonts").exists()
    assert _raw(project_dir)["branding"] == {"name": "Studio", "accent": "#22CCAA"}

    service.close_project()
    with pytest.raises(ConflictError) as error:
        service.store_font_file(str(source))
    assert error.value.code == "no_project"


def test_sidecar_custom_font_reference_stays_relative_and_preserves_fields(tmp_path):
    root = tmp_path / "Sidecar Font Studio"
    root.mkdir()
    sidecar = root / "branding.yaml"
    sidecar.write_text(
        'name: Sidecar Studio\naccent: "#ABCDEF"\nbackground: "#101010"\n'
        'foreground: "#FAFAFA"\nfont: Georgia\nfont_file: fonts/existing.ttf\n',
        encoding="utf-8",
    )
    (root / "workflow.yaml").write_text(
        """\
url: sample/index.html
branding: branding.yaml
opening:
  title: Hello
  subtitle: World
  duration: 4
closing:
  title: Bye
  subtitle: Now
  duration: 5
workflow:
  - action: wait
    caption: Wait
""",
        encoding="utf-8",
    )
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    project_before = (root / "workflow.yaml").read_text(encoding="utf-8")
    document = service.current_document()

    stored = service.store_font_file(str(_system_font()))
    updated = service.update_branding(
        {"font_file": stored["path"]},
        document["sha256"],
        document["brandingSource"]["sha256"],
    )

    raw_sidecar = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    assert raw_sidecar["font_file"] == stored["path"]
    assert not Path(raw_sidecar["font_file"]).is_absolute()
    assert raw_sidecar["name"] == "Sidecar Studio"
    assert raw_sidecar["accent"] == "#ABCDEF"
    assert raw_sidecar["background"] == "#101010"
    assert raw_sidecar["foreground"] == "#FAFAFA"
    assert raw_sidecar["font"] == "Georgia"
    assert (root / "workflow.yaml").read_text(encoding="utf-8") == project_before
    assert updated["project"]["branding"]["fontFile"] == stored["path"]
    assert "supportedFonts" in updated["project"]["branding"]

    project = load_project(root / "workflow.yaml")
    assert Path(project.branding.font_file).resolve() == (
        root / stored["path"]
    ).resolve()
    assert project.branding.name == "Sidecar Studio"
    assert project.branding.font == "Georgia"
