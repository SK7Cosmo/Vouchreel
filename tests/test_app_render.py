"""GUI-05.1 render job service: fresh runs, terminal manifest and read model."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import threading
import time

import pytest
from typer.testing import CliRunner
import yaml

import vouchreel.cli as cli
import vouchreel.doctor as doctor
import vouchreel.app.rendering as rendering
from vouchreel.app.runtime import Application
from vouchreel.config import load_project
from vouchreel.narration import NarrationError
from vouchreel.verification import _project_hash


def request(application, method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", application.api.port, timeout=10)
    headers = {"Authorization": f"Bearer {application.token}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body)
    connection.request(method, path, body=data, headers=headers)
    response = connection.getresponse()
    payload = json.loads(response.read().decode("utf-8"))
    connection.close()
    return response.status, payload


def binary_request(application, method, path, *, token="__default__", headers=None):
    connection = http.client.HTTPConnection(
        "127.0.0.1", application.api.port, timeout=10
    )
    outgoing = dict(headers or {})
    if token == "__default__":
        outgoing["Authorization"] = f"Bearer {application.token}"
    elif token is not None:
        outgoing["Authorization"] = f"Bearer {token}"
    connection.request(method, path, headers=outgoing)
    response = connection.getresponse()
    payload = response.read()
    response_headers = {
        key.lower(): value for key, value in response.getheaders()
    }
    connection.close()
    return response.status, response_headers, payload


def json_payload(headers, payload):
    assert headers.get("content-type", "").startswith("application/json")
    return json.loads(payload.decode("utf-8"))


def wait_for_job(application, job_id, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, payload = request(application, "GET", f"/api/jobs/{job_id}")
        assert status == 200
        job = payload["job"]
        if job["state"] in {"succeeded", "failed", "cancelled"}:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def rewrite_saved_caption(project_dir, caption):
    """Modify workflow.yaml on disk without going through ProjectService."""
    path = project_dir / "workflow.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["workflow"][0]["caption"] = caption
    path.write_text(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def succeeded_evidence(output_dir, *, duration=12.5, marker="run", steps=2, assertions=1):
    """Fake engine output: a real file plus validated CLI-compatible evidence."""
    video = output_dir / "walkthrough.mp4"
    video.write_bytes(f"fake mp4 {marker}".encode("utf-8"))
    (output_dir / "visual-report.json").write_text(
        json.dumps({"summary": {"scenes": 1}, "warnings": [], "notes": []}),
        encoding="utf-8",
    )
    return {
        "path": str(video.resolve()),
        "duration_seconds": duration,
        "resolution": [1920, 1080],
        "fps": 30,
        "decode": "passed",
        "audio": {"codec": "aac", "decode": "passed"},
        "bytes": video.stat().st_size,
        "steps_passed": steps,
        "assertions_passed": assertions,
        "visual": {
            "scenes": 1,
            "zoomed": 0,
            "camera_limited": 0,
            "caption_overflow": 0,
            "warnings": ["Layout note"],
            "notes": ["Checked"],
            "report": "visual-report.json",
        },
    }


@pytest.fixture
def apps(tmp_path):
    """Factory that starts applications with a fresh project and cleans up."""
    created: list[Application] = []

    def start(runner=None, preflight_runner=None, folder_opener=None):
        parent = tmp_path / f"Projects-{len(created)}"
        parent.mkdir()
        application = Application(
            recent_path=tmp_path / "state" / f"recent-{len(created)}.json",
            static_dir=tmp_path / "static",
            render_runner=runner,
            render_preflight_runner=preflight_runner,
            render_folder_opener=folder_opener,
        )
        application.start()
        created.append(application)
        status, payload = request(
            application,
            "POST",
            "/api/projects/create",
            {"name": "Render Demo", "parent": str(parent)},
        )
        assert status == 200
        return application, Path(payload["project"]["directory"])

    yield start
    for application in created:
        application.shutdown()


def test_render_routes_require_open_project(tmp_path):
    application = Application(
        recent_path=tmp_path / "recent.json", static_dir=tmp_path / "static"
    )
    application.start()
    try:
        status, payload = request(application, "GET", "/api/projects/render")
        assert status == 409 and payload["error"]["code"] == "no_project"
        status, payload = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 409 and payload["error"]["code"] == "no_project"
        status, payload = request(
            application, "GET", "/api/projects/render/preflight"
        )
        assert status == 409 and payload["error"]["code"] == "no_project"
        status, payload = request(
            application,
            "POST",
            "/api/projects/render/open-folder",
            {"runId": "run-20260101T000000Z-abcdef"},
        )
        assert status == 409 and payload["error"]["code"] == "no_project"
        status, headers, body = binary_request(
            application,
            "GET",
            "/api/projects/render/runs/run-20260101T000000Z-abcdef/artifacts/video",
        )
        assert status == 409
        assert json_payload(headers, body)["error"]["code"] == "no_project"
    finally:
        application.shutdown()


def test_render_success_report_manifest_and_read_model(apps):
    calls = []

    def runner(project_path, output_dir):
        calls.append((project_path, output_dir))
        assert project_path.is_file()
        assert list(output_dir.iterdir()) == []
        return succeeded_evidence(output_dir, duration=12.5, marker="first")

    application, project_dir = apps(runner)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    job = payload["job"]
    assert job["kind"] == "render"
    assert job["title"] == "Render walkthrough"
    assert job["cancellable"] is False
    assert job["state"] == "pending"
    run_id = payload["runId"]
    assert run_id.startswith("run-")
    assert payload["runPath"] == f"output/render/{run_id}"

    finished = wait_for_job(application, job["id"])
    assert finished["state"] == "succeeded", finished
    assert finished["cancellable"] is False
    assert len(calls) == 1
    assert calls[0][0].resolve() == (project_dir / "workflow.yaml").resolve()
    run_dir = project_dir / payload["runPath"]
    assert calls[0][1] == run_dir

    # CLI-compatible report.json is on disk untouched (including absolute path).
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["decode"] == "passed"
    assert report["steps_passed"] == 2
    assert report["assertions_passed"] == 1
    assert report["path"] == str((run_dir / "walkthrough.mp4").resolve())

    manifest = json.loads((run_dir / "render-run.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == rendering.MANIFEST_SCHEMA
    assert manifest["runId"] == run_id
    assert manifest["jobId"] == job["id"]
    assert manifest["status"] == "succeeded"
    assert manifest["projectSha256"] == _project_hash(
        load_project(project_dir / "workflow.yaml")
    )
    assert manifest["createdAt"]
    assert manifest["startedAt"]
    assert manifest["finishedAt"]
    assert manifest["outputPath"] == f"{payload['runPath']}/walkthrough.mp4"
    assert manifest["output"]["filename"] == "walkthrough.mp4"
    assert manifest["output"]["durationSeconds"] == 12.5
    assert manifest["output"]["resolution"] == [1920, 1080]
    assert manifest["output"]["fps"] == 30
    assert manifest["output"]["decode"] == "passed"
    assert manifest["output"]["audio"] == {"codec": "aac", "decode": "passed"}
    assert manifest["output"]["stepsPassed"] == 2
    assert manifest["output"]["assertionsPassed"] == 1
    assert manifest["output"]["visual"] == {
        "summary": {
            "scenes": 1,
            "zoomed": 0,
            "camera_limited": 0,
            "caption_overflow": 0,
        },
        "warnings": ["Layout note"],
        "notes": ["Checked"],
        "report": "visual-report.json",
    }
    assert manifest["error"] is None

    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = payload["render"]
    assert latest["available"] is True
    assert latest["runId"] == run_id
    assert latest["runPath"] == f"output/render/{run_id}"
    assert latest["matchesCurrentProject"] is True
    assert latest["activeJob"] is None
    assert latest["run"]["status"] == "succeeded"
    assert latest["run"]["projectSha256"] == manifest["projectSha256"]
    assert latest["run"]["output"]["durationSeconds"] == 12.5
    assert latest["run"]["output"]["visual"]["summary"]["scenes"] == 1
    assert latest["run"]["error"] is None

    dump = json.dumps(payload)
    assert str(project_dir) not in dump
    assert str(project_dir.resolve()) not in dump
    assert str(run_dir) not in dump
    assert "Traceback" not in dump


def test_runs_use_fresh_unique_directories_and_never_overwrite(apps):
    seen = []

    def runner(project_path, output_dir):
        assert list(output_dir.iterdir()) == []
        seen.append(output_dir)
        index = len(seen)
        return succeeded_evidence(
            output_dir, duration=8.0 + index, marker=f"attempt-{index}"
        )

    application, project_dir = apps(runner)
    status, first = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, first["job"]["id"])["state"] == "succeeded"
    first_dir = project_dir / first["runPath"]
    first_report = (first_dir / "report.json").read_bytes()
    first_video = (first_dir / "walkthrough.mp4").read_bytes()

    status, second = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, second["job"]["id"])["state"] == "succeeded"
    assert second["runId"] != first["runId"]
    assert seen[0] != seen[1]
    assert sorted((project_dir / "output" / "render").glob("run-*")) == sorted(
        [first_dir, project_dir / second["runPath"]]
    )
    assert (first_dir / "report.json").read_bytes() == first_report
    assert (first_dir / "walkthrough.mp4").read_bytes() == first_video
    assert json.loads(first_report)["duration_seconds"] == 9.0
    assert json.loads((first_dir / "render-run.json").read_text())["status"] == "succeeded"
    assert json.loads(
        (project_dir / second["runPath"] / "report.json").read_text()
    )["duration_seconds"] == 10.0
    status, payload = request(application, "GET", "/api/projects/render")
    assert payload["render"]["runId"] == second["runId"]


def test_default_runner_delegates_to_cli_pipeline_and_writes_report(apps, monkeypatch):
    calls = {}

    def fake_render_project(
        project, output, *, write_resolved_project=False, on_stage=None
    ):
        calls["project"] = project
        calls["output"] = output
        calls["write_resolved_project"] = write_resolved_project
        calls["on_stage"] = on_stage
        return succeeded_evidence(output, duration=7.0, marker="cli")

    monkeypatch.setattr(cli, "render_project", fake_render_project)
    application, project_dir = apps(None)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    finished = wait_for_job(application, payload["job"]["id"])
    assert finished["state"] == "succeeded", finished
    assert callable(calls["on_stage"])
    assert calls["project"].resolve() == (project_dir / "workflow.yaml").resolve()
    assert calls["output"].parent.resolve() == (
        project_dir / "output" / "render"
    ).resolve()
    assert calls["output"].name == payload["runId"]
    assert calls["write_resolved_project"] is True
    run_dir = project_dir / payload["runPath"]
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["duration_seconds"] == 7.0
    assert report["path"] == str((run_dir / "walkthrough.mp4").resolve())
    manifest = json.loads((run_dir / "render-run.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "succeeded"
    assert manifest["output"]["durationSeconds"] == 7.0


def test_failed_render_manifest_and_safe_error_without_success(apps):
    def failing_runner(project_path, output_dir):
        (output_dir / "walkthrough.mp4").write_bytes(b"partial output")
        raise RuntimeError(f"secret-token-123 failed at {project_path}")

    application, project_dir = apps(failing_runner)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    job_id = payload["job"]["id"]
    run_dir = project_dir / payload["runPath"]
    finished = wait_for_job(application, job_id)
    assert finished["state"] == "failed"
    assert finished["cancellable"] is False
    assert finished["error"]["code"] == "render_failed"
    assert "secret-token-123" not in json.dumps(finished)
    assert str(project_dir) not in json.dumps(finished)
    assert "Traceback" not in json.dumps(finished)

    manifest_text = (run_dir / "render-run.json").read_text(encoding="utf-8")
    manifest = json.loads(manifest_text)
    assert manifest["schema"] == 1
    assert manifest["runId"] == payload["runId"]
    assert manifest["jobId"] == job_id
    assert manifest["status"] == "failed"
    assert manifest["projectSha256"]
    assert manifest["startedAt"] and manifest["finishedAt"]
    assert manifest["outputPath"] is None
    assert manifest["output"] is None
    assert manifest["error"]["code"] == "render_failed"
    assert manifest["error"]["message"]
    assert "secret-token-123" not in manifest_text
    assert str(project_dir) not in manifest_text
    assert not (run_dir / "report.json").exists()

    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = payload["render"]
    assert latest["available"] is True
    assert latest["matchesCurrentProject"] is True
    assert latest["run"]["status"] == "failed"
    assert latest["run"]["output"] is None
    assert latest["run"]["outputPath"] is None
    assert latest["run"]["error"]["code"] == "render_failed"
    dump = json.dumps(payload)
    assert "secret-token-123" not in dump
    assert str(project_dir) not in dump
    assert "Traceback" not in dump


def test_unvalidated_output_is_failure_and_next_attempt_is_distinct(apps):
    attempts = []

    def runner(project_path, output_dir):
        attempts.append(output_dir)
        video = output_dir / "walkthrough.mp4"
        video.write_bytes(b"not validated")
        if len(attempts) == 1:
            return {
                "path": str(video.resolve()),
                "duration_seconds": 1.0,
                "resolution": [1920, 1080],
                "fps": 30,
                "decode": "failed",
                "bytes": 13,
            }
        return succeeded_evidence(output_dir, duration=2.0, marker="valid")

    application, project_dir = apps(runner)
    status, first = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, first["job"]["id"])["state"] == "failed"
    first_dir = project_dir / first["runPath"]
    first_manifest = json.loads(
        (first_dir / "render-run.json").read_text(encoding="utf-8")
    )
    assert first_manifest["status"] == "failed"
    assert first_manifest["output"] is None
    assert not (first_dir / "report.json").exists()
    status, payload = request(application, "GET", "/api/projects/render")
    assert payload["render"]["run"]["status"] == "failed"
    assert payload["render"]["run"]["output"] is None

    status, second = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, second["job"]["id"])["state"] == "succeeded"
    assert second["runId"] != first["runId"]
    assert attempts[0] != attempts[1]
    assert json.loads(
        (first_dir / "render-run.json").read_text(encoding="utf-8")
    )["status"] == "failed"
    assert json.loads(
        (project_dir / second["runPath"] / "render-run.json").read_text(
            encoding="utf-8"
        )
    )["status"] == "succeeded"
    status, payload = request(application, "GET", "/api/projects/render")
    assert payload["render"]["runId"] == second["runId"]
    assert payload["render"]["run"]["status"] == "succeeded"


def test_narration_failure_maps_to_safe_code(apps):
    def runner(project_path, output_dir):
        raise NarrationError(f"managed narration invalid at {project_path}")

    application, project_dir = apps(runner)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    finished = wait_for_job(application, payload["job"]["id"])
    assert finished["state"] == "failed"
    assert finished["error"]["code"] == "render_preflight_failed"
    dump = json.dumps(finished)
    assert "managed narration invalid" not in dump
    assert str(project_dir) not in dump
    manifest = json.loads(
        (project_dir / payload["runPath"] / "render-run.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["status"] == "failed"
    assert manifest["error"]["code"] == "render_preflight_failed"


def test_output_facts_can_omit_optional_evidence(apps):
    def runner(project_path, output_dir):
        video = output_dir / "walkthrough.mp4"
        video.write_bytes(b"x")
        return {
            "path": str(video.resolve()),
            "duration_seconds": 1.0,
            "resolution": [1920, 1080],
            "fps": 30,
            "decode": "passed",
            "bytes": 1,
        }

    application, project_dir = apps(runner)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    status, payload = request(application, "GET", "/api/projects/render")
    output = payload["render"]["run"]["output"]
    assert output["audio"] is None
    assert output["visual"] is None
    assert output["stepsPassed"] is None
    assert output["assertionsPassed"] is None


def test_missing_manifest_is_reported_incomplete_not_success(apps):
    def unused_runner(project_path, output_dir):
        raise AssertionError("runner should not be called")

    application, project_dir = apps(unused_runner)
    run_dir = project_dir / "output" / "render" / "run-20260101T000000Z-abcdef"
    run_dir.mkdir(parents=True)
    (run_dir / "walkthrough.mp4").write_bytes(b"left behind")
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = payload["render"]
    assert latest["available"] is True
    assert latest["runId"] == "run-20260101T000000Z-abcdef"
    assert latest["runPath"] == "output/render/run-20260101T000000Z-abcdef"
    assert latest["matchesCurrentProject"] is None
    assert latest["activeJob"] is None
    assert latest["run"]["status"] == "incomplete"
    assert latest["run"]["output"] is None
    assert latest["run"]["error"] is None
    assert str(project_dir) not in json.dumps(payload)


@pytest.mark.parametrize(
    "manifest_text",
    [
        "{broken json",
        json.dumps({"schema": 1, "runId": "run-bad"}),
        json.dumps(
            {
                "schema": 1,
                "runId": "run-bad",
                "jobId": "job-1",
                "status": "succeeded",
                "projectSha256": "abc",
                "createdAt": "2026-01-01T00:00:00+00:00",
                "startedAt": "2026-01-01T00:00:00+00:00",
                "finishedAt": "2026-01-01T00:00:00+00:00",
                "outputPath": "output/render/run-bad/walkthrough.mp4",
                "output": None,
                "error": None,
            }
        ),
    ],
)
def test_malformed_manifest_is_safe_error(apps, manifest_text):
    def unused_runner(project_path, output_dir):
        raise AssertionError("runner should not be called")

    application, project_dir = apps(unused_runner)
    run_dir = project_dir / "output" / "render" / "run-bad"
    run_dir.mkdir(parents=True)
    (run_dir / "render-run.json").write_text(manifest_text, encoding="utf-8")
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 500
    assert payload["error"]["code"] == "render_run_invalid"
    dump = json.dumps(payload)
    assert str(project_dir) not in dump
    assert str(run_dir) not in dump
    assert "Traceback" not in dump


def test_manifest_and_report_use_atomic_writes(apps, monkeypatch):
    writes = []
    real_atomic_write = rendering.atomic_write_text

    def spy(path, content):
        writes.append(Path(path))
        return real_atomic_write(path, content)

    monkeypatch.setattr(rendering, "atomic_write_text", spy)
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    run_dir = project_dir / payload["runPath"]
    assert run_dir / "report.json" in writes
    assert run_dir / "render-run.json" in writes
    assert not list(run_dir.glob(".*.tmp"))
    assert not list(run_dir.glob(".render-run.json.*"))
    assert not list(run_dir.glob(".report.json.*"))


def test_manifest_write_failure_never_reports_success(apps, monkeypatch):
    real_atomic_write = rendering.atomic_write_text

    def failing_write(path, content):
        if Path(path).name == "render-run.json":
            raise OSError("disk full secret-token-456")
        return real_atomic_write(path, content)

    monkeypatch.setattr(rendering, "atomic_write_text", failing_write)
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    finished = wait_for_job(application, payload["job"]["id"])
    assert finished["state"] == "failed"
    assert finished["error"]["code"] == "render_failed"
    assert "secret-token-456" not in json.dumps(finished)
    run_dir = project_dir / payload["runPath"]
    assert not (run_dir / "render-run.json").is_file()
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    assert payload["render"]["run"]["status"] == "incomplete"
    assert payload["render"]["run"]["output"] is None


def test_saved_document_hash_staleness_after_project_edit(apps):
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    status, payload = request(application, "GET", "/api/projects/render")
    assert payload["render"]["matchesCurrentProject"] is True
    original_sha = payload["render"]["run"]["projectSha256"]

    status, payload = request(application, "GET", "/api/projects/document")
    document = payload["document"]
    workflow = document["source"]["workflow"]
    workflow[0] = {**workflow[0], "caption": "Changed after render"}
    status, _ = request(
        application,
        "POST",
        "/api/projects/update",
        {"documentSha256": document["sha256"], "patch": {"workflow": workflow}},
    )
    assert status == 200

    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = payload["render"]
    assert latest["available"] is True
    assert latest["run"]["status"] == "succeeded"
    assert latest["matchesCurrentProject"] is False
    assert latest["run"]["projectSha256"] == original_sha
    assert latest["run"]["projectSha256"] != _project_hash(
        load_project(project_dir / "workflow.yaml")
    )


def test_second_attempt_hashes_updated_saved_document(apps):
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    status, first = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, first["job"]["id"])["state"] == "succeeded"
    status, payload = request(application, "GET", "/api/projects/document")
    document = payload["document"]
    workflow = document["source"]["workflow"]
    workflow[0] = {**workflow[0], "caption": "Fresh"}
    status, _ = request(
        application,
        "POST",
        "/api/projects/update",
        {"documentSha256": document["sha256"], "patch": {"workflow": workflow}},
    )
    assert status == 200
    status, second = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, second["job"]["id"])["state"] == "succeeded"
    status, payload = request(application, "GET", "/api/projects/render")
    assert payload["render"]["runId"] == second["runId"]
    assert payload["render"]["matchesCurrentProject"] is True


def test_concurrent_render_is_refused_and_active_job_is_reported(apps):
    gate = threading.Event()
    started = threading.Event()

    def blocking_runner(project_path, output_dir):
        started.set()
        assert gate.wait(timeout=10)
        return succeeded_evidence(output_dir)

    application, project_dir = apps(blocking_runner)
    try:
        status, payload = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        first_job = payload["job"]["id"]
        assert started.wait(timeout=10)

        status, payload = request(application, "GET", "/api/projects/render")
        assert status == 200
        latest = payload["render"]
        assert latest["activeJob"] is not None
        assert latest["activeJob"]["id"] == first_job
        assert latest["activeJob"]["cancellable"] is False
        assert latest["available"] is True
        assert latest["run"]["status"] == "incomplete"

        status, payload = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 409
        assert payload["error"]["code"] == "render_already_running"

        status, payload = request(
            application, "POST", "/api/projects/render/cancel", {}
        )
        assert status == 404
        assert payload["error"]["code"] == "endpoint_not_found"

        gate.set()
        finished = wait_for_job(application, first_job)
        assert finished["state"] == "succeeded"
        status, payload = request(application, "GET", "/api/projects/render")
        assert payload["render"]["activeJob"] is None

        status, third = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert wait_for_job(application, third["job"]["id"])["state"] == "succeeded"
    finally:
        gate.set()


def test_service_preserves_narration_side_effect_and_writes_no_other_project_files(apps):
    def runner(project_path, output_dir):
        plan = project_path.parent / "narration" / "plan.json"
        plan.parent.mkdir(exist_ok=True)
        plan.write_text('{"plan": "managed"}', encoding="utf-8")
        return succeeded_evidence(output_dir)

    application, project_dir = apps(runner)
    workflow_before = (project_dir / "workflow.yaml").read_bytes()
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"

    assert (project_dir / "workflow.yaml").read_bytes() == workflow_before
    assert (project_dir / "narration" / "plan.json").read_text(
        encoding="utf-8"
    ) == '{"plan": "managed"}'
    assert not (project_dir / "output" / "verification").exists()
    files = {
        path.relative_to(project_dir).as_posix()
        for path in project_dir.rglob("*")
        if path.is_file()
    }
    allowed_prefix = f"{payload['runPath']}/"
    assert files == {
        "workflow.yaml",
        "narration/plan.json",
        f"{allowed_prefix}walkthrough.mp4",
        f"{allowed_prefix}visual-report.json",
        f"{allowed_prefix}report.json",
        f"{allowed_prefix}render-run.json",
    }


def test_saved_file_hash_used_for_render_and_latest_staleness(apps):
    opened_sessions = []
    seen_captions = []

    def runner(project_path, output_dir):
        seen_captions.append(
            yaml.safe_load(project_path.read_text(encoding="utf-8"))["workflow"][0][
                "caption"
            ]
        )
        return succeeded_evidence(output_dir)

    application, project_dir = apps(runner)
    opened_sessions.append(application.projects.current().project)
    stale_hash = _project_hash(opened_sessions[0])

    rewrite_saved_caption(project_dir, "Externally edited before render")
    saved_hash = _project_hash(load_project(project_dir / "workflow.yaml"))
    assert saved_hash != stale_hash

    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    assert seen_captions == ["Externally edited before render"]
    manifest = json.loads(
        (project_dir / payload["runPath"] / "render-run.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["status"] == "succeeded"
    assert manifest["projectSha256"] == saved_hash
    assert manifest["projectSha256"] != stale_hash

    status, latest_response = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = latest_response["render"]
    assert latest["matchesCurrentProject"] is True
    assert latest["run"]["projectSha256"] == saved_hash

    # Change the saved file externally after the completed render; the
    # in-memory session is still the original opened project.
    rewrite_saved_caption(project_dir, "Externally edited after render")
    changed_hash = _project_hash(load_project(project_dir / "workflow.yaml"))
    assert changed_hash != saved_hash
    assert _project_hash(application.projects.current().project) == stale_hash
    status, latest_response = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = latest_response["render"]
    assert latest["available"] is True
    assert latest["run"]["status"] == "succeeded"
    assert latest["run"]["projectSha256"] == saved_hash
    assert latest["matchesCurrentProject"] is False
    assert str(project_dir) not in json.dumps(latest_response)


def test_saved_file_change_between_hash_and_execution_fails_safely(
    apps, monkeypatch
):
    real_hash = rendering._saved_project_hash
    hash_calls = []

    def changing_hash(project_path):
        hash_calls.append(project_path)
        if len(hash_calls) == 2:
            rewrite_saved_caption(
                project_path.parent, "Changed before worker execution"
            )
        return real_hash(project_path)

    monkeypatch.setattr(rendering, "_saved_project_hash", changing_hash)
    invoked = []

    def runner(project_path, output_dir):
        invoked.append(True)
        return succeeded_evidence(output_dir)

    application, project_dir = apps(runner)
    original_hash = real_hash(project_dir / "workflow.yaml")
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    finished = wait_for_job(application, payload["job"]["id"])
    assert finished["state"] == "failed"
    assert finished["error"]["code"] == "render_failed"
    assert invoked == []
    assert len(hash_calls) == 2
    run_dir = project_dir / payload["runPath"]
    manifest_text = (run_dir / "render-run.json").read_text(encoding="utf-8")
    manifest = json.loads(manifest_text)
    assert manifest["status"] == "failed"
    assert manifest["output"] is None
    assert manifest["projectSha256"] == original_hash
    assert manifest["error"] == {
        "code": "render_failed",
        "message": rendering._PROJECT_CHANGED_MESSAGE,
    }
    assert not (run_dir / "report.json").exists()
    assert not (run_dir / "walkthrough.mp4").exists()
    assert str(project_dir) not in manifest_text
    assert "Traceback" not in json.dumps(finished)

    status, latest_response = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = latest_response["render"]
    assert latest["run"]["status"] == "failed"
    assert latest["matchesCurrentProject"] is False
    assert str(project_dir) not in json.dumps(latest_response)


def test_saved_file_change_during_render_fails_safely(apps):
    original_hash_holder = {}
    ran = []

    def runner(project_path, output_dir):
        ran.append(True)
        evidence = succeeded_evidence(output_dir, duration=9.0, marker="during")
        rewrite_saved_caption(project_path.parent, "Changed during render")
        return evidence

    application, project_dir = apps(runner)
    original_hash_holder["hash"] = _project_hash(
        load_project(project_dir / "workflow.yaml")
    )
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    finished = wait_for_job(application, payload["job"]["id"])
    assert ran == [True]
    assert finished["state"] == "failed"
    assert finished["error"] == {
        "code": "render_failed",
        "message": rendering._PROJECT_CHANGED_MESSAGE,
    }
    assert str(project_dir) not in json.dumps(finished)
    assert "Traceback" not in json.dumps(finished)

    run_dir = project_dir / payload["runPath"]
    manifest = json.loads(
        (run_dir / "render-run.json").read_text(encoding="utf-8")
    )
    assert manifest["status"] == "failed"
    assert manifest["outputPath"] is None
    assert manifest["output"] is None
    assert manifest["projectSha256"] == original_hash_holder["hash"]
    assert manifest["error"] == {
        "code": "render_failed",
        "message": rendering._PROJECT_CHANGED_MESSAGE,
    }
    assert not (run_dir / "report.json").exists()

    status, latest_response = request(application, "GET", "/api/projects/render")
    assert status == 200
    latest = latest_response["render"]
    assert latest["run"]["status"] == "failed"
    assert latest["run"]["output"] is None
    assert latest["matchesCurrentProject"] is False
    assert str(project_dir) not in json.dumps(latest_response)


def test_missing_invalid_and_unreadable_saved_file_are_safe_errors(apps, monkeypatch):
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    workflow_path = project_dir / "workflow.yaml"
    original_text = workflow_path.read_text(encoding="utf-8")

    # Invalid saved YAML/configuration.
    workflow_path.write_text("workflow: [not valid", encoding="utf-8")
    for method, path, body in [
        ("GET", "/api/projects/render", None),
        ("POST", "/api/projects/render/run", {}),
        ("GET", "/api/projects/render/preflight", None),
    ]:
        status, response = request(application, method, path, body)
        assert status == 400
        assert response["error"]["code"] == "invalid_project"
        dump = json.dumps(response)
        assert str(project_dir) not in dump
        assert "not valid" not in dump
        assert "Traceback" not in dump

    # Unreadable saved file (filesystem read error).
    workflow_path.write_text(original_text, encoding="utf-8")

    def deny_read(path):
        raise PermissionError("secret permission detail")

    with monkeypatch.context() as scoped:
        scoped.setattr(rendering, "load_project", deny_read)
        for method, path, body in [
            ("GET", "/api/projects/render", None),
            ("POST", "/api/projects/render/run", {}),
            ("GET", "/api/projects/render/preflight", None),
        ]:
            status, response = request(application, method, path, body)
            assert status == 404
            assert response["error"]["code"] == "project_read_error"
            dump = json.dumps(response)
            assert "secret permission detail" not in dump
            assert str(project_dir) not in dump
            assert "Traceback" not in dump

    # Missing saved file.
    workflow_path.unlink()
    for method, path, body in [
        ("GET", "/api/projects/render", None),
        ("POST", "/api/projects/render/run", {}),
        ("GET", "/api/projects/render/preflight", None),
    ]:
        status, response = request(application, method, path, body)
        assert status == 404
        assert response["error"]["code"] == "project_not_found"
        dump = json.dumps(response)
        assert str(project_dir) not in dump
        assert "Traceback" not in dump


@pytest.mark.parametrize(
    "bad_error",
    [
        {"code": "unknown_code", "message": "unrecognised failure"},
        {"code": "render_failed", "message": "C:\\secret\\project token=abc"},
        {
            "code": "render_preflight_failed",
            "message": "Traceback: secret internal failure",
        },
        {"code": "render_failed", "message": ""},
        {"code": 42, "message": rendering._FAILURE_MESSAGE},
        {"code": "render_failed"},
    ],
)
def test_failed_manifest_error_payload_is_allowlisted(apps, bad_error):
    def unused_runner(project_path, output_dir):
        raise AssertionError("runner should not be called")

    application, project_dir = apps(unused_runner)
    run_id = "run-bad-error"
    run_dir = project_dir / "output" / "render" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "schema": 1,
        "runId": run_id,
        "jobId": "job-1",
        "status": "failed",
        "projectSha256": "a" * 64,
        "createdAt": "2026-01-01T00:00:00+00:00",
        "startedAt": "2026-01-01T00:00:00+00:00",
        "finishedAt": "2026-01-01T00:00:00+00:00",
        "outputPath": None,
        "output": None,
        "error": bad_error,
    }
    (run_dir / "render-run.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 500
    assert payload["error"]["code"] == "render_run_invalid"
    dump = json.dumps(payload)
    injected = bad_error.get("message")
    if isinstance(injected, str) and injected:
        assert injected not in dump
    assert "secret" not in dump.lower()
    assert str(project_dir) not in dump
    assert "Traceback" not in dump


def test_cli_render_command_behavior_is_unchanged(tmp_path, monkeypatch):
    config = object()
    calls = {}
    output = tmp_path / "cli-output"

    def fake_render_project(project, output_dir, **kwargs):
        calls["project"] = project
        calls["output"] = output_dir
        calls["kwargs"] = kwargs
        output_dir.mkdir(parents=True, exist_ok=True)
        evidence = {
            "path": str((output_dir / "walkthrough.mp4").resolve()),
            "duration_seconds": 1.5,
            "resolution": [1920, 1080],
            "fps": 30,
            "decode": "passed",
            "bytes": 10,
        }
        return evidence

    monkeypatch.setattr(cli, "load_project", lambda path: config)
    monkeypatch.setattr(cli, "render_project", fake_render_project)
    result = CliRunner().invoke(
        cli.app, ["render", str(tmp_path / "workflow.yaml"), "--output", str(output)]
    )
    assert result.exit_code == 0, result.output
    assert calls["project"] is config
    assert calls["output"] == output.resolve()
    assert calls["kwargs"] == {
        "capture_provider": None,
        "renderer": None,
        "write_resolved_project": True,
    }
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["duration_seconds"] == 1.5


# ---------------------------------------------------------------------------
# GUI-05.2 — preflight
# ---------------------------------------------------------------------------


def _preflight_result(checks, narration=None):
    return {
        "checks": checks,
        "narration": narration
        or {
            "managed": False,
            "state": "not_applicable",
            "ready": True,
            "reasons": [],
            "message": None,
        },
    }


def _snapshot_tree(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_preflight_ready_environment(apps):
    calls = []

    def preflight_runner(project, project_path):
        calls.append((project, project_path))
        return _preflight_result(
            [
                {
                    "name": "FFmpeg (PATH)",
                    "status": "PASS",
                    "message": "ffmpeg ready",
                    "remediation": None,
                },
                {
                    "name": "Browser",
                    "status": "PASS",
                    "message": "browser ready",
                    "remediation": None,
                },
                {
                    "name": "Font",
                    "status": "INFO",
                    "message": "system font",
                    "remediation": None,
                },
            ]
        )

    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), preflight_runner=preflight_runner
    )
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 200
    preflight = payload["preflight"]
    assert preflight["ready"] is True
    assert preflight["blockingCount"] == 0
    assert preflight["warningCount"] == 0
    assert preflight["checkedAt"]
    assert preflight["projectSha256"] == _project_hash(
        application.projects.current().project
    )
    assert preflight["checks"][0] == {
        "name": "FFmpeg (PATH)",
        "status": "PASS",
        "message": "ffmpeg ready",
        "remediation": None,
    }
    assert [check["status"] for check in preflight["checks"]] == [
        "PASS",
        "PASS",
        "INFO",
    ]
    assert preflight["narration"] == {
        "managed": False,
        "state": "not_applicable",
        "ready": True,
        "reasons": [],
        "message": None,
    }
    assert len(calls) == 1
    assert calls[0][0] == application.projects.current().project
    assert calls[0][0] is not application.projects.current().project
    assert calls[0][1].resolve() == (project_dir / "workflow.yaml").resolve()
    assert str(project_dir) not in json.dumps(payload)


def test_preflight_uses_saved_project_after_external_edit(apps):
    seen = []

    def preflight_runner(project, project_path):
        seen.append((project, project_path, project.workflow[0].caption))
        return _preflight_result(
            [
                {
                    "name": "FFmpeg",
                    "status": "PASS",
                    "message": "ffmpeg ready",
                    "remediation": None,
                }
            ]
        )

    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), preflight_runner=preflight_runner
    )
    stale_hash = _project_hash(application.projects.current().project)
    rewrite_saved_caption(project_dir, "Externally edited before preflight")
    saved_hash = _project_hash(load_project(project_dir / "workflow.yaml"))
    assert saved_hash != stale_hash

    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 200
    preflight = payload["preflight"]
    assert preflight["projectSha256"] == saved_hash
    assert preflight["projectSha256"] != stale_hash
    assert preflight["projectSha256"] == _project_hash(
        load_project(project_dir / "workflow.yaml")
    )
    assert len(seen) == 1
    seen_project, seen_path, caption = seen[0]
    assert seen_path.resolve() == (project_dir / "workflow.yaml").resolve()
    assert caption == "Externally edited before preflight"
    assert seen_project.workflow[0].caption == "Externally edited before preflight"
    assert seen_project is not application.projects.current().project
    assert str(project_dir) not in json.dumps(payload)


def test_preflight_missing_required_dependency_is_completed_not_ready(apps):
    def preflight_runner(project, project_path):
        return _preflight_result(
            [
                {
                    "name": "FFmpeg",
                    "status": "FAIL",
                    "message": "FFmpeg was not found.",
                    "remediation": "Install FFmpeg.",
                },
                {
                    "name": "Font",
                    "status": "WARNING",
                    "message": "fallback font in use",
                    "remediation": "Install the configured font.",
                },
            ]
        )

    application, _ = apps(
        lambda p, o: succeeded_evidence(o), preflight_runner=preflight_runner
    )
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 200
    preflight = payload["preflight"]
    assert preflight["ready"] is False
    assert preflight["blockingCount"] == 1
    assert preflight["warningCount"] == 1
    assert preflight["checks"][0]["status"] == "FAIL"
    assert preflight["checks"][0]["remediation"] == "Install FFmpeg."
    assert str(application.token) not in json.dumps(payload)


def test_preflight_managed_narration_not_ready(apps):
    def preflight_runner(project, project_path):
        return _preflight_result(
            [
                {
                    "name": "FFmpeg",
                    "status": "PASS",
                    "message": "ffmpeg ready",
                    "remediation": None,
                }
            ],
            {
                "managed": True,
                "state": "not_approved",
                "ready": False,
                "reasons": ["approval file does not exist"],
                "message": "Managed narration is not approved.",
            },
        )

    application, _ = apps(
        lambda p, o: succeeded_evidence(o), preflight_runner=preflight_runner
    )
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 200
    preflight = payload["preflight"]
    assert preflight["ready"] is False
    assert preflight["blockingCount"] == 0
    assert preflight["narration"]["managed"] is True
    assert preflight["narration"]["state"] == "not_approved"
    assert preflight["narration"]["ready"] is False
    assert preflight["narration"]["reasons"] == ["approval file does not exist"]
    assert preflight["narration"]["message"] == "Managed narration is not approved."


def test_default_preflight_runner_reuses_doctor_and_is_read_only(apps, monkeypatch):
    calls = []

    def fake_run_checks(project):
        calls.append(project)
        return [
            doctor.Diagnostic(doctor.PASS, "FFmpeg", "ffmpeg ready"),
            doctor.Diagnostic(
                doctor.WARNING, "Font", "fallback font in use", "Install the font."
            ),
        ]

    monkeypatch.setattr(doctor, "run_checks", fake_run_checks)
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    before = _snapshot_tree(project_dir)
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 200
    preflight = payload["preflight"]
    assert preflight["ready"] is True
    assert preflight["blockingCount"] == 0
    assert preflight["warningCount"] == 1
    assert preflight["checks"] == [
        {
            "name": "FFmpeg",
            "status": "PASS",
            "message": "ffmpeg ready",
            "remediation": None,
        },
        {
            "name": "Font",
            "status": "WARNING",
            "message": "fallback font in use",
            "remediation": "Install the font.",
        },
    ]
    assert preflight["narration"]["managed"] is False
    assert preflight["narration"]["state"] == "not_applicable"
    assert calls == [application.projects.current().project]
    assert _snapshot_tree(project_dir) == before


def test_default_preflight_managed_narration_is_read_only(apps, monkeypatch):
    monkeypatch.setattr(
        doctor,
        "run_checks",
        lambda project: [doctor.Diagnostic(doctor.PASS, "FFmpeg", "ffmpeg ready")],
    )
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    narration_dir = project_dir / "narration"
    narration_dir.mkdir()
    script = {
        "schema_version": 1,
        "segments": [
            {
                "id": "seg-001",
                "step": 1,
                "text": "Pause briefly.",
                "status": "ready",
                "overflow": "block",
                "provenance": {"kind": "user", "generator": "test"},
            }
        ],
    }
    (narration_dir / "script.yaml").write_text(
        yaml.safe_dump(script, sort_keys=False), encoding="utf-8"
    )
    before = _snapshot_tree(project_dir)
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 200
    preflight = payload["preflight"]
    assert preflight["ready"] is False
    assert preflight["blockingCount"] == 0
    assert preflight["narration"]["managed"] is True
    assert preflight["narration"]["state"] == "not_approved"
    assert preflight["narration"]["ready"] is False
    assert preflight["narration"]["reasons"]
    assert preflight["narration"]["message"]
    dump = json.dumps(payload)
    assert str(project_dir) not in dump
    assert str(project_dir.resolve()) not in dump
    assert "Traceback" not in dump
    assert _snapshot_tree(project_dir) == before
    assert not (narration_dir / "approval.yaml").exists()


# ---------------------------------------------------------------------------
# GUI-05.3 — truthful render progress and stage reporting
# ---------------------------------------------------------------------------


def _fake_stage_render_project(monkeypatch, body):
    def fake_render_project(
        project, output, *, write_resolved_project=False, on_stage=None
    ):
        return body(project, output, on_stage)

    monkeypatch.setattr(cli, "render_project", fake_render_project)


def test_render_progress_exposes_stages_and_capture_steps(apps, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    seen_total = {}

    def body(project, output, on_stage):
        loaded = load_project(project) if isinstance(project, Path) else project
        seen_total["value"] = len(loaded.workflow)
        on_stage("preflight")
        on_stage("capture")
        total = len(loaded.workflow)
        events = [
            {"kind": "step_started", "time": 0.1, "step": 1, "data": {}},
            {"kind": "step_passed", "time": 0.2, "step": 1, "data": {}},
            {
                "kind": "step_started",
                "time": 0.3,
                "step": total,
                "data": {},
            },
        ]
        text = "\n".join(json.dumps(item) for item in events)
        # A partially written final line must not break progress reading.
        text += '\n{"kind": "step_passed", "step": ' + str(total)
        (output / "events.jsonl").write_text(text, encoding="utf-8")
        entered.set()
        assert release.wait(timeout=10)
        on_stage("compose")
        on_stage("encode")
        on_stage("validate")
        return succeeded_evidence(output)

    _fake_stage_render_project(monkeypatch, body)
    application, project_dir = apps(None)
    try:
        status, payload = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert entered.wait(timeout=10)
        total = len(load_project(project_dir / "workflow.yaml").workflow)
        assert seen_total["value"] == total

        status, body_payload = request(application, "GET", "/api/projects/render")
        assert status == 200
        progress = body_payload["render"]["progress"]
        assert progress == {
            "jobId": payload["job"]["id"],
            "runId": payload["runId"],
            "state": "active",
            "stage": "capture",
            "stageLabel": "Capture",
            "message": f"Capturing step {total} of {total}",
            "captureStep": total,
            "captureTotal": total,
        }

        release.set()
        assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
        status, final_payload = request(
            application, "GET", "/api/projects/render"
        )
        final = final_payload["render"]["progress"]
        assert final["state"] == "completed"
        assert final["stage"] == "validate"
        assert final["stageLabel"] == "Validate"
        assert final["captureStep"] is None
        assert final["message"] == rendering._SUCCESS_MESSAGE

        # A new run starts with fresh progress, never the old terminal state.
        status, second = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert second["runId"] != payload["runId"]
        assert wait_for_job(application, second["job"]["id"])["state"] == "succeeded"
        status, after_second = request(application, "GET", "/api/projects/render")
        assert after_second["render"]["progress"]["runId"] == second["runId"]
    finally:
        release.set()


def test_render_progress_handles_missing_and_empty_events_file(apps, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def body(project, output, on_stage):
        on_stage("capture")
        entered.set()
        assert release.wait(timeout=10)
        return succeeded_evidence(output)

    _fake_stage_render_project(monkeypatch, body)
    application, project_dir = apps(None)
    try:
        status, payload = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert entered.wait(timeout=10)
        total = len(load_project(project_dir / "workflow.yaml").workflow)

        # events.jsonl does not exist yet.
        status, body_payload = request(application, "GET", "/api/projects/render")
        progress = body_payload["render"]["progress"]
        assert progress["state"] == "active"
        assert progress["stage"] == "capture"
        assert progress["captureStep"] is None
        assert progress["captureTotal"] == total
        assert progress["message"] == f"Capturing workflow ({total} steps)"

        # Empty event file.
        (project_dir / payload["runPath"] / "events.jsonl").write_text(
            "", encoding="utf-8"
        )
        status, body_payload = request(application, "GET", "/api/projects/render")
        progress = body_payload["render"]["progress"]
        assert progress["captureStep"] is None
        assert progress["state"] == "active"

        release.set()
        assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    finally:
        release.set()


def test_capture_failure_progress_is_truthful_and_terminal(apps, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def body(project, output, on_stage):
        on_stage("capture")
        (output / "events.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {"kind": "step_started", "time": 0.1, "step": 1, "data": {}}
                    ),
                    json.dumps(
                        {
                            "kind": "step_failed",
                            "time": 0.2,
                            "step": 1,
                            "data": {"error": {"category": "target", "reason": "target_missing"}},
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        entered.set()
        assert release.wait(timeout=10)
        raise RuntimeError("secret capture failure")

    _fake_stage_render_project(monkeypatch, body)
    application, project_dir = apps(None)
    try:
        status, payload = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert entered.wait(timeout=10)
        total = len(load_project(project_dir / "workflow.yaml").workflow)

        status, body_payload = request(application, "GET", "/api/projects/render")
        progress = body_payload["render"]["progress"]
        assert progress["state"] == "failed"
        assert progress["stage"] == "capture"
        assert progress["captureStep"] == 1
        assert progress["captureTotal"] == total
        assert progress["message"] == f"Capture failed at step 1 of {total}"

        release.set()
        finished = wait_for_job(application, payload["job"]["id"])
        assert finished["state"] == "failed"
        status, final_payload = request(
            application, "GET", "/api/projects/render"
        )
        final = final_payload["render"]["progress"]
        assert final["state"] == "failed"
        assert final["stage"] == "capture"
        assert final["message"] == f"Capture failed at step 1 of {total}"
        assert final_payload["render"]["activeJob"] is None
        assert "secret capture failure" not in json.dumps(final_payload)
    finally:
        release.set()


def test_two_argument_runners_remain_compatible_and_progress_never_leaks(apps):
    gate = threading.Event()
    started = threading.Event()

    def runner(project_path, output_dir):
        started.set()
        assert gate.wait(timeout=10)
        return succeeded_evidence(output_dir)

    application, _ = apps(runner)
    try:
        status, first = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert started.wait(timeout=10)
        status, payload = request(application, "GET", "/api/projects/render")
        progress = payload["render"]["progress"]
        assert progress["jobId"] == first["job"]["id"]
        assert progress["runId"] == first["runId"]
        assert progress["state"] == "active"
        assert progress["stage"] is None
        assert progress["stageLabel"] is None
        assert progress["captureStep"] is None
        assert progress["captureTotal"] is not None
        gate.set()
        assert wait_for_job(application, first["job"]["id"])["state"] == "succeeded"

        gate.clear()
        started.clear()
        status, second = request(
            application, "POST", "/api/projects/render/run", {}
        )
        assert status == 200
        assert started.wait(timeout=10)
        status, payload = request(application, "GET", "/api/projects/render")
        progress = payload["render"]["progress"]
        assert progress["jobId"] == second["job"]["id"]
        assert progress["runId"] == second["runId"]
        assert progress["state"] == "active"
        assert progress["stage"] is None
        gate.set()
        assert wait_for_job(application, second["job"]["id"])["state"] == "succeeded"
    finally:
        gate.set()


def test_preflight_unavailable_and_malformed_results_are_safe(apps, monkeypatch):
    def broken(project, project_path):
        raise RuntimeError(f"secret preflight failure at {project_path}")

    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), preflight_runner=broken
    )
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 500
    assert payload["error"]["code"] == "render_preflight_failed"
    dump = json.dumps(payload)
    assert "secret preflight failure" not in dump
    assert str(project_dir) not in dump
    assert "Traceback" not in dump

    application, _ = apps(
        lambda p, o: succeeded_evidence(o),
        preflight_runner=lambda project, path: {"checks": "invalid"},
    )
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 500
    assert payload["error"]["code"] == "render_preflight_failed"

    def broken_doctor(project):
        raise RuntimeError(f"secret doctor failure at {project}")

    monkeypatch.setattr(doctor, "run_checks", broken_doctor)
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    status, payload = request(
        application, "GET", "/api/projects/render/preflight"
    )
    assert status == 500
    assert payload["error"]["code"] == "render_preflight_failed"
    dump = json.dumps(payload)
    assert "secret doctor failure" not in dump
    assert str(project_dir) not in dump
    assert "Traceback" not in dump


# ---------------------------------------------------------------------------
# GUI-05.2 — typed artifacts and streaming
# ---------------------------------------------------------------------------


def artifacts_runner(project_path, output_dir):
    evidence = succeeded_evidence(output_dir, marker="artifacts")
    (output_dir / "walkthrough.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8"
    )
    (output_dir / "events.jsonl").write_text(
        '{"kind":"step_passed","time":0.1,"step":1,"data":{}}\n',
        encoding="utf-8",
    )
    keyframes = output_dir / "keyframes"
    keyframes.mkdir()
    (keyframes / "step-01.png").write_bytes(b"png-one")
    (keyframes / "step-02.png").write_bytes(b"png-two")
    (output_dir / "secret.txt").write_text("do not expose", encoding="utf-8")
    return evidence


def render_succeeded(application):
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "succeeded"
    return payload["runId"]


def test_render_read_model_lists_existing_typed_artifacts(apps):
    application, project_dir = apps(artifacts_runner)
    run_id = render_succeeded(application)
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    run = payload["render"]["run"]
    artifacts = run["artifacts"]
    by_key = {artifact["key"]: artifact for artifact in artifacts}
    assert list(by_key) == [
        "video",
        "subtitles",
        "events",
        "report",
        "visual-report",
        "manifest",
        "keyframe-01",
        "keyframe-02",
    ]
    run_path = f"output/render/{run_id}"
    film = (project_dir / "output" / "render" / run_id / "walkthrough.mp4")
    assert by_key["video"] == {
        "key": "video",
        "label": "Walkthrough video",
        "filename": "walkthrough.mp4",
        "mediaType": "video/mp4",
        "kind": "video",
        "path": f"{run_path}/walkthrough.mp4",
        "bytes": film.stat().st_size,
    }
    assert by_key["subtitles"]["mediaType"] == "application/x-subrip; charset=utf-8"
    assert by_key["subtitles"]["kind"] == "subtitles"
    assert by_key["events"]["mediaType"] == "application/jsonl; charset=utf-8"
    assert by_key["report"]["mediaType"] == "application/json; charset=utf-8"
    assert by_key["manifest"]["filename"] == "render-run.json"
    assert by_key["manifest"]["path"] == f"{run_path}/render-run.json"
    assert by_key["visual-report"]["path"] == f"{run_path}/visual-report.json"
    assert by_key["keyframe-01"] == {
        "key": "keyframe-01",
        "label": "Keyframe 01",
        "filename": "step-01.png",
        "mediaType": "image/png",
        "kind": "image",
        "path": f"{run_path}/keyframes/step-01.png",
        "bytes": len(b"png-one"),
    }
    assert "failure" not in by_key
    assert "ffmpeg-log" not in by_key
    assert "validation-log" not in by_key
    assert "secret" not in by_key
    dump = json.dumps(payload)
    assert str(project_dir) not in dump
    assert "secret.txt" not in dump


def test_failed_run_lists_failure_artifacts_but_never_partial_video(apps):
    def failing_runner(project_path, output_dir):
        (output_dir / "walkthrough.mp4").write_bytes(b"partial video")
        (output_dir / "failure.png").write_bytes(b"failure-image")
        (output_dir / "ffmpeg.log").write_text("ffmpeg failed", encoding="utf-8")
        raise RuntimeError("render broke")

    application, project_dir = apps(failing_runner)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "failed"
    run_id = payload["runId"]
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    by_key = {
        artifact["key"]: artifact
        for artifact in payload["render"]["run"]["artifacts"]
    }
    assert set(by_key) == {"manifest", "failure", "ffmpeg-log"}
    assert by_key["failure"]["mediaType"] == "image/png"
    assert by_key["ffmpeg-log"]["mediaType"] == "text/plain; charset=utf-8"

    status, headers, body = binary_request(
        application,
        "GET",
        f"/api/projects/render/runs/{run_id}/artifacts/video",
    )
    assert status == 404
    assert json_payload(headers, body)["error"]["code"] == "render_artifact_not_found"
    status, headers, body = binary_request(
        application,
        "GET",
        f"/api/projects/render/runs/{run_id}/artifacts/failure",
    )
    assert status == 200
    assert headers["content-type"] == "image/png"
    assert body == b"failure-image"


def test_artifact_unknown_run_key_and_traversal_are_rejected(apps):
    application, project_dir = apps(artifacts_runner)
    run_id = render_succeeded(application)
    base = "/api/projects/render/runs"
    cases = [
        (f"{base}/run-unknown/artifacts/video", "render_run_not_found"),
        (f"{base}/../artifacts/video", "render_run_not_found"),
        (f"{base}/%2e%2e/artifacts/video", "render_run_not_found"),
        (f"{base}/run-{run_id[4:]}%2f..%2f..%2fworkflow.yaml/artifacts/video", "render_run_not_found"),
        (f"{base}/{run_id}/artifacts/secret", "render_artifact_not_found"),
        (f"{base}/{run_id}/artifacts/ffmpeg-log", "render_artifact_not_found"),
        (f"{base}/{run_id}/artifacts/%2e%2e", "render_artifact_not_found"),
        (f"{base}/{run_id}/artifacts/..%2F..%2Fworkflow.yaml", "render_artifact_not_found"),
        (f"{base}/{run_id}/artifacts/C:%5Csecret", "render_artifact_not_found"),
    ]
    for path, code in cases:
        status, headers, body = binary_request(application, "GET", path)
        assert status == 404, path
        payload = json_payload(headers, body)
        assert payload["error"]["code"] == code, path
        dump = json.dumps(payload)
        assert str(project_dir) not in dump
        assert "do not expose" not in dump
        assert "Traceback" not in dump

    # Extra path segments never resolve to an artifact.
    status, headers, body = binary_request(
        application,
        "GET",
        f"{base}/{run_id}/artifacts/video/extra",
    )
    assert status == 404
    assert json_payload(headers, body)["error"]["code"] == "endpoint_not_found"


def test_artifact_auth_is_required_and_paths_never_leak(apps):
    application, project_dir = apps(artifacts_runner)
    run_id = render_succeeded(application)
    path = f"/api/projects/render/runs/{run_id}/artifacts/video"
    for method in ("GET", "HEAD"):
        for token in (None, "wrong-token"):
            status, headers, body = binary_request(
                application, method, path, token=token
            )
            assert status == 401
            if method == "GET":
                payload = json_payload(headers, body)
                assert payload["error"]["code"] == "unauthorized"
                assert str(project_dir) not in json.dumps(payload)
                assert "Traceback" not in json.dumps(payload)
            else:
                assert body == b""

    # An authenticated failure response never includes filesystem paths.
    status, headers, body = binary_request(
        application,
        "GET",
        f"/api/projects/render/runs/{run_id}/artifacts/ffmpeg-log",
    )
    assert status == 404
    payload = json_payload(headers, body)
    assert str(project_dir) not in json.dumps(payload)
    assert str(project_dir.resolve()) not in json.dumps(payload)


def test_artifact_full_get_head_and_range_requests(apps):
    content = b"0123456789abcdef"

    def runner(project_path, output_dir):
        evidence = succeeded_evidence(output_dir, marker="stream")
        (output_dir / "walkthrough.mp4").write_bytes(content)
        evidence["bytes"] = len(content)
        return evidence

    application, project_dir = apps(runner)
    run_id = render_succeeded(application)
    path = f"/api/projects/render/runs/{run_id}/artifacts/video"

    status, headers, body = binary_request(application, "GET", path)
    assert status == 200
    assert body == content
    assert headers["content-type"] == "video/mp4"
    assert headers["content-length"] == str(len(content))
    assert headers["accept-ranges"] == "bytes"
    assert headers["cache-control"] == "no-store"
    assert headers["content-disposition"] == 'inline; filename="walkthrough.mp4"'
    assert headers["x-content-type-options"] == "nosniff"
    assert "content-range" not in headers
    assert str(project_dir) not in json.dumps(headers)

    status, headers, body = binary_request(application, "HEAD", path)
    assert status == 200
    assert body == b""
    assert headers["content-type"] == "video/mp4"
    assert headers["content-length"] == str(len(content))
    assert headers["accept-ranges"] == "bytes"
    assert "content-range" not in headers

    range_cases = [
        ("bytes=0-3", b"0123", "bytes 0-3/16"),
        ("bytes=4-", b"456789abcdef", "bytes 4-15/16"),
        ("bytes=-4", b"cdef", "bytes 12-15/16"),
        ("bytes=4-100", b"456789abcdef", "bytes 4-15/16"),
    ]
    for header, expected, content_range in range_cases:
        status, headers, body = binary_request(
            application, "GET", path, headers={"Range": header}
        )
        assert status == 206, header
        assert body == expected, header
        assert headers["content-range"] == content_range, header
        assert headers["content-length"] == str(len(expected)), header
        assert headers["accept-ranges"] == "bytes"

    status, headers, body = binary_request(
        application, "HEAD", path, headers={"Range": "bytes=0-3"}
    )
    assert status == 206
    assert body == b""
    assert headers["content-length"] == "4"
    assert headers["content-range"] == "bytes 0-3/16"

    for header in (
        "bytes=abc",
        "bytes=5-2",
        "bytes=0-1,2-3",
        "items=0-1",
        "bytes=-",
        "bytes=16-",
        "bytes=100-200",
    ):
        status, headers, body = binary_request(
            application, "GET", path, headers={"Range": header}
        )
        assert status == 416, header
        assert headers["content-range"] == "bytes */16", header
        payload = json_payload(headers, body)
        assert payload["error"]["code"] == "range_not_satisfiable"
        assert str(project_dir) not in json.dumps(payload)


def test_artifact_oversized_range_values_saturate_or_reject(apps):
    content = b"0123456789abcdef"

    def runner(project_path, output_dir):
        evidence = succeeded_evidence(output_dir, marker="range")
        (output_dir / "walkthrough.mp4").write_bytes(content)
        evidence["bytes"] = len(content)
        return evidence

    application, project_dir = apps(runner)
    run_id = render_succeeded(application)
    path = f"/api/projects/render/runs/{run_id}/artifacts/video"
    huge = "9" * 5000
    over_bound = "9" * 25

    # Oversized start offsets are unsatisfiable.
    for start in (over_bound, huge):
        for header in (f"bytes={start}-", f"bytes={start}-{start}"):
            status, response_headers, body = binary_request(
                application, "GET", path, headers={"Range": header}
            )
            assert status == 416, header[:40]
            assert response_headers["content-range"] == "bytes */16"
            payload = json_payload(response_headers, body)
            assert payload["error"]["code"] == "range_not_satisfiable"
            assert str(project_dir) not in json.dumps(payload)

    # Oversized end offsets clip to the final byte of the representation.
    for end in (over_bound, huge):
        status, response_headers, body = binary_request(
            application, "GET", path, headers={"Range": f"bytes=4-{end}"}
        )
        assert status == 206, end[:8]
        assert body == content[4:]
        assert response_headers["content-range"] == "bytes 4-15/16"
        assert response_headers["content-length"] == str(len(content) - 4)

        status, response_headers, body = binary_request(
            application, "HEAD", path, headers={"Range": f"bytes=4-{end}"}
        )
        assert status == 206, end[:8]
        assert body == b""
        assert response_headers["content-range"] == "bytes 4-15/16"

    # Oversized suffix lengths select the entire representation.
    for suffix in (over_bound, huge):
        status, response_headers, body = binary_request(
            application, "GET", path, headers={"Range": f"bytes=-{suffix}"}
        )
        assert status == 206, suffix[:8]
        assert body == content
        assert response_headers["content-range"] == "bytes 0-15/16"
        assert response_headers["content-length"] == str(len(content))


def test_artifact_large_file_streams_without_read_bytes(apps, monkeypatch):
    content = b"0123456789abcdef" * 70000

    def runner(project_path, output_dir):
        evidence = succeeded_evidence(output_dir, marker="large")
        (output_dir / "walkthrough.mp4").write_bytes(content)
        evidence["bytes"] = len(content)
        return evidence

    application, _ = apps(runner)
    run_id = render_succeeded(application)
    path = f"/api/projects/render/runs/{run_id}/artifacts/video"
    original_read_bytes = Path.read_bytes

    def forbidden_read_bytes(self):
        if self.name == "walkthrough.mp4":
            raise AssertionError("artifact must be streamed, not read_bytes")
        return original_read_bytes(self)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "read_bytes", forbidden_read_bytes)
        status, headers, body = binary_request(application, "GET", path)
        assert status == 200
        assert headers["content-length"] == str(len(content))
        assert body == content
        status, headers, body = binary_request(
            application, "GET", path, headers={"Range": "bytes=0-65535"}
        )
        assert status == 206
        assert len(body) == 65536
        assert body == content[:65536]


def make_directory_link(link, target):
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if hasattr(os, "name") and os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return True
        except (OSError, ImportError):
            pass
    return False


def test_artifact_symlink_escape_is_rejected(apps):
    application, project_dir = apps(artifacts_runner)
    run_id = render_succeeded(application)
    run_dir = project_dir / "output" / "render" / run_id
    outside = project_dir / "outside-secret.txt"
    outside.write_text("outside secret", encoding="utf-8")
    link = run_dir / "failure.png"
    try:
        link.symlink_to(outside)
        file_link_created = True
    except (OSError, NotImplementedError):
        file_link_created = False
    if file_link_created:
        status, payload = request(application, "GET", "/api/projects/render")
        keys = {item["key"] for item in payload["render"]["run"]["artifacts"]}
        assert "failure" not in keys
        status, headers, body = binary_request(
            application,
            "GET",
            f"/api/projects/render/runs/{run_id}/artifacts/failure",
        )
        assert status == 404
        assert (
            json_payload(headers, body)["error"]["code"]
            == "render_artifact_not_found"
        )

    outside_dir = project_dir / "outside-run"
    outside_dir.mkdir()
    (outside_dir / "walkthrough.mp4").write_bytes(b"outside video")
    escape_run = (
        project_dir / "output" / "render" / "run-20260101T000000Z-escape"
    )
    if make_directory_link(escape_run, outside_dir):
        status, headers, body = binary_request(
            application,
            "GET",
            "/api/projects/render/runs/run-20260101T000000Z-escape/artifacts/video",
        )
        assert status == 404
        assert (
            json_payload(headers, body)["error"]["code"] == "render_run_not_found"
        )

    outside_keyframes = project_dir / "outside-keyframes"
    outside_keyframes.mkdir()
    (outside_keyframes / "step-09.png").write_bytes(b"escaped keyframe")
    keyframes_dir = run_dir / "keyframes"
    if keyframes_dir.exists():
        import shutil

        shutil.rmtree(keyframes_dir)
    keyframes_linked = make_directory_link(keyframes_dir, outside_keyframes)
    if keyframes_linked:
        status, payload = request(application, "GET", "/api/projects/render")
        keys = {item["key"] for item in payload["render"]["run"]["artifacts"]}
        assert "keyframe-09" not in keys
        status, headers, body = binary_request(
            application,
            "GET",
            f"/api/projects/render/runs/{run_id}/artifacts/keyframe-09",
        )
        assert status == 404
        assert (
            json_payload(headers, body)["error"]["code"]
            == "render_artifact_not_found"
        )
    if not file_link_created and not keyframes_linked:
        pytest.skip("symlinks and junctions are not available in this environment")


# ---------------------------------------------------------------------------
# GUI-05.2 — open folder
# ---------------------------------------------------------------------------


def test_open_folder_uses_injected_opener_and_is_not_automatic(apps):
    opened = []
    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), folder_opener=opened.append
    )
    run_id = render_succeeded(application)
    assert opened == []

    status, payload = request(
        application,
        "POST",
        "/api/projects/render/open-folder",
        {"runId": run_id},
    )
    assert status == 200
    assert payload == {"opened": True, "runId": run_id}
    assert len(opened) == 1
    assert opened[0].resolve() == (
        project_dir / "output" / "render" / run_id
    ).resolve()

    status, payload = request(
        application, "POST", "/api/projects/render/open-folder", {}
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_request"
    assert len(opened) == 1

    # A later failed render still does not open anything automatically.
    application, _ = apps(
        lambda p, o: (_ for _ in ()).throw(RuntimeError("failed")),
        folder_opener=opened.append,
    )
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    assert wait_for_job(application, payload["job"]["id"])["state"] == "failed"
    assert len(opened) == 1


def test_open_folder_rejects_unknown_and_traversal_runs(apps):
    opened = []
    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), folder_opener=opened.append
    )
    render_succeeded(application)
    for run_id in (
        "run-missing",
        "../workflow.yaml",
        "..",
        "run-..",
        "C:\\Windows",
        "",
    ):
        status, payload = request(
            application,
            "POST",
            "/api/projects/render/open-folder",
            {"runId": run_id},
        )
        assert status == 404, run_id
        assert payload["error"]["code"] == "render_run_not_found"
        dump = json.dumps(payload)
        assert str(project_dir) not in dump
        assert "Traceback" not in dump
    assert opened == []


def test_open_folder_failure_and_unsupported_platform_are_safe(apps, monkeypatch):
    def broken_opener(folder):
        raise RuntimeError(f"secret opener failure for {folder}")

    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), folder_opener=broken_opener
    )
    run_id = render_succeeded(application)
    status, payload = request(
        application,
        "POST",
        "/api/projects/render/open-folder",
        {"runId": run_id},
    )
    assert status == 500
    assert payload["error"]["code"] == "open_folder_failed"
    dump = json.dumps(payload)
    assert "secret opener failure" not in dump
    assert str(project_dir) not in dump
    assert "Traceback" not in dump

    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    run_id = "run-20260101T000000Z-manual"
    (project_dir / "output" / "render" / run_id).mkdir(parents=True)
    monkeypatch.setattr(rendering.sys, "platform", "linux")
    status, payload = request(
        application,
        "POST",
        "/api/projects/render/open-folder",
        {"runId": run_id},
    )
    assert status == 500
    assert payload["error"]["code"] == "open_folder_unsupported"
    assert str(project_dir) not in json.dumps(payload)


def test_open_folder_rejects_symlink_escape(apps):
    opened = []
    application, project_dir = apps(
        lambda p, o: succeeded_evidence(o), folder_opener=opened.append
    )
    outside = project_dir / "outside-folder"
    outside.mkdir()
    escape_run = (
        project_dir / "output" / "render" / "run-20260101T000000Z-escape"
    )
    escape_run.parent.mkdir(parents=True, exist_ok=True)
    if not make_directory_link(escape_run, outside):
        pytest.skip("directory symlinks and junctions are not available")
    status, payload = request(
        application,
        "POST",
        "/api/projects/render/open-folder",
        {"runId": "run-20260101T000000Z-escape"},
    )
    assert status == 404
    assert payload["error"]["code"] == "render_run_not_found"
    assert opened == []


def test_render_output_root_link_is_rejected_for_run_and_discovery(apps, tmp_path):
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    outside = tmp_path / "outside-render"
    outside.mkdir()
    link = project_dir / "output" / "render"
    link.parent.mkdir(parents=True, exist_ok=True)
    if not make_directory_link(link, outside):
        pytest.skip("directory symlinks and junctions are not available")

    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 500
    assert payload["error"]["code"] == "render_output_error"
    assert not any(outside.iterdir())
    assert str(project_dir) not in json.dumps(payload)
    assert "Traceback" not in json.dumps(payload)

    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    assert payload["render"]["available"] is False


def test_render_discovery_ignores_linked_run_directory(apps, tmp_path):
    application, project_dir = apps(lambda p, o: succeeded_evidence(o))
    outside = tmp_path / "outside-run"
    outside.mkdir()
    base = project_dir / "output" / "render"
    base.mkdir(parents=True)
    link = base / "run-20260101T000000Z-escape"
    if not make_directory_link(link, outside):
        pytest.skip("directory symlinks and junctions are not available")
    status, payload = request(application, "GET", "/api/projects/render")
    assert status == 200
    assert payload["render"]["available"] is False
