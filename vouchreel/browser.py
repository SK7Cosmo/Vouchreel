from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

from playwright.sync_api import expect, sync_playwright

from . import __version__
from .config import Action, Assertion, Project
from .effects import DOMEffects
from .events import Event, EventLog, SCHEMA_VERSION
from .interfaces import (
    BrowserEffects,
    CaptureResult,
    VerificationResult,
)
from .outcomes import (
    assertion_result, assertion_status, conclusion, contradictions_from,
)

# Semantic capture is bounded and best effort. These are privacy policy,
# not user configuration, so they stay constants.
DESCRIBE_TIMEOUT_MS = 500
FORM_CONTROLS = {"input", "select", "textarea"}
SECRET_AUTOCOMPLETE = {
    "one-time-code", "cc-number", "cc-csc", "cc-exp", "cc-exp-month", "cc-exp-year",
}

# URL policy for everything written to the event log. Query, fragment and
# user-info are dropped; origin and path are kept for usefulness.
URL_REDACTION = "<redacted>"
OPAQUE_SCHEMES = {"data", "javascript", "vbscript", "mailto", "tel", "sms"}
URL_IN_TEXT = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s'\"<>]+")


def launch(playwright, project: Project):
    options = {"headless": project.headless}
    if project.browser_channel:
        options["channel"] = project.browser_channel
    return playwright.chromium.launch(**options)


def viewport(project: Project) -> dict:
    return {"width": project.viewport_width, "height": project.viewport_height}


def check_assertion(page, assertion: Assertion, timeout: int) -> None:
    if assertion.kind == "url":
        expect(page).to_have_url(assertion.expected, timeout=timeout)
        return
    target = expect(page.locator(assertion.selector))
    match assertion.kind:
        case "visible":
            target.to_be_visible(timeout=timeout)
        case "hidden":
            target.to_be_hidden(timeout=timeout)
        case "text":
            target.to_contain_text(assertion.expected, timeout=timeout)
        case "value":
            target.to_have_value(assertion.expected, timeout=timeout)


# Event kinds for the four assertion statuses.
ASSERTION_EVENT_KINDS = {
    "passed": "assertion_passed",
    "failed": "assertion_failed",
    "error": "assertion_error",
    "not_evaluated": "assertion_not_evaluated",
}


def page_available(page) -> bool:
    """Whether the page still refers to a live target."""
    check = getattr(page, "is_closed", None)
    if check is None:
        return True
    try:
        return not check()
    except Exception:
        return False


def pre_resolve_selector(page, selector) -> str | None:
    """Pre-resolve an assertion selector.

    Returns None when the selector is usable and resolves to at least one
    target; otherwise the closed assertion reason. Classification uses
    observable facts only: never the exception message.
    """
    if not page_available(page):
        return "page_unavailable"
    try:
        count = page.locator(selector).count()
    except Exception:
        return "invalid_selector"
    if count == 0:
        return "target_detached"
    return None


def classify_assertion_error(page, assertion) -> str:
    """Classify a non-expectation evaluation error from observable facts."""
    if not page_available(page):
        return "page_unavailable"
    if assertion.selector is not None:
        problem = pre_resolve_selector(page, assertion.selector)
        if problem is not None:
            return problem
    return "descriptor_unavailable"


def evaluate_assertion(page, assertion: Assertion, index: int, position: int,
                       timeout: int) -> tuple[dict, Exception | None]:
    """Evaluate one assertion.

    Returns the semantic result record and the original exception when the
    assertion did not pass. Playwright expectation failures (including
    timeouts) mean the expectation was not met within the window, so they
    are ``failed``, never ``error``.
    """
    started = time.perf_counter()
    problem = None if assertion.selector is None else pre_resolve_selector(
        page, assertion.selector)
    error = None
    status = "passed"
    reason = "expectation_met"
    try:
        check_assertion(page, assertion, timeout)
    except AssertionError as exc:
        error = exc
        if problem is not None:
            status, reason = "error", problem
        else:
            status, reason = "failed", "expectation_not_met"
    except TimeoutError as exc:
        error = exc
        if problem is not None:
            status, reason = "error", problem
        else:
            status, reason = "failed", "expectation_not_met"
    except Exception as exc:
        error = exc
        if problem is not None:
            status, reason = "error", problem
        else:
            reason = classify_assertion_error(page, assertion)
            status = assertion_status(reason)
    if problem is not None and status == "passed":
        # The pre-resolved facts win: an unusable selector or a missing
        # target is an evaluation error, never a pass.
        status, reason = "error", problem
        if error is None:
            error = RuntimeError(f"assertion could not be evaluated: {problem}")
    duration_ms = max(0.0, round((time.perf_counter() - started) * 1000, 3))
    record = assertion_result(index, position, status, kind=assertion.kind,
                              selector=assertion.selector, reason=reason,
                              duration_ms=duration_ms)
    return record, error


