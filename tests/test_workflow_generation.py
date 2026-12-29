"""M2.6 Slice 3: workflow generation and replay validation.

Covers the journey:

    RecordingSession -> events.jsonl -> CandidateWorkflow -> reviewed candidates
    -> Project -> YAML -> load_project() -> render_project() -> evidence.

Unit conversion/YAML tests run without a browser. Replay tests drive a local
test application through a real ``RecordingSession`` and ``render_project``
(with an injected stub renderer so FFmpeg is not required).
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from vouchreel.candidates import (
    CLICK,
    NAVIGATE,
    SELECT,
    TYPE,
    CandidateStep,
    CandidateWorkflow,
    ProjectMetadata,
    candidate_workflow_to_project,
    REASON_URL_REDACTED,
    REASON_VALUE_REDACTED,
    aggregate_events,
    to_action,
    validation_errors,
)
from vouchreel.config import (
    Action,
    Assertion,
    Project,
    dump_project,
    load_project,
    save_project,
)
from vouchreel.events import Event, read_events
from vouchreel.recording import (
    INTERACTION_CLICKED,
    INTERACTION_NAVIGATED,
    INTERACTION_SELECTED,
    INTERACTION_TEXT_ENTERED,
    RecordingSession,
)
from vouchreel.cli import render_project
from vouchreel.browser import PlaywrightCapture


def event(kind: str, time: float = 0.0, **data) -> Event:
    return Event(kind=kind, time=time, step=None, data=data)


def metadata(url: str = "https://example.com/") -> ProjectMetadata:
    return ProjectMetadata(
        url=url,
        opening_title="Open",
        opening_subtitle="Opening card.",
        closing_title="Close",
        closing_subtitle="Closing card.",
    )


# ---------------------------------------------------------------------------
# Conversion
# ---------------------------------------------------------------------------


def test_click_candidate_converts_to_action():
    steps = aggregate_events(
        [event(INTERACTION_CLICKED, 1.0, session="s", selector="#save-btn", tag="button")],
        session_id="s",
    ).list_steps()
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), metadata("https://example.com/")
    )
    action = project.workflow[0]
    assert action.action == CLICK
    assert action.selector == "#save-btn"


def test_type_candidate_converts_to_action():
    steps = aggregate_events(
        [
            event(
                INTERACTION_TEXT_ENTERED,
                1.0,
                session="s",
                selector="#task-title",
                tag="input",
                value="Buy milk",
            )
        ],
        session_id="s",
    ).list_steps()
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), metadata("https://example.com/")
    )
    action = project.workflow[0]
    assert action.action == TYPE
    assert action.selector == "#task-title"
    assert action.text == "Buy milk"


def test_select_candidate_converts_to_action():
    steps = aggregate_events(
        [
            event(
                INTERACTION_SELECTED,
                1.0,
                session="s",
                selector="#task-owner",
                tag="select",
                value="maya",
            )
        ],
        session_id="s",
    ).list_steps()
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), metadata("https://example.com/")
    )
    action = project.workflow[0]
    assert action.action == SELECT
    assert action.selector == "#task-owner"
    assert action.text == "maya"


def test_navigation_candidate_converts_to_action():
    steps = aggregate_events(
        [event(INTERACTION_NAVIGATED, 1.0, session="s", url="https://example.com/confirm")],
        session_id="s",
    ).list_steps()
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), metadata("https://example.com/")
    )
    action = project.workflow[0]
    assert action.action == NAVIGATE
    assert action.url == "https://example.com/confirm"


def test_candidate_order_preserved():
    steps = aggregate_events(
        [
            event(INTERACTION_NAVIGATED, 1.0, session="s", url="https://example.com/"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#a", tag="button"),
            event(
                INTERACTION_TEXT_ENTERED,
                3.0,
                session="s",
                selector="#f",
                tag="input",
                value="x",
            ),
            event(
                INTERACTION_SELECTED,
                4.0,
                session="s",
                selector="#s",
                tag="select",
                value="o",
            ),
        ],
        session_id="s",
    ).list_steps()
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), metadata("https://example.com/")
    )
    assert [a.action for a in project.workflow] == [NAVIGATE, CLICK, TYPE, SELECT]


def test_removed_candidates_excluded():
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#a", tag="button"),
            event(INTERACTION_CLICKED, 2.0, session="s", selector="#b", tag="button"),
            event(INTERACTION_CLICKED, 3.0, session="s", selector="#c", tag="button")],
        session_id="s",
    )
    workflow.remove_step(workflow.list_steps()[1].id)
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    assert [s.selector for s in project.workflow] == ["#a", "#c"]


def test_unresolved_candidate_rejected():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="step-1", action=TYPE, selector="#field")],
    )
    with pytest.raises(ValueError, match="step-1"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))


def test_redacted_url_rejected():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="step-2", action=NAVIGATE, url="https://example.com/?<redacted>")],
    )
    with pytest.raises(ValueError, match="step-2"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))


def test_missing_selector_rejected():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="step-3", action=CLICK)],
    )
    with pytest.raises(ValueError, match="step-3"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))


def test_missing_text_rejected():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="step-4", action=TYPE, selector="#field")],
    )
    with pytest.raises(ValueError, match="step-4"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))


def test_invalid_project_metadata_rejected():
    with pytest.raises(ValueError):
        candidate_workflow_to_project(
            CandidateWorkflow(
                session_id="s",
                steps=[CandidateStep(id="a", action=CLICK, selector="#btn")],
            ),
            ProjectMetadata(
                url="not-a-url",
                opening_title="Open",
                opening_subtitle="Sub",
                closing_title="Close",
                closing_subtitle="Sub",
            ),
        )


def test_empty_workflow_rejected():
    with pytest.raises(ValueError):
        candidate_workflow_to_project(CandidateWorkflow(session_id="s"), metadata())


def test_resolved_but_incomplete_candidate_still_rejected():
    step = CandidateStep(id="step-5", action=TYPE, selector="#password", text=None)
    step.mark_resolved()
    workflow = CandidateWorkflow(session_id="s", steps=[step])
    with pytest.raises(ValueError, match="step-5"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))


def test_conversion_does_not_auto_verify_or_mark_resolved():
    steps = aggregate_events(
        [event(INTERACTION_CLICKED, 1.0, session="s", selector="#btn", tag="button")],
        session_id="s",
    ).list_steps()
    project = candidate_workflow_to_project(
        CandidateWorkflow(session_id="s", steps=steps), metadata("https://example.com/")
    )
    assert project.workflow[0].assertions == []
    # Conversion is a pure function: it does not mutate the source workflow.
    assert steps[0].status == "pending"


def test_single_assertion_propagates_to_project_and_yaml(tmp_path):
    assertion = Assertion(kind="value", selector="#task-title", expected="Buy milk")
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[
            CandidateStep(
                id="a",
                action=TYPE,
                selector="#task-title",
                text="Buy milk",
                assertions=[assertion],
            )
        ],
    )
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    assert project.workflow[0].assertions == [assertion]
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project
    assert loaded.workflow[0].assertions == [assertion]


def test_multiple_assertions_all_kinds_propagate_in_order_and_round_trip(tmp_path):
    assertions = [
        Assertion(kind="visible", selector="#save-btn"),
        Assertion(kind="hidden", selector="#spinner"),
        Assertion(kind="text", selector="#total", expected="5"),
        Assertion(kind="value", selector="#task-title", expected="Buy milk"),
        Assertion(kind="url", expected="https://example.com/confirm"),
    ]
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[
            CandidateStep(
                id="a",
                action=CLICK,
                selector="#save-btn",
                assertions=assertions,
            ),
            CandidateStep(
                id="b",
                action=NAVIGATE,
                url="https://example.com/confirm",
                assertions=[{"kind": "visible", "selector": "#confirmation"}],
            ),
        ],
    )
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    assert project.workflow[0].assertions == assertions
    assert project.workflow[1].assertions == [
        Assertion(kind="visible", selector="#confirmation")
    ]
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project
    assert loaded.workflow[0].assertions == assertions
    assert loaded.workflow[1].assertions == [
        Assertion(kind="visible", selector="#confirmation")
    ]


def test_recorded_event_assertions_propagate_but_are_never_generated(tmp_path):
    workflow = aggregate_events(
        [
            event(INTERACTION_CLICKED, 1.0, session="s", selector="#save-btn", tag="button"),
            event(
                INTERACTION_CLICKED,
                2.0,
                session="s",
                selector="#save-btn",
                tag="button",
                assertions=[
                    {"kind": "text", "selector": "#total", "expected": "5"}
                ],
            ),
        ],
        session_id="s",
    )
    assert workflow.list_steps()[0].assertions == []
    assert workflow.list_steps()[1].assertions == [
        {"kind": "text", "selector": "#total", "expected": "5"}
    ]
    assert workflow.list_steps()[1].confidence == "strong"
    assert workflow.list_steps()[1].reasons == []

    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    assert project.workflow[0].assertions == []
    assert project.workflow[1].assertions == [
        Assertion(kind="text", selector="#total", expected="5")
    ]
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project
    assert loaded.workflow[0].assertions == []
    assert loaded.workflow[1].assertions == [
        Assertion(kind="text", selector="#total", expected="5")
    ]


def test_invalid_candidate_assertion_rejected_with_step_context(tmp_path):
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[
            CandidateStep(id="step-bad", action=CLICK, selector="#save-btn"),
            CandidateStep(
                id="step-invalid",
                action=CLICK,
                selector="#save-btn",
                assertions=[{"kind": "text", "selector": "#total"}],
            ),
        ],
    )
    with pytest.raises(ValueError, match=r"candidate step 1 \(id=step-invalid\)"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    assert not (tmp_path / "generated.yaml").exists()


# ---------------------------------------------------------------------------
# YAML
# ---------------------------------------------------------------------------


def test_project_serializes_to_yaml():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=CLICK, selector="#btn")],
    )
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    text = dump_project(project)
    assert isinstance(text, str)
    assert "url: https://example.com/" in text
    assert "workflow:" in text
    assert "- action: click" in text


def test_yaml_round_trip_through_load_project(tmp_path):
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[
            CandidateStep(id="a", action=NAVIGATE, url="https://example.com/"),
            CandidateStep(id="b", action=TYPE, selector="#f", text="hi"),
        ],
    )
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project
    assert loaded.url == project.url
    assert [a.action for a in loaded.workflow] == [a.action for a in project.workflow]
    assert loaded.opening.title == project.opening.title
    assert loaded.closing.title == project.closing.title


def test_yaml_round_trip_file_url(tmp_path):
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=CLICK, selector="#btn")],
    )
    project = candidate_workflow_to_project(
        workflow, metadata((tmp_path / "app.html").resolve().as_uri())
    )
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded == project


def test_serialization_is_deterministic():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=CLICK, selector="#btn")],
    )
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    assert dump_project(project) == dump_project(project)


def test_existing_file_is_not_overwritten(tmp_path):
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=CLICK, selector="#btn")],
    )
    project = candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    path = tmp_path / "generated.yaml"
    save_project(project, path)
    with pytest.raises(FileExistsError):
        save_project(project, path)


def test_redacted_candidate_never_enters_yaml():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=NAVIGATE, url="https://example.com/?<redacted>")],
    )
    with pytest.raises(ValueError):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))
    # The candidate is rejected before a Project exists, so nothing can be
    # serialized into YAML.


def test_sensitive_type_value_is_rejected_before_serialization():
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="a", action=TYPE, selector="#password", text=None)],
    )
    with pytest.raises(ValueError, match="id=a"):
        candidate_workflow_to_project(workflow, metadata("https://example.com/"))


# ---------------------------------------------------------------------------
# Replay through render_project()
# ---------------------------------------------------------------------------

TEST_PAGE_HTML = """
<!doctype html>
<html lang="en">
<body>
  <div id="total">5</div>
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


