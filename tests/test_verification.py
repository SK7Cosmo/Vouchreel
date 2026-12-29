"""M2.8 Slice 1: pure verification report builder.

Deterministic only: no browser, no clock and no FFmpeg. Events are constructed
in the documented JSONL shapes so the report can be tested against every
assertion status, outcome status and incomplete-log case.
"""

import copy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from vouchreel.config import Action, Assertion, Card, Project
from vouchreel.events import Event
from vouchreel.verification import (
    REPORT_STATUSES,
    SCHEMA_VERSION,
    build_verification_report,
    write_verification_report,
)

BOX = {"x": 10.0, "y": 20.0, "width": 30.0, "height": 40.0}


def project(*actions, url="https://example.test/app", semantics="none"):
    project = Project(
        url=url,
        opening=Card(title="Opening", subtitle="Start"),
        closing=Card(title="Closing", subtitle="Done"),
        workflow=list(actions),
    )
    project.capture.semantics = semantics
    return project


def action(name="wait", selector="#total", assertions=None):
    return Action(action=name, selector=selector, assertions=assertions or [])


def descriptor(selector="#total", **fields):
    data = {
        "selector": selector,
        "count": 1,
        "present": True,
        "visible": True,
        "box": dict(BOX),
        "tag": "b",
        "role": None,
        "label": None,
        "text": None,
        "value": None,
    }
    data.update(fields)
    return data


def assertion_event(step, position, status, *, kind="visible", selector="#save",
                    expected=None, reason=None, target=None, time=1.0):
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
    }
    if target is not None:
        data["target"] = target
    return Event(event_kind, time, step, data)


def observed_assertion_event(step, position, status, *, observed, **fields):
    event = assertion_event(step, position, status, **fields)
    event.data["observed"] = observed
    return event


def text_observed_payload(**overrides):
    payload = {
        "field": "text",
        "available": True,
        "value": "6",
        "target_present": True,
        "source": "assertion_target",
        "unavailable_reason": None,
    }
    payload.update(overrides)
    return payload


def explicit_observation_report(kind, expected, observed, *, selector="#total",
                                semantics="text"):
    assertion = Assertion(kind=kind, selector=selector, expected=expected)
    proj = project(action("wait", selector, [assertion]), semantics=semantics)
    event = observed_assertion_event(
        1, 1, "passed", observed=observed, kind=kind, selector=selector,
        expected=expected,
        target=(descriptor(selector, text="legacy-fallback-value",
                           value="legacy-fallback-value")
                if selector is not None else None))
    captured = captured_event(1, [{
        "index": 1, "kind": kind, "selector": selector,
        "expected": expected, "before": None, "after": None,
        "id": "step-1-a1", "status": "passed",
    }], url_after="https://fallback.example/legacy")
    outcome = outcome_event(
        1, "verified", "all_assertions_passed",
        assertions=[assertion_summary(1, 1, "passed", kind=kind,
                                      selector=selector)])
    return proj, build_verification_report(proj, [event, captured, outcome])


def captured_event(step, assertions=None, *, url_after="https://example.test/app",
                   url_before=None, phase="completed", time=2.0):
    return Event("outcome_captured", time, step, {
        "outcome_id": f"step-{step}",
        "phase": phase,
        "target": {"before": None, "after": None},
        "assertions": assertions or [],
        "observed": [],
        "context": {"before": None, "after": None},
        "url": {"before": url_before, "after": url_after},
    })


def outcome_event(step, status, reason, *, assertions=None, contradictions=None,
                  warnings=None, unverified_changes=None, stability=None,
                  evidence=None, time=3.0):
    data = {
        "step": step,
        "status": status,
        "reason": reason,
        "assertions": assertions or [],
        "verified_claims": [],
        "unverified_changes": unverified_changes or [],
        "contradictions": contradictions or [],
        "warnings": warnings or [],
        "stability": stability or {"status": "unknown", "changed": []},
    }
    if evidence is not None:
        data["evidence"] = evidence
    return Event("outcome_concluded", time, step, data)


def assertion_summary(step, position, status, *, kind="visible", selector="#save"):
    return {"id": f"step-{step}-a{position}", "status": status,
            "kind": kind, "selector": selector}


def raw(events):
    return [asdict(event) for event in events]


def full_events(step, status, *, kind="visible", selector="#save",
                expected=None, reason=None, target=None, actual=None,
                outcome_status=None, outcome_reason=None, assertions=None,
                contradictions=None, keyframe=None):
    events = [
        Event("step_started", 0.5, step, {"action": "wait", "selector": selector}),
        assertion_event(step, 1, status, kind=kind, selector=selector,
                        expected=expected, reason=reason, target=target, time=1.0),
        captured_event(step, [{
            "index": 1, "kind": kind, "selector": selector,
            "expected": expected, "before": actual, "after": actual,
            "id": f"step-{step}-a1", "status": status,
        }], time=2.0),
    ]
    if outcome_status is None:
        outcome_status = {"passed": "verified", "failed": "failed",
                          "error": "inconclusive", "not_evaluated": "inconclusive"}[status]
    if outcome_reason is None:
        outcome_reason = {
            "verified": "all_assertions_passed",
            "failed": "assertion_failed",
            "inconclusive": "assertion_error",
            "observed": "no_assertions",
        }[outcome_status]
    summary = assertions if assertions is not None else [
        assertion_summary(step, 1, status, kind=kind, selector=selector)]
    evidence = {"observation": "outcome_captured",
                "url": {"before": "https://example.test/app", "after": "https://example.test/app"},
                "assertions": [f"step-{step}-a{position}"
                               for position in range(1, len(summary) + 1)]}
    if keyframe:
        evidence["keyframe"] = keyframe
    events.append(outcome_event(step, outcome_status, outcome_reason,
                                assertions=summary, contradictions=contradictions,
                                evidence=evidence, time=3.0))
    events.append(Event("step_passed", 4.0, step, {"url": "https://example.test/app"}))
    return events