def framing(page, box: dict | None, context_selector: str = "dialog:modal") -> dict | None:
    """Union a target with the application context so the camera keeps it in view."""
    if box is None:
        return None
    context = page.locator(context_selector)
    if context.count() == 0:
        return None
    layer = context.first.bounding_box()
    if layer is None:
        return None
    x0 = min(box["x"], layer["x"])
    y0 = min(box["y"], layer["y"])
    x1 = max(box["x"] + box["width"], layer["x"] + layer["width"])
    y1 = max(box["y"] + box["height"], layer["y"] + layer["height"])
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def _sanitize_malformed_url(value: str) -> str:
    """Best-effort policy for URLs the standard parser rejects."""
    base, query_mark, _ = value.partition("?")
    base, fragment_mark, _ = base.partition("#")
    scheme, separator, rest = base.partition("://")
    if separator:
        authority, slash, tail = rest.partition("/")
        authority = authority.rsplit("@", 1)[-1]
        base = f"{scheme}://{authority}{slash}{tail}"
    if query_mark:
        base += f"?{URL_REDACTION}"
    if fragment_mark:
        base += f"#{URL_REDACTION}"
    return base


def sanitize_url(url: str | None) -> str | None:
    """Keep origin and path; redact query, fragment and embedded credentials.

    Path segments are preserved for usefulness but can themselves contain
    sensitive identifiers, so this is a reduction of exposure, not anonymity.
    """
    if url is None:
        return None
    value = str(url).strip()
    if not value:
        return value
    try:
        parts = urlsplit(value)
    except ValueError:
        return _sanitize_malformed_url(value)
    if parts.scheme.lower() in OPAQUE_SCHEMES:
        # Non-hierarchical payloads (data:, javascript:, mailto:, ...) have no
        # meaningful origin or path to keep.
        return f"{parts.scheme}:{URL_REDACTION}"
    try:
        return urlunsplit((
            parts.scheme,
            parts.netloc.rsplit("@", 1)[-1],
            parts.path,
            URL_REDACTION if parts.query else "",
            URL_REDACTION if parts.fragment else "",
        ))
    except ValueError:
        return _sanitize_malformed_url(value)


def sanitize_text(value: str | None) -> str | None:
    """Redact URLs embedded in free-form diagnostic text."""
    if value is None:
        return None
    return URL_IN_TEXT.sub(lambda match: sanitize_url(match.group(0)) or "", str(value))


def clip_text(value: str | None, max_text: int) -> str | None:
    """Collapse whitespace and enforce the configured text-length limit."""
    if value is None or max_text <= 0:
        return None
    collapsed = " ".join(str(value).split())
    return collapsed[:max_text].rstrip() or None


# Conservative sensitive-field hints. Classification is defensive: it lowers
# exposure but is not anonymisation and can have false positives and negatives.
SENSITIVE_INPUT_TYPES = {"password", "email", "tel"}
SENSITIVE_TOKENS = {
    "2fa", "apikey", "auth", "bearer", "csc", "csrf", "cvc", "cvv", "email",
    "iban", "jwt", "mfa", "mobile", "nonce", "otp", "passcode", "passwd",
    "password", "phone", "pin", "pwd", "secret", "sessionid", "ssn", "tel",
    "telephone", "token", "totp", "xsrf",
}
SENSITIVE_PAIRS = {
    ("access", "key"), ("access", "token"), ("account", "number"),
    ("api", "key"), ("api", "token"), ("auth", "token"), ("bearer", "token"),
    ("birth", "date"), ("card", "number"), ("cc", "csc"), ("cc", "exp"),
    ("cc", "number"), ("credit", "card"), ("e", "mail"), ("email", "address"),
    ("one", "time"), ("phone", "number"), ("private", "key"),
    ("routing", "number"), ("secret", "key"), ("security", "code"),
    ("session", "id"), ("session", "token"), ("social", "security"),
    ("verification", "code"), ("zip", "code"),
}


def sensitive_autocomplete(value: str | None) -> bool:
    tokens = set((value or "").lower().split())
    return any("password" in token or token in SECRET_AUTOCOMPLETE for token in tokens)


def field_tokens(raw: dict) -> list[str]:
    """Normalise field hints (camelCase, punctuation) into lowercase words."""
    hints = " ".join(str(raw.get(key) or "") for key in
                     ("type", "name", "id", "autocomplete", "label", "placeholder"))
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", hints)
    return re.findall(r"[a-z0-9]+", spaced.lower())


