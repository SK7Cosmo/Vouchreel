"""Tests for AN-1: Assisted Narration script artifacts and approval."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

import vouchreel.cli as cli
from vouchreel.config import Action, CaptionCue, Card, Project, dump_project, load_project
from vouchreel.events import Event
from vouchreel.narration_script import (
    APPROVAL_FILENAME,
    DRAFT_GENERATOR_NAME,
    SCRIPT_FILENAME,
    NarrationApproval,
    NarrationScript,
    NarrationScriptError,
    ScriptSegment,
    approve_script,
    approval_blockers,
    approval_path,
    check_approval,
    draft_from_evidence,
    draft_project_script,
    dump_script,
    import_user_script,
    load_approval,
    load_script,
    parse_plain_text_script,
    review_script,
    segment_content_problems,
    segment_has_uploaded_audio,
    segment_review_issues,
    segment_review_state,
    script_path,
    script_speech_sha256,
    validate_script_for_project,
    workflow_identity_sha256,
    write_script,
)
from vouchreel.recording import (
    INTERACTION_CLICKED,
    INTERACTION_NAVIGATED,
    INTERACTION_SELECTED,
    INTERACTION_TEXT_ENTERED,
)


runner = CliRunner()


def _project(
    tmp_path: Path,
    workflow: list[Action],
    *,
    name: str = "project.yaml",
    url: str = "https://example.com/",
) -> Path:
    project = Project(
        url=url,
        opening=Card(title="Open", subtitle="Opening card."),
        closing=Card(title="Close", subtitle="Closing card."),
        workflow=workflow,
    )
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_project(project), encoding="utf-8")
    return path


def _write_events(path: Path, events: list[Event]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for event in events:
            handle.write(
                json.dumps(
                    {
                        "kind": event.kind,
                        "time": event.time,
                        "step": event.step,
                        "data": event.data,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    return path


def _event(kind: str, time: float, **data) -> Event:
    return Event(kind, time, None, data)


def _full_workflow() -> list[Action]:
    return [
        Action(action="wait"),
        Action(action="click", selector="#save", caption=""),
        Action(action="type", selector="#title", text="Buy milk"),
        Action(action="select", selector="#owner", text="maya"),
        Action(
            action="navigate",
            url="https://user:pass@example.com/confirm?token=secret#frag",
        ),
        Action(action="hover", selector="#help"),
        Action(action="scroll"),
    ]


def _full_events() -> list[Event]:
    return [
        _event(
            INTERACTION_CLICKED,
            1.0,
            session="s",
            selector="#save",
            tag="button",
            label="Save",
            value="typed-click-value",
            result="Saved successfully",
            outcome="created",
        ),
        _event(
            INTERACTION_TEXT_ENTERED,
            2.0,
            session="s",
            selector="#title",
            tag="input",
            label="Task title",
            value="Buy milk",
        ),
        _event(
            INTERACTION_SELECTED,
            3.0,
            session="s",
            selector="#owner",
            tag="select",
            label="Owner",
            value="maya",
        ),
        _event(
            INTERACTION_NAVIGATED,
            4.0,
            session="s",
            url="https://example.com/confirm?<redacted>",
        ),
        _event(
            "interaction_hovered",
            5.0,
            session="s",
            selector="#help",
            tag="button",
            label="Help",
        ),
    ]


def _valid_script_dict() -> dict:
    return {
        "schema_version": 1,
        "segments": [
            {
                "id": "seg-001",
                "step": 1,
                "text": "Select Save.",
                "status": "ready",
                "overflow": "block",
                "provenance": {"kind": "user", "generator": "test"},
            },
            {
                "id": "seg-002",
                "step": 2,
                "text": "Pause on this view.",
                "status": "ready",
                "overflow": "block",
                "provenance": {"kind": "user", "generator": "test"},
            },
        ],
    }


# ---------------------------------------------------------------------------
# Strict models and versions
# ---------------------------------------------------------------------------


def test_script_model_rejects_unknown_fields_and_invalid_versions():
    data = _valid_script_dict()
    data["unexpected"] = True
    with pytest.raises(ValidationError):
        NarrationScript.model_validate(data)

    data = _valid_script_dict()
    data["segments"][0]["unexpected"] = True
    with pytest.raises(ValidationError):
        NarrationScript.model_validate(data)

    for version in (0, 2, "1", None, True):
        data = _valid_script_dict()
        data["schema_version"] = version
        with pytest.raises(ValidationError):
            NarrationScript.model_validate(data)


def test_script_model_round_trips_and_rejects_invalid_segment_states(tmp_path):
    script = NarrationScript.model_validate(_valid_script_dict())
    path = tmp_path / SCRIPT_FILENAME
    path.write_text(dump_script(script), encoding="utf-8")
    loaded = load_script(path)
    assert loaded == script

    bad = _valid_script_dict()
    bad["segments"][0]["status"] = "needs_review"
    with pytest.raises(ValidationError):
        NarrationScript.model_validate(bad)

    bad = _valid_script_dict()
    bad["segments"][0]["status"] = "needs_review"
    bad["segments"][0]["review_reasons"] = ["needs a human"]
    bad["segments"][0]["overflow"] = "trim"
    with pytest.raises(ValidationError):
        NarrationScript.model_validate(bad)

    bad = _valid_script_dict()
    bad["segments"][1]["step"] = 1
    with pytest.raises(ValidationError, match="duplicate"):
        NarrationScript.model_validate(bad)


def test_approval_model_is_strict_and_versioned():
    data = {
        "schema_version": 1,
        "approved_at": "2026-12-30T00:00:00Z",
        "script_sha256": "a" * 64,
        "workflow_sha256": "b" * 64,
        "approval_sha256": "c" * 64,
    }
    approval = NarrationApproval.model_validate(data)
    assert approval.schema_version == 1
    for key, value in (("schema_version", 2), ("unknown", 1)):
        bad = dict(data)
        bad[key] = value
        with pytest.raises(ValidationError):
            NarrationApproval.model_validate(bad)


# ---------------------------------------------------------------------------
# Deterministic drafting and privacy
# ---------------------------------------------------------------------------


def test_deterministic_draft_templates_ids_and_provenance(tmp_path):
    project_path = _project(tmp_path, _full_workflow())
    events_path = _write_events(
        tmp_path / "recordings" / "session-001" / "events.jsonl", _full_events()
    )
    project = load_project(project_path)

    first = draft_project_script(project_path, events_path=events_path)
    second = draft_project_script(project_path, events_path=events_path)

    assert first == second
    assert first.generator.name == DRAFT_GENERATOR_NAME
    assert [segment.id for segment in first.segments] == [
        "seg-001", "seg-002", "seg-003", "seg-004", "seg-005", "seg-006", "seg-007"
    ]
    assert [segment.step for segment in first.segments] == [1, 2, 3, 4, 5, 6, 7]
    assert [segment.status for segment in first.segments] == ["ready"] * 7
    assert [segment.text for segment in first.segments] == [
        "Pause on this view.",
        "Select Save.",
        "Enter text in the Task title field.",
        "Choose an option in the Owner field.",
        "Open https://example.com/confirm.",
        "Point to Help.",
        "Scroll the page.",
    ]
    assert all(segment.provenance.kind == "evidence" for segment in first.segments)
    click = first.segments[1].provenance.evidence
    assert click[0].kind == "workflow_click"
    assert click[0].source == "project.yaml"
    assert click[1].kind == INTERACTION_CLICKED
    assert click[1].source == "recordings/session-001/events.jsonl"
    assert click[1].event_index == 0
    assert click[1].time == 1.0

    serialized = dump_script(first)
    for secret in (
        "Buy milk", "typed-click-value", "maya", "user:pass", "token=secret",
        "frag",
    ):
        assert secret not in serialized
    # No outcome or success claims are generated.
    lowered = serialized.lower()
    for claim in ("success", "saved", "created", "completed", "result"):
        assert claim not in lowered


def test_existing_captions_and_cues_are_reused_independently(tmp_path):
    workflow = [
        Action(action="click", selector="#save", caption="Existing caption."),
        Action(
            action="type",
            selector="#title",
            text="x",
            caption="Ignored because cues win.",
            cues=[
                CaptionCue(text="Second cue.", start=2, end=3),
                CaptionCue(text="First cue.", start=0, end=1),
            ],
        ),
    ]
    project_path = _project(tmp_path, workflow)
    script = draft_project_script(project_path)
    assert [segment.text for segment in script.segments] == [
        "Existing caption.",
        "First cue. Second cue.",
    ]
    assert all(
        segment.provenance.kind == "existing_caption" for segment in script.segments
    )
    assert all(segment.status == "ready" for segment in script.segments)
    # Caption/cue fields are not modified by drafting or approval.
    write_script(script, script_path(project_path))
    before = project_path.read_text(encoding="utf-8")
    approve_script(project_path)
    assert project_path.read_text(encoding="utf-8") == before


def test_missing_weak_redacted_and_sensitive_evidence_needs_review(tmp_path):
    workflow = [
        Action(action="click", selector="#no-label"),
        Action(action="click", selector="#redacted"),
        Action(action="type", selector="#password", text="hunter2"),
        Action(action="hover", selector="#help"),
        Action(action="navigate", url="javascript:alert(1)"),
        Action(action="navigate", url="https://example.com/<redacted>"),
        Action(action="wait"),
        Action(action="scroll"),
    ]
    project_path = _project(tmp_path, workflow)
    events = [
        _event(INTERACTION_CLICKED, 1, selector="#no-label", tag="button"),
        _event(
            INTERACTION_CLICKED, 2, selector="#redacted", label="<redacted>"
        ),
        _event(
            INTERACTION_TEXT_ENTERED,
            3,
            selector="#password",
            tag="input",
            label="Password",
            value="hunter2",
        ),
    ]
    events_path = _write_events(tmp_path / "events.jsonl", events)
    script = draft_project_script(project_path, events_path=events_path)

    statuses = [segment.status for segment in script.segments]
    assert statuses[:6] == ["needs_review"] * 6
    assert statuses[6:] == ["ready", "ready"]
    assert all(segment.text == "" for segment in script.segments[:6])
    reasons = [
        segment.review_reasons[0]
        for segment in script.segments[:6]
    ]
    assert reasons == [
        "missing_safe_label",
        "redacted_evidence",
        "sensitive_evidence",
        "missing_evidence",
        "missing_safe_url",
        "redacted_evidence",
    ]
    assert "hunter2" not in dump_script(script)
    assert script.segments[6].text == "Pause on this view."
    assert script.segments[7].text == "Scroll the page."


def test_navigation_with_sensitive_query_never_leaks_query_fragment_or_credentials(tmp_path):
    workflow = [
        Action(action="navigate", url="https://user:pass@example.com/account?token=s3cr3t#section"),
    ]
    project_path = _project(tmp_path, workflow)
    events_path = _write_events(
        tmp_path / "events.jsonl",
        [_event(INTERACTION_NAVIGATED, 1, url="https://example.com/account?<redacted>")],
    )
    script = draft_project_script(project_path, events_path=events_path)
    segment = script.segments[0]
    assert segment.status == "ready"
    assert segment.text == "Open https://example.com/account."
    dumped = dump_script(script)
    for secret in ("user", "pass", "s3cr3t", "token", "section"):
        assert secret not in dumped


def test_weak_punctuation_only_label_needs_review_without_text(tmp_path):
    project_path = _project(tmp_path, [Action(action="click", selector="#save")])
    events_path = _write_events(
        tmp_path / "events.jsonl",
        [_event(INTERACTION_CLICKED, 1, selector="#save", label="...")],
    )
    script = draft_project_script(project_path, events_path=events_path)
    segment = script.segments[0]
    assert segment.status == "needs_review"
    assert segment.text == ""
    assert segment.review_reasons == ["missing_safe_label"]


def test_email_field_label_is_safe_while_typed_value_is_never_read(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="type", selector="#email", text="person@example.com")],
    )
    events_path = _write_events(
        tmp_path / "events.jsonl",
        [
            _event(
                INTERACTION_TEXT_ENTERED,
                1,
                selector="#email",
                tag="input",
                type="text",
                label="Email",
                value="person@example.com",
            )
        ],
    )
    script = draft_project_script(project_path, events_path=events_path)
    assert script.segments[0].status == "ready"
    assert script.segments[0].text == "Enter text in the Email field."
    assert "person@example.com" not in dump_script(script)


def test_repeated_actions_match_in_sequence_not_by_deduplication(tmp_path):
    workflow = [
        Action(action="click", selector="#add"),
        Action(action="click", selector="#add"),
    ]
    project_path = _project(tmp_path, workflow)
    events_path = _write_events(
        tmp_path / "events.jsonl",
        [
            _event(INTERACTION_CLICKED, 1, selector="#add", label="Add item"),
            _event(INTERACTION_CLICKED, 2, selector="#add", label="Add item"),
        ],
    )
    script = draft_project_script(project_path, events_path=events_path)
    assert [segment.text for segment in script.segments] == [
        "Select Add item.", "Select Add item."
    ]
    assert script.segments[0].provenance.evidence[1].event_index == 0
    assert script.segments[1].provenance.evidence[1].event_index == 1


# ---------------------------------------------------------------------------
# User script import
# ---------------------------------------------------------------------------


PLAIN_SCRIPT = """## Step 1
Open the dashboard.

