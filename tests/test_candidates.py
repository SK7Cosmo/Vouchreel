"""Tests for M2.6 Slice 2: interaction aggregation and candidate workflow review.

Unit tests exercise aggregation and the candidate editing API without a
browser. Browser integration tests drive a local page through
``RecordingSession`` and aggregate the resulting JSONL log.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import sync_playwright

from dataclasses import asdict

from vouchreel.candidates import (
    CLICK,
    MODERATE,
    NAVIGATE,
    PENDING,
    RESOLVED,
    SELECT,
    STRONG,
    TYPE,
    UNRESOLVED,
    WEAK,
    CandidateStep,
    CandidateWorkflow,
    REASON_URL_REDACTED,
    REASON_VALUE_REDACTED,
    aggregate_events,
    aggregate_log,
    classify_selector,
    classify_step,
    to_action,
    validation_errors,
)
from vouchreel.config import Assertion
from vouchreel.events import Event
from vouchreel.recording import (
    INTERACTION_CLICKED,
    INTERACTION_NAVIGATED,
    INTERACTION_SELECTED,
    INTERACTION_TEXT_ENTERED,
    RecordingSession,
    SESSION_STARTED,
    SESSION_STOPPED,
)


def event(kind: str, time: float = 0.0, **data) -> Event:
    return Event(kind=kind, time=time, step=None, data=data)


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def test_click_becomes_click_candidate():
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#save-btn", tag="button"),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [CLICK]
    assert steps[0].selector == "#save-btn"
    assert steps[0].tag == "button"


def test_text_input_becomes_type_candidate():
    steps = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#task-title",
                tag="input",
                value="Buy milk",
            ),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [TYPE]
    assert steps[0].selector == "#task-title"
    assert steps[0].text == "Buy milk"


def test_select_becomes_select_candidate():
    steps = aggregate_events(
        [
            event(
                INTERACTION_SELECTED,
                1.0,
                session="s",
                selector="#task-owner",
                tag="select",
                value="maya",
            ),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [SELECT]
    assert steps[0].selector == "#task-owner"
    assert steps[0].text == "maya"


def test_navigation_becomes_navigate_candidate():
    steps = aggregate_events(
        [
            event(
                INTERACTION_NAVIGATED,
                1.0,
                session="s",
                url="https://example.com/confirm",
            ),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [NAVIGATE]
    assert steps[0].url == "https://example.com/confirm"


def test_lifecycle_events_ignored():
    steps = aggregate_events(
        [
            event(SESSION_STARTED, 0.0, session="s", url="https://example.com"),
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#btn", tag="button"),
            event(SESSION_STOPPED, 2.0, session="s"),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [CLICK]


def test_unknown_events_handled_safely():
    steps = aggregate_events(
        [
            event("interaction_hovered", 1.0, session="s", selector="#btn"),
            event("interaction_scrolled", 2.0, session="s"),
            event(INTERACTION_CLICKED, 3.0, session="s", selector="#btn", tag="button"),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [CLICK]


def test_ordering_preserved():
    steps = aggregate_events(
        [
            event(INTERACTION_NAVIGATED, 1.0, session="s", url="https://example.com"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#a", tag="button"),
            event(INTERACTION_TEXT_ENTERED, 3.0, session="s", selector="#f", tag="input", value="x"),
            event(INTERACTION_SELECTED, 4.0, session="s", selector="#s", tag="select", value="o"),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [NAVIGATE, CLICK, TYPE, SELECT]


def test_repeated_clicks_preserved():
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#save-btn", tag="button"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#save-btn", tag="button"),
            event(INTERACTION_CLICKED, 3.0, session="s", selector="#save-btn", tag="button"),
        ],
        session_id="s",
    ).list_steps()
    assert len(steps) == 3
    assert all(s.action == CLICK for s in steps)
    assert all(s.selector == "#save-btn" for s in steps)


def test_one_click_produces_one_candidate():
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#submit", tag="button"),
        ],
        session_id="s",
    ).list_steps()
    assert len(steps) == 1
    assert steps[0].action == CLICK
    assert steps[0].selector == "#submit"


def test_two_intentional_clicks_produce_two_candidates():
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#submit", tag="button"),
            event(INTERACTION_CLICKED, 5.0, session="s", selector="#submit", tag="button"),
        ],
        session_id="s",
    ).list_steps()
    assert len(steps) == 2
    assert steps[0].action == CLICK
    assert steps[1].action == CLICK
    assert steps[0].id != steps[1].id


def test_clicks_not_deduplicated_by_selector_or_timestamp_proximity():
    # Two clicks on the same selector close in time are two intentional clicks,
    # not duplicate observations of one interaction.
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.00, session="s", selector="#submit", tag="button"),
            event(INTERACTION_CLICKED, 1.05, session="s", selector="#submit", tag="button"),
        ],
        session_id="s",
    ).list_steps()
    assert len(steps) == 2
    assert [s.selector for s in steps] == ["#submit", "#submit"]


def test_duplicate_input_observation_collapsed_without_losing_distinct_actions():
    # Same value repeated for the same field with no intervening action is one
    # duplicate observation of a single completed input.
    steps = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#field",
                tag="input",
                value="same",
            ),
            event(
                INTERACTION_TEXT_ENTERED,
                2.0,
                session="s",
                selector="#field",
                tag="input",
                value="same",
            ),
            event(
                INTERACTION_TEXT_ENTERED,
                3.0,
                session="s",
                selector="#field",
                tag="input",
                value="different",
            ),
        ],
        session_id="s",
    ).list_steps()
    assert len(steps) == 2
    assert steps[0].text == "same"
    assert steps[1].text == "different"


def test_multiple_fields_and_repeated_edits_remain_separate():
    steps = aggregate_events(
        [
            event(INTERACTION_TEXT_ENTERED, 1.0, session="s", selector="#a", tag="input", value="1"),
            event(INTERACTION_TEXT_ENTERED, 2.0, session="s", selector="#b", tag="input", value="2"),
            event(INTERACTION_TEXT_ENTERED, 3.0, session="s", selector="#a", tag="input", value="3"),
        ],
        session_id="s",
    ).list_steps()
    assert [s.text for s in steps] == ["1", "2", "3"]
    assert [s.selector for s in steps] == ["#a", "#b", "#a"]


def test_session_identity_retained():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="rec-123", selector="#btn", tag="button"),
        ],
        session_id="rec-123",
    )
    assert workflow.session_id == "rec-123"


def test_session_id_inferred_from_events_when_not_supplied():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="inferred-session", selector="#btn", tag="button"),
        ],
    )
    assert workflow.session_id == "inferred-session"


def test_aggregate_log_reads_jsonl(tmp_path):
    from vouchreel.events import EventLog

    log = EventLog(tmp_path / "events.jsonl")
    log.emit(INTERACTION_CLICKED, session="s", selector="#btn", tag="button")
    log.emit(
        INTERACTION_TEXT_ENTERED,
        session="s",
        selector="#f",
        tag="input",
        value="x",
    )
    workflow = aggregate_log(tmp_path / "events.jsonl")
    assert workflow.source == str(tmp_path / "events.jsonl")
    assert [s.action for s in workflow.list_steps()] == [CLICK, TYPE]


def test_sensitive_password_type_candidate_remains_unresolved():
    steps = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#password",
                tag="input",
                value=None,
            ),
        ],
        session_id="s",
    ).list_steps()
    assert len(steps) == 1
    assert steps[0].action == TYPE
    assert steps[0].selector == "#password"
    assert steps[0].text is None
    assert REASON_VALUE_REDACTED in steps[0].reasons


# ---------------------------------------------------------------------------
# Candidate review
# ---------------------------------------------------------------------------


def test_edit_selector():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="button", tag="button"),
        ],
        session_id="s",
    )
    step = workflow.list_steps()[0]
    workflow.edit_selector(step.id, "#save-btn")
    updated = workflow.find_step(step.id)
    assert updated.selector == "#save-btn"
    assert updated.confidence == STRONG


def test_edit_value():
    workflow = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#field",
                tag="input",
                value="original",
            ),
        ],
        session_id="s",
    )
    step = workflow.list_steps()[0]
    workflow.edit_value(step.id, "updated")
    assert workflow.find_step(step.id).text == "updated"


def test_edit_url():
    workflow = aggregate_events(
        [
            event(INTERACTION_NAVIGATED, 1.0, session="s", url="https://example.com/a"),
        ],
        session_id="s",
    )
    step = workflow.list_steps()[0]
    workflow.edit_url(step.id, "https://example.com/b")
    assert workflow.find_step(step.id).url == "https://example.com/b"


def test_remove_step():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#a", tag="button"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#b", tag="button"),
        ],
        session_id="s",
    )
    first_id = workflow.list_steps()[0].id
    workflow.remove_step(first_id)
    assert len(workflow.list_steps()) == 1
    with pytest.raises(KeyError):
        workflow.find_step(first_id)


def test_reorder_steps():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#a", tag="button"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#b", tag="button"),
            event(INTERACTION_CLICKED, 3.0, session="s", selector="#c", tag="button"),
        ],
        session_id="s",
    )
    ids = [s.id for s in workflow.list_steps()]
    workflow.reorder_steps([ids[2], ids[0], ids[1]])
    assert [s.selector for s in workflow.list_steps()] == ["#c", "#a", "#b"]


def test_reorder_steps_rejects_invalid_ids():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#a", tag="button"),
        ],
        session_id="s",
    )
    with pytest.raises(ValueError):
        workflow.reorder_steps(["unknown-id"])


def test_mark_resolved():
    workflow = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#password",
                tag="input",
                value=None,
            ),
        ],
        session_id="s",
    )
    step = workflow.list_steps()[0]
    assert step.status == PENDING
    workflow.mark_resolved(step.id)
    assert workflow.find_step(step.id).status == RESOLVED


def test_invalid_edit_selector_rejected():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#btn", tag="button"),
        ],
        session_id="s",
    )
    step_id = workflow.list_steps()[0].id
    with pytest.raises(ValueError):
        workflow.edit_selector(step_id, None)


def test_invalid_edit_value_rejected():
    workflow = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#field",
                tag="input",
                value="x",
            ),
        ],
        session_id="s",
    )
    step_id = workflow.list_steps()[0].id
    with pytest.raises(ValueError):
        workflow.edit_value(step_id, None)


def test_text_value_not_allowed_on_click():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#btn", tag="button"),
        ],
        session_id="s",
    )
    step_id = workflow.list_steps()[0].id
    with pytest.raises(ValueError):
        workflow.edit_value(step_id, "anything")


def test_add_step_requires_valid_combination():
    workflow = CandidateWorkflow(session_id="s")
    with pytest.raises(ValueError):
        workflow.add_step(TYPE, selector="#field")  # missing text
    step = workflow.add_step(CLICK, selector="#btn")
    assert len(workflow.list_steps()) == 1
    assert step.action == CLICK


def test_original_event_log_unchanged():
    events = [
        event(INTERACTION_CLICKED, 1.0, session="s", selector="#btn", tag="button"),
        event(INTERACTION_TEXT_ENTERED, 2.0, session="s", selector="#f", tag="input", value="x"),
    ]
    before = [asdict(e) for e in events]
    workflow = aggregate_events(events, session_id="s")
    workflow.remove_step(workflow.list_steps()[0].id)
    workflow.edit_value(workflow.list_steps()[0].id, "changed")
    after = [asdict(e) for e in events]
    assert before == after


# ---------------------------------------------------------------------------
# Confidence and privacy
# ---------------------------------------------------------------------------


def test_stable_id_classification():
    assert classify_selector("#save-btn") == STRONG


def test_data_testid_classification():
    assert classify_selector('[data-testid="save-btn"]') == STRONG


def test_name_selector_classification():
    assert classify_selector('input[name="task-title"]') == MODERATE


def test_weak_generic_selector_classification():
    assert classify_selector("button") == WEAK
    assert classify_selector("input") == WEAK


def test_missing_selector_classification():
    assert classify_selector(None) == UNRESOLVED
    assert classify_selector("") == UNRESOLVED


def test_classify_step_missing_target():
    step = CandidateStep(id="x", action=CLICK)
    classify_step(step)
    assert step.confidence == UNRESOLVED
    assert "missing_target" in step.reasons


def test_classify_step_weak_selector():
    step = CandidateStep(id="x", action=CLICK, selector="button")
    classify_step(step)
    assert step.confidence == WEAK
    assert "weak_selector" in step.reasons


def test_sensitive_value_remains_unresolved():
    step = CandidateStep(id="x", action=TYPE, selector="#password", text=None)
    classify_step(step)
    assert step.text is None
    assert REASON_VALUE_REDACTED in step.reasons


def test_redacted_url_parameters_remain_unresolved():
    steps = aggregate_events(
        [
            event(
                INTERACTION_NAVIGATED,
                1.0,
                session="s",
                url="https://example.com/page?<redacted>#<redacted>",
            ),
        ],
        session_id="s",
    ).list_steps()
    assert steps[0].action == NAVIGATE
    assert REASON_URL_REDACTED in steps[0].reasons
    assert steps[0].confidence == MODERATE


def test_no_sensitive_value_in_representation():
    workflow = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#password",
                tag="input",
                value=None,
            ),
        ],
        session_id="s",
    )
    text = json.dumps(workflow.to_dict())
    assert "hunter2" not in text
    assert "super-secret" not in text


def test_candidate_converts_to_action():
    workflow = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#field",
                tag="input",
                value="Buy milk",
            ),
        ],
        session_id="s",
    )
    action = to_action(workflow.list_steps()[0])
    assert action.action == TYPE
    assert action.selector == "#field"
    assert action.text == "Buy milk"


def test_to_action_rejects_incomplete_step():
    step = CandidateStep(id="x", action=TYPE, selector="#field")  # no text
    with pytest.raises(ValueError):
        to_action(step)


def test_candidate_step_defaults_to_empty_assertions():
    step = CandidateStep(id="x", action=CLICK, selector="#btn")
    assert step.assertions == []
    assert step.to_dict()["assertions"] == []


def test_candidate_assertions_serialize_as_json_friendly_plain_values():
    assertions = [
        Assertion(kind="visible", selector="#save-btn"),
        Assertion(kind="hidden", selector="#spinner"),
        Assertion(kind="text", selector="#total", expected="5"),
        Assertion(kind="value", selector="#task-title", expected="Buy milk"),
        Assertion(kind="url", expected="https://example.com/confirm"),
    ]
    step = CandidateStep(
        id="x", action=CLICK, selector="#save-btn", assertions=assertions
    )
    payload = step.to_dict()
    assert payload["assertions"] == [assertion.model_dump() for assertion in assertions]
    json.dumps(payload)


def test_aggregate_events_without_assertions_produces_empty_lists():
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#save-btn", tag="button"),
            event(INTERACTION_NAVIGATED, 2.0, session="s", url="https://example.com/confirm"),
        ],
        session_id="s",
    ).list_steps()
    assert [step.assertions for step in steps] == [[], []]
    assert steps[0].confidence == STRONG
    assert steps[0].reasons == []
    assert steps[0].status == PENDING


def test_aggregate_events_copies_explicit_assertions_without_affecting_classification():
    assertions = [
        {"kind": "visible", "selector": "#total"},
        {"kind": "text", "selector": "#total", "expected": "5"},
    ]
    steps = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#save-btn", tag="button"),
            event(
                INTERACTION_CLICKED,
                2.0,
                session="s",
                selector="#save-btn",
                tag="button",
                assertions=assertions,
            ),
        ],
        session_id="s",
    ).list_steps()
    assert steps[0].assertions == []
    assert steps[1].assertions == assertions
    assert steps[1].confidence == STRONG
    assert steps[1].reasons == []
    assert steps[1].status == PENDING
    assert steps[1].is_executable()


def test_to_action_propagates_assertions_in_order():
    assertions = [
        Assertion(kind="visible", selector="#save-btn"),
        Assertion(kind="hidden", selector="#spinner"),
        Assertion(kind="text", selector="#total", expected="5"),
        Assertion(kind="value", selector="#task-title", expected="Buy milk"),
        Assertion(kind="url", expected="https://example.com/confirm"),
    ]
    step = CandidateStep(
        id="x", action=CLICK, selector="#save-btn", assertions=assertions
    )
    action = to_action(step)
    assert action.assertions == assertions


def test_to_action_accepts_plain_dict_assertions():
    step = CandidateStep(
        id="x",
        action=CLICK,
        selector="#save-btn",
        assertions=[{"kind": "visible", "selector": "#save-btn"}],
    )
    action = to_action(step)
    assert action.assertions == [Assertion(kind="visible", selector="#save-btn")]


def test_assertions_do_not_change_classification_reasons_or_status():
    step = CandidateStep(
        id="x",
        action=CLICK,
        selector="#save-btn",
        assertions=[Assertion(kind="visible", selector="#save-btn")],
    )
    classify_step(step)
    assert step.confidence == STRONG
    assert step.reasons == []
    assert step.status == PENDING
    assert step.is_executable()


def test_to_action_rejects_invalid_assertions():
    step = CandidateStep(
        id="x",
        action=CLICK,
        selector="#save-btn",
        assertions=[{"kind": "text", "selector": "#total"}],
    )
    with pytest.raises(ValueError):
        to_action(step)


def test_redacted_url_navigation_not_executable():
    step = CandidateStep(
        id="x",
        action=NAVIGATE,
        url="https://example.com/page?<redacted>#<redacted>",
    )
    classify_step(step)
    assert REASON_URL_REDACTED in step.reasons
    assert not step.is_executable()
    with pytest.raises(ValueError):
        to_action(step)


def test_mark_resolved_keeps_url_redacted_and_not_executable():
    step = CandidateStep(
        id="x",
        action=NAVIGATE,
        url="https://example.com/page?<redacted>",
    )
    classify_step(step)
    assert not step.is_executable()
    step.mark_resolved()
    assert step.status == RESOLVED
    # Resolved review status does not remove the unresolved execution requirement.
    assert REASON_URL_REDACTED in step.reasons
    assert not step.is_executable()
    with pytest.raises(ValueError):
        to_action(step)


def test_complete_url_navigation_executable():
    step = CandidateStep(
        id="x",
        action=NAVIGATE,
        url="https://example.com/confirm",
    )
    classify_step(step)
    assert step.is_executable()
    action = to_action(step)
    assert action.action == NAVIGATE
    assert action.url == "https://example.com/confirm"


def test_edit_url_to_complete_makes_navigation_executable():
    workflow = aggregate_events(
        [
            event(INTERACTION_NAVIGATED, 1.0, session="s", url="https://example.com/page?<redacted>"),
        ],
        session_id="s",
    )
    step = workflow.list_steps()[0]
    assert not step.is_executable()
    workflow.edit_url(step.id, "https://example.com/confirm")
    updated = workflow.find_step(step.id)
    assert updated.url == "https://example.com/confirm"
    assert updated.is_executable()
    assert to_action(updated).url == "https://example.com/confirm"


def test_resolved_status_does_not_imply_executable():
    step = CandidateStep(id="x", action=TYPE, selector="#password", text=None)
    classify_step(step)
    assert not step.is_executable()
    step.mark_resolved()
    assert step.status == RESOLVED
    assert REASON_VALUE_REDACTED in step.reasons
    assert not step.is_executable()
    with pytest.raises(ValueError):
        to_action(step)


def test_missing_text_type_not_executable():
    step = CandidateStep(id="x", action=TYPE, selector="#field")
    classify_step(step)
    assert not step.is_executable()
    with pytest.raises(ValueError):
        to_action(step)


# ---------------------------------------------------------------------------
# End-to-end synthetic sequence
# ---------------------------------------------------------------------------


def test_end_to_end_synthetic_recording_sequence():
    steps = aggregate_events(
        [
            event(INTERACTION_NAVIGATED, 1.0, session="s", url="https://app.local/"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#task-title", tag="input"),
            event(INTERACTION_TEXT_ENTERED, 3.0, session="s", selector="#task-title", tag="input", value="Buy milk"),
            event(INTERACTION_SELECTED, 4.0, session="s", selector="#task-owner", tag="select", value="alex"),
            event(INTERACTION_CLICKED, 5.0, session="s", selector="#submit-btn", tag="button"),
            event(INTERACTION_NAVIGATED, 6.0, session="s", url="https://app.local/confirm"),
        ],
        session_id="s",
    ).list_steps()
    assert [s.action for s in steps] == [NAVIGATE, CLICK, TYPE, SELECT, CLICK, NAVIGATE]
    # Repeated clicks are distinct actions.
    assert steps[1].id != steps[4].id
    # The first navigation's sanitized URL is preserved as-is.
    assert steps[0].url == "https://app.local/"
    # Uncertainties are surfaced, not fabricated: no value is guessed.


# ---------------------------------------------------------------------------
# Browser integration: a real RecordingSession produces a candidate workflow
# ---------------------------------------------------------------------------

TEST_PAGE_HTML = """
<!doctype html>
<html lang="en">
<body>
  <button id="save-btn" data-testid="save-button">Save</button>
  <input id="task-title" type="text" placeholder="Task name">
  <input id="password" type="password">
  <select id="task-owner">
    <option value="alex">Alex Lee</option>
    <option value="maya">Maya Chen</option>
  </select>