def sensitive_field(raw: dict) -> bool:
    """Heuristic over type, name, id, autocomplete, label and placeholder."""
    if (raw.get("type") or "").lower() in SENSITIVE_INPUT_TYPES:
        return True
    if sensitive_autocomplete(raw.get("autocomplete")):
        return True
    tokens = field_tokens(raw)
    if any(token in SENSITIVE_TOKENS for token in tokens):
        return True
    return any(pair in SENSITIVE_PAIRS or pair[::-1] in SENSITIVE_PAIRS
               for pair in zip(tokens, tokens[1:]))


def descriptor_value(raw: dict) -> str | None:
    """Form values only, never for sensitive fields."""
    if raw.get("tag") not in FORM_CONTROLS:
        return None
    if sensitive_field(raw):
        return None
    return raw.get("value")


def descriptor(selector: str, count: int = 0, box: dict | None = None,
               visible: bool = False, raw: dict | None = None,
               semantics: str = "none", max_text: int = 120) -> dict:
    """Build the privacy-bounded descriptor documented in docs/architecture.md."""
    present = count > 0
    visible = bool(visible and present)
    result = {
        "selector": selector,
        "count": count,
        "present": present,
        "visible": visible,
        "box": None,
        "tag": None,
        "role": None,
        "label": None,
        "text": None,
        "value": None,
    }
    if visible and box is not None:
        result["box"] = {key: round(float(box[key]), 2)
                         for key in ("x", "y", "width", "height")}
    if not present or raw is None or semantics == "none":
        return result
    result["tag"] = raw.get("tag")
    result["role"] = raw.get("role")
    if not visible:
        # Hidden element text, labels and values are never captured.
        return result
    result["label"] = clip_text(raw.get("label"), max_text)
    secret = sensitive_field(raw)
    if semantics == "text" and not secret:
        result["text"] = clip_text(raw.get("text"), max_text)
    result["value"] = clip_text(descriptor_value(raw), max_text)
    return result


DESCRIBE_SCRIPT = r"""
(el, options) => {
  const tag = el.tagName.toLowerCase();
  const formControl = ['input', 'select', 'textarea'].includes(tag);
  const label = el.getAttribute('aria-label')
    || (el.labels && Array.from(el.labels).map(l => l.innerText).join(' '))
    || el.getAttribute('placeholder') || '';
  const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : null;
  return {
    tag,
    role: el.getAttribute('role'),
    label: options.visible ? label : null,
    text: options.visible ? (el.innerText || '') : null,
    value: options.visible && formControl && type !== 'password' ? el.value : null,
    type,
    autocomplete: el.getAttribute('autocomplete') || '',
    name: el.getAttribute('name') || '',
    id: el.id || '',
    placeholder: el.getAttribute('placeholder') || '',
  };
}
"""


def _describe_details(page, selector: str, semantics: str = "none",
                      max_text: int = 120) -> tuple[dict, dict]:
    """Descriptor plus privacy-safe collection state for observation evidence.

    The state never contains captured page content; it only distinguishes an
    absent target, a successfully inspected target (and whether its field was
    classified as sensitive) and a collection error.
    """
    try:
        locator = page.locator(selector)
        count = locator.count()
        if count == 0:
            return (descriptor(selector),
                    {"state": "absent", "sensitive": False})
        first = locator.first
        visible = first.is_visible()
        box = first.bounding_box(timeout=DESCRIBE_TIMEOUT_MS) if visible else None
        raw = None
        if semantics != "none":
            raw = first.evaluate(DESCRIBE_SCRIPT, {"visible": visible},
                                 timeout=DESCRIBE_TIMEOUT_MS)
        result = descriptor(selector, count=count, box=box, visible=visible, raw=raw,
                            semantics=semantics, max_text=max_text)
        sensitive = bool(isinstance(raw, dict) and sensitive_field(raw))
        return result, {"state": "observed", "sensitive": sensitive}
    except Exception:
        # Detached elements, invalid selectors and timeouts degrade to absent.
        return descriptor(selector), {"state": "error", "sensitive": False}


def describe(page, selector: str, semantics: str = "none", max_text: int = 120) -> dict:
    """Best-effort descriptor of the first match. Never raises into the step."""
    return _describe_details(page, selector, semantics, max_text)[0]


OBSERVATION_FIELDS = {
    "visible": "visible",
    "hidden": "visible",
    "text": "text",
    "value": "value",
    "url": "url",
}