# ---------------------------------------------------------------------------
# Structure, PASS and traceability
# ---------------------------------------------------------------------------

def test_pass_report_structure_traceability_and_actual_observation():
    assertions = [Assertion(kind="text", selector="#total", expected="6")]
    proj = project(action("wait", "#total", assertions), semantics="text")
    before_selector = descriptor("#total", text="6", visible=True)
    events = full_events(1, "passed", kind="text", selector="#total", expected="6",
                         target=before_selector,
                         actual=descriptor("#total", text="6"),
                         keyframe="keyframes/step-01.png")
    report = build_verification_report(proj, events, source="examples/workflow.yaml")

    assert report["schema"] == SCHEMA_VERSION == 1
    assert report["project"]["source"] == "examples/workflow.yaml"
    assert report["project"]["url"] == "https://example.test/app"
    assert len(report["project"]["sha256"]) == 64
    expected_hash = hashlib.sha256(json.dumps(
        proj.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()
    assert report["project"]["sha256"] == expected_hash
    assert report["events"]["count"] == len(events)
    assert report["events"]["capture_complete"] is False
    assert report["events"]["capture_meta"] is None
    assert report["summary"] == {
        "status": "PASS",
        "reason": "all_steps_passed",
        "has_assertions": True,
        "steps": {"total": 1, "passed": 1, "failed": 0,
                  "unverified": 0, "observed": 0},
        "assertions": {"total": 1, "passed": 1, "failed": 0, "unverified": 0},
    }
    assert report["warnings"] == []

    step = report["steps"][0]
    assert step["step"] == 1 and step["action"] == "wait"
    assert step["status"] == "PASS"
    assert step["reason"] == "all_assertions_passed"
    assert step["raw_status"] == "verified"
    assert step["raw_reason"] == "all_assertions_passed"
    assert step["evidence"]["outcome_id"] == "step-1"
    assert step["evidence"]["keyframe"] == "keyframes/step-01.png"
    assert step["evidence"]["event_refs"][0]["role"] == "step_started"

    result = step["assertions"][0]
    assert result["id"] == "step-1-a1"
    assert result["index"] == 1
    assert result["kind"] == "text" and result["selector"] == "#total"
    assert result["expected"] == "6"
    assert result["status"] == "PASS"
    assert result["reason"] == "expectation_met"
    assert result["raw_status"] == "passed"
    assert result["raw_reason"] == "expectation_met"
    assert result["actual"] == {"field": "text", "value": "6"}
    assert result["evidence"]["actual_available"] is True
    assert result["evidence"]["unavailable_reason"] is None
    assert result["evidence"]["observation_source"] == "assertion_target"
    assert result["evidence"]["target_present"] is True
    assert result["evidence"]["outcome_id"] == "step-1"
    assert result["evidence"]["keyframe"] == "keyframes/step-01.png"
    roles = [ref["role"] for ref in result["evidence"]["event_refs"]]
    assert roles == ["assertion", "observation", "outcome"]
    for ref in result["evidence"]["event_refs"]:
        event = events[ref["event_index"]]
        assert ref["kind"] == event.kind and ref["time"] == event.time
        assert ref["step"] == event.step
    json.dumps(report)


def test_project_hash_changes_with_project_and_source_optional():
    base = project(action("wait", "#total"))
    other = project(action("wait", "#other"))
    events = [Event("step_passed", 1.0, 1, {})]
    first = build_verification_report(base, events)
    second = build_verification_report(other, events)
    assert first["project"]["source"] is None
    assert first["project"]["sha256"] != second["project"]["sha256"]


# ---------------------------------------------------------------------------
# Assertion status mapping
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw_status, expected_status, expected_reason, raw_reason, outcome_status", [
    ("passed", "PASS", "expectation_met", "expectation_met", "verified"),
    ("failed", "FAIL", "expectation_not_met", "expectation_not_met", "failed"),
    ("error", "UNVERIFIED", "evaluation_error", "target_detached", "inconclusive"),
    ("not_evaluated", "UNVERIFIED", "not_evaluated", "descriptor_unavailable", "inconclusive"),
])
def test_every_assertion_status_maps_to_report_status(
        raw_status, expected_status, expected_reason, raw_reason, outcome_status):
    assertions = [Assertion(kind="visible", selector="#save")]
    proj = project(action("click", "#save", assertions))
    target = descriptor("#save", visible=(raw_status == "passed"))
    events = full_events(1, raw_status, target=target,
                         outcome_status=outcome_status,
                         outcome_reason={
                             "verified": "all_assertions_passed",
                             "failed": "assertion_failed",
                             "inconclusive": "assertion_error",
                         }[outcome_status])
    report = build_verification_report(proj, events)
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == expected_status
    assert result["reason"] == expected_reason
    assert result["raw_status"] == raw_status
    assert result["raw_reason"] == raw_reason
    assert result["evidence"]["actual_available"] is True
    assert result["actual"] == {
        "field": "visible",
        "value": raw_status == "passed",
    }
    assert report["steps"][0]["status"] == expected_status
    if expected_status == "FAIL":
        assert report["steps"][0]["reason"] == "assertion_failed"
    elif expected_status == "UNVERIFIED":
        assert report["steps"][0]["reason"] == "assertion_error"
    json.dumps(report)


# ---------------------------------------------------------------------------
# Outcome status mapping and observed / not asserted
# ---------------------------------------------------------------------------

