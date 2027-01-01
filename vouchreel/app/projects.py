"""Project management service for the Vouchreel desktop application.

One active project per application instance. The service owns the project
session, validates creation requests and keeps a small recent-projects list in
the per-user application data directory.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
import stat
import threading
from typing import Any

from PIL import ImageFont

from ..config import Project, load_project
from ..fonts import SUPPORTED_FONTS
from .errors import AppError, ConflictError, ForbiddenError, NotFoundError, ValidationError
from .file_policy import (
    PathPolicyError,
    is_filesystem_link,
    resolve_contained_directory,
    resolve_project_reference,
)
from .persistence import (
    PROJECT_FILENAME,
    atomic_write_bytes,
    atomic_write_text,
    create_project_file,
    document_sha256,
    dump_project_document,
    project_name_from_path,
    read_project_document,
    resolve_project_file,
    update_project_document,
    validate_project_document,
)
from .workflow import build_workflow_document

RECENT_FILE_NAME = "recent-projects.json"
MAX_RECENT = 12
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_FORBIDDEN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_BRANDING_FIELDS = {"name", "accent", "background", "foreground", "font", "font_file"}
FONTS_DIRECTORY = "fonts"
_FONT_EXTENSIONS = {".ttf", ".otf"}
_MAX_FONT_BYTES = 20 * 1024 * 1024


def default_config_directory() -> Path:
    """Return the per-user Vouchreel application data directory."""
    override = os.environ.get("VOUCHREEL_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Vouchreel"
    return Path.home() / ".vouchreel"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_font_filename(name: str, extension: str) -> str:
    """Return a safe file name for a copied font, preserving its extension."""
    stem = Path(name).stem.strip()
    stem = _FORBIDDEN_CHARS.sub("-", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    stem = stem[:80].rstrip(" .")
    if not stem or stem.upper() in _RESERVED_NAMES:
        stem = "font"
    return f"{stem}{extension}"


@dataclass
class ProjectSession:
    path: Path
    name: str
    document: dict[str, Any]
    project: Project


class ProjectService:
    def __init__(self, recent_path: str | Path | None = None) -> None:
        self._lock = threading.RLock()
        if recent_path is None:
            recent_path = default_config_directory() / RECENT_FILE_NAME
        self._recent_path = Path(recent_path)
        self._session: ProjectSession | None = None
        self._missing_path: str | None = None

    # ------------------------------------------------------------------
    # Recent projects
    # ------------------------------------------------------------------

    def recent(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for item in self._read_recent():
            path = Path(item["path"])
            try:
                available = path.is_file()
            except OSError:
                available = False
            entries.append(
                {
                    "path": item["path"],
                    "name": item.get("name") or project_name_from_path(path),
                    "lastOpenedAt": item.get("lastOpenedAt"),
                    "exists": available,
                }
            )
        return entries

    def _read_recent(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self._recent_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, dict) or not isinstance(data.get("projects"), list):
            return []
        entries: list[dict[str, Any]] = []
        for item in data["projects"]:
            if (
                isinstance(item, dict)
                and isinstance(item.get("path"), str)
                and item["path"]
            ):
                entries.append(item)
        return entries

    def _remember(self, path: Path, name: str) -> None:
        entries = [item for item in self._read_recent() if item.get("path") != str(path)]
        entries.insert(0, {"path": str(path), "name": name, "lastOpenedAt": _now()})
        entries = entries[:MAX_RECENT]
        document = {"version": 1, "projects": entries}
        try:
            self._recent_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(
                self._recent_path,
                json.dumps(document, indent=2, ensure_ascii=False) + "\n",
            )
        except OSError:
            # Recent history is a convenience; never fail project opening for it.
            pass

    def forget_recent(self, path: str | Path) -> None:
        with self._lock:
            entries = self._read_recent()
            remaining = [item for item in entries if item["path"] != str(path)]
            if len(remaining) == len(entries):
                raise NotFoundError("Recent project entry could not be found. Refresh the list.")
            try:
                atomic_write_text(
                    self._recent_path,
                    json.dumps({"version": 1, "projects": remaining}, indent=2, ensure_ascii=False)
                    + "\n",
                )
            except OSError as error:
                raise AppError("Could not save the recent projects list.", code="recent_write_error") from error

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @staticmethod
    def check_project_name(name: str, parent: str | Path) -> dict[str, Any]:
        """Validate a new project name and destination without touching disk."""
        problems: list[str] = []
        if not isinstance(name, str) or not name.strip():
            problems.append("Enter a project name.")
            name = ""
        else:
            name = name.strip()
        if len(name) > 64:
            problems.append("Use a project name of 64 characters or fewer.")
        if name and name != name.rstrip(" ."):
            problems.append("A project name cannot end with a space or a period.")
        if name and _FORBIDDEN_CHARS.search(name):
            problems.append('A project name cannot contain < > : " / \\ | ? * characters.')
        if name and name.upper() in _RESERVED_NAMES:
            problems.append("That name is reserved by Windows. Choose another.")
        parent_path = None
        destination: str | None = None
        if not str(parent).strip():
            problems.append("Choose a parent folder.")
        else:
            # The selected directory is the boundary for this new project.
            # Resolve the parent, never follow a link at the proposed leaf.
            try:
                parent_path = Path(parent).expanduser().resolve(strict=True)
                if not stat.S_ISDIR(parent_path.stat().st_mode):
                    problems.append("The parent location is not a folder.")
                elif not problems:
                    candidate = parent_path / name
                    destination = str(candidate)
                    try:
                        candidate.lstat()
                    except FileNotFoundError:
                        pass
                    else:
                        problems.append("A folder with that name already exists here.")
            except (FileNotFoundError, NotADirectoryError):
                problems.append("The parent folder does not exist.")
            except PermissionError:
                problems.append("Cannot access this folder. Choose a folder you can write to.")
            except (OSError, ValueError, RuntimeError):
                problems.append("The parent folder is unavailable. Choose another folder.")
        return {
            "ok": not problems,
            "name": name,
            "parent": str(parent_path) if parent_path is not None else "",
            "destination": destination,
            "problems": problems,
        }

    @staticmethod
    def preview_project_name(name: str, parent: str | Path) -> dict[str, Any]:
        return ProjectService.check_project_name(name, parent)

    # ------------------------------------------------------------------
    # Project lifecycle
    # ------------------------------------------------------------------

    def create_project(self, name: str, parent: str | Path) -> dict[str, Any]:
        with self._lock:
            check = self.check_project_name(name, parent)
            if not check["ok"]:
                raise ValidationError(
                    check["problems"][0], code="invalid_project_name",
                    details={"problems": check["problems"]},
                )
            destination = Path(check["destination"])
            try:
                yaml_path = create_project_file(destination, check["name"])
            except PermissionError as error:
                raise ForbiddenError(
                    "Access denied. Choose a folder where Vouchreel can create folders and "
                    "write files, or reopen the app in a session with write access.",
                    code="project_access_denied",
                ) from error
            except AppError:
                raise
            except Exception as error:
                raise AppError(
                    "could not create the project", code="project_create_error"
                ) from error
            return self._open_file(yaml_path)

    def open_project(self, path: str | Path) -> dict[str, Any]:
        with self._lock:
            try:
                yaml_path = resolve_project_file(path)
            except AppError:
                raise
            return self._open_file(yaml_path)

    def _open_file(self, yaml_path: Path, *, remember: bool = True) -> dict[str, Any]:
        try:
            document = read_project_document(yaml_path)
        except AppError:
            raise
        try:
            project = load_project(yaml_path)
        except Exception as error:
            raise ValidationError(
                f"this project is not a valid Vouchreel configuration: {error}",
                code="invalid_project",
            ) from error
        name = project_name_from_path(yaml_path)
        self._session = ProjectSession(
            path=yaml_path, name=name, document=document, project=project
        )
        self._missing_path = None
        if remember:
            self._remember(yaml_path, name)
        return self._detail(self._session)

    def close_project(self) -> None:
        with self._lock:
            self._session = None
            self._missing_path = None

    def current(self) -> ProjectSession | None:
        with self._lock:
            session = self._session
            if session is not None:
                try:
                    if stat.S_ISREG(session.path.stat().st_mode):
                        return session
                except (FileNotFoundError, NotADirectoryError):
                    pass
                except OSError:
                    # A transient access error is not evidence of deletion.
                    return session
                self._session = None
                self._missing_path = str(session.path)
            return None

    def require_current(self) -> ProjectSession:
        """Keep missing-file errors distinct from an explicitly closed session."""
        with self._lock:
            session = self.current()
            if session is not None:
                return session
            if self._missing_path:
                raise NotFoundError("the saved project file was not found", code="project_not_found")
            raise ConflictError("no project is open", code="no_project")

    def current_status(self) -> dict[str, Any]:
        with self._lock:
            result = {"project": self.current_detail()}
            if self._missing_path:
                result["missingPath"] = self._missing_path
            return result

    @property
    def has_project(self) -> bool:
        return self.current() is not None

    def current_detail(self) -> dict[str, Any] | None:
        with self._lock:
            session = self.current()
            return self._detail(session) if session else None

    # ------------------------------------------------------------------
    # Workflow editor document (GUI-02)
    # ------------------------------------------------------------------

    def current_document(self) -> dict[str, Any] | None:
        """Return the Workflow Editor read model for the active project."""
        with self._lock:
            session = self.current()
            return self._document(session) if session else None

    def update_document(
        self, patch: dict[str, Any], expected_sha256: str | None = None
    ) -> dict[str, Any]:
        """Apply a validated, path-preserving patch to the active project.

        ``patch`` is merged into the raw YAML document by the existing
        :func:`persistence.update_project_document`; fields not present in the
        patch (including fields the GUI does not edit) are preserved verbatim.
        When ``expected_sha256`` is supplied it must match the current file —
        otherwise the save is refused as a stale-document conflict. The
        session is reloaded from disk after a successful write so the returned
        read model is the saved state, not the pre-edit state.
        """
        with self._lock:
            session = self.require_current()
            if expected_sha256 is not None and expected_sha256 != document_sha256(
                session.path
            ):
                raise ConflictError(
                    "the project file changed on disk since it was loaded; reopen the project",
                    code="stale_document",
                )
            update_project_document(session.path, patch)
            self._open_file(session.path, remember=False)
            return self._document(self._session)

    # ------------------------------------------------------------------
    # Branding (inline mapping or sidecar branding.yaml)
    # ------------------------------------------------------------------

    @staticmethod
    def _branding_sidecar(session: ProjectSession) -> tuple[str, Path] | None:
        reference = session.document.get("branding")
        if isinstance(reference, str) and reference.strip():
            try:
                sidecar_path = resolve_project_reference(
                    session.path.parent,
                    reference,
                    label="branding sidecar reference",
                )
            except PathPolicyError as error:
                raise ValidationError(
                    error.message, code="invalid_project"
                ) from error
            return reference, sidecar_path
        return None

    def _branding_raw(self, session: ProjectSession) -> dict[str, Any]:
        sidecar = self._branding_sidecar(session)
        if sidecar is not None:
            reference, sidecar_path = sidecar
            try:
                data = read_project_document(sidecar_path)
            except AppError:
                return {}
            return data
        raw = session.document.get("branding")
        return raw if isinstance(raw, dict) else {}

    def update_branding(
        self,
        values: dict[str, Any],
        expected_sha256: str | None = None,
        expected_branding_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Validate and save branding changes to its real source.

        For a sidecar project (``branding: branding.yaml``) the sidecar file is
        updated and the project YAML - including its sidecar reference - is left
        untouched. For an inline project the branding mapping in the project
        document is updated. Fields not present in ``values`` are preserved.
        """
        if not isinstance(values, dict):
            raise ValidationError("branding update must be a mapping", code="invalid_update")
        unknown = [key for key in values if key not in _BRANDING_FIELDS]
        if unknown:
            raise ValidationError(
                f"unsupported branding field: {unknown[0]}", code="invalid_update"
            )
        if "font" in values and values["font"] not in SUPPORTED_FONTS:
            raise ValidationError(
                "choose a supported font family or a custom font file",
                code="invalid_update",
            )
        with self._lock:
            session = self.require_current()
            if expected_sha256 is not None and expected_sha256 != document_sha256(
                session.path
            ):
                raise ConflictError(
                    "the project file changed on disk since it was loaded; reopen the project",
                    code="stale_document",
                )
            sidecar = self._branding_sidecar(session)
            if sidecar is not None:
                reference, sidecar_path = sidecar
                if not sidecar_path.is_file():
                    raise NotFoundError(
                        f"branding file not found: {reference}",
                        code="branding_not_found",
                    )
                if (
                    expected_branding_sha256 is not None
                    and expected_branding_sha256 != document_sha256(sidecar_path)
                ):
                    raise ConflictError(
                        "the branding file changed on disk since it was loaded; reload the project",
                        code="stale_document",
                    )
                current = read_project_document(sidecar_path)
                candidate = copy.deepcopy(current)
                candidate.update(copy.deepcopy(values))
                candidate_source = copy.deepcopy(session.document)
                candidate_source["branding"] = candidate
                validate_project_document(candidate_source, session.path.parent)
                if candidate != current:
                    try:
                        atomic_write_text(sidecar_path, dump_project_document(candidate))
                    except OSError as error:
                        raise AppError(
                            "could not save the branding file",
                            code="branding_write_error",
                            status=500,
                        ) from error
                    self._open_file(session.path, remember=False)
            else:
                raw = session.document.get("branding")
                current = raw if isinstance(raw, dict) else {}
                candidate = copy.deepcopy(current)
                candidate.update(copy.deepcopy(values))
                if candidate != current:
                    update_project_document(session.path, {"branding": candidate})
                    self._open_file(session.path, remember=False)
            return self._document(self._session)

    def store_font_file(self, source_path: str | Path) -> dict[str, Any]:
        """Validate a TTF/OTF font file and copy it into the project folder.

        The copy lives in ``<project>/fonts/`` and the returned ``path`` is a
        forward-slash project-relative reference suitable for
        ``branding.font_file``. Existing files are never overwritten: duplicate
        source names receive a numeric suffix. The branding document itself is
        not modified here; the caller saves the returned reference with
        :meth:`update_branding` (or the inline project update).
        """
        if not isinstance(source_path, str) or not source_path.strip():
            raise ValidationError("choose a font file", code="invalid_request")
        with self._lock:
            session = self.require_current()
            source = Path(source_path).expanduser()
            try:
                source_exists = source.is_file()
            except OSError as error:
                raise ValidationError(
                    "the selected font file could not be read", code="font_read_error"
                ) from error
            if not source_exists:
                raise NotFoundError(
                    f"font file not found: {source}", code="font_not_found"
                )
            extension = source.suffix.lower()
            if extension not in _FONT_EXTENSIONS:
                raise ValidationError(
                    "Only .ttf and .otf font files are supported.",
                    code="unsupported_font_format",
                )
            try:
                size = source.stat().st_size
            except OSError as error:
                raise ValidationError(
                    "the selected font file could not be read", code="font_read_error"
                ) from error
            if size <= 0:
                raise ValidationError(
                    "the selected font file is empty", code="invalid_font"
                )
            if size > _MAX_FONT_BYTES:
                raise ValidationError(
                    "the selected font file is too large (20 MB maximum)",
                    code="font_too_large",
                    status=413,
                )
            try:
                content = source.read_bytes()
            except OSError as error:
                raise ValidationError(
                    "the selected font file could not be read", code="font_read_error"
                ) from error
            try:
                face = ImageFont.truetype(io.BytesIO(content), 20)
                face.getname()
            except Exception as error:
                raise ValidationError(
                    "the selected file is not a valid TTF or OTF font",
                    code="invalid_font",
                ) from error

            try:
                fonts_directory = resolve_contained_directory(
                    session.path.parent,
                    FONTS_DIRECTORY,
                    label="project fonts folder",
                    create=False,
                )
            except PathPolicyError as error:
                raise ValidationError(error.message, code="invalid_font_path") from error
            if fonts_directory is not None:
                try:
                    same_folder = source.resolve().parent == fonts_directory
                except OSError:
                    same_folder = False
                if (
                    same_folder
                    and not is_filesystem_link(source)
                    and source.name
                ):
                    return {
                        "path": f"{FONTS_DIRECTORY}/{source.name}",
                        "name": source.name,
                        "originalName": source.name,
                    }
            safe_name = _safe_font_filename(source.name, extension)
            try:
                fonts_directory = resolve_contained_directory(
                    session.path.parent,
                    FONTS_DIRECTORY,
                    label="project fonts folder",
                    create=True,
                )
            except PathPolicyError as error:
                raise ValidationError(error.message, code="invalid_font_path") from error
            if fonts_directory is None:  # pragma: no cover - create=True guarantees a path
                raise AppError(
                    "could not create the project fonts folder",
                    code="font_write_error",
                    status=500,
                )
            candidate = fonts_directory / safe_name
            if candidate.exists() or is_filesystem_link(candidate):
                stem = Path(safe_name).stem
                counter = 2
                while candidate.exists() or is_filesystem_link(candidate):
                    candidate = fonts_directory / f"{stem}-{counter}{extension}"
                    counter += 1
            try:
                atomic_write_bytes(candidate, content)
            except OSError as error:
                raise AppError(
                    "could not save the font file into the project",
                    code="font_write_error",
                    status=500,
                ) from error
            return {
                "path": f"{FONTS_DIRECTORY}/{candidate.name}",
                "name": candidate.name,
                "originalName": source.name,
            }

    def _document(self, session: ProjectSession) -> dict[str, Any]:
        sidecar = self._branding_sidecar(session)
        branding_raw = self._branding_raw(session)
        if sidecar is not None:
            reference, sidecar_path = sidecar
            branding_source: dict[str, Any] = {
                "kind": "sidecar",
                "file": reference,
                "sha256": document_sha256(sidecar_path)
                if sidecar_path.is_file()
                else None,
            }
        else:
            branding_source = {"kind": "inline", "file": None, "sha256": None}
        return build_workflow_document(
            path=session.path,
            name=session.name,
            project=session.project,
            source=session.document,
            sha256=document_sha256(session.path),
            branding_raw=branding_raw,
            branding_source=branding_source,
        )

    # ------------------------------------------------------------------
    # Read model
    # ------------------------------------------------------------------

    def _detail(self, session: ProjectSession) -> dict[str, Any]:
        project = session.project
        steps = []
        for index, action in enumerate(project.workflow, 1):
            steps.append(
                {
                    "index": index,
                    "action": action.action,
                    "selector": action.selector,
                    "caption": action.caption,
                    "chapter": action.chapter,
                    "assertions": len(action.assertions),
                    "hasNarration": bool(action.narration),
                    "zoom": action.zoom,
                }
            )
        text = session.document.get("opening") or {}
        return {
            "name": session.name,
            "path": str(session.path),
            "directory": str(session.path.parent),
            "yamlName": session.path.name,
            "url": project.url,
            "stepCount": len(project.workflow),
            "workflow": steps,
            "opening": {
                "title": project.opening.title,
                "subtitle": project.opening.subtitle,
            },
            "closing": {
                "title": project.closing.title,
                "subtitle": project.closing.subtitle,
            },
            "branding": {
                "name": project.branding.name,
                "accent": project.branding.accent,
                "background": project.branding.background,
                "foreground": project.branding.foreground,
            },
            "validation": {"valid": True, "problems": []},
        }