class _StubRenderer:
    """Stub renderer implementing the Renderer protocol (no FFmpeg)."""

    def render(self, project, capture, directory):
        (directory / "visual-report.json").write_text(
            json.dumps({"summary": {}, "warnings": [], "notes": []}),
            encoding="utf-8",
        )
        return directory / "walkthrough.mp4"


def _validate_mock(return_path: Path):
    return {"path": str(return_path), "decode": "passed"}


def _write_local_page(tmp_path: Path, name: str, html: str) -> str:
    page = tmp_path / name
    page.write_text(html, encoding="utf-8")
    return page.resolve().as_uri()


def _replay(project: Project, output: Path):
    """Replay through render_project with a real browser capture, no FFmpeg."""
    stub_renderer = _StubRenderer()
    with patch(
        "vouchreel.cli.validate_output", return_value=_validate_mock(output / "walkthrough.mp4")
    ):
        return render_project(
            project,
            output,
            capture_provider=PlaywrightCapture(),
            renderer=stub_renderer,
        )


def _captured_actions(output: Path) -> list[str]:
    events = [json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()]
    return [e["data"]["action"] for e in events if e["kind"] == "action_performed"]


def _step_outcomes(output: Path) -> list[str]:
    events = [json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()]
    return [e["data"]["status"] for e in events if e["kind"] == "outcome_concluded"]