def test_every_existing_outcome_status_is_represented():
    # verified -> PASS
    pass_proj = project(action("wait", "#total", [Assertion(kind="visible", selector="#total")]))
    pass_report = build_verification_report(
        pass_proj, full_events(1, "passed", selector="#total"))
    assert pass_report["steps"][0]["raw_status"] == "verified"
    assert pass_report["steps"][0]["status"] == "PASS"

    # failed -> FAIL
    fail_proj = project(action("wait", "#total", [Assertion(kind="visible", selector="#total")]))
    fail_report = build_verification_report(
        fail_proj, full_events(1, "failed", selector="#total"))
    assert fail_report["steps"][0]["raw_status"] == "failed"
    assert fail_report["steps"][0]["status"] == "FAIL"

    # inconclusive -> UNVERIFIED
    inc_proj = project(action("wait", "#total", [Assertion(kind="visible", selector="#total")]))
    inc_report = build_verification_report(
        inc_proj, full_events(1, "error", selector="#total"))
    assert inc_report["steps"][0]["raw_status"] == "inconclusive"
    assert inc_report["steps"][0]["status"] == "UNVERIFIED"

    # observed -> OBSERVED step and NOT_ASSERTED workflow
    observed_proj = project(action("click", "#save"))
    observed_events = [
        Event("step_started", 0.5, 1, {"action": "click", "selector": "#save"}),
        outcome_event(1, "observed", "no_assertions"),
        Event("step_passed", 1.0, 1, {}),
    ]
    observed_report = build_verification_report(observed_proj, observed_events)
    assert observed_report["steps"][0]["raw_status"] == "observed"
    assert observed_report["steps"][0]["status"] == "OBSERVED"
    assert observed_report["steps"][0]["reason"] == "no_assertions"
    assert observed_report["summary"]["status"] == "NOT_ASSERTED"
    assert observed_report["summary"]["reason"] == "no_assertions"
    assert observed_report["summary"]["has_assertions"] is False


def test_raw_inconclusive_overrides_passed_assertion():
    proj = project(action("wait", "#total", [Assertion(kind="visible", selector="#total")]))
    events = full_events(1, "passed", selector="#total",
                         outcome_status="inconclusive",
                         outcome_reason="capture_aborted")
    report = build_verification_report(proj, events)
    step = report["steps"][0]
    assert step["assertions"][0]["status"] == "PASS"
    assert step["status"] == "UNVERIFIED"
    assert step["reason"] == "capture_aborted"
    assert step["raw_status"] == "inconclusive"
    assert step["raw_reason"] == "capture_aborted"
    assert report["summary"]["status"] == "UNVERIFIED"


def test_zero_assertion_workflow_never_passes():
    proj = project(action("click", "#save"))
    events = [
        Event("step_started", 0.1, 1, {}),
        outcome_event(1, "observed", "no_assertions"),
        Event("step_passed", 0.2, 1, {}),
    ]
    report = build_verification_report(proj, events)
    assert report["summary"]["status"] == "NOT_ASSERTED"
    assert report["summary"]["status"] != "PASS"
    assert "PASS" not in {report["summary"]["status"]}


# ---------------------------------------------------------------------------
# Contradictions
# ---------------------------------------------------------------------------

def test_recorded_contradiction_overrides_raw_verified_without_mutating_outcome():
    assertion = Assertion(kind="visible", selector="#save")
    proj = project(action("click", "#save", [assertion]))
    contradiction = [{"selector": "#save", "kind": "visible", "claim": "visible",
                      "observed": False, "field": "visible"}]
    events = full_events(1, "passed", selector="#save", target=descriptor("#save", visible=True),
                         contradictions=contradiction)
    report = build_verification_report(proj, events)

    assert events[-2].data["status"] == "verified"
    step = report["steps"][0]
    assert step["raw_status"] == "verified"
    assert step["status"] == "FAIL"
    assert step["reason"] == "contradiction"
    result = step["assertions"][0]
    assert result["raw_status"] == "passed"
    assert result["status"] == "FAIL"
    assert result["reason"] == "contradiction"
    assert step["evidence"]["contradictions"] == contradiction
    assert report["summary"]["status"] == "FAIL"


def test_derived_contradiction_from_captured_after_state_overrides_pass():
    assertion = Assertion(kind="visible", selector="#save")
    proj = project(action("click", "#save", [assertion]))
    events = [
        assertion_event(1, 1, "passed", selector="#save",
                        target=descriptor("#save", visible=True)),
        captured_event(1, [{"index": 1, "id": "step-1-a1", "status": "passed",
                            "kind": "visible", "selector": "#save",
                            "before": None,
                            "after": descriptor("#save", visible=False)}]),
        outcome_event(1, "verified", "all_assertions_passed",
                      assertions=[assertion_summary(1, 1, "passed", selector="#save")]),
    ]
    report = build_verification_report(proj, events)
    step = report["steps"][0]
    assert step["status"] == "FAIL"
    assert step["reason"] == "contradiction"
    assert step["evidence"]["contradictions"] == [{
        "selector": "#save", "kind": "visible", "claim": "visible",
        "observed": False, "field": "visible",
    }]


# ---------------------------------------------------------------------------
# Precedence and multiple assertions
# ---------------------------------------------------------------------------

