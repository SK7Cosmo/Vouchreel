"""Access to the canonical example bundled as package data."""

from pathlib import Path
import shutil


REQUIRED_EXAMPLE_FILES = (
    "workflow.yaml",
    "branding.yaml",
    "sample/index.html",
)


def _validate_example(directory: Path) -> None:
    missing = [
        relative
        for relative in REQUIRED_EXAMPLE_FILES
        if not (directory / relative).is_file()
    ]
    if missing:
        raise RuntimeError(
            "Bundled Vouchreel example is incomplete; missing "
            + ", ".join(missing)
        )


def example_directory() -> Path:
    """Return the canonical example directory.

    Installed wheels contain the example under ``vouchreel/examples`` (mapped
    from the repository's ``examples/`` directory at build time). Editable and
    source-checkout installs resolve the repository's ``examples/`` directory.
    """
    bundled = Path(__file__).resolve().parent / "examples"
    source_checkout = Path(__file__).resolve().parent.parent / "examples"
    for candidate in (bundled, source_checkout):
        if candidate.is_dir():
            _validate_example(candidate)
            return candidate
    raise RuntimeError(
        "The bundled Vouchreel example is missing from this installation. "
        "Reinstall Vouchreel 0.2.0."
    )


def export_example(destination: str | Path) -> Path:
    """Copy only the canonical example files to *destination* without overwriting."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite existing path: {destination}")
    source = example_directory()
    _validate_example(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    for relative in REQUIRED_EXAMPLE_FILES:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, target)
    return destination