def _single_step_project(action: str, selector: str, url: str, text: str | None = None) -> Project:
    workflow = CandidateWorkflow(
        session_id="s",
        steps=[CandidateStep(id="step-1", action=action, selector=selector, text=text)],
    )
    return candidate_workflow_to_project(workflow, metadata(url))


def test_generated_project_replays_in_correct_order(tmp_path):
    """End-to-end: record -> aggregate -> review -> convert -> YAML -> load -> replay."""
    page_uri = _write_local_page(tmp_path, "form.html", TEST_PAGE_HTML)
    with RecordingSession(tmp_path, page_uri, headless=True) as session:
        page = session._page
        page.click("#save-btn")
        page.fill("#task-title", "Buy milk")
        page.locator("#task-title").blur()
        page.fill("#password", "secret")
        page.locator("#password").blur()
        page.select_option("#task-owner", "maya")
        page.click("#save-btn")

    events = read_events(tmp_path / "events.jsonl")
    workflow = aggregate_events(events, session_id=None)
    # Review: the redacted password value is explicitly resolved with a safe
    # replacement before generation.
    password_steps = [s for s in workflow.list_steps() if s.selector == "#password"]
    assert password_steps and password_steps[0].text is None
    assert REASON_VALUE_REDACTED in password_steps[0].reasons
    workflow.edit_value(password_steps[0].id, "safe-pw")

    project = candidate_workflow_to_project(workflow, metadata(page_uri))

    yaml_path = tmp_path / "generated.yaml"
    save_project(project, yaml_path)
    loaded = load_project(yaml_path)
    assert loaded == project  # YAML round-trips through the existing loader

    output = tmp_path / "replay"
    evidence = _replay(loaded, output)

    # Every intended interaction executed and passed.
    assert evidence["steps_passed"] == len(loaded.workflow)
    # Interactions execute in the recorded order.
    assert _captured_actions(output) == ["click", "type", "type", "select", "click"]
    # No assertions anywhere, so every step remains observed.
    assert all(status == "observed" for status in _step_outcomes(output))


