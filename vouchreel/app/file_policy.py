"""Shared project-relative path containment policy.

Project configurations may reference sibling files (branding sidecars, font
files, output roots). Those references must stay inside the project folder
even after canonicalization, and must not pass through symbolic links or
Windows junctions/reparse points. The helpers here are intentionally small and
stdlib-only so both the CLI loader and the GUI services can share them.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat


class PathPolicyError(ValueError):
    """A project-relative path violates the containment policy."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def is_filesystem_link(path: str | Path) -> bool:
    """Return True when ``path`` itself is a symlink or Windows junction."""
    candidate = Path(path)
    try:
        if candidate.is_symlink():
            return True
    except OSError:
        return True
    is_junction = getattr(candidate, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            return True
    # Python 3.12 exposes Path.is_junction(); keep an explicit Windows reparse
    # point check as defense in depth for other link-like reparse points.
    if os.name == "nt":
        try:
            attributes = candidate.lstat().st_file_attributes
        except (OSError, AttributeError):
            attributes = 0
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if reparse_flag and attributes & reparse_flag:
            # Symlinks and junctions are the supported reparse cases; treat any
            # other reparse point in a project-relative path as unsafe too.
            return True
    return False


def _relative_parts(reference: str | Path, *, label: str) -> list[str]:
    if isinstance(reference, Path):
        text = str(reference)
    elif isinstance(reference, str):
        text = reference
    else:
        raise PathPolicyError("invalid_path", f"{label} must be a relative path.")
    if not text.strip() or "\x00" in text:
        raise PathPolicyError("invalid_path", f"{label} must be a relative path.")

    windows = PureWindowsPath(text)
    posix = PurePosixPath(text)
    if (
        windows.is_absolute()
        or windows.drive
        or windows.root
        or posix.is_absolute()
        or text.startswith(("/", "\\"))
    ):
        raise PathPolicyError(
            "path_not_relative", f"{label} must be a project-relative path."
        )
    if text.startswith("~"):
        raise PathPolicyError(
            "path_not_relative", f"{label} must be a project-relative path."
        )

    raw_parts = text.replace("\\", "/").split("/")
    if any(part == ".." for part in raw_parts):
        raise PathPolicyError(
            "path_traversal",
            f"{label} cannot contain parent-directory traversal.",
        )
    parts = [part for part in raw_parts if part not in {"", "."}]
    if not parts:
        raise PathPolicyError("invalid_path", f"{label} must name a file or folder.")
    return parts


def resolve_project_reference(
    project_root: str | Path,
    reference: str | Path,
    *,
    label: str = "project path",
) -> Path:
    """Resolve a relative project reference safely inside ``project_root``.

    Absolute references, ``..`` traversal, symlink/junction components and
    canonical paths outside the project folder are rejected. Missing leaf files
    are allowed (for example a project referring to a font that has been moved)
    so existing validation can report them normally.
    """
    root = Path(project_root).resolve()
    parts = _relative_parts(reference, label=label)
    current = root
    for part in parts:
        current = current / part
        if is_filesystem_link(current):
            raise PathPolicyError(
                "path_link_escape",
                f"{label} cannot use a symbolic link or junction.",
            )
    try:
        resolved = current.resolve(strict=False)
        resolved.relative_to(root)
    except (OSError, ValueError) as error:
        raise PathPolicyError(
            "path_outside_project",
            f"{label} must stay inside the project folder.",
        ) from error
    return resolved


def resolve_contained_directory(
    project_root: str | Path,
    relative: str | Path,
    *,
    label: str = "project folder",
    create: bool = False,
) -> Path | None:
    """Resolve (and optionally create) a directory safely under the project.

    Returns ``None`` when ``create`` is false and the directory does not exist.
    Raises :class:`PathPolicyError` for absolute/traversal references, links
    (symlinks/junctions), non-directory entries and paths escaping the root.
    """
    root = Path(project_root).resolve()
    parts = _relative_parts(relative, label=label)
    current = root
    for part in parts:
        current = current / part
        if is_filesystem_link(current):
            raise PathPolicyError(
                "path_link_escape",
                f"{label} cannot use a symbolic link or junction.",
            )
        if current.is_dir():
            continue
        if current.exists():
            raise PathPolicyError(
                "path_not_directory", f"{label} must be a folder."
            )
        if not create:
            return None
        try:
            current.mkdir()
        except FileExistsError:
            if is_filesystem_link(current) or not current.is_dir():
                raise PathPolicyError(
                    "path_link_escape",
                    f"{label} cannot use a symbolic link or junction.",
                )
        except OSError as error:
            raise PathPolicyError(
                "path_create_failed", f"{label} could not be created."
            ) from error
    try:
        resolved = current.resolve(strict=False)
        resolved.relative_to(root)
    except (OSError, ValueError) as error:
        raise PathPolicyError(
            "path_outside_project",
            f"{label} must stay inside the project folder.",
        ) from error
    return resolved
