"""Candidate workflow aggregation for recorded interaction sessions.

M2.6 Slice 2. Consumes the JSONL event log written by
:class:`vouchreel.recording.RecordingSession` and produces an editable,
Python-level representation of candidate workflow steps.

This layer is independent of browser execution. It never mutates the source
event log and never serializes YAML. It targets the existing
:class:`vouchreel.config.Action` model as its compatibility target so a
candidate can be checked before conversion to an action, and reviewed
candidate workflows can be converted into a
:class:`vouchreel.config.Project`.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from .config import Action, Assertion, Branding, Card, Project
from .events import Event, read_events
from .recording import (
    INTERACTION_CLICKED,
    INTERACTION_TEXT_ENTERED,
    INTERACTION_SELECTED,
    INTERACTION_NAVIGATED,
    SESSION_STARTED,
    SESSION_STOPPED,
)


# ---------------------------------------------------------------------------
# Candidate action types
# ---------------------------------------------------------------------------

CLICK = "click"
TYPE = "type"
SELECT = "select"
NAVIGATE = "navigate"

SUPPORTED_ACTIONS = frozenset({CLICK, TYPE, SELECT, NAVIGATE})
_INPUT_KINDS = frozenset({INTERACTION_TEXT_ENTERED, INTERACTION_SELECTED})
_INTERACTION_KINDS = frozenset(
    {INTERACTION_CLICKED, INTERACTION_TEXT_ENTERED, INTERACTION_SELECTED, INTERACTION_NAVIGATED}
)
_LIFECYCLE_KINDS = frozenset({SESSION_STARTED, SESSION_STOPPED})

# ---------------------------------------------------------------------------
# Confidence classifications (review guidance, not replayability guarantees).
# ---------------------------------------------------------------------------

STRONG = "strong"
MODERATE = "moderate"
WEAK = "weak"
UNRESOLVED = "unresolved"

CONFIDENCE_LEVELS = frozenset({STRONG, MODERATE, WEAK, UNRESOLVED})

# ---------------------------------------------------------------------------
# Step statuses
# ---------------------------------------------------------------------------

PENDING = "pending"
RESOLVED = "resolved"

# ---------------------------------------------------------------------------
# Unresolved reasons
# ---------------------------------------------------------------------------

REASON_VALUE_REDACTED = "value_redacted"
REASON_URL_REDACTED = "url_redacted"
REASON_MISSING_TARGET = "missing_target"
REASON_WEAK_SELECTOR = "weak_selector"

# Fixed namespace for deriving stable, deterministic candidate step IDs from
# source events so the same recording always aggregates to the same workflow
# (step ids are stable across edits within a workflow too).
_CANDIDATE_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "vouchreel.candidate.step")


def _step_id(event: Event) -> str:
    data = event.data or {}
    name = (
        f"{event.kind}|{event.time}|{data.get('selector', '')}"
        f"|{data.get('value', '')}|{data.get('tag', '')}|{data.get('url', '')}"
    )
    return str(uuid.uuid5(_CANDIDATE_NAMESPACE, name))


def _plain(value):
    """Convert nested config models to JSON/YAML-friendly plain values."""
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


# ---------------------------------------------------------------------------
# Candidate workflow model
# ---------------------------------------------------------------------------


@dataclass
class CandidateEventRef:
    """A reference to one source observation in the recording log."""

    kind: str
    time: float
    selector: str | None = None


@dataclass
class CandidateStep:
    """One editable candidate workflow step.

    A step may be incomplete (missing selector or value). Incompleteness is
    surfaced through ``confidence`` and ``reasons``; values are never guessed
    and redacted values are never reconstructed.
    """

    id: str
    action: str
    selector: str | None = None
    text: str | None = None
    url: str | None = None
    tag: str | None = None
    confidence: str = UNRESOLVED
    status: str = PENDING
    reasons: list[str] = field(default_factory=list)
    source_events: list[CandidateEventRef] = field(default_factory=list)
    # Optional presentation metadata retained when supplied by a reviewed
    # candidate or a recording event. Defaults preserve M2.6 behaviour and
    # never invent captions, narration, cues or annotations.
    caption: str = ""
    chapter: str = ""
    cues: list = field(default_factory=list)
    annotations: list = field(default_factory=list)
    narration: str | None = None
    narration_offset: float = 0
    # Optional user-authored assertions. Never generated from recorded
    # interactions or observed browser data; defaults preserve M2.6 behaviour.
    assertions: list[Assertion] = field(default_factory=list)

    def mark_resolved(self) -> None:
        self.status = RESOLVED

    def mark_unresolved(self) -> None:
        self.status = PENDING

    def is_executable(self) -> bool:
        """Whether this step carries enough information to convert to an Action.

        Review status (``resolved``/``pending``) is orthogonal: a resolved step
        may still be incomplete (for example a redacted navigation URL) and
        therefore not executable. Readiness is derived from validation, not
        from review status.
        """
        return not validation_errors(self)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["cues"] = _plain(self.cues)
        data["annotations"] = _plain(self.annotations)
        data["assertions"] = _plain(self.assertions)
        return data


@dataclass
class CandidateWorkflow:
    """An editable candidate workflow derived from one recording session.

    ``session_id`` retains the source recording session identity so a later
    review interface can trace candidates back to the original log.
    """

    session_id: str
    source: str | None = None
    steps: list[CandidateStep] = field(default_factory=list)

    def list_steps(self) -> list[CandidateStep]:
        """Return a copy of the candidate steps in order."""
        return list(self.steps)

    def find_step(self, step_id: str) -> CandidateStep:
        for step in self.steps:
            if step.id == step_id:
                return step
        raise KeyError(f"unknown candidate step id: {step_id}")

    def edit_selector(self, step_id: str, selector: str | None) -> CandidateStep:
        step = self.find_step(step_id)
        step.selector = selector or None
        classify_step(step)
        self._raise_if_invalid(step)
        return step

    def edit_value(self, step_id: str, text: str | None) -> CandidateStep:
        step = self.find_step(step_id)
        if step.action not in {TYPE, SELECT}:
            raise ValueError(f"{step.action} does not take a text value")
        step.text = text
        classify_step(step)
        self._raise_if_invalid(step)
        return step

    def edit_url(self, step_id: str, url: str | None) -> CandidateStep:
        step = self.find_step(step_id)
        if step.action != NAVIGATE:
            raise ValueError(f"{step.action} does not take a url")
        step.url = url
        classify_step(step)
        self._raise_if_invalid(step)
        return step

    def edit_action(self, step_id: str, action: str) -> CandidateStep:
        step = self.find_step(step_id)
        step.action = action
        if action not in {TYPE, SELECT}:
            step.text = None
        if action != NAVIGATE:
            step.url = None
        classify_step(step)
        self._raise_if_invalid(step)
        return step

    def remove_step(self, step_id: str) -> CandidateStep:
        step = self.find_step(step_id)
        self.steps = [s for s in self.steps if s.id != step_id]
        return step

    def reorder_steps(self, step_ids: list[str]) -> None:
        wanted = list(step_ids)
        existing = [s.id for s in self.steps]
        if sorted(wanted) != sorted(existing) or len(wanted) != len(existing):
            raise ValueError("step_ids must contain each current step id exactly once")
        position = {sid: index for index, sid in enumerate(wanted)}
        self.steps.sort(key=lambda step: position[step.id])

    def mark_resolved(self, step_id: str) -> CandidateStep:
        step = self.find_step(step_id)
        step.mark_resolved()
        return step

    def add_step(
        self,
        action: str,
        *,
        selector: str | None = None,
        text: str | None = None,
        url: str | None = None,
        tag: str | None = None,
    ) -> CandidateStep:
        step = CandidateStep(
            id=str(uuid.uuid4()),
            action=action,
            selector=selector,
            text=text,
            url=url,
            tag=tag,
            source_events=[],
        )
        classify_step(step)
        self._raise_if_invalid(step)
        self.steps.append(step)
        return step

    def _raise_if_invalid(self, step: CandidateStep) -> None:
        errors = validation_errors(step)
        if errors:
            raise ValueError("; ".join(errors))

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "source": self.source,
            "steps": [step.to_dict() for step in self.steps],
        }


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def classify_selector(selector: str | None) -> str:
    """Classify a captured selector's strength.

    Conservative by design: a bare tag or any other form is ``weak`` because
    uniqueness is never claimed without actually checking it, and a missing
    selector is ``unresolved``.
    """
    if not selector:
        return UNRESOLVED
    if selector.startswith("#"):
        return STRONG
    if "data-testid" in selector:
        return STRONG
    if "[name=" in selector:
        return MODERATE
    return WEAK


def classify_step(step: CandidateStep) -> None:
    """Recompute ``confidence`` and ``reasons`` from the step's current fields.

    Deterministic. Selector confidence reflects target evidence only; value
    and URL redaction are surfaced as separate reasons so incomplete input is
    never mistaken for a complete action.
    """
    reasons: list[str] = []

    if step.action == NAVIGATE:
        target = step.url
        if not target:
            step.confidence = UNRESOLVED
            reasons.append(REASON_MISSING_TARGET)
        else:
            # A destination is known, but it is sanitized (query/fragment
            # redacted), so it is not treated as fully replayable.
            step.confidence = MODERATE
            if "<redacted>" in target:
                reasons.append(REASON_URL_REDACTED)
    else:
        target = step.selector
        if not target:
            step.confidence = UNRESOLVED
            reasons.append(REASON_MISSING_TARGET)
        else:
            step.confidence = classify_selector(target)
            if step.confidence == WEAK:
                reasons.append(REASON_WEAK_SELECTOR)

    if step.action in {TYPE, SELECT} and step.text is None:
        reasons.append(REASON_VALUE_REDACTED)

    step.reasons = reasons


def validation_errors(step: CandidateStep) -> list[str]:
    """Return the action/value combinations that would be invalid for replay.

    Mirrors the constraints on :class:`vouchreel.config.Action` so a candidate
    can be checked before conversion to an action.
    """
    errors: list[str] = []
    action = step.action
    if action not in SUPPORTED_ACTIONS:
        errors.append(f"unsupported action: {action}")
        return errors
    if action in {CLICK, TYPE, SELECT} and not step.selector:
        errors.append(f"{action} requires a selector")
    if action == NAVIGATE and not step.url:
        errors.append("navigate requires a url")
    elif action == NAVIGATE and "<redacted>" in step.url:
        errors.append("navigate url is redacted and incomplete")
    if action in {TYPE, SELECT} and not step.text:
        errors.append(f"{action} requires a text value")
    return errors


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _step_from_event(event: Event) -> CandidateStep | None:
    kind = event.kind
    data = event.data or {}
    selector = data.get("selector")
    tag = data.get("tag")
    ref = CandidateEventRef(kind=kind, time=event.time, selector=selector)

    if kind == INTERACTION_CLICKED:
        step = CandidateStep(
            id=_step_id(event),
            action=CLICK,
            selector=selector,
            tag=tag,
            source_events=[ref],
        )
    elif kind == INTERACTION_TEXT_ENTERED:
        step = CandidateStep(
            id=_step_id(event),
            action=TYPE,
            selector=selector,
            text=data.get("value"),
            tag=tag,
            source_events=[ref],
        )
    elif kind == INTERACTION_SELECTED:
        step = CandidateStep(
            id=_step_id(event),
            action=SELECT,
            selector=selector,
            text=data.get("value"),
            tag=tag,
            source_events=[ref],
        )
    elif kind == INTERACTION_NAVIGATED:
        step = CandidateStep(
            id=_step_id(event),
            action=NAVIGATE,
            url=data.get("url"),
            source_events=[ref],
        )
    else:
        return None
    for key in (
        "caption", "chapter", "cues", "annotations", "narration",
        "narration_offset", "assertions",
    ):
        if key in data and data[key] is not None:
            setattr(step, key, data[key])
    classify_step(step)
    return step


def aggregate_events(
    events: Iterable[Event], session_id: str | None = None
) -> CandidateWorkflow:
    """Convert recorded events into an ordered candidate workflow.

    Deterministic: the same input always yields the same output, and it is
    safe to run repeatedly on the same log.

    Grouping/filtering rules:
      * session lifecycle events are ignored;
      * unknown/unsupported events are ignored safely;
      * clicks and navigations are always preserved as distinct actions;
      * consecutive duplicate observations of the same completed form input
        are collapsed into one action (distinct intentional edits are kept);
      * redacted/missing values stay unresolved; they are never guessed.
    """
    events = list(events)
    if session_id is None:
        for event in events:
            if event.data and event.data.get("session"):
                session_id = event.data["session"]
                break
        if session_id is None:
            session_id = ""

    steps: list[CandidateStep] = []
    last_input_signature: tuple | None = None

    for event in events:
        kind = event.kind
        if kind in _LIFECYCLE_KINDS:
            continue
        if kind not in _INTERACTION_KINDS:
            continue  # unknown/unsupported interaction, ignored safely

        if kind in _INPUT_KINDS:
            # Collapse only exact duplicate observations of the same completed
            # input (same kind, selector, value). Two edits to the same field
            # with different values, or the same value after another action,
            # remain distinct intentional actions.
            signature = (kind, event.data.get("selector"), event.data.get("value"))
            if signature == last_input_signature:
                continue
            step = _step_from_event(event)
            if step is not None:
                last_input_signature = signature
                steps.append(step)
        else:
            last_input_signature = None
            step = _step_from_event(event)
            if step is not None:
                steps.append(step)

    return CandidateWorkflow(session_id=session_id, steps=steps)


def aggregate_log(path: str | Path, session_id: str | None = None) -> CandidateWorkflow:
    """Read a JSONL event log and aggregate it into a candidate workflow."""
    events = read_events(path)
    workflow = aggregate_events(events, session_id=session_id)
    workflow.source = str(Path(path))
    return workflow


# ---------------------------------------------------------------------------
# Compatibility with the existing Action model
# ---------------------------------------------------------------------------


def to_action(step: CandidateStep) -> Action:
    """Convert a valid candidate step into an :class:`vouchreel.config.Action`.

    Raises :class:`ValueError` if the step is incomplete or has an invalid
    action/value combination. This is the compatibility target only: no
    :class:`vouchreel.config.Project` or YAML is produced here.
    """
    errors = validation_errors(step)
    if errors:
        raise ValueError("; ".join(errors))
    return Action(
        action=step.action,
        selector=step.selector,
        text=step.text,
        url=step.url,
        caption=step.caption,
        chapter=step.chapter,
        cues=step.cues,
        annotations=step.annotations,
        narration=step.narration,
        narration_offset=step.narration_offset,
        assertions=step.assertions,
    )


# ---------------------------------------------------------------------------
# Candidate workflow to Project conversion (M2.6 Slice 3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProjectMetadata:
    """Minimum metadata required to build a :class:`Project` from a workflow.

    The :class:`vouchreel.config.Project` model requires a starting URL, an
    opening card, a closing card and at least one workflow step. None of
    these can be inferred safely from a recording, so they are supplied
    explicitly. Everything else keeps the Project model's defaults.
    """

    url: str
    opening_title: str
    opening_subtitle: str
    closing_title: str
    closing_subtitle: str
    branding_name: str | None = None


def candidate_workflow_to_project(
    workflow: CandidateWorkflow,
    metadata: ProjectMetadata,
) -> Project:
    """Convert a reviewed :class:`CandidateWorkflow` into a :class:`Project`.

    Steps are converted in their reviewed order using :func:`to_action`, so
    any incomplete or non-executable candidate raises a
    :class:`ValueError` that identifies the offending step. Readiness is
    derived from validation (``validation_errors``), not review status: a
    ``resolved`` step that is still incomplete (for example a redacted
    navigation URL) is rejected.

    Assertions are never generated: recorded interactions carry no
    expectations, so steps without user-authored assertions keep the default
    empty assertion list. Assertions supplied on reviewed candidates are
    validated by :class:`vouchreel.config.Action` and propagated unchanged in
    order.

    Raises :class:`ValueError` for an empty workflow, invalid Project
    metadata, or any non-executable candidate step.
    """
    steps = workflow.list_steps()
    if not steps:
        raise ValueError("cannot generate a project from an empty workflow")

    if not metadata.url or not urlparse(metadata.url).scheme:
        raise ValueError(
            "project metadata requires an absolute starting URL with a scheme"
        )

    actions: list[Action] = []
    for index, step in enumerate(steps):
        try:
            action = to_action(step)
        except ValueError as error:
            raise ValueError(
                f"candidate step {index} (id={step.id}) is not executable: {error}"
            ) from error
        actions.append(action)

    branding = (
        Branding(name=metadata.branding_name) if metadata.branding_name else Branding()
    )
    return Project(
        url=metadata.url,
        branding=branding,
        opening=Card(
            title=metadata.opening_title, subtitle=metadata.opening_subtitle
        ),
        closing=Card(
            title=metadata.closing_title, subtitle=metadata.closing_subtitle
        ),
        workflow=actions,
    )
