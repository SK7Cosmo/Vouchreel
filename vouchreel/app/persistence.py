"""Safe, path-preserving project persistence for the GUI.

The existing CLI loader (``vouchreel.config.load_project``) resolves relative
asset paths into absolute paths in memory, and ``save_project`` refuses to
overwrite an existing file. A GUI must do neither. This module therefore
treats the project YAML document as the source of truth, edits only the
requested top-level keys, validates the candidate by loading it through the
existing model loader, and replaces the file atomically.
"""

from __future__ import annotations

import copy
import hashlib
import os
from pathlib import Path
import tempfile
from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from ..config import Project, load_project
from .errors import AppError, ConflictError, NotFoundError, ValidationError


PROJECT_FILENAME = "workflow.yaml"


def project_name_from_path(path: Path) -> str:
    """Derive a display name for a project YAML path."""
    path = Path(path)
    if path.name.lower() in {"workflow.yaml", "workflow.yml"}:
        return path.parent.name or path.stem
    return path.stem


def resolve_project_file(path: str | Path) -> Path:
    """Resolve a user-supplied project directory or YAML path to its file."""
    candidate = Path(path).expanduser()
    if candidate.is_dir():
        for name in (PROJECT_FILENAME, "workflow.yml"):
            option = candidate / name
            if option.is_file():
                return option.resolve()
        raise NotFoundError(
            f"no {PROJECT_FILENAME} found in {candidate}",
            code="project_not_found",
        )
    if candidate.is_file():
        return candidate.resolve()
    raise NotFoundError(f"project path not found: {candidate}", code="project_not_found")


def atomic_write_text(path: str | Path, content: str) -> Path:
    """Write ``content`` to ``path`` atomically via a same-directory temp file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def atomic_write_bytes(path: str | Path, content: bytes) -> Path:
    """Write binary ``content`` atomically via a same-directory temp file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def dump_project_document(document: dict[str, Any]) -> str:
    """Serialize a project document deterministically without reordering keys."""
    return yaml.safe_dump(
        document,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )


def read_project_document(path: str | Path) -> dict[str, Any]:
    """Read a project YAML document as a plain mapping."""
    source = Path(path)
    try:
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise NotFoundError(f"cannot read project file: {source}", code="project_read_error") from error
    except yaml.YAMLError as error:
        raise ValidationError(
            f"invalid project YAML: {error}", code="invalid_project"
        ) from error
    if not isinstance(data, dict):
        raise ValidationError(
            "Project YAML must contain a mapping", code="invalid_project"
        )
    return data


def _validation_details(error: PydanticValidationError) -> dict[str, Any]:
    """Convert a pydantic error into a JSON-safe, field-addressable payload."""
    entries: list[dict[str, Any]] = []
    for item in error.errors():
        location = [
            part if isinstance(part, (str, int)) else str(part)
            for part in item.get("loc", ())
        ]
        entries.append(
            {
                "loc": location,
                "message": str(item.get("msg", "")),
                "type": str(item.get("type", "")),
            }
        )
    return {"errors": entries}


def validate_project_document(document: dict[str, Any], directory: str | Path) -> Project:
    """Validate a candidate document using the existing project loader.

    The candidate is written to a temporary file in the same directory so the
    loader's relative-path resolution behaves exactly as it will after the
    final atomic replace. The temporary file is always removed.

    A pydantic validation failure is reported with ``details["errors"]`` so a
    GUI can associate each message with the field it belongs to.
    """
    if not isinstance(document, dict):
        raise ValidationError("Project YAML must contain a mapping", code="invalid_project")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=".vouchreel-validate-", suffix=".yaml", dir=str(directory)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(dump_project_document(document))
        try:
            return load_project(temporary)
        except PydanticValidationError as error:
            raise ValidationError(
                f"project configuration is not valid: {error}",
                code="invalid_project",
                details=_validation_details(error),
            ) from error
        except Exception as error:
            raise ValidationError(
                f"project configuration is not valid: {error}",
                code="invalid_project",
            ) from error
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def document_sha256(path: str | Path) -> str:
    """Return the SHA-256 of a project document's bytes.

    The value identifies the exact on-disk revision a GUI loaded and is used
    as an optimistic-concurrency token: a save that no longer matches the
    current file is rejected instead of overwriting another writer's edits.
    """
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def merge_project_document(
    document: dict[str, Any], patch: dict[str, Any]
) -> dict[str, Any]:
    """Return a copy of ``document`` with ``patch`` merged top-level-aware.

    Mappings are merged recursively so unrelated nested fields survive; lists
    and scalars are replaced wholesale. Unknown keys are kept, matching the
    strict loader which will reject them if they are invalid.
    """
    if not isinstance(patch, dict):
        raise ValidationError("project update must be a mapping", code="invalid_update")
    merged = copy.deepcopy(document)

    def merge(target: dict[str, Any], incoming: dict[str, Any]) -> None:
        for key, value in incoming.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                merge(target[key], value)
            else:
                target[key] = copy.deepcopy(value)

    merge(merged, patch)
    return merged


def update_project_document(
    path: str | Path, patch: dict[str, Any]
) -> dict[str, Any]:
    """Validate and atomically update an existing project YAML document.

    Only the keys present in ``patch`` are changed. Relative asset paths and
    all unrelated fields are preserved verbatim. On any validation or write
    failure the existing file is left untouched.
    """
    source = Path(path)
    if not source.is_file():
        raise NotFoundError(f"project file not found: {source}", code="project_not_found")
    document = read_project_document(source)
    merged = merge_project_document(document, patch)
    validate_project_document(merged, source.parent)
    try:
        atomic_write_text(source, dump_project_document(merged))
    except OSError as error:
        raise AppError(
            "could not save the project configuration",
            code="project_write_error",
            status=500,
        ) from error
    return merged


def starter_project_document(name: str) -> dict[str, Any]:
    """Starter project configuration matching the existing CLI template."""
    label = name.strip() or "My product"
    return {
        "url": "https://example.com",
        "browser_channel": "chrome",
        "branding": {"name": label},
        "opening": {
            "title": f"Meet {label}",
            "subtitle": "See how it helps you get things done.",
        },
        "closing": {
            "title": "Ready to get started?",
            "subtitle": f"Explore {label} today.",
        },
        "workflow": [
            {
                "action": "wait",
                "caption": "Start with a clear view of the application.",
                "pause": 5,
                "assertions": [{"kind": "visible", "selector": "body"}],
            }
        ],
    }


def create_project_file(destination: str | Path, name: str) -> Path:
    """Create a new project directory and starter workflow YAML."""
    root = Path(destination)
    if root.exists():
        raise ConflictError(
            f"destination already exists: {root}", code="destination_exists"
        )
    try:
        root.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise ConflictError(
            f"destination already exists: {root}", code="destination_exists"
        ) from error
    except OSError as error:
        raise AppError(
            f"could not create the project folder: {error}",
            code="project_create_error",
            status=500,
        ) from error
    document = starter_project_document(name)
    target = root / PROJECT_FILENAME
    try:
        validate_project_document(document, root)
        atomic_write_text(target, dump_project_document(document))
    except Exception:
        # Do not leave a half-created project behind.
        try:
            target.unlink(missing_ok=True)
            root.rmdir()
        except OSError:
            pass
        raise
    return target
