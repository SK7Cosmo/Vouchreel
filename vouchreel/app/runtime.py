"""Application lifecycle and shared services for the desktop GUI."""

from __future__ import annotations

from pathlib import Path
import secrets
from typing import Callable

from .api import LocalApiServer
from .dialogs import tk_choose_font, tk_choose_folder, tk_choose_project
from .jobs import JobManager
from .projects import ProjectService
from .rendering import RenderService
from .verification import VerificationService

STATIC_DIRECTORY = Path(__file__).resolve().parent / "static"


class Application:
    """Owns the local API, job manager, project service and app token.

    ``start``/``shutdown`` are explicit so tests and the desktop shell share
    the same lifecycle. The token is generated once per application launch.
    """

    def __init__(
        self,
        *,
        static_dir: str | Path | None = None,
        recent_path: str | Path | None = None,
        extra_origins: tuple[str, ...] | list[str] = (),
        desktop_shell: bool = False,
        verification_runner=None,
        render_runner=None,
        render_preflight_runner=None,
        render_folder_opener=None,
    ) -> None:
        self.token = secrets.token_urlsafe(32)
        self.jobs = JobManager()
        self.projects = ProjectService(recent_path=recent_path)
        self.verification = VerificationService(
            self.projects, self.jobs, runner=verification_runner
        )
        self.render = RenderService(
            self.projects,
            self.jobs,
            runner=render_runner,
            preflight_runner=render_preflight_runner,
            folder_opener=render_folder_opener,
        )
        self.desktop_shell = desktop_shell
        self._static_dir = Path(static_dir) if static_dir is not None else STATIC_DIRECTORY
        self._folder_dialog: Callable[[], str | None] | None = None
        self._project_dialog: Callable[[], str | None] | None = None
        self._font_dialog: Callable[[], str | None] | None = None
        self.api = LocalApiServer(
            self, static_dir=self._static_dir, extra_origins=extra_origins
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> "Application":
        self.api.start()
        return self

    def shutdown(self) -> None:
        self.api.stop()

    @property
    def base_url(self) -> str:
        return self.api.base_url

    @property
    def is_running(self) -> bool:
        return self.api.is_running

    # ------------------------------------------------------------------
    # Dialogs (replaced by the desktop shell; tkinter fallback otherwise)
    # ------------------------------------------------------------------

    def configure_dialogs(
        self,
        *,
        folder: Callable[[], str | None] | None = None,
        project: Callable[[], str | None] | None = None,
        font: Callable[[], str | None] | None = None,
    ) -> None:
        self._folder_dialog = folder
        self._project_dialog = project
        self._font_dialog = font

    def choose_folder(self) -> str | None:
        if self._folder_dialog is not None:
            return self._folder_dialog()
        return tk_choose_folder()

    def choose_project_file(self) -> str | None:
        if self._project_dialog is not None:
            return self._project_dialog()
        return tk_choose_project()

    def choose_font_file(self) -> str | None:
        if self._font_dialog is not None:
            return self._font_dialog()
        return tk_choose_font()