def assertion_observation(kind: str, *, target: dict | None = None,
                          details: dict | None = None, url: str | None = None,
                          url_error: bool = False, status: str | None = None,
                          reason: str | None = None, semantics: str = "none") -> dict:
    """Privacy-bounded observed value for one assertion.

    The observed value is derived from the same descriptor and URL sanitization
    path already used for evidence capture. It never widens the semantic
    capture policy: text requires ``semantics="text"``, values require semantic
    capture enabled, sensitive fields are never exposed, and URL observations
    are sanitized. Missing or unavailable observations carry a closed reason.
    """
    field_name = OBSERVATION_FIELDS.get(kind, kind)
    is_url = kind == "url"
    record = {
        "field": field_name,
        "available": False,
        "value": None,
        "target_present": None,
        "source": "assertion_url" if is_url else "assertion_target",
        "unavailable_reason": None,
    }
    if status == "not_evaluated":
        record["unavailable_reason"] = "not_evaluated"
        return record

    if is_url:
        if url_error or reason == "page_unavailable":
            record["unavailable_reason"] = "observation_error"
        elif isinstance(url, str):
            record["value"] = sanitize_url(url)
            record["available"] = True
        else:
            record["unavailable_reason"] = "observation_error"
        return record

    details = details if isinstance(details, dict) else {}
    if not isinstance(target, dict):
        record["unavailable_reason"] = "observation_error"
        return record
    if details.get("state") == "error":
        record["unavailable_reason"] = "observation_error"
        return record
    present = target.get("present")
    if isinstance(present, bool):
        record["target_present"] = present
    if present is not True:
        record["unavailable_reason"] = "target_unavailable"
        return record

    if kind in ("visible", "hidden"):
        visible = target.get("visible")
        if isinstance(visible, bool):
            record["value"] = visible
            record["available"] = True
        else:
            record["unavailable_reason"] = "observation_error"
        return record

    if kind == "text":
        if semantics != "text":
            record["unavailable_reason"] = "capture_semantics_disabled"
            return record
        if not target.get("visible"):
            record["unavailable_reason"] = "target_unavailable"
            return record
        if details.get("sensitive"):
            record["unavailable_reason"] = "sensitive_field"
            return record
        value = target.get("text")
        if isinstance(value, str):
            record["value"] = value
            record["available"] = True
        else:
            record["unavailable_reason"] = "observation_unavailable"
        return record

    if kind == "value":
        if semantics == "none":
            record["unavailable_reason"] = "capture_semantics_disabled"
            return record
        if not target.get("visible"):
            record["unavailable_reason"] = "target_unavailable"
            return record
        if details.get("sensitive"):
            record["unavailable_reason"] = "sensitive_field"
            return record
        value = target.get("value")
        if isinstance(value, str):
            record["value"] = value
            record["available"] = True
        else:
            record["unavailable_reason"] = "observation_unavailable"
        return record

    record["unavailable_reason"] = "observation_error"
    return record


def snapshot(page, step: Action, project: Project) -> dict:
    """Descriptors for every selector the workflow references, plus the URL."""
    options = project.capture
    return {
        "target": (describe(page, step.selector, options.semantics, options.max_text)
                   if step.selector else None),
        "assertions": [
            describe(page, assertion.selector, options.semantics, options.max_text)
            if assertion.selector else None
            for assertion in step.assertions
        ],
        "observed": [
            describe(page, selector, options.semantics, options.max_text)
            for selector in step.observe
        ],
        "context": describe(page, project.context_selector,
                            options.semantics, options.max_text),
        "url": sanitize_url(page.url),
    }


def assertion_expected(assertion: Assertion) -> str | None:
    """Sanitize URL expectations only; other expectations stay untouched."""
    if assertion.kind == "url":
        return sanitize_url(assertion.expected)
    return assertion.expected


def assertion_payload(assertion: Assertion) -> dict:
    """Assertion dump for the event log, with URL expectations sanitized."""
    data = assertion.model_dump()
    data["expected"] = assertion_expected(assertion)
    return data


def capture_metadata(project: Project) -> dict:
    return {
        "schema": SCHEMA_VERSION,
        "tool": "vouchreel",
        "version": __version__,
        "viewport": viewport(project),
        "context_selector": project.context_selector,
    }


def _conclusion_descriptors(step: Action, before: dict, after: dict) -> tuple[dict | None, dict | None]:
    """Descriptors a step conclusion compares: the target, else the first assertion."""
    if step.selector:
        return before["target"], after["target"]
    if step.assertions:
        return before["assertions"][0], after["assertions"][0]
    return None, None


class _StepRun:
    """Mutable state for one workflow step."""

    def __init__(self, index: int, step: Action):
        self.index = index
        self.step = step
        self.error: Exception | None = None
        self.fatal = False
        self.aborted = False
        self.target_missing = False
        self.page_unavailable = False
        self.story_started = False
        self.records: list[dict] = []
        self.before: dict | None = None
        self.after: dict | None = None


