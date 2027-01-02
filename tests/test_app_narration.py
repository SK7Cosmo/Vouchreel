"""GUI-06.2 narration script workspace application-service tests."""

from __future__ import annotations

import http.client
import json
from pathlib import Path

import pytest

from vouchreel.app.errors import ConflictError, ValidationError
from vouchreel.app.narration import NarrationService
from vouchreel.app.persistence import document_sha256
from vouchreel.app.projects import ProjectService
from vouchreel.app.runtime import Application
from vouchreel.narration_script import approve_script, script_path


PROJECT_YAML = """\
url: sample/index.html
browser_channel: chrome
capture:
  semantics: labels
  max_text: 80
visuals:
  transition: 0.7
  transition_style: cut
audio:
  background: music/theme.mp3
  background_volume: 0.25
  narration_volume: 0.9
branding:
  name: Studio
  accent: "#22CCAA"
opening:
  title: Hello
  subtitle: World
  duration: 4
closing:
  title: Bye
  subtitle: Now
workflow:
  - action: click
    selector: "#save"
    caption: ""
"""

CAPTIONED_PROJECT_YAML = PROJECT_YAML.replace('caption: ""', "caption: Start the tour")


def _write_project(root: Path, content: str = PROJECT_YAML) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "workflow.yaml"
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def project_path(tmp_path):
    return _write_project(tmp_path / "Demo")


@pytest.fixture
def service(tmp_path, project_path):
    projects = ProjectService(recent_path=tmp_path / "state" / "recent.json")
    projects.open_project(project_path)
    return NarrationService(projects)


def _script_payload(candidate: dict) -> dict:
    return {
        "schema_version": candidate["schema_version"],
        "generator": candidate["generator"],
        "segments": candidate["segments"],
    }


def test_current_reports_missing_script_without_writing(service, project_path):
    state = service.current()

    assert state["available"] is False
    assert state["scriptPath"] == "narration/script.yaml"
    assert state["scriptSha256"] is None
    assert state["script"] is None
    assert state["review"] is None
    assert not script_path(project_path).exists()


def test_draft_is_unsaved_and_review_exposes_real_findings(service, project_path):
    draft = service.draft()

    assert draft["script"]["schema_version"] == 1
    assert draft["review"]["summary"] == {
        "segments": 1,
        "ready": 0,
        "needs_review": 1,
        "omitted": 0,
    }
    segment = draft["review"]["segments"][0]
    assert segment["step"] == 1
    assert segment["status"] == "needs_review"
    assert segment["review_reasons"] == ["missing_evidence"]
    assert draft["review"]["mapping_valid"] is True
    assert draft["review"]["approval"]["state"] == "not_approved"
    assert any("needs_review" in reason for reason in draft["review"]["blockers"])
    assert not script_path(project_path).exists()


def test_invalid_candidate_maps_model_field_to_segment_and_field(service):
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["unexpected"] = "surprise"

    with pytest.raises(ValidationError) as error:
        service.preview(payload)

    entries = error.value.details["errors"]
    assert entries[0]["segmentIndex"] == 1
    assert entries[0]["segmentId"] == "seg-001"
    assert entries[0]["field"] == "unexpected"


def test_save_creates_script_and_round_trips_identity_status_and_text(service, project_path):
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []

    saved = service.save(payload, None)

    assert saved["available"] is True
    assert saved["scriptSha256"] == document_sha256(script_path(project_path))
    assert saved["script"]["segments"][0]["id"] == "seg-001"
    assert saved["script"]["segments"][0]["step"] == 1
    assert saved["script"]["segments"][0]["text"] == "Start the tour."
    assert saved["script"]["segments"][0]["status"] == "ready"
    assert saved["review"]["summary"]["ready"] == 1

    reloaded = service.current()
    assert reloaded["script"] == saved["script"]


