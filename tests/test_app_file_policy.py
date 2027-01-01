"""Path containment policy for sidecars, custom font references and output roots."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from vouchreel.app.errors import ValidationError
from vouchreel.app.file_policy import PathPolicyError
from vouchreel.app.projects import ProjectService
from vouchreel.config import load_project


def _system_font() -> Path:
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
    for root in (Path("C:/Windows/Fonts"), Path("/usr/share/fonts")):
        if root.is_dir():
            for pattern in ("*.ttf", "*.otf"):
                for match in sorted(root.rglob(pattern)):
                    if match.is_file():
                        return match
    pytest.skip("no system TTF/OTF font available")


def make_directory_link(link: Path, target: Path) -> bool:
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return True
        except (OSError, ImportError):
            pass
    return False


def _workflow_document(branding):
    return {
        "url": "sample/index.html",
        "branding": branding,
        "opening": {"title": "Hello", "subtitle": "World", "duration": 4},
        "closing": {"title": "Bye", "subtitle": "Now", "duration": 5},
        "workflow": [{"action": "wait", "caption": "Wait"}],
    }


def write_workflow(root: Path, branding) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    target = root / "workflow.yaml"
    target.write_text(
        yaml.safe_dump(_workflow_document(branding), sort_keys=False),
        encoding="utf-8",
    )
    return target


def test_valid_relative_sidecar_reads_and_writes_inside_project(tmp_path):
    root = tmp_path / "Valid Studio"
    root.mkdir()
    (root / "config").mkdir()
    sidecar = root / "config" / "branding.yaml"
    sidecar.write_text(
        'name: Sidecar Studio\naccent: "#ABCDEF"\nfont: Georgia\n',
        encoding="utf-8",
    )
    workflow = write_workflow(root, "config/branding.yaml")
    workflow_before = workflow.read_text(encoding="utf-8")

    project = load_project(workflow)
    assert project.branding.name == "Sidecar Studio"
    assert project.branding.accent == "#ABCDEF"

    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    document = service.current_document()
    assert document["source"]["branding"] == "config/branding.yaml"
    assert document["brandingSource"]["kind"] == "sidecar"
    assert document["brandingSource"]["file"] == "config/branding.yaml"

    updated = service.update_branding(
        {"accent": "#112233"},
        document["sha256"],
        document["brandingSource"]["sha256"],
    )
    # The relative sidecar reference is preserved verbatim; the project YAML is
    # untouched and the sidecar is updated in place.
    assert workflow.read_text(encoding="utf-8") == workflow_before
    raw_sidecar = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    assert raw_sidecar["accent"] == "#112233"
    assert raw_sidecar["name"] == "Sidecar Studio"
    assert updated["source"]["branding"] == "config/branding.yaml"
    assert load_project(workflow).branding.accent == "#112233"


def test_sidecar_traversal_and_absolute_references_rejected_on_read(tmp_path):
    outside = tmp_path / "outside.yaml"
    outside.write_text('name: Outside\naccent: "#000000"\n', encoding="utf-8")
    references = [
        "../outside.yaml",
        str(outside),
        "C:/outside.yaml",
    ]
    for index, reference in enumerate(references):
        root = tmp_path / f"escape-{index}"
        workflow = write_workflow(root, reference)
        with pytest.raises(PathPolicyError) as policy_error:
            load_project(workflow)
        assert policy_error.value.code in {
            "path_traversal",
            "path_not_relative",
        }
        assert policy_error.value.code != "path_outside_project"
        service = ProjectService(
            recent_path=tmp_path / "state" / f"recent-{index}.json"
        )
        with pytest.raises(ValidationError) as app_error:
            service.open_project(root)
        assert app_error.value.code == "invalid_project"
        assert service.current() is None
        # The external file is never read as the project's branding source.
        assert outside.read_text(encoding="utf-8").startswith("name: Outside")


def test_sidecar_write_rejects_traversal_absolute_and_link_references(tmp_path):
    root = tmp_path / "Write Guard"
    root.mkdir()
    sidecar = root / "branding.yaml"
    sidecar.write_text('name: Valid\naccent: "#ABCDEF"\n', encoding="utf-8")
    sidecar_before = sidecar.read_text(encoding="utf-8")
    workflow = write_workflow(root, "branding.yaml")
    workflow_before = workflow.read_text(encoding="utf-8")

    outside = tmp_path / "outside.yaml"
    outside.write_text('name: Outside\naccent: "#000000"\n', encoding="utf-8")
    outside_before = outside.read_text(encoding="utf-8")

    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    linked_sidecar = outside_dir / "branding.yaml"
    linked_sidecar.write_text('name: Linked Outside\n', encoding="utf-8")
    linked_before = linked_sidecar.read_text(encoding="utf-8")

    references = ["../outside.yaml", str(outside)]
    if make_directory_link(root / "linked", outside_dir):
        references.append("linked/branding.yaml")

    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    session = service._session
    assert session is not None
    for reference in references:
        session.document["branding"] = reference
        with pytest.raises(ValidationError) as error:
            service.update_branding({"name": "Hacked"})
        assert error.value.code == "invalid_project"
    assert outside.read_text(encoding="utf-8") == outside_before
    assert linked_sidecar.read_text(encoding="utf-8") == linked_before
    assert sidecar.read_text(encoding="utf-8") == sidecar_before
    assert workflow.read_text(encoding="utf-8") == workflow_before


def test_sidecar_file_symlink_escape_is_rejected(tmp_path):
    root = tmp_path / "Sidecar Link"
    root.mkdir()
    outside = tmp_path / "outside-sidecar.yaml"
    outside.write_text('name: Outside\n', encoding="utf-8")
    link = root / "branding.yaml"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks are not available in this environment")
    workflow = write_workflow(root, "branding.yaml")
    with pytest.raises(PathPolicyError) as error:
        load_project(workflow)
    assert error.value.code == "path_link_escape"
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    with pytest.raises(ValidationError) as app_error:
        service.open_project(root)
    assert app_error.value.code == "invalid_project"


def test_sidecar_through_directory_link_is_rejected_on_read(tmp_path):
    root = tmp_path / "Sidecar Linked Dir"
    root.mkdir()
    outside_dir = tmp_path / "outside-sidecar-dir"
    outside_dir.mkdir()
    (outside_dir / "branding.yaml").write_text(
        'name: Outside\\naccent: "#000000"\\n', encoding="utf-8"
    )
    if not make_directory_link(root / "linked", outside_dir):
        pytest.skip("directory symlinks and junctions are not available")
    workflow = write_workflow(root, "linked/branding.yaml")
    with pytest.raises(PathPolicyError) as error:
        load_project(workflow)
    assert error.value.code == "path_link_escape"
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    with pytest.raises(ValidationError) as app_error:
        service.open_project(root)
    assert app_error.value.code == "invalid_project"
    assert service.current() is None


def test_font_reference_containment_for_valid_traversal_and_absolute(tmp_path):
    root = tmp_path / "Font Studio"
    fonts = root / "fonts"
    fonts.mkdir(parents=True)
    (fonts / "brand.ttf").write_bytes(b"font-bytes")
    workflow = write_workflow(
        root,
        {"name": "Studio", "font": "Georgia", "font_file": "fonts/brand.ttf"},
    )
    workflow_before = workflow.read_text(encoding="utf-8")
    project = load_project(workflow)
    assert Path(project.branding.font_file).resolve() == (
        fonts / "brand.ttf"
    ).resolve()
    assert workflow.read_text(encoding="utf-8") == workflow_before

    outside_font = tmp_path / "outside.ttf"
    outside_font.write_bytes(b"outside-font")
    for index, reference in enumerate(
        ("../outside.ttf", str(outside_font), "C:/outside.ttf")
    ):
        bad_root = tmp_path / f"bad-font-{index}"
        bad_workflow = write_workflow(
            bad_root,
            {"name": "Studio", "font": "Georgia", "font_file": reference},
        )
        with pytest.raises(PathPolicyError):
            load_project(bad_workflow)
        service = ProjectService(
            recent_path=tmp_path / "state" / f"recent-font-{index}.json"
        )
        with pytest.raises(ValidationError) as error:
            service.open_project(bad_root)
        assert error.value.code == "invalid_project"

    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    document = service.current_document()
    for reference in ("../outside.ttf", str(outside_font)):
        with pytest.raises(ValidationError) as error:
            service.update_branding(
                {"font_file": reference}, document["sha256"]
            )
        assert error.value.code == "invalid_project"
    assert workflow.read_text(encoding="utf-8") == workflow_before


def test_font_reference_through_link_is_rejected_on_read_and_update(tmp_path):
    root = tmp_path / "Linked Font Studio"
    root.mkdir()
    outside = tmp_path / "outside-fonts"
    outside.mkdir()
    (outside / "brand.ttf").write_bytes(b"outside-font")
    if not make_directory_link(root / "fonts", outside):
        pytest.skip("directory symlinks and junctions are not available")
    workflow = write_workflow(
        root,
        {"name": "Studio", "font": "Georgia", "font_file": "fonts/brand.ttf"},
    )
    with pytest.raises(PathPolicyError) as error:
        load_project(workflow)
    assert error.value.code == "path_link_escape"
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    with pytest.raises(ValidationError) as app_error:
        service.open_project(root)
    assert app_error.value.code == "invalid_project"

    # Write path: a valid project whose branding update points at a linked
    # directory is rejected during candidate validation, leaving files intact.
    write_root = tmp_path / "Write Font Studio"
    write_workflow(write_root, {"name": "Studio", "font": "Georgia"})
    write_workflow_path = write_root / "workflow.yaml"
    before = write_workflow_path.read_text(encoding="utf-8")
    link = write_root / "assets"
    if not make_directory_link(link, outside):
        pytest.skip("directory symlinks and junctions are not available")
    service = ProjectService(recent_path=tmp_path / "state" / "recent-write.json")
    service.open_project(write_root)
    document = service.current_document()
    with pytest.raises(ValidationError) as update_error:
        service.update_branding(
            {"font_file": "assets/brand.ttf"}, document["sha256"]
        )
    assert update_error.value.code == "invalid_project"
    assert write_workflow_path.read_text(encoding="utf-8") == before


def test_font_upload_rejects_linked_fonts_directory(tmp_path):
    root = tmp_path / "Font Upload Studio"
    write_workflow(root, {"name": "Studio"})
    service = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    service.open_project(root)
    outside = tmp_path / "outside-fonts"
    outside.mkdir()
    if not make_directory_link(root / "fonts", outside):
        pytest.skip("directory symlinks and junctions are not available")
    source = _system_font()
    with pytest.raises(ValidationError) as error:
        service.store_font_file(str(source))
    assert error.value.code == "invalid_font_path"
    assert list(outside.iterdir()) == []
