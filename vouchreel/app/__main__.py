"""Entry point for the Vouchreel desktop application.

Usage:
  python -m vouchreel.app                 desktop window (pywebview/WebView2)
  python -m vouchreel.app --browser       local server + system browser
  python -m vouchreel.app --dev           dev: local server allowing the Vite dev origin
"""

from __future__ import annotations

import argparse
import sys
import urllib.parse
import webbrowser


def _run_browser(dev: bool) -> int:
    from .runtime import Application

    extra_origins = (
        ("http://localhost:5173", "http://127.0.0.1:5173") if dev else ()
    )
    application = Application(extra_origins=extra_origins).start()
    try:
        if dev:
            target = (
                "http://localhost:5173/?api="
                + urllib.parse.quote(application.base_url, safe="")
                + "&token="
                + urllib.parse.quote(application.token, safe="")
            )
            print("Vouchreel development mode")
            print("Start the frontend with: cd frontend && npm run dev")
            print(f"Open: {target}")
        else:
            target = application.base_url + "/"
            print(f"Vouchreel is running at {target}")
        webbrowser.open(target)
        print("Press Ctrl+C to stop.")
        try:
            import time

            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        return 0
    finally:
        application.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vouchreel desktop application")
    parser.add_argument(
        "--browser", action="store_true", help="Run the local server and open the system browser."
    )
    parser.add_argument(
        "--dev", action="store_true", help="Allow the Vite dev server origin (development)."
    )
    parser.add_argument("--debug", action="store_true", help="Enable webview debugging.")
    args = parser.parse_args(argv)

    if args.browser or args.dev:
        return _run_browser(args.dev)

    from .desktop import run_desktop

    return run_desktop(debug=args.debug)


if __name__ == "__main__":
    raise SystemExit(main())