def test_save_rejects_new_script_when_workflow_no_longer_matches(service, project_path):
    draft = service.draft()
    project_path.write_text(
        CAPTIONED_PROJECT_YAML.replace(
            "  - action: click",
            "  - action: wait\n    caption: Pause\n  - action: click",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValidationError) as error:
        service.save(_script_payload(draft["script"]), None)

    assert error.value.code == "invalid_narration_script"
    assert "does not match" in error.value.message
    assert not script_path(project_path).exists()


def test_save_requires_a_current_concurrency_token(service, project_path):
    draft = service.draft()
    payload = _script_payload(draft["script"])
    saved = service.save(payload, None)

    with pytest.raises(ConflictError) as error:
        service.save(payload, None)

    assert error.value.code == "stale_script"

    changed_payload = _script_payload(saved["script"])
    changed_payload["segments"][0]["text"] = "Different text."
    with pytest.raises(ConflictError) as error:
        service.save(changed_payload, "0" * 64)
    assert error.value.code == "stale_script"


def test_save_rejects_identity_order_and_unsupported_review_changes(service, project_path):
    draft = service.draft()
    saved = service.save(_script_payload(draft["script"]), None)
    base = _script_payload(saved["script"])
    script_file = script_path(project_path)

    identity_change = _script_payload(base)
    identity_change["segments"][0]["step"] = 2
    identity_change["segments"][0]["id"] = "seg-999"
    with pytest.raises(ValidationError) as error:
        service.save(identity_change, saved["scriptSha256"])
    assert "unsupported changes" in error.value.message
    assert error.value.details["errors"]

    status_change = _script_payload(base)
    status_change["segments"][0]["status"] = "ready"
    status_change["segments"][0]["review_reasons"] = ["user_says_ready"]
    with pytest.raises(ValidationError) as error:
        service.save(status_change, saved["scriptSha256"])
    assert error.value.code == "invalid_narration_script"

    reordered = _script_payload(base)
    reordered["segments"] = [
        {**reordered["segments"][0], "step": 1, "id": "moved"}
    ]
    with pytest.raises(ValidationError):
        service.save(reordered, saved["scriptSha256"])
    assert script_file.is_file()


def test_save_preserves_immutable_segment_fields_from_disk(service, project_path):
    draft = service.draft()
    saved = service.save(_script_payload(draft["script"]), None)
    payload = _script_payload(saved["script"])
    payload["segments"][0]["provenance"] = {
        "kind": "user",
        "generator": "user-import",
        "evidence": [],
    }
    payload["segments"][0]["overflow"] = "spill"

    with pytest.raises(ValidationError) as error:
        service.save(payload, saved["scriptSha256"])

    assert any(
        item["field"] == "provenance" for item in error.value.details["errors"]
    )
    assert any(
        item["field"] == "overflow" for item in error.value.details["errors"]
    )


def test_editing_script_invalidates_hash_bound_approval(service, project_path):
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    approve_script(project_path)
    approved = service.current()
    assert approved["review"]["approval"]["state"] == "approved"

    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Start the tour again."
    result = service.save(edited, saved["scriptSha256"])

    assert result["review"]["approval"]["state"] == "stale"
    assert "script speech content or mapping has changed since approval" in (
        result["review"]["approval"]["reasons"]
    )


def test_external_workflow_change_is_visible_in_review(service, project_path):
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)
    approve_script(project_path)

    project_path.write_text(
        PROJECT_YAML.replace(
            'selector: "#save"',
            'selector: "#save-renamed"',
        ),
        encoding="utf-8",
    )
    after_selector = service.current()
    assert after_selector["review"]["mapping_valid"] is True
    assert after_selector["review"]["approval"]["state"] == "stale"
    assert any(
        "workflow identity" in reason
        for reason in after_selector["review"]["approval"]["reasons"]
    )

    project_path.write_text(CAPTIONED_PROJECT_YAML + "  - action: wait\n", encoding="utf-8")
    after_shape = service.current()
    assert after_shape["review"]["mapping_valid"] is False
    assert any(
        "missing narration segment for workflow step(s): 2" in error
        for error in after_shape["review"]["validation_errors"]
    )


def test_saving_valid_text_edit_accepts_as_ready(service, project_path):
    """Saving valid narration text is explicit acceptance: Ready."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)
    assert saved["review"]["summary"]["ready"] == 1
    assert saved["review"]["segments"][0]["review_state"] == "ready"

    # Editing valid text and saving accepts the new content as Ready.
    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Start the tour again."
    result = service.save(edited, saved["scriptSha256"])

    assert result["review"]["summary"]["ready"] == 1
    assert result["review"]["segments"][0]["review_state"] == "ready"


def test_saving_empty_text_keeps_needs_review(service, project_path):
    """Empty narration cannot become Ready on save."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)
    assert saved["review"]["summary"]["ready"] == 1

    # Clearing the text and saving must not make it Ready.
    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = ""
    result = service.save(edited, saved["scriptSha256"])

    assert result["review"]["summary"]["ready"] == 0
    assert result["review"]["summary"]["needs_review"] == 1
    assert result["review"]["segments"][0]["review_state"] == "needs_review"