def test_workflow_precedence_fail_over_unverified_over_pass_over_observed():
    actions = [
        action("click", "#save"),
        action("wait", "#total", [Assertion(kind="visible", selector="#total")]),
        action("wait", "#status", [Assertion(kind="text", selector="#status", expected="OK")]),
    ]
    proj = project(*actions)
    # Step 1 observed, step 2 pass, step 3 unverified: UNVERIFIED wins over PASS.
    events = [
        outcome_event(1, "observed", "no_assertions"),
        Event("step_passed", 1.0, 1, {}),
        assertion_event(2, 1, "passed", selector="#total"),
        outcome_event(2, "verified", "all_assertions_passed",
                      assertions=[assertion_summary(2, 1, "passed", selector="#total")]),
        Event("step_passed", 2.0, 2, {}),
        assertion_event(3, 1, "error", kind="text", selector="#status",
                        expected="OK", reason="target_detached"),
        outcome_event(3, "inconclusive", "assertion_error",
                      assertions=[assertion_summary(3, 1, "error", kind="text", selector="#status")]),
    ]
    report = build_verification_report(proj, events)
    assert [step["status"] for step in report["steps"]] == [
        "OBSERVED", "PASS", "UNVERIFIED"]
    assert report["summary"]["status"] == "UNVERIFIED"

    # Add a definitive failure: FAIL wins over UNVERIFIED and PASS.
    events.append(assertion_event(3, 2, "failed", kind="text", selector="#status",
                                  expected="OK", reason="expectation_not_met"))
    events.append(outcome_event(3, "failed", "assertion_failed", assertions=[
        assertion_summary(3, 1, "error", kind="text", selector="#status"),
        assertion_summary(3, 2, "failed", kind="text", selector="#status"),
    ]))
    proj.workflow[2].assertions.append(
        Assertion(kind="text", selector="#status", expected="OK"))
    failed = build_verification_report(proj, events)
    assert failed["steps"][2]["status"] == "FAIL"
    assert failed["summary"]["status"] == "FAIL"

    # All passing plus observed -> PASS.
    pass_actions = [
        action("click", "#save"),
        action("wait", "#total", [Assertion(kind="visible", selector="#total")]),
    ]
    pass_proj = project(*pass_actions)
    pass_events = [
        outcome_event(1, "observed", "no_assertions"),
        Event("step_passed", 1.0, 1, {}),
        assertion_event(2, 1, "passed", selector="#total"),
        outcome_event(2, "verified", "all_assertions_passed",
                      assertions=[assertion_summary(2, 1, "passed", selector="#total")]),
        Event("step_passed", 2.0, 2, {}),
    ]
    assert build_verification_report(pass_proj, pass_events)["summary"]["status"] == "PASS"


def test_multiple_assertions_per_step_and_counts():
    assertions = [
        Assertion(kind="visible", selector="#saved"),
        Assertion(kind="text", selector="#message", expected="Saved"),
        Assertion(kind="value", selector="#field", expected="name"),
    ]
    proj = project(action("click", "#save", assertions))
    events = [
        assertion_event(1, 1, "passed", selector="#saved",
                        target=descriptor("#saved", visible=True)),
        assertion_event(1, 2, "failed", kind="text", selector="#message",
                        expected="Saved", target=descriptor("#message", text="Error")),
        assertion_event(1, 3, "not_evaluated", kind="value", selector="#field",
                        expected="name"),
        captured_event(1, [
            {"index": 1, "id": "step-1-a1", "status": "passed",
             "after": descriptor("#saved", visible=True)},
            {"index": 2, "id": "step-1-a2", "status": "failed",
             "after": descriptor("#message", text="Error")},
            {"index": 3, "id": "step-1-a3", "status": "not_evaluated", "after": None},
        ]),
        outcome_event(1, "failed", "assertion_failed", assertions=[
            assertion_summary(1, 1, "passed", selector="#saved"),
            assertion_summary(1, 2, "failed", kind="text", selector="#message"),
            assertion_summary(1, 3, "not_evaluated", kind="value", selector="#field"),
        ]),
    ]
    report = build_verification_report(proj, events, source="multi.yaml")
    step = report["steps"][0]
    assert [a["id"] for a in step["assertions"]] == [
        "step-1-a1", "step-1-a2", "step-1-a3"]
    assert [a["status"] for a in step["assertions"]] == [
        "PASS", "FAIL", "UNVERIFIED"]
    assert [a["reason"] for a in step["assertions"]] == [
        "expectation_met", "expectation_not_met", "not_evaluated"]
    assert step["status"] == "FAIL"
    assert report["summary"]["assertions"] == {
        "total": 3, "passed": 1, "failed": 1, "unverified": 1}


# ---------------------------------------------------------------------------
# Unreached steps, incomplete and historical logs
# ---------------------------------------------------------------------------

def test_steps_never_reached_are_reported_unverified():
    proj = project(
        action("click", "#save", [Assertion(kind="visible", selector="#saved")]),
        action("wait", "#total", [Assertion(kind="text", selector="#total", expected="6")]),
        action("click", "#close"),
    )
    events = [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "click", "selector": "#save"}),
        assertion_event(1, 1, "failed", selector="#saved",
                        target=descriptor("#saved", visible=False)),
        captured_event(1, [{"index": 1, "id": "step-1-a1", "status": "failed",
                            "after": descriptor("#saved", visible=False)}]),
        outcome_event(1, "failed", "assertion_failed", assertions=[
            assertion_summary(1, 1, "failed", selector="#saved")]),
        Event("step_failed", 0.5, 1, {"error": {"category": "assertion",
                                                "reason": "expectation_not_met"}}),
    ]
    snapshot = copy.deepcopy(events)
    report = build_verification_report(proj, events)

    assert report["events"]["capture_meta"] == {"schema": 2, "tool": "vouchreel"}
    assert len(report["steps"]) == 3
    assert report["steps"][0]["status"] == "FAIL"
    assert report["steps"][0]["evidence"]["event_refs"][-1]["role"] == "step_failed"
    for index in (1, 2):
        step = report["steps"][index]
        assert step["status"] == "UNVERIFIED"
        assert step["reason"] == "step_not_run"
        assert step["raw_status"] is None and step["raw_reason"] is None
        assert step["evidence"]["outcome_id"] == f"step-{index + 1}"
        assert step["evidence"]["event_refs"] == []
    unreached_assertion = report["steps"][1]["assertions"][0]
    assert unreached_assertion["id"] == "step-2-a1"
    assert unreached_assertion["status"] == "UNVERIFIED"
    assert unreached_assertion["reason"] == "evidence_missing"
    assert unreached_assertion["raw_status"] is None
    assert unreached_assertion["actual"] is None
    assert unreached_assertion["evidence"]["actual_available"] is False
    assert unreached_assertion["evidence"]["event_refs"] == []
    assert report["summary"]["status"] == "FAIL"
    assert report["summary"]["steps"]["unverified"] == 2
    # No synthetic events or outcomes were fabricated or mutated.
    assert events == snapshot
    assert report["steps"][2]["raw_status"] is None
    assert any("outcome_concluded event missing" in warning
               for warning in report["warnings"])


