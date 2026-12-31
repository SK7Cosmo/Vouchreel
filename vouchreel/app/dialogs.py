"""Native folder/file dialog helpers with a safe tkinter fallback.

The desktop shell replaces these with pywebview dialogs. The fallback keeps
the browser development mode usable without pywebview.
"""

from __future__ import annotations


def _prepare_tk():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    return root


def tk_choose_folder(initial: str | None = None) -> str | None:
    try:
        from tkinter import filedialog

        root = _prepare_tk()
        try:
            selected = filedialog.askdirectory(
                initialdir=initial or None, mustexist=True, title="Choose a folder"
            )
        finally:
            root.destroy()
        return selected or None
    except Exception:
        return None


def tk_choose_font(initial: str | None = None) -> str | None:
    try:
        from tkinter import filedialog

        root = _prepare_tk()
        try:
            selected = filedialog.askopenfilename(
                initialdir=initial or None,
                title="Choose a font file",
                filetypes=[
                    ("TrueType / OpenType font", "*.ttf *.otf"),
                    ("TrueType font", "*.ttf"),
                    ("OpenType font", "*.otf"),
                ],
            )
        finally:
            root.destroy()
        return selected or None
    except Exception:
        return None


def tk_choose_project(initial: str | None = None) -> str | None:
    try:
        from tkinter import filedialog

        root = _prepare_tk()
        try:
            selected = filedialog.askopenfilename(
                initialdir=initial or None,
                title="Open a Vouchreel project",
                filetypes=[
                    ("Vouchreel project", "*.yaml *.yml"),
                    ("Workflow YAML", "workflow.yaml workflow.yml"),
                    ("All files", "*.*"),
                ],
            )
        finally:
            root.destroy()
        return selected or None
    except Exception:
        return None
