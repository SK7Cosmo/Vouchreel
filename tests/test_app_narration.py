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


# ---------------------------------------------------------------------------
# GUI-06.3.1 TTS engine configuration tests
# ---------------------------------------------------------------------------


def test_tts_current_reports_none_when_not_configured(service):
    result = service.current_tts()
    assert result["tts"] is None
    assert result["settings_sha256"] is None


def test_tts_available_engines_returns_all_engines(service):
    result = service.available_engines()
    engines = {e["engine"]: e for e in result["engines"]}
    assert set(engines) == {"sapi", "sherpa", "provider"}
    assert engines["provider"]["available"] is True
    # SAPI5 availability depends on platform and pyttsx3 installation.
    assert isinstance(engines["sapi"]["available"], bool)
    assert isinstance(engines["sherpa"]["available"], bool)


def test_tts_save_and_retrieve_sapi_config(service, project_path):
    result = service.save_tts_config(
        {
            "engine": "sapi",
            "voice": "Microsoft David",
            "options": {"rate": 170, "volume": 0.8},
        },
        None,
    )
    assert result["tts"] is not None
    assert result["tts"]["engine"] == "sapi"
    assert result["tts"]["voice"] == "Microsoft David"
    assert result["tts"]["options"] == {"rate": 170, "volume": 0.8}
    assert result["settings_sha256"] is not None
    assert len(result["settings_sha256"]) == 64

    # Retrieve and confirm persistence.
    current = service.current_tts()
    assert current["tts"] is not None
    assert current["tts"]["engine"] == "sapi"
    assert current["tts"]["voice"] == "Microsoft David"
    assert current["settings_sha256"] == result["settings_sha256"]


def test_tts_save_and_retrieve_sherpa_config(service, project_path, tmp_path):
    model_dir = tmp_path / "kokoro"
    model_dir.mkdir()
    (model_dir / "model.int8.onnx").write_bytes(b"fake onnx model")
    (model_dir / "voices.bin").write_bytes(b"fake voices")
    (model_dir / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    (model_dir / "lexicon-us-en.txt").write_text("hello hh ax l ow\n", encoding="utf-8")

    result = service.save_tts_config(
        {
            "engine": "sherpa",
            "model_dir": str(model_dir),
            "speaker_id": 3,
            "lexicon": ["lexicon-us-en.txt"],
        },
        None,
    )
    assert result["tts"] is not None
    assert result["tts"]["engine"] == "sherpa"
    assert result["tts"]["model_dir"] == str(model_dir)
    assert result["tts"]["speaker_id"] == 3
    assert result["tts"]["lexicon"] == ["lexicon-us-en.txt"]

    current = service.current_tts()
    assert current["tts"]["engine"] == "sherpa"
    assert current["tts"]["speaker_id"] == 3


def test_tts_save_preserves_unrelated_project_configuration(service, project_path):
    # Save TTS config, then confirm unrelated project fields are unchanged.
    service.save_tts_config({"engine": "sapi", "voice": "Test Voice"}, None)

    document = (project_path).read_text(encoding="utf-8")
    assert "url: sample/index.html" in document
    assert "branding:" in document
    assert "tts:" in document
    assert "engine: sapi" in document
    assert "voice: Test Voice" in document


def test_tts_save_rejects_invalid_sapi_config(service):
    # SAPI requires a voice.
    with pytest.raises(ValidationError) as error:
        service.save_tts_config({"engine": "sapi"}, None)
    assert error.value.code == "invalid_tts_config"
    assert "voice" in str(error.value.message).lower()


def test_tts_save_rejects_invalid_sherpa_config(service):
    # Sherpa requires model_dir, speaker_id and lexicon.
    with pytest.raises(ValidationError) as error:
        service.save_tts_config({"engine": "sherpa"}, None)
    assert error.value.code == "invalid_tts_config"


def test_tts_save_rejects_invalid_options(service):
    # SAPI does not accept unknown options.
    with pytest.raises(ValidationError) as error:
        service.save_tts_config(
            {"engine": "sapi", "voice": "Test Voice", "options": {"pitch": 50}},
            None,
        )
    assert error.value.code == "invalid_tts_config"


def test_tts_digest_changes_when_settings_change(service, project_path):
    first = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice A"}, None
    )
    second = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice B"}, first["documentSha256"]
    )
    assert first["settings_sha256"] != second["settings_sha256"]

    # Same settings should produce the same digest.
    third = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice B"}, second["documentSha256"]
    )
    assert second["settings_sha256"] == third["settings_sha256"]