def test_replay_with_passing_assertion_is_verified(tmp_path):
    page_uri = _write_local_page(tmp_path, "form.html", TEST_PAGE_HTML)
    project = _single_step_project(TYPE, "#task-title", page_uri, "Buy milk")
    # User-authored assertion (not invented by conversion).
    project.workflow[0].assertions = [
        Assertion(kind="value", selector="#task-title", expected="Buy milk")
    ]
    output = tmp_path / "replay-verified"
    _replay(project, output)
    assert _step_outcomes(output) == ["verified"]


def test_replay_with_failing_assertion_is_failed(tmp_path):
    page_uri = _write_local_page(tmp_path, "form.html", TEST_PAGE_HTML)
    project = _single_step_project(TYPE, "#task-title", page_uri, "Buy milk")
    project.workflow[0].assertions = [
        Assertion(kind="value", selector="#task-title", expected="definitely-not-this")
    ]
    output = tmp_path / "replay-failed"
    with pytest.raises(AssertionError):
        _replay(project, output)
    # The capture still records the failed outcome before propagating.
    assert _step_outcomes(output) == ["failed"]


def test_no_assertion_replay_remains_observed(tmp_path):
    page_uri = _write_local_page(tmp_path, "form.html", TEST_PAGE_HTML)
    project = _single_step_project(CLICK, "#save-btn", page_uri)
    output = tmp_path / "replay-observed"
    _replay(project, output)
    assert _step_outcomes(output) == ["observed"]
