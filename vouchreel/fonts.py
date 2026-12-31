"""Supported brand font families and their installed font files.

The renderer asks Pillow for a concrete font file. Family names do not always
map to ``<family>.ttf`` on every platform, so the supported families are listed
explicitly with their regular and bold file names. The GUI offers only these
families (plus System Default and a validated project-local custom font file).
"""

from __future__ import annotations

SYSTEM_DEFAULT_FONT = "Arial"

# family -> (regular file name, bold file name)
FONT_FILES: dict[str, tuple[str, str]] = {
    "Arial": ("arial.ttf", "arialbd.ttf"),
    "Calibri": ("calibri.ttf", "calibrib.ttf"),
    "Consolas": ("consola.ttf", "consolab.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf"),
    "Tahoma": ("tahoma.ttf", "tahomabd.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf"),
    "Trebuchet MS": ("trebuc.ttf", "trebucbd.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf"),
}

SUPPORTED_FONTS: tuple[str, ...] = tuple(FONT_FILES)


def is_supported_font(family: str) -> bool:
    return family in FONT_FILES


def font_file_candidates(family: str, bold: bool) -> list[str]:
    """Return known file names for a supported family, regular or bold."""
    spec = FONT_FILES.get(family)
    if spec is None:
        return []
    return [spec[1] if bold else spec[0]]