def _missing_snapshots(step: Action) -> dict:
    """Structural stand-in for a snapshot that could not be taken."""
    return {
        "target": None,
        "assertions": [None for _ in step.assertions],
        "observed": [None for _ in step.observe],
        "context": None,
        "url": None,
    }


def _safe_snapshot(page, step, project) -> dict:
    """Best-effort snapshot: descriptor collection failure never fails the step."""
    try:
        return snapshot(page, step, project)
    except Exception:
        return _missing_snapshots(step)


def _normalize_records(run: _StepRun) -> None:
    """Give every assertion position a record, in original order."""
    for position in range(len(run.records) + 1, len(run.step.assertions) + 1):
        assertion = run.step.assertions[position - 1]
        run.records.append(assertion_result(
            run.index, position, "not_evaluated", kind=assertion.kind,
            selector=assertion.selector, reason="descriptor_unavailable"))


def _execute_step(page, step, project, effects, log, index, run,
                  *, verification: bool = False,
                  timing_only: bool = False) -> None:
    """Run one step up to and including its assertions.

    Raises on failure; the terminal outcome emission happens in ``perform``
    so a failed step still gets exactly one ``outcome_captured`` and one
    ``outcome_concluded``. In verification mode a non-fatal assertion result
    does not stop the remaining assertions; page loss still stops the step.
    In timing-only mode assertions are skipped entirely and no visual effects
    are applied, while the story timing events and pauses are preserved.
    """
    box = None
    if step.selector:
        try:
            target = page.locator(step.selector)
            target.wait_for(state="visible")
            target.scroll_into_view_if_needed()
            box = target.bounding_box()
            if box is None:
                raise RuntimeError(f"Element has no visible bounding box: {step.selector}")
        except Exception:
            run.target_missing = True
            raise
    run.before = _safe_snapshot(page, step, project)
    log.emit("story_start", index, caption=step.caption, chapter=step.chapter,
             cues=[cue.model_dump() for cue in step.cues],
             box=box, frame=framing(page, box, project.context_selector), zoom=step.zoom)
    run.story_started = True
    if box and timing_only:
        # Mirror the render-time cursor move wait without applying effects.
        page.wait_for_timeout(project.visuals.cursor_duration * 1000)
    elif box and not verification:
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        effects.move(page, x, y)
        page.wait_for_timeout(project.visuals.cursor_duration * 1000)
        if step.highlight:
            effects.highlight(page, box)

    match step.action:
        case "navigate":
            page.goto(urljoin(project.url, step.url or project.url), wait_until="domcontentloaded")
        case "click":
            if not verification and not timing_only:
                effects.click(page)
            target.click()
        case "type":
            if not verification and not timing_only:
                effects.click(page)
            target.fill("")
            target.press_sequentially(step.text, delay=55)
        case "hover":
            target.hover()
        case "select":
            if not verification and not timing_only:
                effects.click(page)
            target.select_option(value=step.text)
        case "scroll":
            page.mouse.wheel(0, step.scroll_y)
        case "wait":
            pass
    log.emit("action_performed", index, action=step.action)

    stopped = False
    for position, assertion in (() if timing_only else enumerate(step.assertions, 1)):
        if stopped:
            # Remaining assertions after an early stop are not evaluated.
            record = assertion_result(index, position, "not_evaluated",
                                      kind=assertion.kind, selector=assertion.selector,
                                      reason="descriptor_unavailable")
            run.records.append(record)
            log.emit("assertion_not_evaluated", index,
                     id=record["id"], status=record["status"],
                     reason=record["reason"], assertion=assertion_payload(assertion),
                     observed=assertion_observation(
                         assertion.kind, status="not_evaluated",
                         semantics=project.capture.semantics))
            continue
        record, error = evaluate_assertion(page, assertion, index, position,
                                           project.timeout_ms)
        run.records.append(record)
        kind = ASSERTION_EVENT_KINDS[record["status"]]
        target = None
        details = None
        if assertion.selector is not None:
            target, details = _describe_details(
                page, assertion.selector, project.capture.semantics,
                project.capture.max_text)
        observed_url = None
        url_error = False
        if assertion.kind == "url":
            try:
                observed_url = sanitize_url(page.url)
            except Exception:
                url_error = True
        observed = assertion_observation(
            assertion.kind, target=target, details=details,
            url=observed_url, url_error=url_error, status=record["status"],
            reason=record["reason"], semantics=project.capture.semantics)
        payload = {
            "id": record["id"],
            "status": record["status"],
            "reason": record["reason"],
            "assertion": assertion_payload(assertion),
            "target": target,
            "observed": observed,
        }
        if "duration_ms" in record:
            payload["duration_ms"] = record["duration_ms"]
        log.emit(kind, index, **payload)
        if record["status"] != "passed":
            if verification:
                if run.error is None:
                    run.error = (error if error is not None
                                 else RuntimeError("assertion did not pass"))
                if (record["reason"] == "page_unavailable"
                        or not page_available(page)):
                    run.page_unavailable = True
                    run.fatal = True
                    if error is not None:
                        run.error = error
                    stopped = True
            else:
                # Early stop: the remaining assertions are not evaluated.
                if error is not None:
                    run.error = error
                stopped = True
    run.after = _safe_snapshot(page, step, project)


