"""Optional narration synthesis orchestration.

This module is the only place that invokes a :class:`NarrationProvider`.
It is opt-in: rendering and workflow generation never import or call a
provider, and projects with prerecorded narration paths continue to work
without one.

The script text for an action is derived from its existing presentation
copy: timed caption cues (in chronological order) take precedence over the
legacy scene caption. No text is invented; actions without copy and actions
that already specify a narration audio path are left untouched.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import yaml

from .config import Action, load_project
from .interfaces import NarrationProvider


DEFAULT_NARRATION_DIRECTORY = "narration"


class NarrationError(RuntimeError):
    """Raised when narration synthesis cannot be completed."""


def narration_text(action: Action) -> str:
    """Return the script text to synthesize for one action.

    Timed caption cues, ordered chronologically and joined with spaces, take
    precedence over ``Action.caption``. Whitespace-only scripts return ``""``
    and are skipped.
    """
    if action.cues:
        ordered = sorted(action.cues, key=lambda cue: (cue.start, cue.end))
        texts = [cue.text.strip() for cue in ordered if cue.text.strip()]
        if texts:
            return " ".join(texts)
    return action.caption.strip()


def _validate_provider(provider: NarrationProvider | None) -> NarrationProvider:
    if provider is None:
        raise NarrationError(
            "No narration provider was supplied; pass an explicit provider "
            "implementing synthesize(text, directory) -> Path."
        )
    if not callable(getattr(provider, "synthesize", None)):
        raise NarrationError(
            "Narration provider must implement synthesize(text, directory) -> Path."
        )
    return provider


def _relative_to(path: Path, base: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(base.resolve()).as_posix()
    except ValueError:
        try:
            return Path(os.path.relpath(resolved, base.resolve())).as_posix()
        except ValueError:
            return str(resolved)


def narrate_project(
    project_path: str | Path,
    provider: NarrationProvider | None,
    *,
    directory: str | Path = DEFAULT_NARRATION_DIRECTORY,
    output_path: str | Path | None = None,
) -> list[Path]:
    """Synthesize missing narration for a project YAML and update that YAML.

    Actions with caption text (or cues) and no existing ``narration`` path are
    synthesized through the explicitly supplied ``provider``. Each action gets
    an isolated, deterministic destination directory under
    ``<project-dir>/<directory>/step-NN/``; the provider chooses the audio
    filename inside it. Generated files are written as project-relative
    ``narration`` paths. Already-specified narration paths and unrelated
    configuration are preserved, and the YAML is only rewritten after every
    requested synthesis succeeds.

    Returns the list of generated audio paths. Raises :class:`NarrationError`
    when no provider is supplied, a provider fails, or it does not produce an
    audio file.
    """
    provider = _validate_provider(provider)
    path = Path(project_path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as error:
        raise NarrationError(f"cannot read project YAML {path}: {error}") from error
    if not isinstance(raw, dict):
        raise NarrationError("Project YAML must contain a mapping")
    workflow_data = raw.get("workflow")
    if not isinstance(workflow_data, list):
        raise NarrationError("Project YAML workflow must be a list")
    try:
        project = load_project(path)
    except Exception as error:
        raise NarrationError(f"invalid project YAML {path}: {error}") from error
    if len(workflow_data) != len(project.workflow):
        raise NarrationError("Project YAML workflow does not match validated project")

    project_dir = path.parent.resolve()
    base_dir = Path(directory)
    if not base_dir.is_absolute():
        base_dir = project_dir / base_dir
    base_dir = base_dir.resolve()

    generated: list[Path] = []
    for index, action in enumerate(project.workflow, 1):
        if action.narration:
            continue
        text = narration_text(action)
        if not text:
            continue
        destination = base_dir / f"step-{index:02d}"
        destination.mkdir(parents=True, exist_ok=True)
        try:
            result = provider.synthesize(text, destination)
        except Exception as error:
            raise NarrationError(
                f"Step {index}: narration synthesis failed: {error}"
            ) from error
        if not isinstance(result, (str, Path)):
            raise NarrationError(
                f"Step {index}: narration provider returned an invalid path: "
                f"{result!r}"
            )
        audio = Path(result)
        if not audio.is_absolute():
            audio = destination / audio
        audio = audio.resolve()
        if not audio.is_file():
            raise NarrationError(
                f"Step {index}: narration provider did not produce an audio file: "
                f"{audio}"
            )
        workflow_data[index - 1]["narration"] = _relative_to(audio, project_dir)
        generated.append(audio)

    if generated:
        target = Path(output_path) if output_path is not None else path
        try:
            target.write_text(
                yaml.safe_dump(
                    raw,
                    sort_keys=False,
                    allow_unicode=True,
                    default_flow_style=False,
                ),
                encoding="utf-8",
            )
        except Exception as error:
            raise NarrationError(f"cannot update project YAML {target}: {error}") from error
    return generated


def load_narration_provider(spec: str) -> NarrationProvider:
    """Resolve a provider from an import spec such as ``module:attribute``.

    The attribute may be a provider instance, a class or a factory returning a
    provider. ``module.attribute`` is also accepted. This is a generic seam
    for CLI use; no concrete provider or credential handling is bundled.
    """
    text = (spec or "").strip()
    if not text:
        raise NarrationError("A narration provider import path is required.")
    if ":" in text:
        module_name, _, attribute = text.partition(":")
    else:
        module_name, dot, attribute = text.rpartition(".")
        if not dot:
            module_name, attribute = text, ""
    try:
        module = importlib.import_module(module_name)
    except Exception as error:
        raise NarrationError(
            f"cannot import narration provider module {module_name!r}: {error}"
        ) from error
    obj = module
    if attribute:
        for part in attribute.split("."):
            try:
                obj = getattr(obj, part)
            except AttributeError as error:
                raise NarrationError(
                    f"narration provider {text!r} was not found"
                ) from error
    elif not callable(getattr(obj, "synthesize", None)):
        candidate = getattr(obj, "provider", None)
        if candidate is not None:
            obj = candidate
    if not callable(getattr(obj, "synthesize", None)) and callable(obj):
        try:
            obj = obj()
        except Exception as error:
            raise NarrationError(
                f"cannot create narration provider {text!r}: {error}"
            ) from error
    return _validate_provider(obj)
