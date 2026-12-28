"""Tests for M2.6.1 Slice 1: structured interaction observation.

Unit tests exercise RecordingSession logic without a browser.
Browser integration tests drive a local page through Playwright.
"""

import json
from pathlib import Path
from urllib.parse import quote
from unittest.mock import MagicMock, patch

import pytest
from playwright.sync_api import sync_playwright

from vouchreel.recording import (
    RecordingSession,
    INTERACTION_CLICKED,
    INTERACTION_TEXT_ENTERED,
    INTERACTION_SELECTED,
    INTERACTION_NAVIGATED,
    SESSION_STARTED,
    SESSION_STOPPED,
)
from vouchreel.events import EventLog, read_events


# ---------------------------------------------------------------------------
# Unit tests (no browser)
# ---------------------------------------------------------------------------

def test_event_kinds_are_defined():
    assert INTERACTION_CLICKED == "interaction_clicked"
    assert INTERACTION_TEXT_ENTERED == "interaction_text_entered"
    assert INTERACTION_SELECTED == "interaction_selected"
    assert INTERACTION_NAVIGATED == "interaction_navigated"


def test_session_events_are_defined():
    assert SESSION_STARTED == "recording_started"
    assert SESSION_STOPPED == "recording_stopped"


def test_session_has_unique_identity():
    a = RecordingSession(Path("/tmp/rec-a"), "https://example.com")
    b = RecordingSession(Path("/tmp/rec-b"), "https://example.com")
    assert a.session_id != b.session_id


def test_session_defaults_are_visible_and_safe():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    assert session.headless is False
    assert session.start_url == "https://example.com"
    assert session.max_text == 120


def test_click_event_data():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"

    raw = {
        "tag": "button",
        "role": "button",
        "label": "Save",
        "text": "Save",
        "value": None,
        "type": None,
        "box": {"x": 10.0, "y": 20.0, "width": 100.0, "height": 40.0},
    }
    session._handle_event("click", "#save-btn", raw, {})

    session._log.emit.assert_called_once()
    args, kwargs = session._log.emit.call_args
    assert args[0] == INTERACTION_CLICKED
    assert kwargs["step"] is None
    assert kwargs["session"] == "test-session"
    assert kwargs["selector"] == "#save-btn"
    assert kwargs["tag"] == "button"
    assert kwargs["box"] == {"x": 10.0, "y": 20.0, "width": 100.0, "height": 40.0}


def test_text_input_event_captures_completed_value():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"

    raw = {
        "tag": "input",
        "type": "text",
        "name": "task-title",
        "id": "task-title",
        "value": "Approve campaign brief",
        "box": {"x": 10.0, "y": 20.0, "width": 200.0, "height": 40.0},
    }
    session._handle_event("change", "#task-title", raw, {})

    session._log.emit.assert_called_once()
    args, kwargs = session._log.emit.call_args
    assert args[0] == INTERACTION_TEXT_ENTERED
    assert kwargs["selector"] == "#task-title"
    assert kwargs["value"] == "Approve campaign brief"


def test_select_event_captures_selected_value():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"

    raw = {
        "tag": "select",
        "name": "task-owner",
        "id": "task-owner",
        "value": "Alex Lee",
        "box": {"x": 10.0, "y": 70.0, "width": 200.0, "height": 40.0},
    }
    session._handle_event("change", "#task-owner", raw, {})

    session._log.emit.assert_called_once()
    args, kwargs = session._log.emit.call_args
    assert args[0] == INTERACTION_SELECTED
    assert kwargs["selector"] == "#task-owner"
    assert kwargs["value"] == "Alex Lee"


def test_sensitive_password_value_is_omitted():
    """Password values must never reach the persisted event."""
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"

    raw = {
        "tag": "input",
        "type": "password",
        "name": "password",
        "id": "password",
        "value": "hunter2",
    }
    session._handle_event("change", "#password", raw, {})

    session._log.emit.assert_called_once()
    kwargs = session._log.emit.call_args.kwargs
    # descriptor_value returns None for sensitive fields
    assert kwargs.get("value") is None
    # The secret must not appear anywhere in the persisted call
    assert "hunter2" not in str(kwargs)


def test_sensitive_email_value_is_omitted():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"

    raw = {
        "tag": "input",
        "type": "email",
        "name": "email",
        "id": "email",
        "value": "someone@example.com",
    }
    session._handle_event("change", "#email", raw, {})

    session._log.emit.assert_called_once()
    kwargs = session._log.emit.call_args.kwargs
    assert kwargs.get("value") is None
    assert "someone@example.com" not in str(kwargs)


