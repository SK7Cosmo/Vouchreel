"""Project management service for the Vouchreel desktop application.

One active project per application instance. The service owns the project
session, validates creation requests and keeps a small recent-projects list in
the per-user application data directory.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading
from typing import Any

from ..config import Project, load_project
from .errors import AppError, ConflictError, NotFoundError, ValidationError
from .persistence import (
    PROJECT_FILENAME,
    atomic_write_text,
    create_project_file,
    document_sha256,
    project_name_from_path,
    read_project_document,
    resolve_project_file,
    update_project_document,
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

    # ------------------------------------------------------------------
    # Recent projects
    # ------------------------------------------------------------------

    def recent(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for item in self._read_recent():
            path = Path(item["path"])
            entries.append(
                {
                    "path": item["path"],
                    "name": item.get("name") or project_name_from_path(path),
                    "lastOpenedAt": item.get("lastOpenedAt"),
                    "exists": path.is_file(),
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
        target = str(Path(path))
        entries = [item for item in self._read_recent() if item.get("path") != target]
        try:
            atomic_write_text(
                self._recent_path,
                json.dumps({"version": 1, "projects": entries}, indent=2, ensure_ascii=False)
                + "\n",
            )
        except OSError:
            pass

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
        parent_path = Path(parent).expanduser() if str(parent).strip() else None
        destination: str | None = None
        if not str(parent).strip():
            problems.append("Choose a parent folder.")
        elif parent_path is not None:
            if not parent_path.exists():
                problems.append("The parent folder does not exist.")
            elif not parent_path.is_dir():
                problems.append("The parent location is not a folder.")
            if name:
                destination = str((parent_path / name).resolve())
                if parent_path.exists() and (parent_path / name).exists():
                    problems.append("A folder with that name already exists here.")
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

    def _open_file(self, yaml_path: Path) -> dict[str, Any]:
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
        self._remember(yaml_path, name)
        return self._detail(self._session)

    def close_project(self) -> None:
        with self._lock:
            self._session = None

    def current(self) -> ProjectSession | None:
        with self._lock:
            return self._session

    @property
    def has_project(self) -> bool:
        return self.current() is not None

    def current_detail(self) -> dict[str, Any] | None:
        with self._lock:
            if self._session is None:
                return None
            return self._detail(self._session)

    # ------------------------------------------------------------------
    # Workflow editor document (GUI-02)
    # ------------------------------------------------------------------

    def current_document(self) -> dict[str, Any] | None:
        """Return the Workflow Editor read model for the active project."""
        with self._lock:
            if self._session is None:
                return None
            return self._document(self._session)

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
            session = self._session
            if session is None:
                raise ConflictError("no project is open", code="no_project")
            if expected_sha256 is not None and expected_sha256 != document_sha256(
                session.path
            ):
                raise ConflictError(
                    "the project file changed on disk since it was loaded; reopen the project",
                    code="stale_document",
                )
            update_project_document(session.path, patch)
            self._open_file(session.path)
            return self._document(self._session)

    def _document(self, session: ProjectSession) -> dict[str, Any]:
        return build_workflow_document(
            path=session.path,
            name=session.name,
            project=session.project,
            source=session.document,
            sha256=document_sha256(session.path),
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