def test_empty_and_historical_logs_are_handled_gracefully():
    proj = project(
        action("wait", "#total", [Assertion(kind="visible", selector="#total")]),
        action("click", "#save"),
    )
    empty = build_verification_report(proj, [])
    assert [step["status"] for step in empty["steps"]] == ["UNVERIFIED", "UNVERIFIED"]
    assert all(step["reason"] == "step_not_run" for step in empty["steps"])
    assert empty["summary"]["status"] == "UNVERIFIED"
    assert "no events recorded" in empty["warnings"]

    # Schema-1-style raw records with unknown kinds are ignored safely.
    historical = [
        {"kind": "navigation", "time": 0.1, "step": None,
         "data": {"url": "file:///fixture/index.html"}},
        {"kind": "capture_meta", "time": 0.0, "step": None,
         "data": {"schema": 1}},
        {"kind": "step_started", "time": 0.2, "step": 1, "data": {"action": "wait"}},
        {"kind": "step_passed", "time": 0.3, "step": 1, "data": {}},
        {"kind": "step_started", "time": 0.4, "step": 2, "data": {"action": "click"}},
        {"kind": "outcome_captured", "time": 0.5, "step": 2, "data": None},
        {"kind": "step_passed", "time": 0.6, "step": 2, "data": {}},
    ]
    report = build_verification_report(proj, historical)
    # Step 1 has a configured assertion but no evidence; step 2 completed with
    # no assertions only via step_passed (legacy/incomplete log).
    assert report["steps"][0]["status"] == "UNVERIFIED"
    assert report["steps"][1]["status"] == "OBSERVED"
    assert report["summary"]["status"] == "UNVERIFIED"
    json.dumps(report)


def test_missing_assertion_event_uses_recorded_summary_status():
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    events = [
        outcome_event(1, "verified", "all_assertions_passed",
                      assertions=[assertion_summary(1, 1, "passed", selector="#total")]),
    ]
    report = build_verification_report(proj, events)
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "PASS"
    assert result["raw_status"] == "passed"
    assert result["raw_reason"] is None
    assert result["actual"] is None
    assert result["evidence"]["actual_available"] is False
    assert result["evidence"]["unavailable_reason"] == "observation_unavailable"
    assert [ref["role"] for ref in result["evidence"]["event_refs"]] == ["outcome"]
    assert report["summary"]["status"] == "PASS"


def test_assertion_event_without_outcome_conclusion_keeps_recorded_verdict():
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    events = [assertion_event(1, 1, "passed", selector="#total",
                              target=descriptor("#total", visible=True))]
    report = build_verification_report(proj, events)
    step = report["steps"][0]
    assert step["status"] == "PASS"
    assert step["raw_status"] is None and step["raw_reason"] is None
    assert step["assertions"][0]["status"] == "PASS"
    assert "step 1: outcome_concluded event missing" in report["warnings"]


def test_missing_one_assertion_record_is_unverified_not_fail():
    assertions = [
        Assertion(kind="visible", selector="#saved"),
        Assertion(kind="text", selector="#message", expected="Saved"),
    ]
    proj = project(action("click", "#save", assertions),
                   semantics="text")
    events = [
        assertion_event(1, 1, "passed", selector="#saved",
                        target=descriptor("#saved", visible=True)),
        outcome_event(1, "verified", "all_assertions_passed", assertions=[
            assertion_summary(1, 1, "passed", selector="#saved")]),
    ]
    report = build_verification_report(proj, events)
    step = report["steps"][0]
    assert step["assertions"][0]["status"] == "PASS"
    assert step["assertions"][1]["status"] == "UNVERIFIED"
    assert step["assertions"][1]["reason"] == "evidence_missing"
    assert step["assertions"][1]["raw_status"] is None
    assert step["status"] == "UNVERIFIED"
    assert step["reason"] == "evidence_missing"
    assert step["raw_status"] == "verified"
    assert report["summary"]["status"] == "UNVERIFIED"
    assert report["summary"]["assertions"]["unverified"] == 1
    assert any("step-1-a2" in warning for warning in report["warnings"])


def test_unknown_raw_assertion_status_is_unverified_and_preserved():
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    event = assertion_event(1, 1, "passed", selector="#total")
    event.data["status"] = "banana"
    report = build_verification_report(proj, [event])
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["reason"] == "evidence_missing"
    assert result["raw_status"] == "banana"
    assert report["steps"][0]["status"] == "UNVERIFIED"


# ---------------------------------------------------------------------------
# Evidence gaps and observations
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("kind, semantics, reason", [
    ("text", "none", "capture_semantics_disabled"),
    ("text", "labels", "capture_semantics_disabled"),
    ("value", "none", "capture_semantics_disabled"),
    ("value", "labels", "observation_unavailable"),
])
def test_text_and_value_without_actual_evidence_return_null(kind, semantics, reason):
    expected = "6" if kind == "text" else "fifty"
    assertions = [Assertion(kind=kind, selector="#total", expected=expected)]
    proj = project(action("wait", "#total", assertions), semantics=semantics)
    target = descriptor("#total", text=None, value=None)
    events = full_events(1, "passed", kind=kind, selector="#total",
                         expected=expected, target=target,
                         actual=descriptor("#total", text=None, value=None))
    report = build_verification_report(proj, events)
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "PASS"
    assert result["actual"] is None
    assert result["evidence"]["actual_available"] is False
    assert result["evidence"]["unavailable_reason"] == reason
    assert result["evidence"]["observation_source"] is None
    assert result["evidence"]["target_present"] is True
    # Missing actual evidence alone never downgrades or fails the recorded pass.
    assert report["steps"][0]["status"] == "PASS"