## Step 2
Select Save.
"""


def test_plain_text_script_import(tmp_path):
    project_path = _project(
        tmp_path,
        [
            Action(action="wait"),
            Action(action="click", selector="#save"),
        ],
    )
    source = tmp_path / "script.txt"
    source.write_text(PLAIN_SCRIPT, encoding="utf-8")
    script = import_user_script(project_path, source)
    assert script.generator.mode == "user"
    assert [segment.text for segment in script.segments] == [
        "Open the dashboard.", "Select Save."
    ]
    assert [segment.id for segment in script.segments] == ["seg-001", "seg-002"]
    assert all(segment.provenance.kind == "user" for segment in script.segments)
    assert all(segment.status == "ready" for segment in script.segments)


@pytest.mark.parametrize(
    "text, message",
    [
        ("Intro\n## Step 1\nOne.\n## Step 2\nTwo.\n", "unmapped"),
        ("## Step 1\nOne.\n", "missing narration heading"),
        ("## Step 1\nOne.\n## Step 1\nAgain.\n## Step 2\nTwo.\n", "duplicate"),
        ("## Step 1\nOne.\n## Step 3\nThree.\n", "outside workflow range"),
        ("## Step 1\nOne.\n## Notes\nTwo.\n", "unrecognized heading"),
        ("## Step 1\nOne.\n## Step 2\n   \n", "narration text is empty"),
        ("plain text only\n", "no '## Step N' headings"),
    ],
)
def test_plain_text_import_rejects_invalid_or_unmapped_input(text, message):
    with pytest.raises(NarrationScriptError, match=message):
        parse_plain_text_script(text, 2)


def test_strict_yaml_script_import_and_mapping_validation(tmp_path):
    project_path = _project(
        tmp_path,
        [
            Action(action="wait"),
            Action(action="click", selector="#save"),
        ],
    )
    source = tmp_path / "script.yaml"
    source.write_text(
        yaml.safe_dump(_valid_script_dict(), sort_keys=False), encoding="utf-8"
    )
    script = import_user_script(project_path, source)
    assert [segment.id for segment in script.segments] == ["seg-001", "seg-002"]
    assert [segment.text for segment in script.segments] == [
        "Select Save.", "Pause on this view."
    ]

    # Explicit mappings without optional defaults are accepted.
    source.write_text(
        """schema_version: 1
