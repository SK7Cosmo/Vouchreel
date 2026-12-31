"""pywebview/WebView2 desktop shell for Vouchreel."""

from __future__ import annotations

import sys

from .runtime import Application


def run_desktop(*, debug: bool = False) -> int:
    try:
        import webview
    except ImportError:
        print(
            "The Vouchreel desktop shell requires the optional 'gui' extra. "
            'Install it with: python -m pip install "vouchreel[gui]"',
            file=sys.stderr,
        )
        return 1

    application = Application(desktop_shell=True)
    application.start()
    try:
        width, height = 1480, 940
        screens = getattr(webview, "screens", None) or []
        if screens:
            primary = screens[0]
            width = min(width, max(960, int(primary.width * 0.94)))
            height = min(height, max(640, int(primary.height * 0.92)))
        window = webview.create_window(
            "Vouchreel",
            application.base_url + "/",
            width=width,
            height=height,
            min_size=(960, 640),
            background_color="#080D12",
            text_select=True,
        )

        def choose(dialog_type, file_types=()):
            try:
                result = window.create_file_dialog(dialog_type, file_types=file_types)
            except Exception:
                return None
            if not result:
                return None
            return result[0]

        application.configure_dialogs(
            folder=lambda: choose(webview.FOLDER_DIALOG),
            project=lambda: choose(
                webview.OPEN_DIALOG,
                (
                    "Vouchreel project (*.yaml;*.yml)",
                    "All files (*.*)",
                ),
            ),
            font=lambda: choose(
                webview.OPEN_DIALOG,
                (
                    "TrueType / OpenType font (*.ttf;*.otf)",
                    "TrueType font (*.ttf)",
                    "OpenType font (*.otf)",
                ),
            ),
        )

        def on_closed():
            application.shutdown()

        window.events.closed += on_closed

        webview.start(gui="edgechromium", debug=debug)
    finally:
        application.shutdown()
    return 0