def test_observation_falls_back_to_captured_after_when_event_target_missing():
    proj = project(action("wait", "#total",
                          [Assertion(kind="text", selector="#total", expected="6")]),
                   semantics="text")
    events = [
        captured_event(1, [{"index": 1, "id": "step-1-a1", "status": "passed",
                            "after": descriptor("#total", text="6")}]),
        outcome_event(1, "verified", "all_assertions_passed",
                      assertions=[assertion_summary(1, 1, "passed",
                                                    kind="text", selector="#total")]),
    ]
    report = build_verification_report(proj, events)
    result = report["steps"][0]["assertions"][0]
    assert result["actual"] == {"field": "text", "value": "6"}
    assert result["evidence"]["observation_source"] == "outcome_captured_after"
    assert result["evidence"]["actual_available"] is True


def test_not_evaluated_assertion_has_no_actual_observation():
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    events = [assertion_event(1, 1, "not_evaluated", selector="#total")]
    report = build_verification_report(proj, events)
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["actual"] is None
    assert result["evidence"]["actual_available"] is False
    assert result["evidence"]["unavailable_reason"] == "not_evaluated"


def test_report_consumes_explicit_observed_payload_for_all_fields():
    assertions = [
        Assertion(kind="visible", selector="#status"),
        Assertion(kind="hidden", selector="#old"),
        Assertion(kind="text", selector="#status", expected="Saved"),
        Assertion(kind="value", selector="#field", expected="name"),
        Assertion(kind="url", selector=None,
                  expected="https://example.test/app?token=secret"),
    ]
    proj = project(action("wait", "#status", assertions), semantics="text")
    observed = [
        {"field": "visible", "available": True, "value": True,
         "target_present": True, "source": "assertion_target",
         "unavailable_reason": None},
        {"field": "visible", "available": True, "value": False,
         "target_present": True, "source": "assertion_target",
         "unavailable_reason": None},
        {"field": "text", "available": True, "value": "Saved",
         "target_present": True, "source": "assertion_target",
         "unavailable_reason": None},
        {"field": "value", "available": False, "value": None,
         "target_present": True, "source": "assertion_target",
         "unavailable_reason": "sensitive_field"},
        {"field": "url", "available": True,
         "value": "https://user:secret@example.test/app?token=abc#frag",
         "target_present": None, "source": "assertion_url",
         "unavailable_reason": None},
    ]
    events = [
        observed_assertion_event(1, position, "passed", observed=seen,
                                 kind=assertion.kind, selector=assertion.selector,
                                 expected=assertion.expected,
                                 time=float(position))
        for position, (assertion, seen) in enumerate(zip(assertions, observed), 1)
    ]
    events.append(outcome_event(1, "verified", "all_assertions_passed", assertions=[
        assertion_summary(1, position, "passed", kind=assertion.kind,
                          selector=assertion.selector)
        for position, assertion in enumerate(assertions, 1)
    ]))
    report = build_verification_report(proj, events)
    results = report["steps"][0]["assertions"]

    assert results[0]["actual"] == {"field": "visible", "value": True}
    assert results[0]["evidence"]["observation_source"] == "assertion_target"
    assert results[1]["actual"] == {"field": "visible", "value": False}
    assert results[2]["actual"] == {"field": "text", "value": "Saved"}
    assert results[2]["evidence"]["actual_available"] is True

    assert results[3]["actual"] is None
    assert results[3]["evidence"]["actual_available"] is False
    assert results[3]["evidence"]["unavailable_reason"] == "sensitive_field"
    assert results[3]["evidence"]["observation_source"] is None

    assert results[4]["actual"] == {
        "field": "url",
        "value": "https://example.test/app?<redacted>#<redacted>",
    }
    assert results[4]["evidence"]["observation_source"] == "assertion_url"
    assert "secret" not in json.dumps(report)
    assert "token=abc" not in json.dumps(report)
    assert report["summary"]["status"] == "PASS"


@pytest.mark.parametrize("reason, present", [
    ("capture_semantics_disabled", True),
    ("target_unavailable", False),
    ("observation_error", None),
    ("sensitive_field", True),
    ("observation_unavailable", True),
    ("not_evaluated", None),
])
def test_report_consumes_explicit_unavailable_reasons(reason, present):
    proj = project(action("wait", "#total",
                          [Assertion(kind="text", selector="#total", expected="6")]),
                   semantics="none")
    raw_status = "not_evaluated" if reason == "not_evaluated" else "error"
    raw_reason = ("descriptor_unavailable" if raw_status == "not_evaluated"
                  else "target_detached")
    event = observed_assertion_event(1, 1, raw_status, kind="text", selector="#total",
                                     expected="6", reason=raw_reason, observed={
                                         "field": "text", "available": False,
                                         "value": None, "target_present": present,
                                         "source": "assertion_target",
                                         "unavailable_reason": reason,
                                     })
    report = build_verification_report(proj, [event])
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["actual"] is None
    assert result["evidence"]["actual_available"] is False
    assert result["evidence"]["unavailable_reason"] == reason
    assert result["evidence"]["target_present"] is present


def _malformed_text_observations():
    def without(payload, key):
        payload.pop(key)
        return payload

    cases = [
        ("missing_field", without(text_observed_payload(), "field")),
        ("null_field", text_observed_payload(field=None)),
        ("wrong_field", text_observed_payload(field="visible")),
        ("non_dict_string", "not-a-dict"),
        ("non_dict_list", []),
        ("non_dict_none", None),
        ("non_dict_integer", 123),
        ("missing_available", without(text_observed_payload(), "available")),
        ("non_bool_available_string", text_observed_payload(available="true")),
        ("non_bool_available_integer", text_observed_payload(available=1)),
        ("missing_target_present",
         without(text_observed_payload(), "target_present")),
        ("invalid_target_present", text_observed_payload(target_present="true")),
        ("available_with_false_target",
         text_observed_payload(target_present=False)),
        ("available_with_null_target",
         text_observed_payload(target_present=None)),
        ("available_with_missing_value",
         without(text_observed_payload(), "value")),
        ("available_with_null_value", text_observed_payload(value=None)),
        ("available_with_wrong_value_type", text_observed_payload(value=6)),
        ("available_with_bool_value", text_observed_payload(value=True)),
        ("unavailable_with_value", text_observed_payload(
            available=False, value="fabricated-secret-value",
            unavailable_reason="sensitive_field")),
        ("unavailable_with_missing_value",
         without(text_observed_payload(available=False,
                                       unavailable_reason="sensitive_field"),
                 "value")),
        ("unavailable_with_missing_reason",
         without(text_observed_payload(available=False, value=None),
                 "unavailable_reason")),
        ("unavailable_with_null_reason",
         text_observed_payload(available=False, value=None,
                               unavailable_reason=None)),
        ("unavailable_with_unknown_reason",
         text_observed_payload(available=False, value=None,
                               unavailable_reason="made_up_reason")),
    ]
    return cases