def test_untouched_needs_review_segment_stays_needs_review_on_save(
    service, project_path
):
    """Drafted needs_review content retains its review requirement until
    the user explicitly edits and saves it."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    # Segment is needs_review with empty text; save without editing.
    saved = service.save(payload, None)

    segment = saved["review"]["segments"][0]
    assert segment["review_state"] == "needs_review"
    assert saved["review"]["summary"]["needs_review"] == 1


def test_saving_text_edit_from_needs_review_accepts_valid_text(
    service, project_path
):
    """Editing a needs_review segment to valid text and saving makes it Ready."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    saved = service.save(payload, None)

    segment = saved["review"]["segments"][0]
    assert segment["review_state"] == "needs_review"

    # Edit the text to something valid and save: Ready.
    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Start the tour again."
    result = service.save(edited, saved["scriptSha256"])

    assert result["review"]["summary"]["ready"] == 1
    assert result["review"]["segments"][0]["review_state"] == "ready"


def test_saving_omission_persists_disposition(service, project_path):
    """Saving an intentional omission persists disposition: omitted."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)
    assert saved["review"]["summary"]["ready"] == 1

    # Omit the segment and save.
    omitted = _script_payload(saved["script"])
    omitted["segments"][0]["disposition"] = "omitted"
    omitted["segments"][0]["omission_reason"] = "self_explanatory"
    omitted["segments"][0]["status"] = "ready"
    omitted["segments"][0]["review_reasons"] = []
    result = service.save(omitted, saved["scriptSha256"])

    assert result["review"]["summary"]["omitted"] == 1
    assert result["review"]["summary"]["ready"] == 0
    assert result["review"]["segments"][0]["disposition"] == "omitted"
    assert result["review"]["segments"][0]["omission_reason"] == "self_explanatory"
    assert result["review"]["segments"][0]["review_state"] == "omitted"


def test_reload_preserves_omission(service, project_path):
    """Omission persists through save/reload."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["disposition"] = "omitted"
    payload["segments"][0]["omission_reason"] = "on_screen_text"
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    reloaded = service.current()
    assert reloaded["review"]["summary"]["omitted"] == 1
    assert reloaded["script"]["segments"][0]["disposition"] == "omitted"
    assert reloaded["script"]["segments"][0]["omission_reason"] == "on_screen_text"
    assert reloaded["script"]["segments"][0]["review_state"] == "omitted"


def test_omitted_segment_complete_for_approval(service, project_path):
    """Omitted segment has no narration requirement and is not an approval
    blocker."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = ""
    payload["segments"][0]["disposition"] = "omitted"
    payload["segments"][0]["omission_reason"] = "self_explanatory"
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    assert saved["review"]["summary"]["omitted"] == 1
    assert saved["review"]["summary"]["needs_review"] == 0
    # No approval blockers for an omitted segment with empty text.
    blockers = saved["review"]["blockers"]
    assert not any("narration text is empty" in b for b in blockers)


def test_saving_restore_to_required_with_empty_text_keeps_needs_review(
    service, project_path
):
    """Restoring an omitted segment with no valid content requires narration."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = ""
    payload["segments"][0]["disposition"] = "omitted"
    payload["segments"][0]["omission_reason"] = "self_explanatory"
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    omitted = service.save(payload, None)

    # Restore to required with empty text: needs_review.
    restored = _script_payload(omitted["script"])
    restored["segments"][0]["disposition"] = "required"
    restored["segments"][0]["omission_reason"] = None
    restored["segments"][0]["status"] = "needs_review"
    restored["segments"][0]["review_reasons"] = ["narration_required"]
    result = service.save(restored, omitted["scriptSha256"])

    assert result["review"]["summary"]["needs_review"] == 1
    assert result["review"]["summary"]["omitted"] == 0
    assert result["review"]["segments"][0]["disposition"] == "required"
    assert result["review"]["segments"][0]["review_state"] == "needs_review"