segments:
  - step: 1
    text: First.
  - step: 2
    text: Second.
""",
        encoding="utf-8",
    )
    script = import_user_script(project_path, source)
    assert [segment.provenance.kind for segment in script.segments] == ["user", "user"]
    assert [segment.id for segment in script.segments] == ["seg-001", "seg-002"]

    # Unknown fields and invalid versions are rejected.
    source.write_text(
        """schema_version: 2
segments:
  - step: 1
    text: First.
  - step: 2
    text: Second.
""",
        encoding="utf-8",
    )
    with pytest.raises(NarrationScriptError, match="schema_version"):
        import_user_script(project_path, source)

    source.write_text(
        """schema_version: 1
extra: true
segments:
  - step: 1
    text: First.
  - step: 2
    text: Second.
""",
        encoding="utf-8",
    )
    with pytest.raises(NarrationScriptError, match="extra"):
        import_user_script(project_path, source)


def test_strict_yaml_import_rejects_duplicate_missing_and_out_of_range(tmp_path):
    project_path = _project(
        tmp_path,
        [
            Action(action="wait"),
            Action(action="click", selector="#save"),
        ],
    )
    source = tmp_path / "script.yaml"

    source.write_text(
        """schema_version: 1
segments:
  - step: 1
    text: First.
  - step: 1
    text: Duplicate.