@pytest.mark.parametrize(
    "observed", [payload for _, payload in _malformed_text_observations()],
    ids=[case for case, _ in _malformed_text_observations()])
def test_malformed_explicit_observation_does_not_pass_or_fabricate(observed):
    _, report = explicit_observation_report(
        "text", "expected-text", observed)
    result = report["steps"][0]["assertions"][0]
    assert result["raw_status"] == "passed"
    assert result["status"] == "UNVERIFIED"
    assert result["reason"] == "observation_error"
    assert result["actual"] is None
    assert result["evidence"]["actual_available"] is False
    assert result["evidence"]["unavailable_reason"] == "observation_error"
    serialized = json.dumps(report)
    assert "legacy-fallback-value" not in serialized
    assert "fabricated-secret-value" not in serialized
    assert report["steps"][0]["status"] == "UNVERIFIED"
    assert report["steps"][0]["reason"] == "observation_error"
    assert report["summary"]["status"] == "UNVERIFIED"


@pytest.mark.parametrize("kind, selector, expected, field, value", [
    ("visible", "#total", None, "visible", "true"),
    ("hidden", "#old", None, "visible", 1),
    ("text", "#total", "expected-text", "text", 123),
    ("value", "#total", "expected-text", "value", True),
    ("url", None, "https://example.test/app", "url", 123),
])
def test_explicit_observation_requires_valid_value_type(
        kind, selector, expected, field, value):
    is_url = kind == "url"
    observed = {
        "field": field,
        "available": True,
        "value": value,
        "target_present": None if is_url else True,
        "source": "assertion_url" if is_url else "assertion_target",
        "unavailable_reason": None,
    }
    _, report = explicit_observation_report(
        kind, expected, observed, selector=selector)
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["reason"] == "observation_error"
    assert result["actual"] is None
    assert result["evidence"]["unavailable_reason"] == "observation_error"


@pytest.mark.parametrize("observed", [
    {"field": "url", "available": True, "value": "https://example.test/app",
     "target_present": True, "source": "assertion_url",
     "unavailable_reason": None},
    {"field": "url", "available": True, "value": "https://example.test/app",
     "source": "assertion_url", "unavailable_reason": None},
    {"field": "url", "available": False, "value": None,
     "target_present": True, "source": "assertion_url",
     "unavailable_reason": "observation_error"},
    "not-a-dict",
], ids=["target_true", "missing_target", "unavailable_target_true",
        "non_dict"])