def _outcome_captured_data(index: int, step: Action, before: dict, after: dict,
                           records: list[dict], phase: str) -> dict:
    """``outcome_captured`` payload, preserving the M02.2 shape."""
    return {
        "outcome_id": f"step-{index}",
        "phase": phase,
        "target": {"before": before["target"], "after": after["target"]},
        "assertions": [
            {"index": position, "kind": assertion.kind, "selector": assertion.selector,
             "expected": assertion_expected(assertion),
             "before": before["assertions"][position - 1],
             "after": after["assertions"][position - 1],
             "id": records[position - 1]["id"],
             "status": records[position - 1]["status"]}
            for position, assertion in enumerate(step.assertions, 1)
        ],
        "observed": [
            {"selector": selector, "before": before["observed"][position],
             "after": after["observed"][position]}
            for position, selector in enumerate(step.observe)
        ],
        "context": {"before": before["context"], "after": after["context"]},
        "url": {"before": before["url"], "after": after["url"]},
    }


def _complete_step(run: _StepRun, log: EventLog) -> None:
    """Emit the terminal ``outcome_captured`` (when the step got that far)
    and exactly one ``outcome_concluded`` for the step."""
    _normalize_records(run)
    index = run.index
    step = run.step
    before = run.before if run.before is not None else _missing_snapshots(step)
    after = run.after if run.after is not None else _missing_snapshots(step)
    phase = "completed"
    if run.error is not None:
        phase = "aborted" if run.aborted else "failed"
    if run.story_started:
        log.emit("outcome_captured", index, **_outcome_captured_data(
            index, step, before, after, run.records, phase))
    probe_before, probe_after = _conclusion_descriptors(step, before, after)
    # A generic execution error (action/target failure not explained by a
    # closed page or a missing target) must not allow a ``verified``
    # conclusion. Page-unavailable and target-missing stay more specific.
    execution_failed = (run.error is not None
                        and not run.page_unavailable
                        and not run.target_missing)
    # Detect direct conflicts between verified claims and the captured
    # after-state. Missing evidence never produces a contradiction.
    contradictions = contradictions_from(run.records, after=after)
    concluded = conclusion(
        index, run.records, before=probe_before, after=probe_after,
        aborted=run.aborted, execution_failed=execution_failed,
        target_missing=run.target_missing,
        page_unavailable=run.page_unavailable,
        contradictions=contradictions,
    )
    if run.story_started:
        evidence = {
            "observation": "outcome_captured",
            "url": {"before": before["url"], "after": after["url"]},
            "assertions": [record["id"] for record in run.records],
        }
        if step.keyframe:
            evidence["keyframe"] = (Path("keyframes") / f"step-{index:02d}.png").as_posix()
        concluded["evidence"] = evidence
    # EventLog.emit reserves ``step`` for the envelope, so the conclusion is
    # recorded as a prepared event to keep its own ``step`` field in the data.
    log.record(Event("outcome_concluded", log.now(), index, concluded))


def perform(page, step: Action, project: Project, effects: BrowserEffects,
            log: EventLog, index: int, *, verification: bool = False,
            timing_only: bool = False):
    run = _StepRun(index, step)
    try:
        _execute_step(page, step, project, effects, log, index, run,
                      verification=verification, timing_only=timing_only)
    except Exception as error:
        run.error = error
        run.fatal = True
        if not page_available(page):
            # The capture lost the page: the observable fact is a page
            # that is no longer available, not a capture abort.
            run.page_unavailable = True
    try:
        _complete_step(run, log)
    except Exception:
        if run.error is None:
            raise
    if run.error is not None and (not verification or run.fatal):
        raise run.error
    if not verification:
        page.wait_for_timeout(step.pause * 1000)
    log.emit("story_end", index)
    if verification:
        return run


# Bounded step_failed diagnostics: closed category and reason codes only.
STEP_ERROR_CATEGORIES = ("assertion", "target", "page", "timeout", "unknown")
STEP_ERROR_REASONS = ("expectation_not_met", "target_missing", "page_unavailable",
                      "timeout", "unknown")


