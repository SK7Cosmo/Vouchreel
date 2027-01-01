"""Shared native dialog broker with typed outcomes.

All GUI file/folder pickers go through :class:`FileDialogService`. The service
serialises dialog requests (so a second click cannot stack a second modal),
normalises provider results into a typed outcome, and never converts a provider
failure into a user cancellation.

Providers are zero-argument callables returning a selected path string, ``None``
(cancelled), or a :class:`DialogOutcome`. The desktop shell installs a
UI-thread dispatcher so pywebview/WinForms dialogs run on the window's UI
thread instead of the HTTP worker thread.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import threading
from typing import Any, Callable, Literal

DIALOG_UNAVAILABLE_MESSAGE = "Native file dialogs are not available in this environment."
DIALOG_FAILED_MESSAGE = "The file dialog could not be opened. Please try again."
DIALOG_BUSY_MESSAGE = (
    "A file dialog is already open. Finish or cancel it before opening another."
)

DialogProvider = Callable[[], Any]


class DialogUnavailableError(RuntimeError):
    """Raised when the current runtime cannot show a native dialog."""


@dataclass(frozen=True)
class DialogOutcome:
    """Typed result of a native dialog request."""

    outcome: Literal["selected", "cancelled", "failed"]
    path: str | None = None
    code: str | None = None
    message: str | None = None

    @classmethod
    def selected(cls, path: str) -> "DialogOutcome":
        return cls(outcome="selected", path=path)

    @classmethod
    def cancelled(cls) -> "DialogOutcome":
        return cls(outcome="cancelled")

    @classmethod
    def failed(cls, code: str, message: str) -> "DialogOutcome":
        return cls(outcome="failed", code=code, message=message)

    def to_dict(self) -> dict[str, Any]:
        if self.outcome == "selected":
            return {"outcome": "selected", "path": self.path}
        if self.outcome == "cancelled":
            return {"outcome": "cancelled"}
        return {
            "outcome": "failed",
            "code": self.code or "dialog_failed",
            "message": self.message or DIALOG_FAILED_MESSAGE,
        }


# ---------------------------------------------------------------------------
# Browser/development tkinter fallback
# ---------------------------------------------------------------------------


def _prepare_tk():
    try:
        import tkinter as tk
    except Exception as error:  # ImportError or broken local Tk install
        raise DialogUnavailableError("tkinter is not available") from error
    try:
        root = tk.Tk()
    except Exception as error:
        raise DialogUnavailableError(
            "no interactive desktop is available for tkinter dialogs"
        ) from error
    try:
        root.withdraw()
    except Exception as error:
        try:
            root.destroy()
        except Exception:
            pass
        raise DialogUnavailableError("tkinter dialog could not be prepared") from error
    return root


def _run_tk_dialog(
    initial: str | None,
    *,
    title: str,
    directory: bool,
    filetypes: tuple[tuple[str, str], ...] = (),
) -> str | None:
    root = _prepare_tk()
    try:
        from tkinter import filedialog

        if directory:
            selected = filedialog.askdirectory(
                initialdir=initial or None,
                mustexist=True,
                title=title,
            )
        else:
            selected = filedialog.askopenfilename(
                initialdir=initial or None,
                title=title,
                filetypes=filetypes,
            )
    finally:
        try:
            root.destroy()
        except Exception:
            pass
    if isinstance(selected, tuple):
        selected = selected[0] if selected else ""
    return selected or None


def tk_choose_folder(initial: str | None = None) -> str | None:
    return _run_tk_dialog(
        initial,
        title="Choose a folder",
        directory=True,
    )


def tk_choose_font(initial: str | None = None) -> str | None:
    return _run_tk_dialog(
        initial,
        title="Choose a font file",
        directory=False,
        filetypes=(
            ("TrueType / OpenType font", "*.ttf *.otf"),
            ("TrueType font", "*.ttf"),
            ("OpenType font", "*.otf"),
        ),
    )


def tk_choose_project(initial: str | None = None) -> str | None:
    return _run_tk_dialog(
        initial,
        title="Open a Vouchreel project",
        directory=False,
        filetypes=(
            ("Vouchreel project", "*.yaml *.yml"),
            ("Workflow YAML", "workflow.yaml workflow.yml"),
            ("All files", "*.*"),
        ),
    )


# ---------------------------------------------------------------------------
# Desktop UI-thread dispatch (pywebview / WinForms)
# ---------------------------------------------------------------------------


def _default_winforms_delegate_factory(action: Callable[[], None]):
    try:
        from System import Func, Type
    except Exception as error:
        raise DialogUnavailableError(
            "desktop UI-thread dispatch is unavailable"
        ) from error
    return Func[Type](action)


class WinFormsUiDispatcher:
    """Run an action on the WinForms UI thread using ``Control.Invoke``.

    ``native_getter`` resolves the current native window (``window.native`` in
    pywebview, a WinForms ``Form``). Resolution is lazy because the native
    handle does not exist when callbacks are configured before
    ``webview.start()``.
    """

    def __init__(
        self,
        native_getter: Callable[[], Any],
        *,
        delegate_factory: Callable[[Callable[[], None]], Any] | None = None,
    ) -> None:
        self._native_getter = native_getter
        self._delegate_factory = delegate_factory or _default_winforms_delegate_factory

    def __call__(self, action: Callable[[], Any]) -> Any:
        try:
            native = self._native_getter()
        except Exception as error:
            raise DialogUnavailableError(
                "the desktop window is not available"
            ) from error
        if native is None:
            raise DialogUnavailableError("the desktop window is not ready for dialogs")
        try:
            invoke_required = native.InvokeRequired
        except Exception as error:
            raise DialogUnavailableError(
                "desktop UI-thread dispatch is unavailable"
            ) from error
        invoke = getattr(native, "Invoke", None)
        if invoke_required is None or not callable(invoke):
            raise DialogUnavailableError(
                "desktop UI-thread dispatch is unavailable"
            )
        if not invoke_required:
            return action()

        result: dict[str, Any] = {}

        def run() -> None:
            try:
                result["value"] = action()
            except Exception as error:
                result["error"] = error

        try:
            delegate = self._delegate_factory(run)
            invoke(delegate)
        except DialogUnavailableError:
            raise
        except Exception as error:
            raise DialogUnavailableError(
                "desktop UI-thread dispatch failed"
            ) from error
        if "error" in result:
            raise result["error"]
        return result.get("value")


# ---------------------------------------------------------------------------
# Dialog service
# ---------------------------------------------------------------------------

_UNSET = object()


def _normalise_outcome(raw: Any) -> DialogOutcome:
    if isinstance(raw, DialogOutcome):
        if raw.outcome == "selected":
            if isinstance(raw.path, str) and raw.path.strip() != "":
                return raw
            return DialogOutcome.failed("dialog_failed", DIALOG_FAILED_MESSAGE)
        if raw.outcome == "cancelled":
            return DialogOutcome.cancelled()
        if raw.outcome == "failed":
            code = (
                raw.code
                if isinstance(raw.code, str) and raw.code.strip() != ""
                else "dialog_failed"
            )
            message = (
                raw.message
                if isinstance(raw.message, str) and raw.message.strip() != ""
                else DIALOG_FAILED_MESSAGE
            )
            return DialogOutcome.failed(code, message)
        raise ValueError("dialog provider returned an unsupported result")
    if raw is None:
        return DialogOutcome.cancelled()
    if isinstance(raw, str):
        if raw.strip() == "":
            return DialogOutcome.cancelled()
        return DialogOutcome.selected(raw)
    if isinstance(raw, Sequence) and not isinstance(raw, (bytes, bytearray)):
        if len(raw) == 0:
            return DialogOutcome.cancelled()
        first = raw[0]
        if isinstance(first, str) and first.strip() != "":
            return DialogOutcome.selected(first)
    raise ValueError("dialog provider returned an unsupported result")


class FileDialogService:
    """Single-flight, typed-outcome native dialog service."""

    def __init__(
        self,
        *,
        folder: DialogProvider | None = None,
        project: DialogProvider | None = None,
        font: DialogProvider | None = None,
        dispatcher: Callable[[Callable[[], Any]], Any] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self._providers: dict[str, DialogProvider] = {
            "folder": folder or tk_choose_folder,
            "project": project or tk_choose_project,
            "font": font or tk_choose_font,
        }
        self._dispatcher = dispatcher
        self._log = log or (lambda message: print(message, flush=True))
        self._dialog_lock = threading.Lock()

    def configure(
        self,
        *,
        folder: DialogProvider | None | object = _UNSET,
        project: DialogProvider | None | object = _UNSET,
        font: DialogProvider | None | object = _UNSET,
        dispatcher: Callable[[Callable[[], Any]], Any] | None | object = _UNSET,
    ) -> None:
        defaults: dict[str, DialogProvider] = {
            "folder": tk_choose_folder,
            "project": tk_choose_project,
            "font": tk_choose_font,
        }
        for operation, value in (
            ("folder", folder),
            ("project", project),
            ("font", font),
        ):
            if value is _UNSET:
                continue
            provider = defaults[operation] if value is None else value
            if not callable(provider):
                raise TypeError(f"{operation} dialog provider must be callable")
            self._providers[operation] = provider
        if dispatcher is not _UNSET:
            if dispatcher is not None and not callable(dispatcher):
                raise TypeError("dialog dispatcher must be callable")
            self._dispatcher = dispatcher

    def choose_folder(self) -> DialogOutcome:
        return self._run("folder")

    def choose_project(self) -> DialogOutcome:
        return self._run("project")

    def choose_font(self) -> DialogOutcome:
        return self._run("font")

    def _run(self, operation: str) -> DialogOutcome:
        # Non-blocking single-flight: a stacked modal is refused, never queued.
        if not self._dialog_lock.acquire(blocking=False):
            return DialogOutcome.failed("dialog_busy", DIALOG_BUSY_MESSAGE)
        try:
            provider = self._providers[operation]
            try:
                if self._dispatcher is None:
                    raw = provider()
                else:
                    raw = self._dispatcher(provider)
                return _normalise_outcome(raw)
            except DialogUnavailableError as error:
                self._log(
                    f"[vouchreel] {operation} dialog unavailable "
                    f"({type(error).__name__})"
                )
                return DialogOutcome.failed(
                    "dialog_unavailable", DIALOG_UNAVAILABLE_MESSAGE
                )
            except Exception as error:
                # Log only the exception type: no paths, messages or tracebacks.
                self._log(
                    f"[vouchreel] {operation} dialog failed "
                    f"({type(error).__name__})"
                )
                return DialogOutcome.failed("dialog_failed", DIALOG_FAILED_MESSAGE)
        finally:
            self._dialog_lock.release()
