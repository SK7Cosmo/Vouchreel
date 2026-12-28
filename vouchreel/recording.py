"""Passive observation of user-driven browser interactions.

This module is separate from ``PlaywrightCapture`` (scripted execution).
It launches a visible browser session, observes what a real user does, and
writes timestamped, privacy-bounded observations to a JSONL event log for
later review and workflow generation (M2.6.2+).

No scripted workflow behaviour is changed by this module.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright

from .browser import (
    descriptor,
    descriptor_value,
    page_available,
    sanitize_url,
)
from .events import EventLog


# ---------------------------------------------------------------------------
# Interaction event kinds (consistent with existing event conventions).
# ---------------------------------------------------------------------------

INTERACTION_CLICKED = "interaction_clicked"
INTERACTION_TEXT_ENTERED = "interaction_text_entered"
INTERACTION_SELECTED = "interaction_selected"
INTERACTION_NAVIGATED = "interaction_navigated"

# Session-level identity events (carry session id in ``data``; no envelope change).
SESSION_STARTED = "recording_started"
SESSION_STOPPED = "recording_stopped"

# ---------------------------------------------------------------------------
# Defaults.
# ---------------------------------------------------------------------------

DEFAULT_VIEWPORT_WIDTH = 1600
DEFAULT_VIEWPORT_HEIGHT = 900
DEFAULT_TIMEOUT_MS = 10000
DEFAULT_MAX_TEXT = 120


# JavaScript injected into every page load to observe DOM interactions.
# Uses passive listeners only; never calls preventDefault or stops propagation,
# so normal application behaviour is never modified.
OBSERVER_SCRIPT = r"""
(function () {
  "use strict";

  function rawFor(el) {
    if (!el || el.nodeType !== 1) { return null; }
    var tag = (el.tagName || "").toLowerCase();
    var formControl = (tag === "input" || tag === "select" || tag === "textarea");
    var type = tag === "input" ? (el.getAttribute("type") || "text").toLowerCase() : null;
    var rect = el.getBoundingClientRect();
    var label = el.getAttribute("aria-label") || "";
    if (!label && el.labels) {
      try {
        label = Array.from(el.labels).map(function (l) { return l.innerText || ""; }).join(" ");
      } catch (e) { label = ""; }
    }
    if (!label) { label = el.getAttribute("placeholder") || ""; }
    return {
      tag: tag,
      role: el.getAttribute("role") || null,
      label: label,
      text: el.innerText || "",
      value: (formControl && type !== "password") ? el.value : null,
      type: type,
      autocomplete: el.getAttribute("autocomplete") || "",
      name: el.getAttribute("name") || "",
      id: el.id || "",
      placeholder: el.getAttribute("placeholder") || "",
      box: {
        x: Math.round(rect.x * 100) / 100,
        y: Math.round(rect.y * 100) / 100,
        width: Math.round(rect.width * 100) / 100,
        height: Math.round(rect.height * 100) / 100,
      },
    };
  }

  function selectorFor(el) {
    if (!el || el.nodeType !== 1) { return ""; }
    if (el.id) { return "#" + el.id; }
    if (el.name) {
      return tagName(el) + "[name=\"" + el.name.replace(/"/g, "\\\\\"") + "\"]";
    }
    var testid = el.getAttribute("data-testid");
    if (testid) { return "[data-testid=\"" + testid.replace(/"/g, "\\\\\"") + "\"]"; }
    return tagName(el);
  }

  function tagName(el) { return (el.tagName || "").toLowerCase(); }

  function record(kind, el, extra) {
    if (!el || typeof window.__vouchreel_record !== "function") { return; }
    try {
      window.__vouchreel_record(kind, selectorFor(el), rawFor(el), extra || {});
    } catch (err) {
      // Never let observation break the application.
    }
  }

  document.addEventListener("click", function (e) {
    record("click", e.target);
  }, true);

  document.addEventListener("change", function (e) {
    if (e.target &&
        ["INPUT", "SELECT", "TEXTAREA"].indexOf(e.target.tagName) !== -1) {
      record("change", e.target);
    }
  }, true);

  document.addEventListener("blur", function (e) {
    if (e.target &&
        ["INPUT", "SELECT", "TEXTAREA"].indexOf(e.target.tagName) !== -1) {
      record("blur", e.target);
    }
  }, true);
})();
"""


class RecordingSession:
    """A passive browser-recording session.

    Launches a visible browser at ``start_url``, installs passive DOM
    observers, and writes timestamped interaction events to a JSONL log.
    Use as a context manager or call :meth:`start` / :meth:`stop`
    directly.

    This class is intentionally independent of ``PlaywrightCapture`` and
    does not execute scripted workflow steps.
    """

    def __init__(
        self,
        directory: Path,
        start_url: str,
        *,
        headless: bool = False,
        browser_channel: str | None = None,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        viewport_width: int = DEFAULT_VIEWPORT_WIDTH,
        viewport_height: int = DEFAULT_VIEWPORT_HEIGHT,
        max_text: int = DEFAULT_MAX_TEXT,
    ) -> None:
        self.directory = Path(directory)
        self.start_url = start_url
        self.headless = headless
        self.browser_channel = browser_channel
        self.timeout_ms = timeout_ms
        self.viewport_width = viewport_width
        self.viewport_height = viewport_height
        self.max_text = max_text

        self.session_id = str(uuid.uuid4())

        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._log: EventLog | None = None
        self._started = False
        self._stopped = False
        self._initial_navigation_done = False
        self._last_value_by_selector: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Launch the browser, navigate to ``start_url``, and begin observing."""
        if self._started:
            raise RuntimeError("recording session already started")
        if self._stopped:
            raise RuntimeError("recording session already stopped")

        self._started = True
        self.directory.mkdir(parents=True, exist_ok=True)

        try:
            self._playwright = sync_playwright().start()
            launch_options = {"headless": self.headless}
            if self.browser_channel:
                launch_options["channel"] = self.browser_channel
            self._browser = self._playwright.chromium.launch(**launch_options)

            self._context = self._browser.new_context(
                viewport={
                    "width": self.viewport_width,
                    "height": self.viewport_height,
                },
                device_scale_factor=1,
            )
            self._context.set_default_timeout(self.timeout_ms)
            self._context.add_init_script(OBSERVER_SCRIPT)

            self._page = self._context.new_page()
            self._page.expose_function("__vouchreel_record", self._handle_event)

            self._log = EventLog(self.directory / "events.jsonl")
            self._log.emit(
                SESSION_STARTED,
                session=self.session_id,
                url=sanitize_url(self.start_url),
            )

            # Navigate to the starting URL. The initial navigation is NOT
            # recorded as a user-initiated navigation.
            self._initial_navigation_done = False
            self._page.goto(self.start_url, wait_until="domcontentloaded")
            self._initial_navigation_done = True

            # Align the session clock to the first painted page (same pattern
            # as scripted capture).
            self._log.align()

            # Observe main-frame navigations triggered during the session.
            self._page.on("framenavigated", self._on_frame_navigated)
        except Exception:
            # Clean up anything that was started so a failed start() does not
            # leave the Playwright loop or browser running.
            self.stop()
            raise

    def wait_for_interactions(self) -> None:
        """Dispatch Playwright callbacks while waiting for the next CLI poll."""
        self._page.wait_for_timeout(500)

    def stop(self) -> None:
        """Stop observing, flush final values, and close browser resources.

        Safe to call multiple times; subsequent calls are no-ops.
        """
        if self._stopped:
            return
        if not self._started:
            raise RuntimeError("recording session not started")

        # Best-effort flush of current field values before closing.
        try:
            self._flush_values()
        except Exception:
            pass

        # Closing the context can dispatch queued observer callbacks. Keep
        # accepting them until Playwright has finished shutting down.
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass

        self._stopped = True
        try:
            if self._log is not None:
                self._log.emit(SESSION_STOPPED, session=self.session_id)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> "RecordingSession":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # Event handling (called from the in-page observer)
    # ------------------------------------------------------------------

    def _handle_event(self, kind: str, selector: str, raw: dict, extra: dict) -> None:
        """Callback invoked by the in-page observer via ``expose_function``."""
        if self._log is None or self._stopped:
            return

        try:
            desc = descriptor(
                selector,
                count=1,
                box=(raw or {}).get("box"),
                visible=True,
                raw=raw,
                semantics="text",
                max_text=self.max_text,
            )
        except Exception:
            desc = {"selector": selector}

        data = {"session": self.session_id}
        data["selector"] = desc.get("selector")
        tag = desc.get("tag")
        if tag is not None:
            data["tag"] = tag
        box = desc.get("box")
        if box is not None:
            data["box"] = box
        value = desc.get("value")
        if value is not None:
            data["value"] = value

        if kind == "click":
            self._emit(INTERACTION_CLICKED, data)
        elif kind in ("change", "blur"):
            self._handle_form_event(tag, selector, data)

    def _handle_form_event(self, tag: str | None, selector: str, data: dict) -> None:
        if not selector:
            return

        # Privacy: descriptor() already returns None for sensitive values.
        value = data.get("value")

        # Deduplicate: skip if the same selector already yielded this value.
        last = self._last_value_by_selector.get(selector)
        if value is not None and value == last:
            return
        if value is not None:
            self._last_value_by_selector[selector] = value

        if tag == "select":
            self._emit(INTERACTION_SELECTED, data)
        else:
            self._emit(INTERACTION_TEXT_ENTERED, data)

    def _on_frame_navigated(self, frame) -> None:
        if self._log is None or self._stopped:
            return
        if self._page is None:
            return
        # Main frame only: child frames have a non-None parent_frame.
        # Using parent_frame is None (a property check) rather than Python
        # object identity to avoid unreliable frame-object comparison.
        try:
            if frame.parent_frame is not None:
                return
        except Exception:
            return
        # Skip the initial navigation performed at session start.
        if not self._initial_navigation_done:
            self._initial_navigation_done = True
            return
        try:
            url = sanitize_url(self._page.url)
        except Exception:
            url = None
        self._emit(INTERACTION_NAVIGATED, {"session": self.session_id, "url": url})

    def _emit(self, kind: str, data: dict) -> None:
        if self._log is None:
            return
        # Recording observations are not workflow steps, so step stays None.
        self._log.emit(kind, step=None, **data)

    def _flush_values(self) -> None:
        """Best-effort capture of current values for known fields on stop."""
        if self._page is None or self._log is None or not page_available(self._page):
            return
        for selector in list(self._last_value_by_selector.keys()):
            try:
                locator = self._page.locator(selector)
                if locator.count() == 0:
                    continue
                element = locator.first
                tag = element.evaluate(
                    "(el) => el.tagName.toLowerCase()", timeout=500
                )
                if tag not in ("input", "select", "textarea"):
                    continue
                raw = {
                    "tag": tag,
                    "type": element.get_attribute("type") or "",
                    "name": element.get_attribute("name") or "",
                    "id": element.get_attribute("id") or "",
                }
                if tag == "select":
                    raw["value"] = element.evaluate(
                        "(el) => el.options[el.selectedIndex]?.value || null",
                        timeout=500,
                    )
                else:
                    raw["value"] = element.input_value(timeout=500)

                # Reuse descriptor() for consistent privacy bounding.
                desc = descriptor(
                    selector,
                    count=1,
                    box=None,
                    visible=True,
                    raw=raw,
                    semantics="text",
                    max_text=self.max_text,
                )
                value = desc.get("value")
                if value is None:
                    continue
                last = self._last_value_by_selector.get(selector)
                if value == last:
                    continue
                event_data = {
                    "session": self.session_id,
                    "selector": selector,
                    "tag": tag,
                    "value": value,
                }
                if tag == "select":
                    self._emit(INTERACTION_SELECTED, event_data)
                else:
                    self._emit(INTERACTION_TEXT_ENTERED, event_data)
                self._last_value_by_selector[selector] = value
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Read-only
    # ------------------------------------------------------------------

    @property
    def events(self) -> list:
        return self._log.events if self._log is not None else []

    @property
    def events_path(self) -> Path | None:
        return self._log.path if self._log is not None else None