def safe_step_error(error) -> dict:
    """Bounded, privacy-safe diagnostic for ``step_failed``.

    Only closed category and reason codes are persisted; the original
    exception object is preserved for propagation and debugging.
    """
    name = type(error).__name__
    if isinstance(error, AssertionError):
        category, reason = "assertion", "expectation_not_met"
    elif isinstance(error, TimeoutError) or name == "TimeoutError":
        category, reason = "timeout", "timeout"
    elif name in ("TargetClosedError", "PageClosedError"):
        category, reason = "page", "page_unavailable"
    elif isinstance(error, RuntimeError) or name == "RuntimeError":
        category, reason = "target", "target_missing"
    else:
        category, reason = "unknown", "unknown"
    return {"category": category, "reason": reason}


def _verification_step_error(run: _StepRun) -> dict:
    """Bounded ``step_failed`` error for a non-fatal verification miss."""
    for record in run.records:
        if record.get("status") == "failed":
            return {"category": "assertion", "reason": "expectation_not_met"}
    for record in run.records:
        if record.get("status") == "error":
            reason = record.get("reason")
            if reason == "page_unavailable":
                return {"category": "page", "reason": "page_unavailable"}
            if reason == "target_detached":
                return {"category": "target", "reason": "target_missing"}
            return {"category": "assertion", "reason": "unknown"}
    if run.error is not None:
        return safe_step_error(run.error)
    return {"category": "assertion", "reason": "unknown"}


