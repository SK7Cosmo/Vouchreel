"""Browser-independent verification report builder.

This module turns an authored :class:`~vouchreel.config.Project` and the
structured events recorded for it into a deterministic verification report.
It is reporting only: it never executes a browser, never evaluates an
assertion, never renders video and never changes the project or its events.

The report maps the existing assertion and outcome vocabularies onto
report-level statuses (``PASS``, ``FAIL``, ``UNVERIFIED``, ``OBSERVED`` and
``NOT_ASSERTED``) without altering the raw ``outcome_concluded`` payloads.
Expectations and privacy sanitization follow the capture layer's documented
rules; actual observations are only reported when already present in the
event log.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .config import Project
from .outcomes import (
    ASSERTION_STATUSES,
    assertion_id,
    contradictions_from,
    outcomes_from,
)

SCHEMA_VERSION = 1
REPORT_STATUSES = ("PASS", "FAIL", "UNVERIFIED", "OBSERVED", "NOT_ASSERTED")

# Assertion statuses carried by the existing event kinds. The payload's
# ``status`` field wins when present; this mapping is only a fallback for
# incomplete or historical events.
_ASSERTION_EVENT_STATUS = {
    "assertion_passed": "passed",
    "assertion_failed": "failed",
    "assertion_error": "error",
    "assertion_not_evaluated": "not_evaluated",
}

# Keep URL sanitization aligned with the capture layer's documented policy.
# This module does not import browser.py because importing that module loads
# Playwright, which a pure verification report must not require.
_URL_REDACTION = "<redacted>"
_OPAQUE_SCHEMES = {"data", "javascript", "vbscript", "mailto", "tel", "sms"}

# Closed observation-gap reasons carried by explicit assertion event
# ``observed`` payloads.
_OBSERVATION_UNAVAILABLE_REASONS = {
    "capture_semantics_disabled",
    "sensitive_field",
    "target_unavailable",
    "observation_error",
    "observation_unavailable",
    "not_evaluated",
}

# Raw assertion evaluation-error reasons from historical events. These are
# separate from explicit observation reasons and map to observation_error.
_LEGACY_EVALUATION_ERROR_REASONS = {
    "invalid_selector",
    "page_unavailable",
    "descriptor_unavailable",
    "capture_aborted",
}

_EVENT_OBSERVED_MISSING = object()


def _sanitize_malformed_url(value: str) -> str:
    base, query_mark, _ = value.partition("?")
    base, fragment_mark, _ = base.partition("#")
    scheme, separator, rest = base.partition("://")
    if separator:
        authority, slash, tail = rest.partition("/")
        authority = authority.rsplit("@", 1)[-1]
        base = f"{scheme}://{authority}{slash}{tail}"
    if query_mark:
        base += f"?{_URL_REDACTION}"
    if fragment_mark:
        base += f"#{_URL_REDACTION}"
    return base


def _sanitize_url(url) -> str | None:
    """Keep origin and path; redact query, fragment and credentials."""
    if url is None:
        return None
    if not isinstance(url, str):
        url = str(url)
    value = url.strip()
    if not value:
        return value
    try:
        parts = urlsplit(value)
    except ValueError:
        return _sanitize_malformed_url(value)
    if parts.scheme.lower() in _OPAQUE_SCHEMES:
        return f"{parts.scheme}:{_URL_REDACTION}"
    try:
        return urlunsplit((
            parts.scheme,
            parts.netloc.rsplit("@", 1)[-1],
            parts.path,
            _URL_REDACTION if parts.query else "",
            _URL_REDACTION if parts.fragment else "",
        ))
    except ValueError:
        return _sanitize_malformed_url(value)


def _project_hash(project: Project) -> str:
    """Stable SHA-256 over a canonical JSON serialization of the project."""
    canonical = json.dumps(
        project.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _canonical(value) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        default=str,
    )


def _raw_data(event):
    if isinstance(event, dict):
        return event.get("data")
    return getattr(event, "data", None)


def _event_parts(event):
    """Extract ``kind, time, step, data`` from Event objects or raw records."""
    if isinstance(event, dict):
        kind = event.get("kind")
        moment = event.get("time")
        step = event.get("step")
        data = event.get("data")
    else:
        kind = getattr(event, "kind", None)
        moment = getattr(event, "time", None)
        step = getattr(event, "step", None)
        data = getattr(event, "data", None)
    if not isinstance(data, dict):
        data = {}
    return kind, moment, step, data


def _step_number(first, second=None) -> int | None:
    for value in (first, second):
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def _event_ref(index: int, kind, moment, step, role: str) -> dict:
    return {
        "event_index": index,
        "kind": kind if isinstance(kind, str) else None,
        "time": moment if isinstance(moment, (int, float))
        and not isinstance(moment, bool) else None,
        "step": step if isinstance(step, int) and not isinstance(step, bool) else None,
        "role": role,
    }


def _bounded_execution_error(data: dict | None) -> dict | None:
    if not isinstance(data, dict):
        return None
    raw = data.get("error")
    if not isinstance(raw, dict):
        return None
    category = raw.get("category")
    reason = raw.get("reason")
    return {
        "category": category if isinstance(category, str) else None,
        "reason": reason if isinstance(reason, str) else None,
    }


def _empty_slot() -> dict:
    return {
        "refs": [],
        "assertion_events": [],
        "captured": [],
        "outcomes": [],
        "step_started": False,
        "step_passed": False,
        "step_failed": False,
    }


def _slot(slots: dict, step: int) -> dict:
    if step not in slots:
        slots[step] = _empty_slot()
    return slots[step]


def _sorted_refs(refs: list[dict]) -> list[dict]:
    seen = set()
    ordered = []
    for ref in sorted(refs, key=lambda item: (item["event_index"], item["role"])):
        key = (ref["event_index"], ref["role"])
        if key in seen:
            continue
        seen.add(key)
        ordered.append(dict(ref))
    return ordered


def _match_assertion_events(entries: list[dict], aid: str, assertion,
                            position: int, used: set[int]) -> list[dict]:
    matches = [entry for entry in entries if entry["id"] == aid]
    if matches:
        return matches
    # Historical logs may omit the assertion id. Match an unused id-less event
    # only when its payload identifies the same kind and selector.
    for entry in entries:
        if entry["id"] is not None:
            continue
        event_index = entry["ref"]["event_index"]
        if event_index in used:
            continue
        payload = entry["data"].get("assertion")
        if (isinstance(payload, dict) and payload.get("kind") == assertion.kind
                and payload.get("selector") == assertion.selector):
            used.add(event_index)
            return [entry]
    return []


def _match_summary_entry(entries, aid: str, position: int) -> dict | None:
    if not isinstance(entries, list):
        return None
    records = [entry for entry in entries if isinstance(entry, dict)]
    for entry in records:
        if entry.get("id") == aid:
            return entry
    for entry in records:
        if entry.get("index") == position:
            return entry
    return None


def _raw_outcome_reason(outcome) -> str | None:
    if not isinstance(outcome, dict):
        return None
    reason = outcome.get("reason")
    return reason if isinstance(reason, str) else None


def _keyframe(raw_outcome) -> str | None:
    if not isinstance(raw_outcome, dict):
        return None
    evidence = raw_outcome.get("evidence")
    if not isinstance(evidence, dict):
        return None
    keyframe = evidence.get("keyframe")
    return keyframe if isinstance(keyframe, str) else None


def _url_value(value) -> str | None:
    if value is None or not isinstance(value, str):
        return None
    return _sanitize_url(value)


def _url_pair(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    return {
        "before": _url_value(value.get("before")),
        "after": _url_value(value.get("after")),
    }


def _after_snapshot(captured_data: dict | None) -> dict | None:
    if not isinstance(captured_data, dict):
        return None
    target_container = captured_data.get("target")
    target = (target_container.get("after")
              if isinstance(target_container, dict) else None)
    assertions = []
    entries = captured_data.get("assertions")
    if isinstance(entries, list):
        for entry in entries:
            assertions.append(entry.get("after") if isinstance(entry, dict) else None)
    return {"target": target, "assertions": assertions}


def _unavailable_reason(kind: str, raw_status, raw_reason: str | None,
                        project: Project, target_present: bool | None) -> str:
    if raw_status is None or raw_status not in ASSERTION_STATUSES:
        return "evidence_missing"
    if raw_status == "not_evaluated":
        return "not_evaluated"
    if raw_reason in _LEGACY_EVALUATION_ERROR_REASONS:
        return "observation_error"
    if target_present is False or raw_reason == "target_detached":
        return "target_unavailable"
    if kind == "text" and project.capture.semantics != "text":
        return "capture_semantics_disabled"
    if kind == "value" and project.capture.semantics == "none":
        return "capture_semantics_disabled"
    return "observation_unavailable"


def _event_observed(event_data: dict | None) -> tuple[bool, object]:
    if not isinstance(event_data, dict) or "observed" not in event_data:
        return False, None
    return True, event_data.get("observed")


def _descriptor_present(event_data: dict | None,
                        captured_entry: dict | None) -> bool | None:
    candidates = []
    if isinstance(event_data, dict):
        target = event_data.get("target")
        if isinstance(target, dict):
            candidates.append(target)
    if isinstance(captured_entry, dict):
        after = captured_entry.get("after")
        if isinstance(after, dict):
            candidates.append(after)
    for descriptor in candidates:
        present = descriptor.get("present")
        if isinstance(present, bool):
            return present
    return None


def _malformed_observation(target_present: bool | None = None):
    return None, None, "observation_error", target_present, True


def _observation_from_observed(observed, field: str):
    """Validate one explicit ``observed`` payload.

    Returns ``(actual, source, unavailable_reason, target_present, malformed)``.
    Explicit payloads are authoritative: malformed data never falls back to
    legacy descriptor evidence and is always reported as ``observation_error``.
    """
    if not isinstance(observed, dict):
        return _malformed_observation()
    if observed.get("field", _EVENT_OBSERVED_MISSING) != field:
        return _malformed_observation()
    available = observed.get("available", _EVENT_OBSERVED_MISSING)
    if not isinstance(available, bool):
        return _malformed_observation()

    raw_present = observed.get("target_present", _EVENT_OBSERVED_MISSING)
    if field == "url":
        if raw_present is not None:
            return _malformed_observation()
        target_present = None
    else:
        if not (isinstance(raw_present, bool) or raw_present is None):
            return _malformed_observation()
        target_present = raw_present

    raw_source = observed.get("source")
    source = raw_source if isinstance(raw_source, str) and raw_source else None

    if available:
        if field == "url":
            if raw_present is not None:
                return _malformed_observation()
        elif target_present is not True:
            return _malformed_observation(target_present)
        value = observed.get("value", _EVENT_OBSERVED_MISSING)
        if field == "visible":
            if not isinstance(value, bool):
                return _malformed_observation(target_present)
            return ({"field": "visible", "value": value},
                    source, None, target_present, False)
        if field in ("text", "value") and isinstance(value, str):
            return ({"field": field, "value": copy.deepcopy(value)},
                    source, None, target_present, False)
        if field == "url" and isinstance(value, str):
            return ({"field": "url", "value": _sanitize_url(value)},
                    source, None, target_present, False)
        return _malformed_observation(target_present)

    if observed.get("value", _EVENT_OBSERVED_MISSING) is not None:
        return _malformed_observation(target_present)
    raw_reason = observed.get("unavailable_reason", _EVENT_OBSERVED_MISSING)
    if (isinstance(raw_reason, str)
            and raw_reason in _OBSERVATION_UNAVAILABLE_REASONS):
        return None, None, raw_reason, target_present, False
    return _malformed_observation(target_present)


def _actual_observation(kind: str, project: Project, event_data: dict | None,
                        captured_entry: dict | None,
                        captured_data: dict | None,
                        raw_outcome: dict | None,
                        raw_status, raw_reason: str | None):
    """Return ``(actual, source, unavailable_reason, target_present, malformed)``.

    Only observations already present in the recorded events are returned;
    nothing is inferred from the project's expected value. Explicit additive
    ``observed`` payloads are authoritative; logs without them fall back to
    the original descriptor/outcome-capture derivation.
    """
    field = "visible" if kind in ("visible", "hidden") else kind
    has_observed, observed = _event_observed(event_data)
    if has_observed:
        return _observation_from_observed(observed, field)

    if kind == "url":
        source = None
        actual_url = None
        if isinstance(captured_data, dict):
            url_obj = captured_data.get("url")
            if isinstance(url_obj, dict) and isinstance(url_obj.get("after"), str):
                actual_url = url_obj["after"]
                source = "outcome_captured_url"
        if actual_url is None and isinstance(raw_outcome, dict):
            evidence = raw_outcome.get("evidence")
            if isinstance(evidence, dict):
                url_obj = evidence.get("url")
                if isinstance(url_obj, dict) and isinstance(url_obj.get("after"), str):
                    actual_url = url_obj["after"]
                    source = "outcome_evidence_url"
        if actual_url is not None:
            return ({"field": "url", "value": _sanitize_url(actual_url)},
                    source, None, None, False)
        if raw_status is None or raw_status not in ASSERTION_STATUSES:
            reason = "evidence_missing"
        elif raw_status == "not_evaluated":
            reason = "not_evaluated"
        elif raw_reason in _LEGACY_EVALUATION_ERROR_REASONS:
            reason = "observation_error"
        else:
            reason = "observation_unavailable"
        return None, None, reason, None, False

    candidates = []
    if isinstance(event_data, dict):
        target = event_data.get("target")
        if isinstance(target, dict):
            candidates.append(("assertion_target", target))
    if isinstance(captured_entry, dict):
        after = captured_entry.get("after")
        if isinstance(after, dict):
            candidates.append(("outcome_captured_after", after))

    target_present = None
    for source, descriptor in candidates:
        present = descriptor.get("present")
        if target_present is None and isinstance(present, bool):
            target_present = present
        if field not in descriptor:
            continue
        value = descriptor.get(field)
        if field == "visible":
            if isinstance(value, bool):
                return ({"field": "visible", "value": value},
                        source, None, target_present, False)
        elif value is not None:
            return ({"field": field, "value": copy.deepcopy(value)},
                    source, None, target_present, False)

    reason = _unavailable_reason(kind, raw_status, raw_reason, project, target_present)
    return None, None, reason, target_present, False


def build_verification_report(project: Project, events, *, source=None) -> dict:
    """Build a deterministic, JSON-native verification report.

    ``events`` may contain :class:`~vouchreel.events.Event` objects or raw
    JSONL-shaped dictionaries. Neither the project nor the events are mutated.
    """
    event_list = list(events)
    conclusions = outcomes_from(event_list)

    slots: dict[int, dict] = {}
    capture_meta = None
    capture_complete = False
    conclusion_cursor = 0
    step_failures = []

    for index, event in enumerate(event_list):
        kind, moment, envelope_step, data = _event_parts(event)
        data_present = isinstance(_raw_data(event), dict)
        if kind == "capture_meta":
            if capture_meta is None and data_present:
                capture_meta = copy.deepcopy(data)
        elif kind == "capture_complete":
            capture_complete = True
        elif kind == "outcome_concluded":
            if data_present:
                payload = (conclusions[conclusion_cursor]
                           if conclusion_cursor < len(conclusions)
                           else copy.deepcopy(data))
                conclusion_cursor += 1
                step = _step_number(payload.get("step"), envelope_step)
                if step is not None:
                    ref = _event_ref(index, kind, moment, step, "outcome")
                    slot = _slot(slots, step)
                    slot["outcomes"].append({"payload": payload, "ref": ref})
                    slot["refs"].append(ref)
        elif kind in _ASSERTION_EVENT_STATUS:
            step = _step_number(envelope_step, data.get("step"))
            if step is not None:
                status = data.get("status")
                if status is None:
                    status = _ASSERTION_EVENT_STATUS[kind]
                event_id = data.get("id")
                entry = {
                    "ref": _event_ref(index, kind, moment, step, "assertion"),
                    "data": data,
                    "id": event_id if isinstance(event_id, str) else None,
                    "status": status,
                }
                slot = _slot(slots, step)
                slot["assertion_events"].append(entry)
                slot["refs"].append(entry["ref"])
        elif kind == "outcome_captured":
            step = _step_number(envelope_step, data.get("step"))
            if step is not None and data_present:
                ref = _event_ref(index, kind, moment, step, "observation")
                slot = _slot(slots, step)
                slot["captured"].append({"data": data, "ref": ref})
                slot["refs"].append(ref)
        elif kind in ("step_started", "step_passed", "step_failed"):
            step = _step_number(envelope_step, data.get("step"))
            if step is not None:
                ref = _event_ref(index, kind, moment, step, kind)
                slot = _slot(slots, step)
                slot["refs"].append(ref)
                if kind == "step_started":
                    slot["step_started"] = True
                elif kind == "step_passed":
                    slot["step_passed"] = True
                else:
                    slot["step_failed"] = True
            if kind == "step_failed":
                step_failures.append({
                    "event_index": index,
                    "step": step,
                    "error": _bounded_execution_error(data),
                })

    warnings: list[str] = []
    if not event_list:
        warnings.append("no events recorded")

    execution = {"stopped": False, "step": None, "error": None}
    if (not capture_complete and step_failures
            and step_failures[-1]["event_index"] == len(event_list) - 1):
        last_failure = step_failures[-1]
        execution = {
            "stopped": True,
            "step": last_failure["step"],
            "error": last_failure["error"],
        }
        where = (f" at step {last_failure['step']}"
                 if last_failure["step"] is not None else "")
        detail = ""
        if isinstance(last_failure["error"], dict):
            detail = (
                f" ({last_failure['error'].get('category') or 'unknown'}/"
                f"{last_failure['error'].get('reason') or 'unknown'})"
            )
        warnings.append(f"execution stopped{where}{detail}")

    report_steps = []
    step_counts = {"total": 0, "passed": 0, "failed": 0,
                   "unverified": 0, "observed": 0}
    assertion_counts = {"total": 0, "passed": 0, "failed": 0, "unverified": 0}

    for step_index, action in enumerate(project.workflow, 1):
        slot = slots.get(step_index, _empty_slot())
        raw_outcome = slot["outcomes"][-1]["payload"] if slot["outcomes"] else None
        outcome_ref = slot["outcomes"][-1]["ref"] if slot["outcomes"] else None
        captured_entry = slot["captured"][-1] if slot["captured"] else None
        captured_data = captured_entry["data"] if captured_entry else None
        captured_ref = captured_entry["ref"] if captured_entry else None
        keyframe = _keyframe(raw_outcome)

        raw_outcome_status_raw = (raw_outcome.get("status")
                                  if isinstance(raw_outcome, dict) else None)
        raw_outcome_status = (raw_outcome_status_raw
                              if isinstance(raw_outcome_status_raw, str) else None)
        raw_outcome_reason = _raw_outcome_reason(raw_outcome)

        if raw_outcome is None:
            warnings.append(f"step {step_index}: outcome_concluded event missing")

        summary_assertions = (raw_outcome.get("assertions")
                              if isinstance(raw_outcome, dict) else None)
        captured_assertions = (captured_data.get("assertions")
                               if isinstance(captured_data, dict) else None)

        raw_infos = []
        used_event_indexes: set[int] = set()
        for position, assertion in enumerate(action.assertions, 1):
            aid = assertion_id(step_index, position)
            matched_events = _match_assertion_events(
                slot["assertion_events"], aid, assertion, position,
                used_event_indexes,
            )
            event_entry = matched_events[-1] if matched_events else None
            event_data = event_entry["data"] if event_entry else None
            summary_entry = _match_summary_entry(summary_assertions, aid, position)
            captured_assertion = _match_summary_entry(
                captured_assertions, aid, position)

            raw_status = None
            if event_entry is not None:
                raw_status = event_entry["status"]
            if raw_status is None and summary_entry is not None:
                raw_status = summary_entry.get("status")
            if raw_status is None and captured_assertion is not None:
                raw_status = captured_assertion.get("status")

            raw_reason = None
            if isinstance(event_data, dict):
                reason = event_data.get("reason")
                raw_reason = reason if isinstance(reason, str) else None

            duration = None
            if isinstance(event_data, dict):
                value = event_data.get("duration_ms")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    duration = value

            if raw_status is None:
                warnings.append(
                    f"step {step_index} assertion {aid}: assertion evidence missing")
            raw_infos.append({
                "id": aid,
                "index": position,
                "assertion": assertion,
                "events": matched_events,
                "event_data": event_data,
                "captured_entry": captured_assertion,
                "raw_status": raw_status,
                "raw_reason": raw_reason,
                "duration_ms": duration,
            })

        # Contradictions: recorded contradictions are authoritative. When an
        # after-state snapshot is available, also reuse the outcome domain's
        # deterministic detector so historical logs without a recorded list
        # still surface direct conflicts. Missing evidence never adds one.
        recorded_contradictions = []
        if isinstance(raw_outcome, dict) and isinstance(
                raw_outcome.get("contradictions"), list):
            recorded_contradictions = [
                copy.deepcopy(entry)
                for entry in raw_outcome["contradictions"]
                if isinstance(entry, dict)
            ]
        derived_contradictions = []
        after_snapshot = _after_snapshot(captured_data)
        if after_snapshot is not None:
            raw_records = [
                {"id": info["id"], "status": info["raw_status"],
                 "kind": info["assertion"].kind,
                 "selector": info["assertion"].selector}
                for info in raw_infos
                if info["raw_status"] in ASSERTION_STATUSES
            ]
            if raw_records:
                derived_contradictions = contradictions_from(
                    raw_records, after=after_snapshot)
        contradictions = list(recorded_contradictions)
        seen_contradictions = {_canonical(entry) for entry in contradictions}
        for entry in derived_contradictions:
            key = _canonical(entry)
            if key not in seen_contradictions:
                seen_contradictions.add(key)
                contradictions.append(copy.deepcopy(entry))

        assertion_results = []
        for info in raw_infos:
            assertion = info["assertion"]
            raw_status = info["raw_status"]
            raw_reason = info["raw_reason"]
            contradicted = any(
                isinstance(entry, dict)
                and entry.get("selector") == assertion.selector
                and entry.get("kind") == assertion.kind
                for entry in contradictions
            )

            (actual, observation_source, unavailable, target_present,
             malformed_observation) = _actual_observation(
                assertion.kind, project, info["event_data"],
                info["captured_entry"], captured_data, raw_outcome,
                raw_status, raw_reason,
            )

            if raw_status == "passed":
                if contradicted:
                    report_status, report_reason = "FAIL", "contradiction"
                elif malformed_observation:
                    report_status, report_reason = "UNVERIFIED", "observation_error"
                else:
                    report_status, report_reason = "PASS", "expectation_met"
            elif raw_status == "failed":
                report_status, report_reason = "FAIL", "expectation_not_met"
            elif raw_status == "error":
                report_status, report_reason = "UNVERIFIED", "evaluation_error"
            elif raw_status == "not_evaluated":
                report_status, report_reason = "UNVERIFIED", "not_evaluated"
            else:
                report_status, report_reason = "UNVERIFIED", "evidence_missing"

            refs = [entry["ref"] for entry in info["events"]]
            if captured_ref is not None:
                refs.append(captured_ref)
            if outcome_ref is not None:
                refs.append(outcome_ref)

            expected = (_sanitize_url(assertion.expected)
                        if assertion.kind == "url" else assertion.expected)
            assertion_results.append({
                "id": info["id"],
                "index": info["index"],
                "kind": assertion.kind,
                "selector": assertion.selector,
                "expected": expected,
                "status": report_status,
                "reason": report_reason,
                "raw_status": raw_status if isinstance(raw_status, str) else None,
                "raw_reason": raw_reason,
                "duration_ms": info["duration_ms"],
                "actual": actual,
                "evidence": {
                    "actual_available": actual is not None,
                    "unavailable_reason": unavailable,
                    "observation_source": observation_source,
                    "target_present": target_present,
                    "outcome_id": f"step-{step_index}",
                    "keyframe": keyframe,
                    "event_refs": _sorted_refs(refs),
                },
            })

        for result in assertion_results:
            assertion_counts["total"] += 1
            if result["status"] == "PASS":
                assertion_counts["passed"] += 1
            elif result["status"] == "FAIL":
                assertion_counts["failed"] += 1
            else:
                assertion_counts["unverified"] += 1

        has_assertions = bool(assertion_results)
        failed = (
            any(result["status"] == "FAIL" for result in assertion_results)
            or raw_outcome_status == "failed"
            or bool(contradictions)
        )
        unverified = (
            any(result["status"] == "UNVERIFIED" for result in assertion_results)
            or raw_outcome_status == "inconclusive"
            or (has_assertions and raw_outcome_status == "observed")
            or (has_assertions and raw_outcome_status not in (None, "verified"))
            or (not has_assertions and raw_outcome_status == "verified")
            or (not has_assertions and raw_outcome is not None
                and raw_outcome_status not in ("observed", "inconclusive", "failed"))
            or (not has_assertions and raw_outcome is None
                and not slot["step_passed"])
        )

        if failed:
            status = "FAIL"
        elif unverified:
            status = "UNVERIFIED"
        elif has_assertions:
            status = "PASS" if raw_outcome_status in (None, "verified") else "UNVERIFIED"
        else:
            status = "OBSERVED"

        activity = bool(slot["refs"])
        if status == "FAIL":
            if (any(result["reason"] == "expectation_not_met"
                    for result in assertion_results)
                    or raw_outcome_status == "failed"):
                reason = "assertion_failed"
            elif (any(result["reason"] == "contradiction"
                      for result in assertion_results)
                  or contradictions):
                reason = "contradiction"
            else:
                reason = "assertion_failed"
        elif status == "UNVERIFIED":
            if not activity:
                reason = "step_not_run"
            elif raw_outcome_status == "inconclusive" and raw_outcome_reason:
                reason = raw_outcome_reason
            elif any(result["reason"] == "evaluation_error"
                     for result in assertion_results):
                reason = "assertion_error"
            elif any(result["reason"] == "not_evaluated"
                     for result in assertion_results):
                reason = "assertion_not_evaluated"
            elif any(result["reason"] == "observation_error"
                     for result in assertion_results):
                reason = "observation_error"
            elif not has_assertions and raw_outcome is None and slot["step_started"]:
                reason = "step_incomplete"
            else:
                reason = "evidence_missing"
        elif status == "PASS":
            reason = "all_assertions_passed"
        else:
            reason = "no_assertions"

        step_urls = None
        if isinstance(captured_data, dict):
            step_urls = _url_pair(captured_data.get("url"))
        if step_urls is None and isinstance(raw_outcome, dict):
            raw_evidence = raw_outcome.get("evidence")
            if isinstance(raw_evidence, dict):
                step_urls = _url_pair(raw_evidence.get("url"))

        raw_unverified_changes = []
        raw_warnings = []
        stability = None
        if isinstance(raw_outcome, dict):
            if isinstance(raw_outcome.get("unverified_changes"), list):
                raw_unverified_changes = copy.deepcopy(
                    raw_outcome["unverified_changes"])
            if isinstance(raw_outcome.get("warnings"), list):
                raw_warnings = copy.deepcopy(raw_outcome["warnings"])
                for warning in raw_warnings:
                    text = warning if isinstance(warning, str) else _canonical(warning)
                    warnings.append(f"step {step_index}: {text}")
            if isinstance(raw_outcome.get("stability"), dict):
                stability = copy.deepcopy(raw_outcome["stability"])

        report_steps.append({
            "step": step_index,
            "action": action.action,
            "status": status,
            "reason": reason,
            "raw_status": raw_outcome_status,
            "raw_reason": raw_outcome_reason,
            "assertions": assertion_results,
            "evidence": {
                "outcome_id": f"step-{step_index}",
                "contradictions": copy.deepcopy(contradictions),
                "unverified_changes": raw_unverified_changes,
                "warnings": raw_warnings,
                "stability": stability,
                "url": step_urls,
                "keyframe": keyframe,
                "event_refs": _sorted_refs(slot["refs"]),
            },
        })

        step_counts["total"] += 1
        if status == "PASS":
            step_counts["passed"] += 1
        elif status == "FAIL":
            step_counts["failed"] += 1
        elif status == "UNVERIFIED":
            step_counts["unverified"] += 1
        else:
            step_counts["observed"] += 1

    total_assertions = assertion_counts["total"]
    if step_counts["failed"]:
        overall_status, overall_reason = "FAIL", "one_or_more_steps_failed"
    elif step_counts["unverified"]:
        overall_status, overall_reason = "UNVERIFIED", "one_or_more_steps_unverified"
    elif total_assertions == 0:
        overall_status, overall_reason = "NOT_ASSERTED", "no_assertions"
    elif step_counts["passed"]:
        overall_status, overall_reason = "PASS", "all_steps_passed"
    else:
        overall_status, overall_reason = "UNVERIFIED", "one_or_more_steps_unverified"

    return {
        "schema": SCHEMA_VERSION,
        "project": {
            "source": str(source) if source is not None else None,
            "url": _sanitize_url(project.url),
            "sha256": _project_hash(project),
        },
        "events": {
            "count": len(event_list),
            "capture_complete": capture_complete,
            "capture_meta": capture_meta,
        },
        "execution": execution,
        "summary": {
            "status": overall_status,
            "reason": overall_reason,
            "has_assertions": total_assertions > 0,
            "steps": step_counts,
            "assertions": assertion_counts,
        },
        "steps": report_steps,
        "warnings": warnings,
    }


def write_verification_report(report: dict, path) -> Path:
    """Write a verification report as deterministic, indented JSON."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return destination