def test_ordinary_field_keeps_value():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"

    raw = {
        "tag": "input",
        "type": "text",
        "name": "task-title",
        "id": "task-title",
        "value": "Buy milk",
    }
    session._handle_event("change", "#task-title", raw, {})

    kwargs = session._log.emit.call_args.kwargs
    assert kwargs.get("value") == "Buy milk"


def test_text_input_dedup_skips_duplicate_values():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"
    session._last_value_by_selector = {}

    raw = {
        "tag": "input",
        "type": "text",
        "name": "field",
        "id": "field",
        "value": "same-value",
    }
    session._handle_event("change", "#field", raw, {})
    session._handle_event("blur", "#field", raw, {})  # duplicate, should be skipped

    assert session._log.emit.call_count == 1


def test_navigation_url_is_sanitized():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._log = MagicMock()
    session.session_id = "test-session"
    session._initial_navigation_done = True

    main_frame = MagicMock()
    main_frame.parent_frame = None  # main frame has no parent
    session._page = MagicMock()
    session._page.url = "https://example.com/page?access_token=abc#frag"

    session._on_frame_navigated(main_frame)

    session._log.emit.assert_called_once()
    args, kwargs = session._log.emit.call_args
    assert args[0] == INTERACTION_NAVIGATED
    assert kwargs["url"] == "https://example.com/page?<redacted>#<redacted>"
    assert "access_token=abc" not in str(kwargs)


def test_stop_is_idempotent():
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._started = True
    session._stopped = True
    session._log = MagicMock()

    session.stop()
    session.stop()

    session._log.emit.assert_not_called()


@pytest.mark.parametrize("close_fails", [False, True])
def test_stop_records_queued_callbacks_before_final_event(tmp_path, close_fails):
    session = RecordingSession(tmp_path, "https://example.com")
    session._started = True
    session._log = EventLog(tmp_path / "events.jsonl")
    session._log.emit(SESSION_STARTED, session=session.session_id)
    session._context = MagicMock()
    session._browser = MagicMock()
    session._playwright = MagicMock()

    def close_context():
        session._handle_event("click", "#btn", {"tag": "button"}, {})
        session._handle_event("blur", "#text", {"tag": "input", "value": "test"}, {})
        session._handle_event("change", "#sel", {"tag": "select", "value": "b"}, {})
        if close_fails:
            raise RuntimeError("context close failed")

    session._context.close.side_effect = close_context
    session.stop()
    session._handle_event("click", "#late", {"tag": "button"}, {})
    session.stop()

    assert [e.kind for e in read_events(tmp_path / "events.jsonl")] == [
        SESSION_STARTED, INTERACTION_CLICKED, INTERACTION_TEXT_ENTERED,
        INTERACTION_SELECTED, SESSION_STOPPED,
    ]
    session._context.close.assert_called_once()
    session._browser.close.assert_called_once()
    session._playwright.stop.assert_called_once()


def test_stop_closes_resources_even_when_flush_raises():
    """Exception-safe cleanup: _flush_values raising must not skip close."""
    session = RecordingSession(Path("/tmp/rec"), "https://example.com")
    session._started = True
    session._stopped = False

    session._log = MagicMock()
    session._page = MagicMock()
    session._context = MagicMock()
    session._browser = MagicMock()
    session._playwright = MagicMock()

    with patch.object(session, "_flush_values", side_effect=RuntimeError("boom")):
        session.stop()

    session._context.close.assert_called_once()
    session._browser.close.assert_called_once()
    session._playwright.stop.assert_called_once()


# ---------------------------------------------------------------------------
# Browser integration tests
# ---------------------------------------------------------------------------

TEST_PAGE_HTML = """
<!doctype html>
<html lang="en">
<body>
  <button id="save-btn">Save</button>
  <input id="task-title" type="text" placeholder="Task name">
  <input id="password" type="password">
  <select id="task-owner">
    <option value="alex">Alex Lee</option>
    <option value="maya">Maya Chen</option>
  </select>
  <a id="next-link" href="data:text/html,<html><body>Next page</body></html>">Next page</a>
</body>
</html>
"""

TEST_PAGE_DATA_URL = "data:text/html," + quote(TEST_PAGE_HTML)