""",
        encoding="utf-8",
    )
    with pytest.raises(NarrationScriptError, match="duplicate"):
        import_user_script(project_path, source)

    source.write_text(
        """schema_version: 1
segments:
  - step: 1
    text: First.
""",
        encoding="utf-8",
    )
    with pytest.raises(NarrationScriptError, match="missing narration segment"):
        import_user_script(project_path, source)

    source.write_text(
        """schema_version: 1
segments:
  - step: 1
    text: First.
  - step: 2
    text: Second.
  - step: 3
    text: Extra.
""",
        encoding="utf-8",
    )
    with pytest.raises(NarrationScriptError, match="out-of-range"):
        import_user_script(project_path, source)


@pytest.mark.parametrize(
    "segment, message",
    [
        (
            {
                "step": 1,
                "text": "Text.",
                "provenance": {"kind": "evidence"},
            },
            "requires evidence references",
        ),
        (
            {
                "step": 1,
                "text": "Text.",
                "provenance": {
                    "kind": "evidence",
                    "evidence": [{"kind": "workflow_wait", "source": " "}],
                },
            },
            "must not be empty",
        ),
        (
            {
                "step": 1,
                "text": "Text.",
                "provenance": {"kind": "unknown_source"},
            },
            "provenance",
        ),
        (
            {
                "step": 1,
                "text": "Text.",
                "provenance": {"kind": "uploaded_audio"},
            },
            "requires uploaded_audio path",
        ),
        (
            {
                "step": 1,
                "text": "Text.",
                "provenance": {"kind": "uploaded_audio", "evidence": []},
                "uploaded_audio": "../outside.wav",
            },
            "inside the project directory",
        ),
        (
            {
                "step": 1,
                "text": "Text.",
                "provenance": {"kind": "user"},
                "uploaded_audio": "narration/uploaded.wav",
            },
            "requires provenance kind 'uploaded_audio'",
        ),
    ],
)
def test_strict_yaml_import_rejects_invalid_references(tmp_path, segment, message):
    project_path = _project(tmp_path, [Action(action="wait")])
    source = tmp_path / "script.yaml"
    source.write_text(
        yaml.safe_dump({"schema_version": 1, "segments": [segment]}),
        encoding="utf-8",
    )
    with pytest.raises(NarrationScriptError, match=message):
        import_user_script(project_path, source)


# ---------------------------------------------------------------------------
# Approval, hashing and invalidation
# ---------------------------------------------------------------------------


def _approved_project(tmp_path: Path, *, create_events: bool = True) -> Path:
    project_path = _project(tmp_path, _full_workflow())
    events_path = None
    if create_events:
        events_path = _write_events(
            tmp_path / "recordings" / "session-001" / "events.jsonl",
            _full_events(),
        )
    script = draft_project_script(project_path, events_path=events_path)
    write_script(script, script_path(project_path))
    approve_script(project_path)
    return project_path


def test_approval_writes_hash_bound_artifact_and_reviews_as_approved(tmp_path):
    project_path = _approved_project(tmp_path)
    approval_file = approval_path(project_path)
    assert approval_file == tmp_path / "narration" / APPROVAL_FILENAME
    data = json.loads(approval_file.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert len(data["script_sha256"]) == 64
    assert len(data["workflow_sha256"]) == 64
    assert len(data["approval_sha256"]) == 64
    assert data["approved_at"].endswith("Z")

    project = load_project(project_path)
    script = load_script(script_path(project_path))
    assert check_approval(project_path, project, script) == {
        "state": "approved", "reasons": []
    }
    payload = review_script(project_path)
    assert payload["approval"]["state"] == "approved"
    assert payload["mapping_valid"] is True
    assert payload["summary"] == {
        "segments": 7, "ready": 7, "needs_review": 0, "omitted": 0
    }
    assert payload["segments"][1]["text"] == "Select Save."
    assert payload["segments"][1]["provenance"]["kind"] == "evidence"


def test_approval_refuses_needs_review_empty_and_invalid_mappings(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#save")],
    )
    script = draft_project_script(project_path)
    assert script.segments[0].status == "needs_review"
    write_script(script, script_path(project_path))
    with pytest.raises(NarrationScriptError, match="needs_review"):
        approve_script(project_path)
    assert not approval_path(project_path).exists()

    # A ready segment with empty text (no uploaded audio) is also refused.
    empty = NarrationScript(
        schema_version=1,
        segments=[
            ScriptSegment(
                id="seg-001",
                step=1,
                text="",
                status="ready",
                provenance={"kind": "user", "generator": "test"},
            )
        ],
    )
    write_script(empty, script_path(project_path))
    with pytest.raises(NarrationScriptError, match="empty"):
        approve_script(project_path)
    assert not approval_path(project_path).exists()

    # Invalid mapping (missing workflow step) is refused by approval.
    other_dir = tmp_path / "other"
    project_two = _project(
        other_dir,
        [Action(action="wait"), Action(action="scroll")],
    )
    one = NarrationScript(
        schema_version=1,
        segments=[
            ScriptSegment(step=1, text="One.", provenance={"kind": "user"})
        ],
    )
    write_script(one, script_path(project_two))
    with pytest.raises(NarrationScriptError, match="missing narration segment"):
        approve_script(project_two)
    assert not approval_path(project_two).exists()


def test_approval_invalidated_by_speech_mapping_overflow_and_workflow_changes(tmp_path):
    project_path = _approved_project(tmp_path)
    project = load_project(project_path)
    script = load_script(script_path(project_path))
    assert check_approval(project_path, project, script)["state"] == "approved"

    # Text change.
    changed = script.model_copy(deep=True)
    changed.segments[0].text = "Different text."
    write_script(changed, script_path(project_path))
    project = load_project(project_path)
    state = check_approval(project_path, project, load_script(script_path(project_path)))
    assert state["state"] == "stale"
    assert any("script" in reason for reason in state["reasons"])
    approve_script(project_path)

    # Overflow change.
    changed = load_script(script_path(project_path)).model_copy(deep=True)
    changed.segments[0].overflow = "spill"
    write_script(changed, script_path(project_path))
    state = check_approval(project_path, project, changed)
    assert state["state"] == "stale"
    approve_script(project_path)

    # Segment mapping change (swap steps, remain a valid complete mapping).
    changed = load_script(script_path(project_path)).model_copy(deep=True)
    changed.segments[0].step, changed.segments[1].step = (
        changed.segments[1].step,
        changed.segments[0].step,
    )
    write_script(changed, script_path(project_path))
    validate_script_for_project(changed, project)
    state = check_approval(project_path, project, changed)
    assert state["state"] == "stale"
    approve_script(project_path)

    # Workflow identity change (selector changed).
    original_workflow_hash = workflow_identity_sha256(project)
    workflow = list(project.workflow)
    workflow[1] = workflow[1].model_copy(update={"selector": "#save-renamed"})
    changed_project = Project(
        url=project.url,
        opening=project.opening,
        closing=project.closing,
        workflow=workflow,
    )
    assert check_approval(project_path, changed_project, changed)["state"] == "stale"
    assert workflow_identity_sha256(changed_project) != original_workflow_hash


def test_timing_caption_and_pause_changes_do_not_invalidate_approval(tmp_path):
    project_path = _approved_project(tmp_path)
    before = load_approval(approval_path(project_path))
    project = load_project(project_path)
    project.workflow[0].narration_offset = 2.5
    project.workflow[1].pause = 9
    project.workflow[1].caption = "A newly authored caption."
    project.workflow[1].cues = [
        CaptionCue(text="A new cue.", start=0, end=1)
    ]
    project_path.write_text(dump_project(project), encoding="utf-8")

    reloaded = load_project(project_path)
    script = load_script(script_path(project_path))
    state = check_approval(project_path, reloaded, script)
    assert state == {"state": "approved", "reasons": []}
    after = load_approval(approval_path(project_path))
    assert after == before
    assert script_speech_sha256(script, tmp_path) == before.script_sha256
    assert workflow_identity_sha256(reloaded) == before.workflow_sha256


def test_uploaded_audio_is_supported_in_schema_and_approval_integrity(tmp_path):
    project_path = _project(tmp_path, [Action(action="wait")])
    audio_rel = "narration/step-01/uploaded.wav"
    audio_file = tmp_path / audio_rel
    audio_file.parent.mkdir(parents=True)
    audio_file.write_bytes(b"fake audio bytes")
    script = NarrationScript(
        schema_version=1,
        generator={"mode": "user", "name": "test"},
        segments=[
            ScriptSegment(
                id="seg-001",
                step=1,
                text="",
                status="ready",
                provenance={
                    "kind": "uploaded_audio",
                    "generator": "test",
                    "evidence": [],
                },
                uploaded_audio=audio_rel,
            )
        ],
    )
    write_script(script, script_path(project_path))
    approval = approve_script(project_path)
    project = load_project(project_path)
    assert check_approval(project_path, project, script)["state"] == "approved"

    audio_file.write_bytes(b"different audio bytes")
    state = check_approval(project_path, project, script)
    assert state["state"] == "stale"
    assert approval.script_sha256 != script_speech_sha256(script, tmp_path)

    audio_file.unlink()
    blockers = approval_blockers(script, project, tmp_path)
    assert any("uploaded audio" in blocker for blocker in blockers)
    with pytest.raises(NarrationScriptError, match="uploaded audio"):
        approve_script(project_path)


def test_tampered_or_invalid_approval_is_reported(tmp_path):
    project_path = _approved_project(tmp_path)
    project = load_project(project_path)
    script = load_script(script_path(project_path))
    approval_file = approval_path(project_path)
    data = json.loads(approval_file.read_text(encoding="utf-8"))
    data["script_sha256"] = "0" * 64
    approval_file.write_text(json.dumps(data), encoding="utf-8")
    state = check_approval(project_path, project, script)
    assert state["state"] == "invalid"
    assert "digest" in state["reasons"][0]

    approval_file.write_text("{not-json", encoding="utf-8")
    state = check_approval(project_path, project, script)
    assert state["state"] == "invalid"

    approval_file.unlink()
    assert check_approval(project_path, project, script)["state"] == "not_approved"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_narration_cli_help():
    result = runner.invoke(cli.app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "narration" in result.output

    result = runner.invoke(cli.app, ["narration", "--help"])
    assert result.exit_code == 0, result.output
    for command in ("draft", "review", "approve"):
        assert command in result.output
    for command in ("draft", "review", "approve"):
        result = runner.invoke(cli.app, ["narration", command, "--help"])
        assert result.exit_code == 0, result.output


def test_narration_cli_draft_review_approve_flow_and_json(tmp_path):
    project_path = _project(tmp_path, _full_workflow())
    events_path = _write_events(
        tmp_path / "recordings" / "session-001" / "events.jsonl", _full_events()
    )

    result = runner.invoke(
        cli.app,
        ["narration", "draft", str(project_path), "--events", str(events_path)],
    )
    assert result.exit_code == 0, result.output
    assert "Narration script written" in result.output
    assert script_path(project_path).is_file()

    # Second draft refuses overwrite; --force replaces it.
    result = runner.invoke(
        cli.app, ["narration", "draft", str(project_path), "--events", str(events_path)]
    )
    assert result.exit_code == 1
    assert "refusing to overwrite" in result.output

    result = runner.invoke(
        cli.app,
        [
            "narration", "draft", str(project_path),
            "--events", str(events_path), "--force",
        ],
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(cli.app, ["narration", "review", str(project_path)])
    assert result.exit_code == 0, result.output
    assert "Approval: not_approved" in result.output
    assert "Step 2 [seg-002]" in result.output
    assert "Select Save." in result.output
    assert "provenance=evidence" in result.output

    result = runner.invoke(
        cli.app, ["narration", "review", str(project_path), "--json"]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["approval"]["state"] == "not_approved"
    assert payload["segments"][1]["text"] == "Select Save."

    result = runner.invoke(cli.app, ["narration", "approve", str(project_path)])
    assert result.exit_code == 0, result.output
    assert approval_path(project_path).is_file()

    result = runner.invoke(
        cli.app, ["narration", "review", str(project_path), "--json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["approval"]["state"] == "approved"


def test_narration_cli_from_script_and_error_paths(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="wait"), Action(action="click", selector="#save")],
    )
    source = tmp_path / "script.txt"
    source.write_text(PLAIN_SCRIPT, encoding="utf-8")

    # Both sources at once is an error.
    result = runner.invoke(
        cli.app,
        [
            "narration", "draft", str(project_path),
            "--events", str(tmp_path / "events.jsonl"),
            "--from-script", str(source),
        ],
    )
    assert result.exit_code == 1
    assert "cannot be used together" in result.output

    result = runner.invoke(
        cli.app,
        ["narration", "draft", str(project_path), "--from-script", str(source)],
    )
    assert result.exit_code == 0, result.output
    assert load_script(script_path(project_path)).segments[0].text == "Open the dashboard."

    # Missing script for review/approve fails cleanly.
    missing_project = _project(
        tmp_path / "missing", [Action(action="wait")]
    )
    for command in ("review", "approve"):
        result = runner.invoke(
            cli.app, ["narration", command, str(missing_project)]
        )
        assert result.exit_code == 1
        assert "cannot read narration script" in result.output

    # needs_review draft cannot be approved.
    needs_dir = tmp_path / "needs"
    needs_project = _project(
        needs_dir, [Action(action="click", selector="#save")]
    )
    result = runner.invoke(
        cli.app, ["narration", "draft", str(needs_project)]
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        cli.app, ["narration", "approve", str(needs_project)]
    )
    assert result.exit_code == 1
    assert "needs_review" in result.output
    result = runner.invoke(
        cli.app, ["narration", "review", str(needs_project)]
    )
    assert result.exit_code == 0, result.output
    assert "status=needs_review" in result.output
    assert "text: <empty>" in result.output
    assert "reasons: missing_evidence" in result.output
    result = runner.invoke(
        cli.app, ["narration", "review", str(needs_project), "--json"]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["segments"][0]["status"] == "needs_review"
    assert payload["segments"][0]["review_reasons"] == ["missing_evidence"]

    # Invalid plain text import fails non-zero.
    bad = tmp_path / "bad.txt"
    bad.write_text("Only one step without a heading.\n", encoding="utf-8")
    result = runner.invoke(
        cli.app,
        [
            "narration", "draft", str(needs_project),
            "--from-script", str(bad), "--force",
        ],
    )
    assert result.exit_code == 1
    assert "no '## Step N' headings" in result.output


# ---------------------------------------------------------------------------
# GUI-06.2.1: derived review state and intentional omission
# ---------------------------------------------------------------------------


def _two_segment_script(step_texts):
    return NarrationScript(
        schema_version=1,
        segments=[
            ScriptSegment(
                id=f"seg-{index:03d}",
                step=index,
                text=text,
                status="ready",
                review_reasons=[],
                provenance={"kind": "user", "generator": "test"},
            )
            for index, text in enumerate(step_texts, 1)
        ],
    )


def test_ready_segment_with_empty_text_is_effectively_needs_review(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a"), Action(action="click", selector="#b")],
    )
    script = _two_segment_script(["Hello.", ""])
    state = segment_review_state(script.segments[1], project_path)
    assert state == "needs_review"
    assert segment_content_problems(script.segments[1], project_path) == [
        "missing_narration_text"
    ]


def test_ready_segment_with_valid_text_stays_ready(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a"), Action(action="click", selector="#b")],
    )
    script = _two_segment_script(["Hello.", "Goodbye."])
    assert segment_review_state(script.segments[0], project_path) == "ready"
    assert segment_review_state(script.segments[1], project_path) == "ready"
    assert segment_content_problems(script.segments[0], project_path) == []


def test_needs_review_stays_needs_review_even_with_text(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a")],
    )
    script = _two_segment_script(["Hello."])
    script.segments[0].status = "needs_review"
    script.segments[0].review_reasons = ["missing_evidence"]
    assert segment_review_state(script.segments[0], project_path) == "needs_review"


def test_uploaded_audio_removed_becomes_needs_review(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a")],
    )
    script = _two_segment_script(["Hello."])
    script.segments[0].uploaded_audio = "narration/step-01/uploaded-abc.audio"
    assert segment_review_state(script.segments[0], project_path) == "needs_review"
    assert "uploaded_audio_missing" in segment_review_issues(
        script.segments[0], project_path
    )


def test_omitted_segment_is_complete_and_excluded_from_blockers(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a"), Action(action="click", selector="#b")],
    )
    script = _two_segment_script(["Hello.", ""])
    script.segments[1].disposition = "omitted"
    script.segments[1].omission_reason = "self_explanatory"
    script.segments[1].status = "ready"
    script.segments[1].review_reasons = []

    assert segment_review_state(script.segments[1], project_path) == "omitted"
    assert segment_content_problems(script.segments[1], project_path) == []
    assert segment_review_issues(script.segments[1], project_path) == []

    project = load_project(project_path)
    blockers = approval_blockers(script, project, project_path.resolve().parent)
    assert not any("seg-002" in blocker for blocker in blockers)


def test_summary_counts_genuinely_ready_and_omitted(tmp_path):
    project_path = _project(
        tmp_path,
        [
            Action(action="click", selector="#a"),
            Action(action="click", selector="#b"),
            Action(action="click", selector="#c"),
        ],
    )
    script = _two_segment_script(["Hello.", "Goodbye.", "Thanks."])
    script.segments[1].disposition = "omitted"
    script.segments[1].omission_reason = "on_screen_text"
    script.segments[1].status = "ready"
    script.segments[1].review_reasons = []
    script.segments[2].status = "needs_review"
    script.segments[2].review_reasons = ["missing_evidence"]
    write_script(script, script_path(project_path))

    payload = review_script(project_path)
    assert payload["summary"] == {
        "segments": 3,
        "ready": 1,
        "needs_review": 1,
        "omitted": 1,
    }
    states = {seg["step"]: seg["review_state"] for seg in payload["segments"]}
    assert states == {1: "ready", 2: "omitted", 3: "needs_review"}


def test_legacy_script_without_disposition_defaults_to_required(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a")],
    )
    script = _two_segment_script(["Hello."])
    document = script.model_dump(mode="python")
    document["segments"][0].pop("disposition", None)
    document["segments"][0].pop("omission_reason", None)
    legacy = NarrationScript.model_validate(document)
    assert legacy.segments[0].disposition == "required"
    assert legacy.segments[0].omission_reason is None


def test_omission_changes_speech_hash_legacy_does_not(tmp_path):
    project_path = _project(
        tmp_path,
        [Action(action="click", selector="#a")],
    )
    base = _two_segment_script(["Hello."])
    base_hash = script_speech_sha256(base, project_path)

    required = _two_segment_script(["Hello."])
    assert script_speech_sha256(required, project_path) == base_hash

    omitted = _two_segment_script(["Hello."])
    omitted.segments[0].disposition = "omitted"
    omitted.segments[0].omission_reason = "self_explanatory"
    assert script_speech_sha256(omitted, project_path) != base_hash