def test_tts_save_conflict_on_stale_document(service, project_path):
    first = service.save_tts_config({"engine": "sapi", "voice": "Voice A"}, None)
    with pytest.raises(ConflictError) as error:
        service.save_tts_config(
            {"engine": "sapi", "voice": "Voice B"}, "0" * 64
        )
    assert error.value.code == "stale_document"

    # Correct token succeeds.
    result = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice B"}, first["documentSha256"]
    )
    assert result["tts"]["voice"] == "Voice B"


def test_tts_validation_before_save(service):
    # Valid config validates successfully.
    result = service.validate_tts_config(
        {"engine": "sapi", "voice": "Test Voice", "options": {"rate": 170}}
    )
    assert result["engine"] == "sapi"
    assert result["voice"] == "Test Voice"

    # Invalid config raises.
    with pytest.raises(ValidationError):
        service.validate_tts_config({"engine": "sapi"})


def test_tts_legacy_project_without_tts_field(service, project_path):
    # A project without a tts field should still load and report None.
    result = service.current_tts()
    assert result["tts"] is None
    assert result["settings_sha256"] is None


def test_tts_current_reports_document_sha256(service, project_path):
    from vouchreel.app.persistence import document_sha256

    result = service.current_tts()
    assert result["documentSha256"] == document_sha256(project_path)
    saved = service.save_tts_config({"engine": "sapi", "voice": "Voice A"}, None)
    assert saved["documentSha256"] == document_sha256(project_path)
    assert saved["documentSha256"] != saved["settings_sha256"]


def test_sapi_voices_value_falls_back_to_name_when_id_empty(service, monkeypatch):
    import vouchreel.app.narration as narration_app
    from vouchreel.tts import SapiVoice

    monkeypatch.setattr(
        narration_app,
        "list_sapi_voices",
        lambda: [
            SapiVoice(id="", name="Microsoft David", languages=("en-US",)),
            SapiVoice(id="HKEY\\Voice\\Zira", name="Microsoft Zira", languages=("en-US",)),
            SapiVoice(id="", name="Microsoft David", languages=("en-US",)),
            SapiVoice(id="", name="", languages=()),
        ],
    )
    result = service.sapi_voices()
    voices = result["voices"]
    # Empty-id voice is selectable by its exact name; duplicates and
    # identity-less voices are omitted.
    assert [voice["value"] for voice in voices] == [
        "Microsoft David",
        "HKEY\\Voice\\Zira",
    ]
    assert voices[0]["name"] == "Microsoft David"
    assert voices[0]["id"] == ""


def test_sapi_voice_value_round_trips_through_save(service, monkeypatch):
    """A voice submitted by its canonical value reaches TtsConfig unchanged."""
    import vouchreel.app.narration as narration_app
    from vouchreel.tts import SapiVoice

    monkeypatch.setattr(
        narration_app,
        "list_sapi_voices",
        lambda: [SapiVoice(id="", name="Microsoft David", languages=("en-US",))],
    )
    value = service.sapi_voices()["voices"][0]["value"]
    saved = service.save_tts_config({"engine": "sapi", "voice": value}, None)
    assert saved["tts"]["voice"] == "Microsoft David"
    assert service.current_tts()["tts"]["voice"] == "Microsoft David"