def _read_log_events(directory: Path) -> list:
    return read_events(directory / "events.jsonl")


def test_real_click_is_observed(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.click("#save-btn")
    events = _read_log_events(tmp_path)
    click_events = [e for e in events if e.kind == INTERACTION_CLICKED]
    assert len(click_events) >= 1, f"expected {INTERACTION_CLICKED}, got {[e.kind for e in events]}"
    assert click_events[0].data["selector"] == "#save-btn"
    assert click_events[0].data["session"] == session.session_id
    assert "time" in click_events[0].__dict__ or click_events[0].time >= 0


def test_completed_text_input_is_observed(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.fill("#task-title", "Test task")
        session._page.locator("#task-title").blur()
    events = _read_log_events(tmp_path)
    text_events = [e for e in events if e.kind == INTERACTION_TEXT_ENTERED]
    assert len(text_events) >= 1, f"expected {INTERACTION_TEXT_ENTERED}, got {[e.kind for e in events]}"
    assert text_events[0].data["selector"] == "#task-title"
    assert text_events[0].data["value"] == "Test task"


def test_select_change_is_observed(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.select_option("#task-owner", "maya")
    events = _read_log_events(tmp_path)
    select_events = [e for e in events if e.kind == INTERACTION_SELECTED]
    assert len(select_events) >= 1, f"expected {INTERACTION_SELECTED}, got {[e.kind for e in events]}"
    assert select_events[0].data["selector"] == "#task-owner"
    assert select_events[0].data["value"] == "maya"


def test_navigation_is_observed_with_sanitized_url(tmp_path):
    with RecordingSession(tmp_path, "about:blank", headless=True, browser_channel="chrome") as session:
        session._page.goto(TEST_PAGE_DATA_URL)
        session._page.wait_for_load_state("domcontentloaded")
    events = _read_log_events(tmp_path)
    nav_events = [e for e in events if e.kind == INTERACTION_NAVIGATED]
    assert len(nav_events) >= 1, f"expected {INTERACTION_NAVIGATED}, got {[e.kind for e in events]}"
    url = nav_events[0].data.get("url")
    assert url is not None
    assert "data:<redacted>" == url, f"expected sanitized data URL, got {url}"


def test_sensitive_password_value_not_in_persisted_log(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.fill("#password", "super-secret-pw")
        session._page.locator("#password").blur()
    events = _read_log_events(tmp_path)
    log_text = json.dumps([e.data for e in events])
    assert "super-secret-pw" not in log_text, "sensitive value found in persisted log"
    # But the interaction itself should still be observed (without the value)
    text_events = [e for e in events if e.kind == INTERACTION_TEXT_ENTERED]
    password_events = [e for e in text_events if e.data.get("selector") == "#password"]
    assert len(password_events) >= 1, "password field interaction should still be observed"
    assert password_events[0].data.get("value") is None


def test_session_identity_in_every_event(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.click("#save-btn")
    events = _read_log_events(tmp_path)
    for event in events:
        assert event.data.get("session") == session.session_id


def test_session_start_and_stop_events_recorded(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.click("#save-btn")
    events = _read_log_events(tmp_path)
    kinds = [e.kind for e in events]
    assert SESSION_STARTED in kinds
    assert SESSION_STOPPED in kinds


def test_initial_navigation_not_recorded_as_user_navigation(tmp_path):
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        pass  # initial navigation to TEST_PAGE_DATA_URL should not produce interaction_navigated
    events = _read_log_events(tmp_path)
    # No interaction_navigated for the initial data URL load
    nav_events = [e for e in events if e.kind == INTERACTION_NAVIGATED]
    assert len(nav_events) == 0, f"initial navigation should not be recorded, got {len(nav_events)}"


def test_events_are_readable_with_existing_utils(tmp_path):
    """The JSONL log must be readable by existing read_events()."""
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        session._page.click("#save-btn")
    events = read_events(tmp_path / "events.jsonl")
    assert len(events) >= 2  # recording_started + at least one interaction
    for event in events:
        assert hasattr(event, "kind")
        assert hasattr(event, "time")
        assert hasattr(event, "data")
        assert isinstance(event.data, dict)


def test_browser_remains_interactive_during_recording(tmp_path):
    """Interactions after recording starts are still observed (page is usable)."""
    with RecordingSession(tmp_path, TEST_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        # First interaction
        session._page.click("#save-btn")
        # Second interaction - page still responsive
        session._page.fill("#task-title", "Still working")
        session._page.locator("#task-title").blur()
    events = _read_log_events(tmp_path)
    clicks = [e for e in events if e.kind == INTERACTION_CLICKED]
    texts = [e for e in events if e.kind == INTERACTION_TEXT_ENTERED]
    assert len(clicks) >= 1
    assert len(texts) >= 1
    assert texts[0].data["value"] == "Still working"


# ---------------------------------------------------------------------------
# Follow-up: main-frame navigation filtering and observer persistence
# ---------------------------------------------------------------------------

IFRAME_PAGE_HTML = """
<!doctype html>
<html lang="en">
<body>
  <button id="main-btn">Main button</button>
  <iframe id="frame1" src="data:text/html,<html><body><button id=\"frame-btn\">Frame button</button></body></html>"></iframe>
</body>
</html>
"""

IFRAME_PAGE_DATA_URL = "data:text/html," + quote(IFRAME_PAGE_HTML)

IFRAME_TARGET_HTML = """
<!doctype html>
<html lang="en">
<body>
  <button id="frame-btn-2">Frame button 2</button>
</body>
</html>
"""

PAGE_A_HTML = """
<!doctype html>
<html lang="en">
<body>
  <button id="btn-a">Button A</button>
</body>
</html>
"""

PAGE_B_HTML = """
<!doctype html>
<html lang="en">
<body>
  <input id="inp-b" type="text">
  <button id="btn-b">Button B</button>
</body>
</html>
"""


def test_iframe_navigation_not_recorded(tmp_path):
    """Child-frame navigations must not produce interaction_navigated events."""
    with RecordingSession(tmp_path, IFRAME_PAGE_DATA_URL, headless=True, browser_channel="chrome") as session:
        page = session._page

        # Navigate the iframe to a new document (child-frame navigation).
        page.evaluate(
            "() => document.getElementById('frame1').src = "
            "'data:text/html,<html><body><button id=\"frame-btn-2\">Frame button 2</button></body></html>'"
        )
        page.wait_for_timeout(500)

        # Navigate the main frame.
        page.goto("data:text/html,<html><body><button id=\"main-btn-2\">Main button 2</button></body></html>",
                  wait_until="domcontentloaded")

    events = _read_log_events(tmp_path)
    nav_events = [e for e in events if e.kind == INTERACTION_NAVIGATED]

    # Exactly one navigation event: the main-frame navigation only.
    assert len(nav_events) == 1, (
        f"expected exactly 1 interaction_navigated (main frame only), "
        f"got {len(nav_events)}: {[e.data for e in nav_events]}"
    )
    assert nav_events[0].data["session"] == session.session_id


def test_observers_persist_across_document_navigation(tmp_path):
    """Interactions before and after a full document navigation are all recorded exactly once."""
    page_a_url = "data:text/html," + quote(PAGE_A_HTML)
    page_b_url = "data:text/html," + quote(PAGE_B_HTML)

    with RecordingSession(tmp_path, page_a_url, headless=True, browser_channel="chrome") as session:
        page = session._page

        # Interaction on page A.
        page.click("#btn-a")

        # Full document navigation to page B.
        page.goto(page_b_url, wait_until="domcontentloaded")

        # Interactions on page B.
        page.click("#btn-b")
        page.fill("#inp-b", "text after navigation")
        page.locator("#inp-b").blur()

    events = _read_log_events(tmp_path)

    # All expected interactions present, exactly once each.
    clicks = [e for e in events if e.kind == INTERACTION_CLICKED]
    texts = [e for e in events if e.kind == INTERACTION_TEXT_ENTERED]

    assert len(clicks) == 2, f"expected exactly 2 clicks, got {len(clicks)}"
    assert len(texts) == 1, f"expected exactly 1 text input, got {len(texts)}"

    # All events share the same session identity.
    for event in events:
        assert event.data.get("session") == session.session_id

    # Click selectors span both pages.
    click_selectors = {e.data.get("selector") for e in clicks}
    assert click_selectors == {"#btn-a", "#btn-b"}, click_selectors

    # Text value captured after navigation.
    assert texts[0].data.get("selector") == "#inp-b"
    assert texts[0].data.get("value") == "text after navigation"

    # Timestamps present on every event.
    for event in events:
        assert isinstance(event.time, (int, float))
        assert event.time >= 0