def test_malformed_explicit_url_observation_does_not_fallback(observed):
    _, report = explicit_observation_report(
        "url", "https://example.test/app", observed, selector=None)
    result = report["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["reason"] == "observation_error"
    assert result["actual"] is None
    assert result["evidence"]["unavailable_reason"] == "observation_error"
    assert "fallback.example" not in json.dumps(result)


@pytest.mark.parametrize("reason", [
    "page_unavailable",
    "invalid_selector",
    "target_detached",
    "descriptor_unavailable",
    "capture_aborted",
    "evidence_missing",
    "unknown_reason",
])
def test_explicit_observation_rejects_legacy_and_unknown_reasons(reason):
    observed = text_observed_payload(
        available=False, value=None, unavailable_reason=reason)
    _, report = explicit_observation_report(
        "text", "expected-text", observed)
    result = report["steps"][0]["assertions"][0]
    assert result["raw_status"] == "passed"
    assert result["status"] == "UNVERIFIED"
    assert result["reason"] == "observation_error"
    assert result["actual"] is None
    assert result["evidence"]["unavailable_reason"] == "observation_error"
    assert report["summary"]["status"] == "UNVERIFIED"


@pytest.mark.parametrize("reason", [
    "invalid_selector",
    "page_unavailable",
    "descriptor_unavailable",
    "capture_aborted",
])
def test_legacy_evaluation_errors_win_over_absent_target_descriptor(reason):
    proj = project(action("wait", "#total",
                          [Assertion(kind="text", selector="#total", expected="6")]),
                   semantics="text")
    event = assertion_event(
        1, 1, "error", kind="text", selector="#total", expected="6",
        reason=reason,
        target=descriptor("#total", present=False, visible=False))
    result = build_verification_report(proj, [event])["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["actual"] is None
    assert result["evidence"]["unavailable_reason"] == "observation_error"


@pytest.mark.parametrize("raw_reason", ["target_detached", None])
def test_legacy_genuine_missing_target_stays_target_unavailable(raw_reason):
    proj = project(action("wait", "#total",
                          [Assertion(kind="text", selector="#total", expected="6")]),
                   semantics="text")
    event = assertion_event(
        1, 1, "error", kind="text", selector="#total", expected="6",
        reason="target_detached",
        target=descriptor("#total", present=False, visible=False))
    event.data["reason"] = raw_reason
    result = build_verification_report(proj, [event])["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["actual"] is None
    assert result["evidence"]["target_present"] is False
    assert result["evidence"]["unavailable_reason"] == "target_unavailable"


def test_legacy_page_unavailable_without_target_descriptor_is_observation_error():
    proj = project(action("wait", "#total",
                          [Assertion(kind="text", selector="#total", expected="6")]),
                   semantics="text")
    events = [
        Event("step_started", 0.5, 1, {"action": "wait"}),
        assertion_event(1, 1, "error", kind="text", selector="#total",
                        expected="6", reason="page_unavailable", target=None),
        Event("step_failed", 1.0, 1, {}),
    ]
    result = build_verification_report(proj, events)["steps"][0]["assertions"][0]
    assert result["status"] == "UNVERIFIED"
    assert result["actual"] is None
    assert result["evidence"]["unavailable_reason"] == "observation_error"


# ---------------------------------------------------------------------------
# URL sanitization
# ---------------------------------------------------------------------------

def test_url_sanitization_applies_to_project_expectation_actual_and_evidence():
    proj = project(
        action("navigate", None,
               [Assertion(kind="url", selector=None,
                          expected="https://user:secret@example.test/items?token=xyz#frag")]),
        url="https://user:secret@example.test/app?token=secret#frag",
    )
    events = [
        assertion_event(1, 1, "passed", kind="url", selector=None,
                        expected="https://user:secret@example.test/items?token=xyz#frag",
                        target=None),
        captured_event(1, [{"index": 1, "id": "step-1-a1", "status": "passed",
                            "kind": "url", "selector": None, "expected": None,
                            "before": None, "after": None}],
                       url_before="https://user:secret@example.test/app?token=secret#old",
                       url_after="https://user:secret@example.test/items?token=xyz#frag"),
        outcome_event(1, "verified", "all_assertions_passed", assertions=[
            assertion_summary(1, 1, "passed", kind="url", selector=None)],
            evidence={"url": {
                "before": "https://user:secret@example.test/app?token=secret#old",
                "after": "https://user:secret@example.test/items?token=xyz#frag",
            }}),
    ]
    report = build_verification_report(proj, events)
    text = json.dumps(report)
    for sensitive in ("user:secret", "token=xyz", "token=secret", "#frag", "#old"):
        assert sensitive not in text

    assert report["project"]["url"] == (
        "https://example.test/app?<redacted>#<redacted>")
    result = report["steps"][0]["assertions"][0]
    assert result["expected"] == (
        "https://example.test/items?<redacted>#<redacted>")
    assert result["actual"] == {
        "field": "url",
        "value": "https://example.test/items?<redacted>#<redacted>",
    }
    assert result["evidence"]["observation_source"] == "outcome_captured_url"
    assert report["steps"][0]["evidence"]["url"] == {
        "before": "https://example.test/app?<redacted>#<redacted>",
        "after": "https://example.test/items?<redacted>#<redacted>",
    }


def test_unreached_url_assertion_expected_is_still_sanitized():
    proj = project(action("navigate", None, [Assertion(
        kind="url", selector=None,
        expected="https://user:secret@example.test/x?token=a#b")]))
    report = build_verification_report(proj, [])
    result = report["steps"][0]["assertions"][0]
    assert result["expected"] == "https://example.test/x?<redacted>#<redacted>"
    assert "secret" not in json.dumps(report)
    assert result["actual"] is None


# ---------------------------------------------------------------------------
# Determinism, writing and immutability
# ---------------------------------------------------------------------------

def test_raw_record_input_and_event_objects_produce_identical_reports():
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    events = full_events(1, "passed", selector="#total",
                         target=descriptor("#total", visible=True))
    from_objects = build_verification_report(proj, events, source="p.yaml")
    from_raw = build_verification_report(proj, raw(events), source="p.yaml")
    assert from_objects == from_raw


def test_report_is_deterministic_json_native_and_writeable(tmp_path):
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    events = full_events(1, "passed", selector="#total",
                         target=descriptor("#total", visible=True))
    first = build_verification_report(proj, events, source="a/b.yaml")
    second = build_verification_report(proj, events, source="a/b.yaml")
    assert first == second
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert json.loads(json.dumps(first)) == first

    destination = tmp_path / "nested" / "deep" / "verification-report.json"
    written = write_verification_report(first, destination)
    assert written == destination
    assert destination.exists()
    expected_text = json.dumps(first, indent=2, ensure_ascii=False) + "\n"
    assert destination.read_text(encoding="utf-8") == expected_text
    assert "\n  " in destination.read_text(encoding="utf-8")
    assert json.loads(destination.read_text(encoding="utf-8")) == first


def test_building_and_writing_never_mutates_project_or_events(tmp_path):
    proj = project(action("wait", "#total",
                          [Assertion(kind="visible", selector="#total")]))
    proj_before = proj.model_copy(deep=True)
    events = full_events(1, "passed", selector="#total",
                         target=descriptor("#total", visible=True),
                         contradictions=[],
                         keyframe="keyframes/step-01.png")
    events_before = copy.deepcopy(events)
    report = build_verification_report(proj, events, source="x.yaml")
    assert proj == proj_before
    assert proj.model_dump() == proj_before.model_dump()
    assert events == events_before

    # Mutating the report must not reach back into the source events/project.
    report["steps"][0]["evidence"]["contradictions"].append({"tampered": True})
    report["steps"][0]["evidence"]["event_refs"].clear()
    report["steps"][0]["assertions"][0]["actual"]["value"] = "tampered"
    assert events == events_before
    assert proj == proj_before


# ---------------------------------------------------------------------------
# Import independence
# ---------------------------------------------------------------------------

def test_importing_verification_does_not_import_browser_or_render_layers():
    code = (
        "import sys\n"
        "import vouchreel.verification\n"
        "banned = ('playwright', 'vouchreel.browser', 'vouchreel.render',\n"
        "          'vouchreel.audio', 'vouchreel.camera', 'vouchreel.annotations',\n"
        "          'ffmpeg', 'imageio_ffmpeg')\n"
        "loaded = []\n"
        "for name in sys.modules:\n"
        "    for prefix in banned:\n"
        "        if name == prefix or name.startswith(prefix + '.'):\n"
        "            loaded.append(name)\n"
        "            break\n"
        "assert not loaded, loaded\n"
    )
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_report_statuses_vocabulary_is_exported():
    assert set(REPORT_STATUSES) == {
        "PASS", "FAIL", "UNVERIFIED", "OBSERVED", "NOT_ASSERTED"}
