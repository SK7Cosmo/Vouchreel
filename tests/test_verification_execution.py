"""M2.8 Slice 3: standalone verification execution and CLI."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

import vouchreel.browser as browser_module
import vouchreel.cli as cli
from vouchreel.browser import PlaywrightCapture, perform
from vouchreel.cli import app, verify_project
from vouchreel.config import Action, Assertion, Card, Project, save_project
from vouchreel.effects import DOMEffects
from vouchreel.events import Event, EventLog
from vouchreel.interfaces import VerificationResult
from vouchreel.outcomes import assertion_result
from vouchreel.verification import build_verification_report


runner = CliRunner()


def make_project(*actions, url="https://example.test/app", semantics="none"):
    project = Project(
        url=url,
        opening=Card(title="Opening", subtitle="Start"),
        closing=Card(title="Closing", subtitle="Done"),
        workflow=list(actions),
    )
    project.timeout_ms = 1000
    project.capture.semantics = semantics
    return project


def write_project(project: Project, path: Path) -> Path:
    save_project(project, path)
    return path


def descriptor(selector="#status", **fields):
    data = {
        "selector": selector,
        "count": 1,
        "present": True,
        "visible": True,
        "box": {"x": 1.0, "y": 2.0, "width": 10.0, "height": 10.0},
        "tag": "div",
        "role": None,
        "label": None,
        "text": None,
        "value": None,
    }
    data.update(fields)
    return data


def assertion_event(step, position, status, *, kind="visible", selector="#status",
                    expected=None, reason=None, observed=None, time=1.0):
    event_kind = {
        "passed": "assertion_passed",
        "failed": "assertion_failed",
        "error": "assertion_error",
        "not_evaluated": "assertion_not_evaluated",
    }[status]
    default_reason = {
        "passed": "expectation_met",
        "failed": "expectation_not_met",
        "error": "target_detached",
        "not_evaluated": "descriptor_unavailable",
    }[status]
    data = {
        "id": f"step-{step}-a{position}",
        "status": status,
        "reason": reason or default_reason,
        "assertion": {"kind": kind, "selector": selector, "expected": expected},
        "observed": observed if observed is not None else {
            "field": "visible",
            "available": True,
            "value": True,
            "target_present": True,
            "source": "assertion_target",
            "unavailable_reason": None,
        },
    }
    return Event(event_kind, time, step, data)


def captured_event(step, *, status="passed", kind="visible", selector="#status"):
    return Event("outcome_captured", 1.5, step, {
        "outcome_id": f"step-{step}",
        "phase": "completed" if status == "passed" else "failed",
        "target": {"before": None, "after": None},
        "assertions": [{
            "index": 1, "kind": kind, "selector": selector, "expected": None,
            "before": None, "after": descriptor(selector),
            "id": f"step-{step}-a1", "status": status,
        }],
        "observed": [],
        "context": {"before": None, "after": None},
        "url": {"before": "https://example.test/app",
                "after": "https://example.test/app"},
    })


def outcome_event(step, status, reason, assertion_status=None):
    assertions = []
    if assertion_status is not None:
        assertions = [{
            "id": f"step-{step}-a1", "status": assertion_status,
            "kind": "visible", "selector": "#status",
        }]
    return Event("outcome_concluded", 2.0, step, {
        "step": step,
        "status": status,
        "reason": reason,
        "assertions": assertions,
        "verified_claims": [],
        "unverified_changes": [],
        "contradictions": [],
        "warnings": [],
        "stability": {"status": "unknown", "changed": []},
    })


def pass_events():
    return [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": "#status"}),
        assertion_event(1, 1, "passed", selector="#status"),
        captured_event(1, status="passed"),
        outcome_event(1, "verified", "all_assertions_passed", "passed"),
        Event("story_end", 2.1, 1, {}),
        Event("step_passed", 2.2, 1, {"url": "https://example.test/app"}),
        Event("capture_complete", 2.3, None, {}),
    ]


def fail_events():
    return [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": "#status"}),
        assertion_event(1, 1, "failed", selector="#status"),
        captured_event(1, status="failed"),
        outcome_event(1, "failed", "assertion_failed", "failed"),
        Event("step_failed", 1.8, 1, {
            "error": {"category": "assertion", "reason": "expectation_not_met"},
        }),
        Event("capture_complete", 2.0, None, {}),
    ]


def unverified_events():
    return [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": "#status"}),
        assertion_event(
            1, 1, "error", selector="#missing", reason="target_detached",
            observed={
                "field": "visible", "available": False, "value": None,
                "target_present": False, "source": "assertion_target",
                "unavailable_reason": "target_unavailable",
            },
        ),
        captured_event(1, status="error", selector="#missing"),
        outcome_event(1, "inconclusive", "assertion_error", "error"),
        Event("step_failed", 1.8, 1, {
            "error": {"category": "assertion", "reason": "unknown"},
        }),
        Event("capture_complete", 2.0, None, {}),
    ]


def not_asserted_events():
    return [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": None}),
        Event("outcome_concluded", 2.0, 1, {
            "step": 1, "status": "observed", "reason": "no_assertions",
            "assertions": [], "verified_claims": [], "unverified_changes": [],
            "contradictions": [], "warnings": [],
            "stability": {"status": "unknown", "changed": []},
        }),
        Event("story_end", 2.1, 1, {}),
        Event("step_passed", 2.2, 1, {"url": "https://example.test/app"}),
        Event("capture_complete", 2.3, None, {}),
    ]


class StubVerificationCapture:
    def __init__(self, events):
        self._events = events
        self.captured_with = None

    def capture(self, project, directory):
        self.captured_with = (project, directory)
        return VerificationResult(events=list(self._events))


# ---------------------------------------------------------------------------
# CLI registration, output directory, report creation and exit codes
# ---------------------------------------------------------------------------


def test_verify_command_is_registered_and_accepts_project_path():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "verify" in result.output

    help_result = runner.invoke(app, ["verify", "--help"])
    assert help_result.exit_code == 0, help_result.output
    assert "verify" in help_result.output
    assert "project" in help_result.output


@pytest.mark.parametrize(
    ("events_factory", "expected_status", "expected_exit", "with_assertion"),
    [
        (pass_events, "PASS", 0, True),
        (fail_events, "FAIL", 1, True),
        (unverified_events, "UNVERIFIED", 1, True),
        (not_asserted_events, "NOT_ASSERTED", 1, False),
    ],
)
def test_verify_cli_writes_report_and_maps_exit_codes(
        tmp_path, events_factory, expected_status, expected_exit,
        with_assertion):
    assertions = ([Assertion(kind="visible", selector="#status")]
                  if with_assertion else [])
    project = make_project(Action(action="wait", selector="#status", pause=0,
                                  assertions=assertions))
    config = write_project(project, tmp_path / "project.yaml")
    output = tmp_path / "verify-output"
    capture = StubVerificationCapture(events_factory())

    with patch.object(cli, "PlaywrightCapture", return_value=capture):
        result = runner.invoke(app, [
            "verify", str(config), "--output", str(output),
        ])

    assert result.exit_code == expected_exit, result.output
    report_path = output / "verification-report.json"
    assert report_path.exists()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["summary"]["status"] == expected_status
    assert json.loads(result.output) == report
    assert capture.captured_with is not None
    assert capture.captured_with[0].workflow[0].action == "wait"
    assert capture.captured_with[1] == output.resolve()
    assert report["project"]["source"] == str(config)


def test_verify_cli_observed_status_is_not_success(tmp_path):
    project = make_project(Action(action="wait", selector="#status", pause=0))
    config = write_project(project, tmp_path / "project.yaml")
    output = tmp_path / "verify-output"

    with patch.object(cli, "verify_project", return_value={
        "summary": {"status": "OBSERVED"},
    }):
        result = runner.invoke(app, [
            "verify", str(config), "--output", str(output),
        ])

    assert result.exit_code != 0
    assert "OBSERVED" in result.output


def test_verify_cli_uses_custom_output_directory_and_rejects_nonempty(tmp_path):
    project = make_project(Action(action="wait", selector="#status", pause=0,
                                  assertions=[Assertion(kind="visible",
                                                        selector="#status")]))
    config = write_project(project, tmp_path / "project.yaml")
    output = tmp_path / "nested" / "verify-output"
    capture = StubVerificationCapture(pass_events())

    with patch.object(cli, "PlaywrightCapture", return_value=capture):
        result = runner.invoke(app, [
            "verify", str(config), "--output", str(output),
        ])
    assert result.exit_code == 0, result.output
    assert (output / "verification-report.json").exists()

    (output / "existing.txt").write_text("keep", encoding="utf-8")
    second_capture = StubVerificationCapture(pass_events())
    with patch.object(cli, "PlaywrightCapture", return_value=second_capture):
        second = runner.invoke(app, [
            "verify", str(config), "--output", str(output),
        ])
    assert second.exit_code == 1
    assert "Output directory must be empty" in second.output
    assert second_capture.captured_with is None
    assert (output / "existing.txt").read_text(encoding="utf-8") == "keep"


def test_verify_cli_invalid_project_fails_without_report(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("not: a valid project\n", encoding="utf-8")
    output = tmp_path / "verify-output"

    result = runner.invoke(app, [
        "verify", str(bad), "--output", str(output),
    ])

    assert result.exit_code == 1
    assert "Vouchreel:" in result.output
    assert not output.exists()
    assert not (output / "verification-report.json").exists()


def test_verify_project_default_provider_is_verification_only(tmp_path):
    project = make_project(Action(action="wait", pause=0))
    capture = StubVerificationCapture(not_asserted_events())
    with patch.object(cli, "PlaywrightCapture", return_value=capture) as factory:
        report = verify_project(project, tmp_path / "verify-output")

    factory.assert_called_once_with(verification=True)
    assert report["summary"]["status"] == "NOT_ASSERTED"
    assert (tmp_path / "verify-output" / "verification-report.json").exists()


def test_verify_report_sanitizes_project_url_and_assertion_urls(tmp_path):
    project = make_project(
        Action(
            action="wait", selector="#status", pause=0,
            assertions=[
                Assertion(kind="url",
                          expected="https://example.test/app?token=top-secret#frag"),
                Assertion(kind="visible", selector="#status"),
            ],
        ),
        url="https://user:pass@example.test/app?token=top-secret#frag",
    )
    config = write_project(project, tmp_path / "project.yaml")
    output = tmp_path / "verify-output"
    events = [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": "#status"}),
        assertion_event(
            1, 1, "passed", kind="url", selector=None,
            expected="https://example.test/app?<redacted>#<redacted>",
            observed={
                "field": "url", "available": True,
                "value": "https://example.test/app?<redacted>#<redacted>",
                "target_present": None, "source": "assertion_url",
                "unavailable_reason": None,
            },
        ),
        assertion_event(1, 2, "passed", selector="#status"),
        captured_event(1, status="passed"),
        outcome_event(1, "verified", "all_assertions_passed", "passed"),
        Event("step_passed", 0.3, 1, {
            "url": "https://example.test/app?<redacted>#<redacted>"}),
        Event("capture_complete", 0.4, None, {}),
    ]
    capture = StubVerificationCapture(events)

    with patch.object(cli, "PlaywrightCapture", return_value=capture):
        result = runner.invoke(app, [
            "verify", str(config), "--output", str(output),
        ])

    assert result.exit_code == 0, result.output
    written = (output / "verification-report.json").read_text(encoding="utf-8")
    report = json.loads(written)
    assert report["project"]["url"] == (
        "https://example.test/app?<redacted>#<redacted>")
    serialized = json.dumps(report)
    assert "top-secret" not in serialized
    assert "user:pass" not in serialized
    assert report["steps"][0]["assertions"][0]["expected"] == (
        "https://example.test/app?<redacted>#<redacted>")
    assert report["steps"][0]["assertions"][0]["actual"] == {
        "field": "url",
        "value": "https://example.test/app?<redacted>#<redacted>",
    }


def test_verify_cli_failure_before_execution_has_no_fabricated_report(tmp_path):
    project = make_project(Action(action="wait", pause=0))
    config = write_project(project, tmp_path / "project.yaml")
    output = tmp_path / "verify-output"

    with patch.object(
        cli, "PlaywrightCapture",
        side_effect=RuntimeError("browser launch failed"),
    ):
        result = runner.invoke(app, [
            "verify", str(config), "--output", str(output),
        ])

    assert result.exit_code == 1
    assert "browser launch failed" in result.output
    assert not (output / "verification-report.json").exists()


def test_verify_project_accepts_project_path_and_stub_provider(tmp_path):
    project = make_project(Action(action="wait", selector="#status", pause=0,
                                  assertions=[Assertion(kind="visible",
                                                        selector="#status")]))
    config = write_project(project, tmp_path / "project.yaml")
    output = tmp_path / "verify-output"
    capture = StubVerificationCapture(pass_events())

    report = verify_project(config, output, capture_provider=capture)

    assert capture.captured_with[0] == project
    assert report["project"]["source"] == str(config)
    assert (output / "verification-report.json").exists()


# ---------------------------------------------------------------------------
# Continue after failure and stop on execution errors (browser logic)
# ---------------------------------------------------------------------------


class FakePage:
    def __init__(self, *, closed=False, url="https://example.test/app"):
        self.closed = closed
        self.url = url

    def is_closed(self):
        return self.closed

    def wait_for_timeout(self, milliseconds):
        self.waited = getattr(self, "waited", 0) + milliseconds


def _fake_snapshot(page, step, project):
    return {
        "target": None,
        "assertions": [None for _ in step.assertions],
        "observed": [None for _ in step.observe],
        "context": None,
        "url": "https://example.test/app",
    }


def _fake_describe_details(page, selector, semantics, max_text):
    return descriptor(selector), {"state": "observed", "sensitive": False}


def _install_perform_fakes(monkeypatch, outcomes):
    monkeypatch.setattr(browser_module, "snapshot", _fake_snapshot)
    monkeypatch.setattr(browser_module, "_describe_details", _fake_describe_details)
    calls = []

    def fake_evaluate(page, assertion, index, position, timeout):
        calls.append(position)
        return outcomes[position - 1]

    monkeypatch.setattr(browser_module, "evaluate_assertion", fake_evaluate)
    return calls


def test_verification_continues_after_assertion_failure_within_step(
        monkeypatch, tmp_path):
    first = assertion_result(1, 1, "failed", kind="text", selector="#status",
                             reason="expectation_not_met", duration_ms=1.0)
    second = assertion_result(1, 2, "passed", kind="visible", selector="#other",
                              reason="expectation_met", duration_ms=1.0)
    outcomes = [
        (first, AssertionError("mismatch")),
        (second, None),
    ]
    calls = _install_perform_fakes(monkeypatch, outcomes)
    project = make_project(Action(
        action="wait", selector=None, pause=0,
        assertions=[
            Assertion(kind="text", selector="#status", expected="expected"),
            Assertion(kind="visible", selector="#other"),
        ],
    ))
    log = EventLog(tmp_path / "events.jsonl")

    run = perform(FakePage(), project.workflow[0], project, DOMEffects(), log, 1,
                  verification=True)

    assert calls == [1, 2]
    assert [record["status"] for record in run.records] == ["failed", "passed"]
    kinds = [event.kind for event in log.events]
    assert kinds == [
        "story_start", "action_performed", "assertion_failed",
        "assertion_passed", "outcome_captured", "outcome_concluded", "story_end",
    ]
    concluded = [event for event in log.events if event.kind == "outcome_concluded"][0]
    assert (concluded.data["status"], concluded.data["reason"]) == (
        "failed", "assertion_failed")
    assert [a["status"] for a in concluded.data["assertions"]] == [
        "failed", "passed"]


def test_normal_render_perform_remains_fail_fast(monkeypatch, tmp_path):
    first = assertion_result(1, 1, "failed", kind="text", selector="#status",
                             reason="expectation_not_met", duration_ms=1.0)
    second = assertion_result(1, 2, "passed", kind="visible", selector="#other",
                              reason="expectation_met", duration_ms=1.0)
    calls = _install_perform_fakes(
        monkeypatch, [(first, AssertionError("mismatch")), (second, None)])
    project = make_project(Action(
        action="wait", selector=None, pause=0,
        assertions=[
            Assertion(kind="text", selector="#status", expected="expected"),
            Assertion(kind="visible", selector="#other"),
        ],
    ))
    log = EventLog(tmp_path / "events.jsonl")

    with pytest.raises(AssertionError):
        perform(FakePage(), project.workflow[0], project, DOMEffects(), log, 1)

    assert calls == [1]
    kinds = [event.kind for event in log.events]
    assert "assertion_failed" in kinds
    assert "assertion_not_evaluated" in kinds
    assert "story_end" not in kinds
    concluded = [event for event in log.events if event.kind == "outcome_concluded"][0]
    assert [a["status"] for a in concluded.data["assertions"]] == [
        "failed", "not_evaluated"]


def test_verification_page_unavailable_marks_remaining_assertions_not_evaluated(
        monkeypatch, tmp_path):
    fatal = assertion_result(1, 1, "error", kind="visible", selector="#status",
                             reason="page_unavailable", duration_ms=1.0)
    later = assertion_result(1, 2, "passed", kind="visible", selector="#other",
                             reason="expectation_met", duration_ms=1.0)
    calls = _install_perform_fakes(
        monkeypatch, [(fatal, RuntimeError("page closed")), (later, None)])
    project = make_project(Action(
        action="wait", selector=None, pause=0,
        assertions=[
            Assertion(kind="visible", selector="#status"),
            Assertion(kind="visible", selector="#other"),
        ],
    ))
    log = EventLog(tmp_path / "events.jsonl")

    with pytest.raises(RuntimeError):
        perform(FakePage(), project.workflow[0], project, DOMEffects(), log, 1,
                verification=True)

    assert calls == [1]
    kinds = [event.kind for event in log.events]
    assert "assertion_error" in kinds
    assert "assertion_not_evaluated" in kinds
    assert "story_end" not in kinds
    concluded = [event for event in log.events if event.kind == "outcome_concluded"][0]
    assert (concluded.data["status"], concluded.data["reason"]) == (
        "inconclusive", "page_unavailable")
    assert [a["status"] for a in concluded.data["assertions"]] == [
        "error", "not_evaluated"]


# ---------------------------------------------------------------------------
# Verification capture lifecycle: stop, remaining steps, cleanup, no render
# ---------------------------------------------------------------------------


class FakeSyncPlaywright:
    def __init__(self):
        self.exited = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.exited = True
        return False


class FakeContext:
    def __init__(self, page):
        self.page = page
        self.closed = False
        self.fail_close = False
        self.timeout = None

    def set_default_timeout(self, timeout):
        self.timeout = timeout

    def new_page(self):
        return self.page

    def close(self):
        if self.fail_close:
            raise RuntimeError("close failed")
        self.closed = True


class FakeBrowser:
    def __init__(self, context):
        self.context = context
        self.closed = False
        self.context_kwargs = None

    def new_context(self, **kwargs):
        self.context_kwargs = kwargs
        return self.context

    def close(self):
        self.closed = True


class FakeVerificationPage:
    def __init__(self, url="https://example.test/app"):
        self.url = url
        self.goto_calls = []
        self.closed = False

    def goto(self, url, wait_until=None):
        self.goto_calls.append((url, wait_until))
        self.url = url

    def is_closed(self):
        return self.closed


def _install_fake_browser(monkeypatch, page):
    context = FakeContext(page)
    fake_browser = FakeBrowser(context)
    fake_playwright = FakeSyncPlaywright()
    monkeypatch.setattr(browser_module, "sync_playwright", lambda: fake_playwright)
    monkeypatch.setattr(
        browser_module, "launch", lambda playwright, project: fake_browser)
    return fake_playwright, fake_browser, context


def test_verification_capture_runs_all_steps_without_video_or_render(
        monkeypatch, tmp_path):
    page = FakeVerificationPage()
    fake_playwright, fake_browser, context = _install_fake_browser(monkeypatch, page)
    seen = []

    def fake_perform(page, step, project, effects, log, index, *, verification=False):
        assert verification is True
        seen.append(index)
        return SimpleNamespace(records=[], error=None)

    monkeypatch.setattr(browser_module, "perform", fake_perform)
    project = make_project(
        Action(action="wait", pause=0),
        Action(action="wait", pause=0),
        Action(action="wait", pause=0),
    )
    output = tmp_path / "output"

    result = PlaywrightCapture(verification=True).capture(project, output)

    assert seen == [1, 2, 3]
    assert result.stopped is False
    assert fake_playwright.exited and fake_browser.closed and context.closed
    assert "record_video_dir" not in fake_browser.context_kwargs
    assert [event.kind for event in result.events] == [
        "capture_meta", "navigation",
        "step_started", "step_passed",
        "step_started", "step_passed",
        "step_started", "step_passed",
        "capture_complete",
    ]
    assert not (output / "raw").exists()
    assert not (output / "keyframes").exists()
    assert not (output / "failure.png").exists()


def test_verification_capture_stops_on_execution_error_and_cleans_up(
        monkeypatch, tmp_path):
    page = FakeVerificationPage()
    fake_playwright, fake_browser, context = _install_fake_browser(monkeypatch, page)
    seen = []

    def fake_perform(page, step, project, effects, log, index, *, verification=False):
        seen.append(index)
        if index == 2:
            raise RuntimeError("navigation failed")
        return SimpleNamespace(records=[], error=None)

    monkeypatch.setattr(browser_module, "perform", fake_perform)
    project = make_project(
        Action(action="wait", pause=0),
        Action(action="navigate", url="https://example.test/next", pause=0),
        Action(action="wait", pause=0),
    )
    output = tmp_path / "output"

    result = PlaywrightCapture(verification=True).capture(project, output)

    assert seen == [1, 2]
    assert result.stopped is True
    assert fake_playwright.exited and fake_browser.closed and context.closed
    assert [event.kind for event in result.events] == [
        "capture_meta", "navigation",
        "step_started", "step_passed",
        "step_started", "step_failed",
    ]
    failed = result.events[-1]
    assert failed.step == 2
    assert failed.data["error"] == {
        "category": "target", "reason": "target_missing"}


def test_verification_capture_continues_to_later_steps_after_assertion_failure(
        monkeypatch, tmp_path):
    page = FakeVerificationPage()
    fake_playwright, fake_browser, context = _install_fake_browser(monkeypatch, page)
    seen = []

    def fake_perform(page, step, project, effects, log, index, *, verification=False):
        seen.append(index)
        if index == 1:
            return SimpleNamespace(
                records=[{"status": "failed", "reason": "expectation_not_met"}],
                error=AssertionError("mismatch"),
            )
        return SimpleNamespace(
            records=[{"status": "passed", "reason": "expectation_met"}],
            error=None,
        )

    monkeypatch.setattr(browser_module, "perform", fake_perform)
    project = make_project(Action(action="wait", pause=0),
                           Action(action="wait", pause=0))
    output = tmp_path / "output"

    result = PlaywrightCapture(verification=True).capture(project, output)

    assert seen == [1, 2]
    assert result.stopped is False
    assert fake_playwright.exited and fake_browser.closed and context.closed
    assert [event.kind for event in result.events] == [
        "capture_meta", "navigation",
        "step_started", "step_failed",
        "step_started", "step_passed",
        "capture_complete",
    ]
    assert result.events[3].data["error"] == {
        "category": "assertion", "reason": "expectation_not_met",
    }


def test_verification_capture_stops_when_page_closed_before_step(
        monkeypatch, tmp_path):
    page = FakeVerificationPage()
    fake_playwright, fake_browser, context = _install_fake_browser(monkeypatch, page)
    calls = []

    def fake_perform(page, step, project, effects, log, index, *, verification=False):
        calls.append(index)
        page.closed = True
        return SimpleNamespace(records=[], error=None)

    monkeypatch.setattr(browser_module, "perform", fake_perform)
    project = make_project(Action(action="wait", pause=0),
                           Action(action="wait", pause=0))
    output = tmp_path / "output"

    result = PlaywrightCapture(verification=True).capture(project, output)

    assert calls == [1]
    assert result.stopped is True
    assert fake_playwright.exited and fake_browser.closed and context.closed
    assert [event.kind for event in result.events] == [
        "capture_meta", "navigation",
        "step_started", "step_passed",
        "step_started", "step_failed",
    ]
    assert result.events[-1].step == 2
    assert result.events[-1].data["error"] == {
        "category": "page", "reason": "page_unavailable",
    }


def test_verification_initial_navigation_failure_reports_stop(
        monkeypatch, tmp_path):
    page = FakeVerificationPage()

    def fail_goto(url, wait_until=None):
        raise RuntimeError("navigation failed")

    page.goto = fail_goto
    fake_playwright, fake_browser, context = _install_fake_browser(monkeypatch, page)
    project = make_project(
        Action(action="wait", selector="#status", pause=0,
               assertions=[Assertion(kind="visible", selector="#status")]),
    )
    output = tmp_path / "output"

    report = verify_project(
        project, output, capture_provider=PlaywrightCapture(verification=True),
    )

    assert report["summary"]["status"] == "UNVERIFIED"
    assert report["execution"] == {
        "stopped": True,
        "step": None,
        "error": {"category": "target", "reason": "target_missing"},
    }
    assert report["events"]["capture_complete"] is False
    assert report["steps"][0]["status"] == "UNVERIFIED"
    assert report["steps"][0]["reason"] == "step_not_run"
    assert report["steps"][0]["assertions"][0]["status"] == "UNVERIFIED"
    assert any("execution stopped" in warning for warning in report["warnings"])
    assert (output / "verification-report.json").exists()
    assert (output / "events.jsonl").exists()
    assert fake_playwright.exited and fake_browser.closed and context.closed


def test_verification_capture_cleanup_survives_context_close_error(
        monkeypatch, tmp_path):
    page = FakeVerificationPage()
    fake_playwright, fake_browser, context = _install_fake_browser(monkeypatch, page)
    context.fail_close = True
    monkeypatch.setattr(
        browser_module, "perform",
        lambda page, step, project, effects, log, index, *, verification=False:
            SimpleNamespace(records=[], error=None),
    )
    project = make_project(Action(action="wait", pause=0))
    output = tmp_path / "output"

    result = PlaywrightCapture(verification=True).capture(project, output)

    assert result.stopped is False
    assert fake_playwright.exited
    assert fake_browser.closed
    assert context.closed is False


def test_verification_does_not_invoke_render_or_ffmpeg(tmp_path):
    project = make_project(Action(action="wait", selector="#status", pause=0,
                                  assertions=[Assertion(kind="visible",
                                                        selector="#status")]))
    capture = StubVerificationCapture(pass_events())

    with patch.object(cli, "FFmpegRenderer",
                      side_effect=AssertionError("renderer must not be used")), \
            patch.object(cli, "validate_output",
                         side_effect=AssertionError("validation must not run")), \
            patch.object(cli, "render_project",
                         side_effect=AssertionError("render_project must not run")):
        report = verify_project(project, tmp_path / "out",
                                capture_provider=capture)

    assert report["summary"]["status"] == "PASS"


# ---------------------------------------------------------------------------
# Report compatibility, execution-stop info and observations
# ---------------------------------------------------------------------------


def test_report_records_execution_stop_and_unreached_assertions():
    project = make_project(
        Action(action="wait", selector="#status", pause=0,
               assertions=[Assertion(kind="visible", selector="#status")]),
        Action(action="click", selector="#next", pause=0,
               assertions=[Assertion(kind="visible", selector="#other")]),
    )
    events = [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": "#status"}),
        assertion_event(1, 1, "passed", selector="#status"),
        captured_event(1, status="passed"),
        outcome_event(1, "verified", "all_assertions_passed", "passed"),
        Event("step_passed", 0.5, 1, {"url": "https://example.test/app"}),
        Event("step_started", 0.6, 2, {"action": "click", "selector": "#next"}),
        Event("outcome_concluded", 0.7, 2, {
            "step": 2, "status": "inconclusive", "reason": "page_unavailable",
            "assertions": [{
                "id": "step-2-a1", "status": "not_evaluated",
                "kind": "visible", "selector": "#other",
            }],
            "verified_claims": [], "unverified_changes": [],
            "contradictions": [], "warnings": [],
            "stability": {"status": "unknown", "changed": []},
        }),
        Event("step_failed", 0.8, 2, {
            "error": {"category": "page", "reason": "page_unavailable"},
        }),
    ]

    report = build_verification_report(project, events)

    assert report["execution"] == {
        "stopped": True,
        "step": 2,
        "error": {"category": "page", "reason": "page_unavailable"},
    }
    assert report["steps"][0]["status"] == "PASS"
    assert report["steps"][1]["status"] == "UNVERIFIED"
    assertion = report["steps"][1]["assertions"][0]
    assert assertion["status"] == "UNVERIFIED"
    assert assertion["raw_status"] == "not_evaluated"
    assert assertion["actual"] is None
    assert any("execution stopped at step 2" in warning
               for warning in report["warnings"])
    assert report["events"]["capture_complete"] is False


def test_report_marks_completed_workflow_with_failed_assertion_not_stopped():
    project = make_project(Action(
        action="wait", selector="#status", pause=0,
        assertions=[Assertion(kind="visible", selector="#status")]))
    report = build_verification_report(project, fail_events())

    assert report["summary"]["status"] == "FAIL"
    assert report["execution"] == {
        "stopped": False, "step": None, "error": None}
    assert report["steps"][0]["assertions"][0]["actual"] == {
        "field": "visible", "value": True}


def test_historical_event_log_still_builds_report():
    project = make_project(Action(
        action="wait", selector="#status", pause=0,
        assertions=[Assertion(kind="visible", selector="#status")]))
    historical = [
        {"kind": "step_started", "time": 0.1, "step": 1,
         "data": {"action": "wait", "selector": "#status"}},
        {"kind": "assertion_passed", "time": 0.2, "step": 1,
         "data": {"id": "step-1-a1", "status": "passed",
                  "reason": "expectation_met",
                  "assertion": {"kind": "visible", "selector": "#status",
                                "expected": None},
                  "target": descriptor("#status")}},
        {"kind": "outcome_concluded", "time": 0.3, "step": 1,
         "data": {"step": 1, "status": "verified",
                  "reason": "all_assertions_passed",
                  "assertions": [{"id": "step-1-a1", "status": "passed",
                                  "kind": "visible", "selector": "#status"}],
                  "verified_claims": [], "unverified_changes": [],
                  "contradictions": [], "warnings": [],
                  "stability": {"status": "unknown", "changed": []}}},
    ]

    report = build_verification_report(project, historical)

    assert report["summary"]["status"] == "PASS"
    assert report["execution"] == {
        "stopped": False, "step": None, "error": None}
    assert report["steps"][0]["assertions"][0]["actual"] == {
        "field": "visible", "value": True}


# ---------------------------------------------------------------------------
# Real-browser integration (small, local HTML)
# ---------------------------------------------------------------------------


def test_real_browser_verification_continues_after_failure_then_stops_safely(
        tmp_path):
    html = tmp_path / "page.html"
    html.write_text(
        '<div id="status">Saved</div>'
        '<div id="other">Other</div>',
        encoding="utf-8",
    )
    example = Path(__file__).resolve().parents[1] / "examples" / "workflow.yaml"
    from vouchreel.config import load_project
    project = load_project(example)
    project.url = html.as_uri()
    project.timeout_ms = 1000
    project.capture.semantics = "text"
    project.workflow = [
        Action(
            action="wait", pause=0,
            assertions=[
                Assertion(kind="text", selector="#status", expected="Wrong"),
                Assertion(kind="visible", selector="#other"),
            ],
        ),
        Action(
            action="wait", pause=0,
            assertions=[Assertion(kind="visible", selector="#status")],
        ),
        Action(action="click", selector="#does-not-exist", pause=0),
        Action(
            action="wait", pause=0,
            assertions=[Assertion(kind="visible", selector="#other")],
        ),
    ]
    output = tmp_path / "verify-out"

    report = verify_project(project, output, source="workflow.yaml")

    assert report["summary"]["status"] == "FAIL"
    assert report["steps"][0]["status"] == "FAIL"
    assert [a["status"] for a in report["steps"][0]["assertions"]] == [
        "FAIL", "PASS"]
    failed_assertion = report["steps"][0]["assertions"][0]
    assert failed_assertion["actual"] == {"field": "text", "value": "Saved"}
    assert report["steps"][1]["status"] == "PASS"
    assert report["steps"][2]["status"] == "UNVERIFIED"
    assert report["steps"][3]["status"] == "UNVERIFIED"
    assert report["steps"][3]["reason"] == "step_not_run"
    assert report["steps"][3]["assertions"][0]["status"] == "UNVERIFIED"
    assert report["execution"]["stopped"] is True
    assert report["execution"]["step"] == 3
    assert report["events"]["capture_complete"] is False
    assert (output / "verification-report.json").exists()
    assert not (output / "raw").exists()
    assert not (output / "walkthrough.mp4").exists()
    assert not (output / "failure.png").exists()