def test_tts_http_contract_shapes_and_voice_round_trip(tmp_path, monkeypatch):
    """GET /tts and POST /tts/save return the unwrapped state the GUI reads."""
    import vouchreel.app.narration as narration_app
    from vouchreel.tts import SapiVoice

    monkeypatch.setattr(
        narration_app,
        "list_sapi_voices",
        lambda: [SapiVoice(id="", name="Microsoft David", languages=("en-US",))],
    )
    app = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
    )
    app.start()
    try:
        project_root = _write_project(tmp_path / "TTS Demo")
        status, _ = _api_request(
            app, "POST", "/api/projects/open", body={"path": str(project_root)}
        )
        assert status == 200

        status, payload = _api_request(app, "GET", "/api/projects/narration/voices")
        assert status == 200
        voice = payload["voices"][0]
        assert voice["value"] == "Microsoft David"
        assert voice["name"] == "Microsoft David"

        status, payload = _api_request(app, "GET", "/api/projects/narration/tts")
        assert status == 200
        assert payload["tts"] is None
        assert payload["documentSha256"]

        status, payload = _api_request(
            app,
            "POST",
            "/api/projects/narration/tts/save",
            body={
                "config": {"engine": "sapi", "voice": voice["value"]},
                "documentSha256": payload["documentSha256"],
            },
        )
        assert status == 200, payload
        assert payload["tts"]["voice"] == "Microsoft David"
        assert payload["documentSha256"]

        status, payload = _api_request(app, "GET", "/api/projects/narration/tts")
        assert status == 200
        assert payload["tts"]["voice"] == "Microsoft David"
    finally:
        app.shutdown()


# ---------------------------------------------------------------------------
# GUI-06.3.2 Narration approval lifecycle tests
# ---------------------------------------------------------------------------


def test_approve_narration_requires_saved_script(service):
    """Approval is rejected when no narration script has been saved."""
    with pytest.raises(ValidationError) as error:
        service.approve_narration()
    assert error.value.code == "narration_script_missing"