def test_saving_restore_to_required_with_valid_text_becomes_ready(
    service, project_path
):
    """Restoring an omitted segment with valid text and saving makes it Ready."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Original text."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    # Omit then restore with valid text.
    omitted = _script_payload(saved["script"])
    omitted["segments"][0]["disposition"] = "omitted"
    omitted["segments"][0]["omission_reason"] = "self_explanatory"
    omitted["segments"][0]["status"] = "ready"
    omitted["segments"][0]["review_reasons"] = []
    omitted_result = service.save(omitted, saved["scriptSha256"])

    restored = _script_payload(omitted_result["script"])
    restored["segments"][0]["disposition"] = "required"
    restored["segments"][0]["omission_reason"] = None
    restored["segments"][0]["text"] = "Restored narration text."
    restored["segments"][0]["status"] = "ready"
    restored["segments"][0]["review_reasons"] = []
    result = service.save(restored, omitted_result["scriptSha256"])

    assert result["review"]["summary"]["ready"] == 1
    assert result["review"]["summary"]["omitted"] == 0
    assert result["review"]["segments"][0]["disposition"] == "required"
    assert result["review"]["segments"][0]["review_state"] == "ready"


def test_stale_write_protection_for_disposition_changes(service, project_path):
    """Stale-write protection applies to disposition changes."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    # Save without a valid token should conflict.
    omitted = _script_payload(saved["script"])
    omitted["segments"][0]["disposition"] = "omitted"
    omitted["segments"][0]["omission_reason"] = "self_explanatory"
    with pytest.raises(Exception) as error:
        service.save(omitted, "0" * 64)
    assert error.value.code == "stale_script"

    # Save with the correct token succeeds.
    result = service.save(omitted, saved["scriptSha256"])
    assert result["review"]["summary"]["omitted"] == 1


def test_invalid_saved_script_error_does_not_leak_project_path(service, project_path, tmp_path):
    target = script_path(project_path)
    target.parent.mkdir(parents=True)
    target.write_text("{", encoding="utf-8")

    with pytest.raises(ValidationError) as error:
        service.current()

    assert error.value.code == "invalid_narration_script"
    assert str(project_path) not in error.value.message
    assert str(project_path.parent) not in error.value.message


def _api_request(application, method, path, *, body=None):
    connection = http.client.HTTPConnection(
        "127.0.0.1", application.api.port, timeout=10
    )
    headers = {"Authorization": f"Bearer {application.token}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    connection.request(method, path, body=data, headers=headers)
    response = connection.getresponse()
    payload = response.read()
    connection.close()
    return response.status, json.loads(payload.decode("utf-8"))


def test_narration_routes_require_open_project_and_validate_payloads(tmp_path):
    app = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
    )
    app.start()
    try:
        status, payload = _api_request(app, "GET", "/api/projects/narration")
        assert status == 409
        assert payload["error"]["code"] == "no_project"

        project_root = _write_project(tmp_path / "HTTP Demo")
        status, payload = _api_request(
            app, "POST", "/api/projects/open", body={"path": str(project_root)}
        )
        assert status == 200

        status, payload = _api_request(app, "GET", "/api/projects/narration")
        assert status == 200
        assert payload["narration"]["available"] is False

        status, payload = _api_request(
            app, "POST", "/api/projects/narration/draft", body={}
        )
        assert status == 200
        assert payload["script"]["segments"][0]["status"] == "needs_review"

        status, payload = _api_request(
            app, "POST", "/api/projects/narration/preview", body={"script": "bad"}
        )
        assert status == 400
        assert payload["error"]["code"] == "invalid_request"

        status, payload = _api_request(
            app, "POST", "/api/projects/narration/save", body={"script": {}}
        )
        assert status == 400
        assert payload["error"]["code"] == "invalid_request"

        status, payload = _api_request(
            app,
            "POST",
            "/api/projects/narration/save",
            body={
                "scriptSha256": None,
                "script": _script_payload(
                    _api_request(
                        app, "POST", "/api/projects/narration/draft", body={}
                    )[1]["script"]
                ),
            },
        )
        assert status == 200
        assert payload["narration"]["available"] is True

        status, payload = _api_request(
            app, "POST", "/api/projects/narration/draft", body={}
        )
        assert status == 409
        assert payload["error"]["code"] == "narration_script_exists"
    finally:
        app.shutdown()
