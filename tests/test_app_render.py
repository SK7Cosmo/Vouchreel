"""GUI-05.1 render job service: fresh runs, terminal manifest and read model."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import threading
import time

import pytest
from typer.testing import CliRunner
import yaml

import vouchreel.cli as cli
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

    def start(runner=None):
        parent = tmp_path / f"Projects-{len(created)}"
        parent.mkdir()
        application = Application(
            recent_path=tmp_path / "state" / f"recent-{len(created)}.json",
            static_dir=tmp_path / "static",
            render_runner=runner,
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

    def fake_render_project(project, output, *, write_resolved_project=False):
        calls["project"] = project
        calls["output"] = output
        calls["write_resolved_project"] = write_resolved_project
        return succeeded_evidence(output, duration=7.0, marker="cli")

    monkeypatch.setattr(cli, "render_project", fake_render_project)
    application, project_dir = apps(None)
    status, payload = request(application, "POST", "/api/projects/render/run", {})
    assert status == 200
    finished = wait_for_job(application, payload["job"]["id"])
    assert finished["state"] == "succeeded", finished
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