</body>
</html>
"""

CONFIRM_PAGE_HTML = """
<!doctype html>
<html lang="en">
<body>
  <h1 id="confirmation">Confirmation</h1>
</body>
</html>
"""


def _write_local_pages(tmp_path: Path) -> tuple[str, str]:
    form = tmp_path / "form.html"
    form.write_text(TEST_PAGE_HTML, encoding="utf-8")
    confirm = tmp_path / "confirm.html"
    confirm.write_text(CONFIRM_PAGE_HTML, encoding="utf-8")
    return form.resolve().as_uri(), confirm.resolve().as_uri()


def _read_log_events(directory: Path):
    from vouchreel.events import read_events

    return read_events(directory / "events.jsonl")


def test_real_browser_recording_produces_candidate_workflow(tmp_path):
    form_uri, confirm_uri = _write_local_pages(tmp_path)
    with RecordingSession(tmp_path, form_uri, headless=True) as session:
        page = session._page
        page.click("#save-btn")
        page.fill("#task-title", "Buy milk")
        page.locator("#task-title").blur()
        page.fill("#password", "super-secret-pw")
        page.locator("#password").blur()
        page.select_option("#task-owner", "maya")
        page.click("#save-btn")
        page.goto(confirm_uri, wait_until="domcontentloaded")

    events = _read_log_events(tmp_path)
    assert any(e.kind == INTERACTION_CLICKED for e in events)
    workflow = aggregate_events(events, session_id=None)
    steps = workflow.list_steps()
    assert workflow.session_id == session.session_id
    actions = [s.action for s in steps]
    assert CLICK in actions
    assert TYPE in actions
    assert SELECT in actions
    assert NAVIGATE in actions
    # Ordering: navigation to confirmation comes last.
    assert actions[-1] == NAVIGATE
    # The two clicks on #save-btn are distinct actions.
    click_steps = [s for s in steps if s.action == CLICK]
    assert len(click_steps) >= 2
    # Privacy: the redacted password value never appears in the candidate.
    password_steps = [s for s in steps if s.selector == "#password"]
    assert len(password_steps) >= 1
    assert password_steps[0].text is None
    assert REASON_VALUE_REDACTED in password_steps[0].reasons
    payload = json.dumps(workflow.to_dict())
    assert "super-secret-pw" not in payload