def test_approve_narration_creates_hash_bound_approval(service, project_path):
    """Successful approval writes a hash-bound approval and reports approved."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    result = service.approve_narration()

    assert result["approval"]["state"] == "approved"
    assert result["approval"]["reasons"] == []
    assert result["blockers"] == []
    assert result["script_sha256"] is not None
    assert len(result["script_sha256"]) == 64
    assert result["workflow_sha256"] is not None
    assert len(result["workflow_sha256"]) == 64
    # No TTS config saved: legacy approval without TTS binding.
    assert result["tts"] is None
    assert result["settings_sha256"] is None

    # The saved approval is reflected in the current review state.
    current = service.current()
    assert current["review"]["approval"]["state"] == "approved"


def test_approve_narration_with_saved_tts_config(service, project_path):
    """Approval binds to the saved TTS configuration and its settings digest."""
    service.save_tts_config(
        {"engine": "sapi", "voice": "Microsoft David", "options": {"rate": 170}},
        None,
    )

    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    result = service.approve_narration()

    assert result["approval"]["state"] == "approved"
    assert result["tts"] is not None
    assert result["tts"]["engine"] == "sapi"
    assert result["tts"]["voice"] == "Microsoft David"
    assert result["tts"]["options"] == {"rate": 170}
    assert result["settings_sha256"] is not None
    assert len(result["settings_sha256"]) == 64

    # The recorded snapshot digest matches the saved synthesis configuration.
    current_tts = service.current_tts()
    assert current_tts["settings_sha256"] == result["settings_sha256"]


def test_approve_narration_rejects_when_blockers_exist(service, project_path):
    """Approval is rejected when the saved script has review blockers."""
    # Save with empty text: segment stays needs_review and blocks approval.
    draft = service.draft()
    payload = _script_payload(draft["script"])
    saved = service.save(payload, None)

    assert saved["review"]["summary"]["needs_review"] == 1

    with pytest.raises(ValidationError) as error:
        service.approve_narration()
    assert error.value.code == "narration_approval_blocked"
    assert error.value.details.get("blockers")
    assert any("needs_review" in blocker for blocker in error.value.details["blockers"])


def test_approve_narration_stale_after_script_edit(service, project_path):
    """Editing the saved script invalidates approval; re-approve restores it."""
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    saved = service.save(payload, None)

    result = service.approve_narration()
    assert result["approval"]["state"] == "approved"

    # Edit the script text and save.
    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Start the tour again."
    service.save(edited, saved["scriptSha256"])

    # Approval is now stale.
    current = service.current()
    assert current["review"]["approval"]["state"] == "stale"
    assert any(
        "script speech content" in reason
        for reason in current["review"]["approval"]["reasons"]
    )

    # Re-approving succeeds with the updated script hash.
    reapproved = service.approve_narration()
    assert reapproved["approval"]["state"] == "approved"
    assert reapproved["script_sha256"] != result["script_sha256"]


def test_approval_remains_valid_after_synthesis_setting_changes(service, project_path):
    """GUI-06.3.2: WPM, volume and voice changes do not invalidate approval
    of unchanged narration content; the synthesis digest changes instead."""
    service.save_tts_config(
        {"engine": "sapi", "voice": "Voice A", "options": {"rate": 170, "volume": 0.9}},
        None,
    )
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = "Start the tour."
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    service.save(payload, None)

    result = service.approve_narration()
    assert result["approval"]["state"] == "approved"
    first_digest = result["settings_sha256"]
    assert result["synthesis_settings_sha256"] == first_digest

    doc_sha = service.current_tts()["documentSha256"]

    # WPM change: approval stays valid, synthesis digest changes.
    changed = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice A", "options": {"rate": 200, "volume": 0.9}},
        doc_sha,
    )
    assert changed["settings_sha256"] != first_digest
    current = service.current()
    assert current["review"]["approval"]["state"] == "approved"
    assert current["review"]["approval"]["reasons"] == []

    # Volume change: approval stays valid.
    changed = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice A", "options": {"rate": 200, "volume": 0.5}},
        changed["documentSha256"],
    )
    assert service.current()["review"]["approval"]["state"] == "approved"

    # Voice change: approval stays valid.
    changed = service.save_tts_config(
        {"engine": "sapi", "voice": "Voice B", "options": {"rate": 200, "volume": 0.5}},
        changed["documentSha256"],
    )
    assert changed["settings_sha256"] != first_digest
    assert service.current()["review"]["approval"]["state"] == "approved"

    # Editing the script text still stales approval (content binding intact).
    saved = service.current()
    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Start the tour again."
    service.save(edited, saved["scriptSha256"])
    assert service.current()["review"]["approval"]["state"] == "stale"


def test_approve_narration_omitted_segment_not_a_blocker(service, project_path):
    """An intentionally omitted segment with empty text is not an approval blocker."""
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

    # Approval succeeds despite the omitted segment having empty narration text.
    result = service.approve_narration()
    assert result["approval"]["state"] == "approved"
    assert result["blockers"] == []


def test_approve_narration_api_contract(tmp_path):
    """POST /api/projects/narration/approve returns the authoritative approval state."""
    app = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
    )
    app.start()
    try:
        project_root = _write_project(tmp_path / "Approve Demo")
        status, _ = _api_request(
            app, "POST", "/api/projects/open", body={"path": str(project_root)}
        )
        assert status == 200

        # No script yet: approval is rejected.
        status, payload = _api_request(
            app, "POST", "/api/projects/narration/approve", body={}
        )
        assert status == 400
        assert payload["error"]["code"] == "narration_script_missing"

        # Draft and save a valid script.
        status, payload = _api_request(app, "POST", "/api/projects/narration/draft", body={})
        assert status == 200
        script = payload["script"]
        script["segments"][0]["text"] = "Start the tour."
        script["segments"][0]["status"] = "ready"
        script["segments"][0]["review_reasons"] = []

        status, payload = _api_request(
            app,
            "POST",
            "/api/projects/narration/save",
            body={"scriptSha256": None, "script": script},
        )
        assert status == 200

        # Approve: returns the authoritative post-approval state.
        status, payload = _api_request(
            app, "POST", "/api/projects/narration/approve", body={}
        )
        assert status == 200, payload
        assert payload["approval"]["state"] == "approved"
        assert payload["approval"]["reasons"] == []
        assert payload["blockers"] == []
        assert payload["script_sha256"]
        assert len(payload["script_sha256"]) == 64
        assert payload["workflow_sha256"]
        assert len(payload["workflow_sha256"]) == 64
        assert payload["tts"] is None
        assert payload["settings_sha256"] is None

        # GET current confirms the saved approval.
        status, payload = _api_request(app, "GET", "/api/projects/narration")
        assert status == 200
        assert payload["narration"]["review"]["approval"]["state"] == "approved"
    finally:
        app.shutdown()


# ---------------------------------------------------------------------------
# GUI-06.3.3 synthesis service + audio read model tests
# ---------------------------------------------------------------------------

import sys as _sys
import time as _time
import types as _types
import wave as _wave

from vouchreel.app.jobs import JobManager as _JobManager
from vouchreel.narration import NarrationError as _NarrationError
from vouchreel.narration import synthesize_project as _real_synthesize


class _FakeResult:
    def __init__(self, counts):
        self._counts = counts

    def to_dict(self):
        return {
            "manifest": "narration/audio.json",
            "approval_sha256": "0" * 64,
            "engine": "provider",
            "voice": "Fake",
            "counts": self._counts,
            "segments": [],
        }


class _RecordingProvider:
    def __init__(self):
        self.calls = []

    def synthesize(self, text, directory):
        self.calls.append(text)
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        out = directory / f"voice-{len(self.calls)}.wav"
        with _wave.open(str(out), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 1600)
        return out


def _synthesis_service(service, runner=None):
    jobs = _JobManager()
    svc = NarrationService(
        service._projects, jobs=jobs, synthesis_runner=runner or _real_synthesize
    )
    return svc, jobs


def _ready_saved(service, text="Start the tour."):
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = text
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    return service.save(payload, None)


def _wait_job(svc, timeout=10.0):
    deadline = _time.time() + timeout
    while _time.time() < deadline:
        status = svc.synthesis_status()
        job = status["job"]
        if job is not None and job["state"] in {"succeeded", "failed", "cancelled"}:
            return status
        _time.sleep(0.05)
    raise AssertionError("synthesis job did not finish in time")


def _install_gui_provider(monkeypatch, provider):
    module = _types.ModuleType("gui_synth_provider")
    module.provider = provider
    monkeypatch.setitem(_sys.modules, "gui_synth_provider", module)
    return "gui_synth_provider:provider"


def test_synthesis_requires_approval(service):
    svc, jobs = _synthesis_service(service)
    _ready_saved(service)
    with pytest.raises(ConflictError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_not_approved"
    assert jobs.list() == []


def test_synthesis_rejected_when_approval_stale(service):
    svc, jobs = _synthesis_service(service)
    saved = _ready_saved(service)
    service.approve_narration()
    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Changed text."
    service.save(edited, saved["scriptSha256"])
    assert service.current()["review"]["approval"]["state"] == "stale"
    with pytest.raises(ConflictError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_not_approved"
    assert jobs.list() == []


def test_synthesis_missing_engine_config_rejected(service):
    svc, _ = _synthesis_service(service)
    _ready_saved(service)
    service.approve_narration()  # no TTS anywhere
    audio = svc.audio_state()
    assert audio["canSynthesize"] is False
    assert audio["segments"][0]["freshness"] == "missing"
    with pytest.raises(ValidationError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_synthesis_not_ready"


def test_synthesis_job_success_and_audio_current(service, monkeypatch):
    provider = _RecordingProvider()
    spec = _install_gui_provider(monkeypatch, provider)
    svc, _ = _synthesis_service(service)
    service.save_tts_config(
        {"engine": "provider", "provider_spec": spec, "voice": "Narrator One"}, None
    )
    _ready_saved(service)
    service.approve_narration()

    started = svc.start_synthesis()
    assert started["job"]["kind"] == "narration_synthesis"
    assert started["job"]["cancellable"] is False

    status = _wait_job(svc)
    assert status["job"]["state"] == "succeeded"
    assert status["result"]["counts"] == {
        "generated": 1,
        "uploaded": 0,
        "reused_cache": 0,
        "omitted": 0,
    }
    segment = status["audio"]["segments"][0]
    assert segment["freshness"] == "current"
    assert segment["available"] is True
    assert segment["source"] == "generated"
    assert segment["durationSeconds"] > 0
    assert provider.calls == ["Start the tour."]

    # Re-synthesis with unchanged settings reuses cache (no provider calls).
    svc.start_synthesis()
    status = _wait_job(svc)
    assert status["job"]["state"] == "succeeded"
    assert provider.calls == ["Start the tour."]
    assert status["audio"]["segments"][0]["freshness"] == "current"


def test_synthesis_settings_change_stales_audio_and_regenerates(service, monkeypatch):
    provider = _RecordingProvider()
    spec = _install_gui_provider(monkeypatch, provider)
    svc, _ = _synthesis_service(service)
    service.save_tts_config(
        {"engine": "provider", "provider_spec": spec, "voice": "Narrator One"}, None
    )
    _ready_saved(service)
    service.approve_narration()
    svc.start_synthesis()
    assert _wait_job(svc)["audio"]["segments"][0]["freshness"] == "current"

    # Voice change: approval remains valid, audio becomes stale.
    doc_sha = service.current_tts()["documentSha256"]
    service.save_tts_config(
        {"engine": "provider", "provider_spec": spec, "voice": "Narrator Two"},
        doc_sha,
    )
    audio = svc.audio_state()
    assert audio["approval"]["state"] == "approved"
    assert audio["segments"][0]["freshness"] == "stale"

    svc.start_synthesis()
    status = _wait_job(svc)
    assert status["job"]["state"] == "succeeded"
    assert len(provider.calls) == 2
    assert status["audio"]["segments"][0]["freshness"] == "current"
    assert status["audio"]["segments"][0]["voice"] == "Narrator Two"


def test_synthesis_engine_failure_preserves_state(service, monkeypatch):
    def failing_runner(_path):
        raise _NarrationError("Step 1: synthetic engine outage")

    svc, _ = _synthesis_service(
        service, runner=failing_runner
    )
    service.save_tts_config(
        {"engine": "provider", "provider_spec": "x:y", "voice": "V"}, None
    )
    _ready_saved(service)
    service.approve_narration()

    svc.start_synthesis()
    status = _wait_job(svc)
    assert status["job"]["state"] == "failed"
    assert status["job"]["error"]["code"] == "narration_synthesis_failed"
    assert "outage" in status["job"]["error"]["message"]
    assert status["result"] is None
    assert status["audio"]["segments"][0]["freshness"] == "missing"


def test_synthesis_omitted_segment_excluded(service):
    svc, _ = _synthesis_service(service)
    draft = service.draft()
    payload = _script_payload(draft["script"])
    payload["segments"][0]["text"] = ""
    payload["segments"][0]["disposition"] = "omitted"
    payload["segments"][0]["omission_reason"] = "self_explanatory"
    payload["segments"][0]["status"] = "ready"
    payload["segments"][0]["review_reasons"] = []
    service.save(payload, None)
    service.approve_narration()

    audio = svc.audio_state()
    assert audio["canSynthesize"] is True
    assert audio["segments"][0]["freshness"] == "omitted"

    svc.start_synthesis()
    status = _wait_job(svc)
    assert status["job"]["state"] == "succeeded"
    assert status["result"]["counts"]["omitted"] == 1
    assert status["audio"]["segments"][0]["freshness"] == "omitted"


def test_synthesis_invalid_approval_rejected(service):
    """A tampered approval is invalid and can never start synthesis."""
    svc, jobs = _synthesis_service(service)
    service.save_tts_config(
        {"engine": "provider", "provider_spec": "x:y", "voice": "V"}, None
    )
    _ready_saved(service)
    service.approve_narration()
    approval_file = service._projects.require_current().path.parent / "narration" / "approval.json"
    approval_payload = json.loads(approval_file.read_text(encoding="utf-8"))
    approval_payload["schema_version"] = 999
    approval_file.write_text(json.dumps(approval_payload), encoding="utf-8")
    assert service.current()["review"]["approval"]["state"] == "invalid"
    assert svc.audio_state()["canSynthesize"] is False
    with pytest.raises(ConflictError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_not_approved"
    assert jobs.list() == []


def test_synthesis_unavailable_engine_rejected(service):
    """Missing engine dependencies block synthesis before a job is created."""
    svc, jobs = _synthesis_service(service)
    service.save_tts_config(
        {"engine": "sapi", "voice": "Microsoft David"}, None
    )
    _ready_saved(service)
    service.approve_narration()
    svc.available_engines = lambda: {
        "engines": [
            {
                "engine": "sapi",
                "available": False,
                "diagnostic": "pyttsx3 is not installed.",
                "install_hint": "Install optional SAPI5 TTS.",
            }
        ]
    }
    audio = svc.audio_state()
    assert audio["engineAvailable"] is False
    assert "pyttsx3" in (audio["engineDiagnostic"] or "")
    assert audio["canSynthesize"] is False
    with pytest.raises(ValidationError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_synthesis_not_ready"
    assert error.value.details.get("readyReasons")
    assert jobs.list() == []


def test_synthesis_job_lifecycle_and_repeat_guard(service):
    """Active jobs report truthful states and reject concurrent requests."""
    import threading

    started = threading.Event()
    release = threading.Event()

    def gated_runner(_path):
        started.set()
        release.wait(5)
        return _FakeResult(
            {"generated": 1, "uploaded": 0, "reused_cache": 0, "omitted": 0}
        )

    svc, _ = _synthesis_service(service, runner=gated_runner)
    service.save_tts_config(
        {"engine": "provider", "provider_spec": "x:y", "voice": "V"}, None
    )
    _ready_saved(service)
    service.approve_narration()

    created = svc.start_synthesis()
    assert created["job"]["state"] in {"pending", "running"}
    assert started.wait(5)
    deadline = _time.time() + 5
    active_status = None
    while _time.time() < deadline:
        active_status = svc.synthesis_status()
        if active_status["job"]["state"] == "running":
            break
        _time.sleep(0.02)
    assert active_status is not None
    assert active_status["job"]["state"] == "running"
    # Status polling returns the pre-run audio snapshot while active.
    assert active_status["audio"]["segments"][0]["freshness"] == "missing"

    with pytest.raises(ConflictError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_synthesis_already_running"

    release.set()
    final = _wait_job(svc)
    assert final["job"]["state"] == "succeeded"
    assert final["result"]["counts"]["generated"] == 1


def test_synthesis_script_edit_stales_audio(service, monkeypatch):
    """Editing narration text stales both approval and previously generated audio."""
    provider = _RecordingProvider()
    spec = _install_gui_provider(monkeypatch, provider)
    svc, _ = _synthesis_service(service)
    service.save_tts_config(
        {"engine": "provider", "provider_spec": spec, "voice": "Narrator One"}, None
    )
    saved = _ready_saved(service)
    service.approve_narration()
    svc.start_synthesis()
    assert _wait_job(svc)["audio"]["segments"][0]["freshness"] == "current"

    edited = _script_payload(saved["script"])
    edited["segments"][0]["text"] = "Edited narration text."
    service.save(edited, saved["scriptSha256"])

    audio = svc.audio_state()
    assert audio["approval"]["state"] == "stale"
    assert audio["segments"][0]["freshness"] == "stale"
    assert "different narration text" in (audio["segments"][0]["error"] or "")
    with pytest.raises(ConflictError) as error:
        svc.start_synthesis()
    assert error.value.code == "narration_not_approved"


def test_synthesis_failure_preserves_existing_audio(service, monkeypatch):
    """A failed regeneration leaves previously committed audio current."""
    provider = _RecordingProvider()
    spec = _install_gui_provider(monkeypatch, provider)
    svc, _ = _synthesis_service(service)
    service.save_tts_config(
        {"engine": "provider", "provider_spec": spec, "voice": "Narrator One"}, None
    )
    _ready_saved(service)
    service.approve_narration()
    svc.start_synthesis()
    assert _wait_job(svc)["audio"]["segments"][0]["freshness"] == "current"

    def failing_runner(_path):
        raise _NarrationError("Step 1: synthetic outage")

    failing_svc, _ = _synthesis_service(service, runner=failing_runner)
    failing_svc.start_synthesis()
    status = _wait_job(failing_svc)
    assert status["job"]["state"] == "failed"
    assert status["audio"]["segments"][0]["freshness"] == "current"
    assert status["audio"]["segments"][0]["available"] is True


def test_synthesis_api_contract(tmp_path):
    def fake_runner(_path):
        return _FakeResult(
            {"generated": 1, "uploaded": 0, "reused_cache": 0, "omitted": 0}
        )

    app = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
        narration_synthesis_runner=fake_runner,
    )
    app.start()
    try:
        project_root = _write_project(tmp_path / "Synth Demo")
        status, _ = _api_request(
            app, "POST", "/api/projects/open", body={"path": str(project_root)}
        )
        assert status == 200

        # No script/approval: synthesis rejected before any job.
        status, payload = _api_request(
            app, "POST", "/api/projects/narration/synthesize", body={}
        )
        assert status == 409
        assert payload["error"]["code"] == "narration_not_approved"

        status, payload = _api_request(
            app, "GET", "/api/projects/narration/synthesis"
        )
        assert status == 200
        assert payload["job"] is None
        assert payload["audio"]["scriptAvailable"] is False

        # Ready script + provider config + approval.
        status, payload = _api_request(app, "POST", "/api/projects/narration/draft", body={})
        script = payload["script"]
        script["segments"][0]["text"] = "Start the tour."
        script["segments"][0]["status"] = "ready"
        script["segments"][0]["review_reasons"] = []
        status, payload = _api_request(
            app,
            "POST",
            "/api/projects/narration/save",
            body={"scriptSha256": None, "script": script},
        )
        assert status == 200
        doc_sha = payload["narration"]["scriptSha256"]

        status, payload = _api_request(app, "GET", "/api/projects/narration/tts")
        status, payload = _api_request(
            app,
            "POST",
            "/api/projects/narration/tts/save",
            body={
                "config": {
                    "engine": "provider",
                    "provider_spec": "fake:provider",
                    "voice": "Narrator",
                },
                "documentSha256": payload["documentSha256"],
            },
        )
        assert status == 200, payload

        status, payload = _api_request(
            app, "POST", "/api/projects/narration/approve", body={}
        )
        assert status == 200, payload

        status, payload = _api_request(
            app, "POST", "/api/projects/narration/synthesize", body={}
        )
        assert status == 200, payload
        assert payload["job"]["kind"] == "narration_synthesis"
        assert payload["job"]["cancellable"] is False

        deadline = _time.time() + 10
        final = None
        while _time.time() < deadline:
            status, payload = _api_request(
                app, "GET", "/api/projects/narration/synthesis"
            )
            assert status == 200
            if payload["job"] and payload["job"]["state"] in {
                "succeeded",
                "failed",
                "cancelled",
            }:
                final = payload
                break
            _time.sleep(0.05)
        assert final is not None
        assert final["job"]["state"] == "succeeded"
        assert final["result"]["counts"]["generated"] == 1
        assert final["audio"]["segments"][0]["id"] == "seg-001"
        assert final["audio"]["segments"][0]["freshness"] == "missing"
    finally:
        app.shutdown()