class PlaywrightCapture:
    def __init__(self, effects: BrowserEffects | None = None, *,
                 verification: bool = False, timing_only: bool = False):
        self.effects = effects or DOMEffects()
        self.verification = verification
        self.timing_only = timing_only

    def capture(self, project: Project, directory: Path) -> CaptureResult | VerificationResult:
        if self.timing_only:
            return self._capture_timing(project, directory)
        if self.verification:
            return self._capture_verification(project, directory)
        return self._capture_render(project, directory)

    def _capture_render(self, project: Project, directory: Path) -> CaptureResult:
        directory.mkdir(parents=True, exist_ok=True)
        frames = directory / "keyframes"
        frames.mkdir(exist_ok=True)
        with sync_playwright() as playwright:
            browser = launch(playwright, project)
            # Start the event clock at recording start so events and footage share an origin.
            log = EventLog(directory / "events.jsonl")
            context = browser.new_context(
                viewport=viewport(project), device_scale_factor=1,
                record_video_dir=str(directory / "raw"),
                record_video_size=viewport(project),
            )
            context.set_default_timeout(project.timeout_ms)
            self.effects.install(context, project)
            page = context.new_page()
            video = page.video
            current = None
            try:
                page.goto(project.url, wait_until="domcontentloaded")
                # The recorder timeline starts at the first painted page, so align the
                # event clock there rather than at context creation.
                log.align()
                log.emit("capture_meta", **capture_metadata(project))
                log.emit("navigation", url=sanitize_url(page.url))
                for index, step in enumerate(project.workflow, 1):
                    current = index
                    log.emit("step_started", index, action=step.action, selector=step.selector)
                    perform(page, step, project, self.effects, log, index)
                    if step.keyframe:
                        page.screenshot(path=str(frames / f"step-{index:02d}.png"))
                    log.emit("step_passed", index, url=sanitize_url(page.url))
                duration = log.emit("capture_complete").time
            except Exception as error:
                log.emit("step_failed", current, error=safe_step_error(error))
                try:
                    page.screenshot(path=str(directory / "failure.png"), timeout=2000)
                except Exception:
                    pass
                raise
            finally:
                context.close()
                browser.close()
            return CaptureResult(Path(video.path()), log.events, duration)

    def _capture_timing(self, project: Project,
                        directory: Path) -> VerificationResult:
        """Execute the workflow with real pauses but no video or assertions."""
        directory.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = launch(playwright, project)
            context = None
            try:
                context = browser.new_context(
                    viewport=viewport(project), device_scale_factor=1)
                context.set_default_timeout(project.timeout_ms)
                page = context.new_page()
                log = EventLog(directory / "events.jsonl")
                try:
                    page.goto(project.url, wait_until="domcontentloaded")
                except Exception as error:
                    log.emit("step_failed", None, error=safe_step_error(error))
                    return VerificationResult(
                        events=log.events, stopped=True, duration=log.now())
                log.align()
                log.emit("capture_meta", **capture_metadata(project))
                log.emit("navigation", url=sanitize_url(page.url))
                stopped = False
                for index, step in enumerate(project.workflow, 1):
                    log.emit("step_started", index, action=step.action,
                             selector=step.selector)
                    if not page_available(page):
                        log.emit("step_failed", index, error={
                            "category": "page", "reason": "page_unavailable"})
                        stopped = True
                        break
                    try:
                        perform(page, step, project, self.effects, log,
                                index, timing_only=True)
                    except Exception as error:
                        error_info = (
                            {"category": "page", "reason": "page_unavailable"}
                            if not page_available(page)
                            else safe_step_error(error)
                        )
                        log.emit("step_failed", index, error=error_info)
                        stopped = True
                        break
                    try:
                        url = sanitize_url(page.url)
                    except Exception as error:
                        log.emit(
                            "step_failed", index,
                            error=(
                                {"category": "page", "reason": "page_unavailable"}
                                if not page_available(page)
                                else safe_step_error(error)
                            ),
                        )
                        stopped = True
                        break
                    log.emit("step_passed", index, url=url)
                if not stopped:
                    log.emit("capture_complete")
                return VerificationResult(events=log.events, stopped=stopped,
                                           duration=log.now())
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass
                try:
                    browser.close()
                except Exception:
                    pass

    def _capture_verification(self, project: Project,
                              directory: Path) -> VerificationResult:
        """Execute workflow verification without video or rendering."""
        directory.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = launch(playwright, project)
            context = None
            try:
                context = browser.new_context(
                    viewport=viewport(project), device_scale_factor=1)
                context.set_default_timeout(project.timeout_ms)
                page = context.new_page()
                log = EventLog(directory / "events.jsonl")
                try:
                    page.goto(project.url, wait_until="domcontentloaded")
                except Exception as error:
                    # The browser and session exist, so this is a recorded
                    # execution stop rather than a pre-execution error.
                    log.emit("step_failed", None, error=safe_step_error(error))
                    return VerificationResult(events=log.events, stopped=True,
                                              duration=log.now())
                # The verification timeline starts at the first painted page,
                # matching capture's event clock origin.
                log.align()
                log.emit("capture_meta", **capture_metadata(project))
                log.emit("navigation", url=sanitize_url(page.url))
                stopped = False
                for index, step in enumerate(project.workflow, 1):
                    log.emit("step_started", index, action=step.action,
                             selector=step.selector)
                    if not page_available(page):
                        log.emit("step_failed", index, error={
                            "category": "page", "reason": "page_unavailable"})
                        stopped = True
                        break
                    try:
                        run = perform(page, step, project, self.effects, log,
                                      index, verification=True)
                    except Exception as error:
                        error_info = (
                            {"category": "page", "reason": "page_unavailable"}
                            if not page_available(page)
                            else safe_step_error(error)
                        )
                        log.emit("step_failed", index, error=error_info)
                        stopped = True
                        break
                    if any(record["status"] != "passed"
                           for record in run.records):
                        log.emit("step_failed", index,
                                 error=_verification_step_error(run))
                    else:
                        try:
                            url = sanitize_url(page.url)
                        except Exception as error:
                            log.emit(
                                "step_failed", index,
                                error=(
                                    {"category": "page",
                                     "reason": "page_unavailable"}
                                    if not page_available(page)
                                    else safe_step_error(error)
                                ),
                            )
                            stopped = True
                            break
                        log.emit("step_passed", index, url=url)
                if not stopped:
                    log.emit("capture_complete")
                return VerificationResult(events=log.events, stopped=stopped,
                                           duration=log.now())
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass
                try:
                    browser.close()
                except Exception:
                    pass


def explore(project: Project) -> dict:
    with sync_playwright() as playwright:
        browser = launch(playwright, project)
        try:
            page = browser.new_page(viewport=viewport(project))
            page.goto(project.url, wait_until="domcontentloaded", timeout=project.timeout_ms)
            elements = page.locator(
                'a[href], button, input, select, textarea, [role="button"], [role="tab"], [contenteditable="true"]'
            ).evaluate_all("""nodes => nodes.map(e => {
                const r=e.getBoundingClientRect(), s=getComputedStyle(e);
                return {tag:e.tagName.toLowerCase(), id:e.id || null, role:e.getAttribute('role'),
                    label:e.getAttribute('aria-label') || e.getAttribute('placeholder') ||
                        e.innerText || e.labels?.[0]?.innerText || '',
                    test_id:e.getAttribute('data-testid'), href:e.getAttribute('href'),
                    disabled:!!e.disabled || e.getAttribute('aria-disabled')==='true',
                    visible:r.width>0 && r.height>0 && s.visibility!=='hidden',
                    box:{x:r.x,y:r.y,width:r.width,height:r.height}};
            })""")
            return {"url":page.url, "title":page.title(), "viewport":viewport(project),
                    "accessibility":page.locator("body").aria_snapshot(),
                    "elements":elements}
        finally:
            browser.close()
