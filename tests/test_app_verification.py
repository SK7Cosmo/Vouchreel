"""GUI-04.1 verification workspace: run lifecycle and report read model."""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from vouchreel.app.runtime import Application
from vouchreel.config import load_project
from vouchreel.verification import build_verification_report, write_verification_report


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


def empty_events_runner(project_path, output_dir):
    """Fake capture: reuse the real report builder over zero events.

    The resulting report is honestly UNVERIFIED (no evidence was recorded);
    no browser runs and no result is manufactured beyond what the builder
    derives from the (empty) event list.
    """
    project = load_project(Path(project_path))
    report = build_verification_report(project, [], source=str(project_path))
    write_verification_report(report, Path(output_dir) / "verification-report.json")
    return report


@pytest.fixture
def gui(tmp_path):
    parent = tmp_path / "Projects"
    parent.mkdir()
    application = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
        verification_runner=empty_events_runner,
    )
    application.start()
    status, payload = request(
        application, "POST", "/api/projects/create",
        {"name": "Verify Demo", "parent": str(parent)},
    )
    assert status == 200
    application.project_dir = Path(payload["project"]["directory"])
    try:
        yield application
    finally:
        application.shutdown()


def wait_for_job(application, job_id, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, payload = request(application, "GET", f"/api/jobs/{job_id}")
        assert status == 200
        job = payload["job"]
        if job["state"] in {"succeeded", "failed", "cancelled"}:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish")


def test_verification_requires_open_project(tmp_path):
    application = Application(
        recent_path=tmp_path / "r.json", static_dir=tmp_path / "s",
        verification_runner=empty_events_runner,
    )
    application.start()
    try:
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 409 and payload["error"]["code"] == "no_project"
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 409 and payload["error"]["code"] == "no_project"
    finally:
        application.shutdown()


def test_no_report_yet_is_available_false(gui):
    status, payload = request(gui, "GET", "/api/projects/verification")
    assert status == 200
    result = payload["verification"]
    assert result["available"] is False
    assert result["report"] is None
    assert result["matchesCurrentProject"] is None


def test_run_produces_report_read_back_verbatim(gui):
    status, payload = request(gui, "POST", "/api/projects/verification/run", {})
    assert status == 200
    job = payload["job"]
    assert job["kind"] == "verification"
    assert job["cancellable"] is False

    finished = wait_for_job(gui, job["id"])
    assert finished["state"] == "succeeded", finished

    status, payload = request(gui, "GET", "/api/projects/verification")
    assert status == 200
    result = payload["verification"]
    assert result["available"] is True
    assert result["runId"].startswith("run-")
    assert result["reportPath"].endswith("verification-report.json")
    assert result["matchesCurrentProject"] is True

    report = result["report"]
    # Zero recorded events: the builder's own verdict, shown as-is.
    assert report["summary"]["status"] == "UNVERIFIED"
    assert report["events"]["count"] == 0
    on_disk = json.loads(
        (gui.project_dir / result["reportPath"]).read_text(encoding="utf-8")
    )
    assert report == on_disk

    # A second run gets a fresh directory; the first report is kept.
    status, payload = request(gui, "POST", "/api/projects/verification/run", {})
    assert status == 200
    wait_for_job(gui, payload["job"]["id"])
    runs = sorted((gui.project_dir / "output" / "verification").glob("run-*"))
    assert len(runs) == 2
    assert all((run / "verification-report.json").is_file() for run in runs)


def test_report_becomes_stale_after_project_edit(gui):
    status, payload = request(gui, "POST", "/api/projects/verification/run", {})
    wait_for_job(gui, payload["job"]["id"])

    status, payload = request(gui, "GET", "/api/projects/document")
    document = payload["document"]
    workflow = document["source"]["workflow"]
    workflow[0] = {**workflow[0], "caption": "Changed after the run"}
    status, _ = request(
        gui, "POST", "/api/projects/update",
        {"documentSha256": document["sha256"], "patch": {"workflow": workflow}},
    )
    assert status == 200

    status, payload = request(gui, "GET", "/api/projects/verification")
    assert payload["verification"]["available"] is True
    assert payload["verification"]["matchesCurrentProject"] is False


def test_invalid_report_file_is_reported_not_served(gui):
    bad_dir = gui.project_dir / "output" / "verification" / "run-bad"
    bad_dir.mkdir(parents=True)
    (bad_dir / "verification-report.json").write_text(
        json.dumps({"not": "a verification report"}), encoding="utf-8"
    )
    status, payload = request(gui, "GET", "/api/projects/verification")
    assert status == 500
    assert payload["error"]["code"] == "verification_report_invalid"


def test_concurrent_run_is_refused_and_failure_is_safe(tmp_path):
    parent = tmp_path / "Projects"
    parent.mkdir()
    gate = threading.Event()

    def blocking_runner(project_path, output_dir):
        assert gate.wait(timeout=10)
        raise RuntimeError("secret-token-123 should never reach the API")

    application = Application(
        recent_path=tmp_path / "r.json", static_dir=tmp_path / "s",
        verification_runner=blocking_runner,
    )
    application.start()
    try:
        status, _ = request(
            application, "POST", "/api/projects/create",
            {"name": "Slow Demo", "parent": str(parent)},
        )
        assert status == 200
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 200
        job_id = payload["job"]["id"]

        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 409
        assert payload["error"]["code"] == "verification_already_running"

        gate.set()
        finished = wait_for_job(application, job_id)
        assert finished["state"] == "failed"
        assert finished["error"]["code"] == "verification_failed"
        assert "secret-token-123" not in json.dumps(finished)

        status, payload = request(application, "GET", "/api/projects/verification")
        assert payload["verification"]["available"] is False
    finally:
        gate.set()
        application.shutdown()


def test_cross_project_verification_isolation(tmp_path):
    """CD-02: Verification active job must be project-scoped.

    Project A's active verification job must not be attributed to project B
    after switching projects. B must receive truthful conflict feedback under
    the global concurrency policy. A must still be able to discover and
    reattach to its own job. Terminal completion clears active state.
    """
    parent = tmp_path / "Projects"
    parent.mkdir()
    gate = threading.Event()
    started = threading.Event()

    def blocking_runner(project_path, output_dir):
        started.set()
        assert gate.wait(timeout=10)
        project = load_project(Path(project_path))
        report = build_verification_report(project, [], source=str(project_path))
        write_verification_report(report, Path(output_dir) / "verification-report.json")
        return report

    application = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
        verification_runner=blocking_runner,
    )
    application.start()
    try:
        # Create project A; session is A.
        status, payload = request(
            application, "POST", "/api/projects/create",
            {"name": "Project A", "parent": str(parent)},
        )
        assert status == 200
        project_a_dir = Path(payload["project"]["directory"])

        # Start verification on A.
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 200
        job_a_id = payload["job"]["id"]
        assert started.wait(timeout=10)

        # A's read model shows its own active job.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is not None
        assert payload["verification"]["activeJob"]["id"] == job_a_id
        assert payload["verification"]["activeJob"]["state"] in {"pending", "running"}

        # Create/switch to project B.
        status, payload = request(
            application, "POST", "/api/projects/create",
            {"name": "Project B", "parent": str(parent)},
        )
        assert status == 200
        project_b_dir = Path(payload["project"]["directory"])

        # B's read model must NOT show A's job or progress.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None, payload["verification"]

        # B's run attempt gets truthful conflict feedback under global policy.
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 409
        assert payload["error"]["code"] == "verification_already_running"

        # Switch back to A; A can still discover and reattach to its own job.
        status, payload = request(
            application, "POST", "/api/projects/open",
            {"path": str(project_a_dir / "workflow.yaml")},
        )
        assert status == 200

        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is not None
        assert payload["verification"]["activeJob"]["id"] == job_a_id

        # Release the gate; A's job completes.
        gate.set()
        finished = wait_for_job(application, job_a_id)
        assert finished["state"] == "succeeded"

        # Active state clears after terminal completion.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None
        assert payload["verification"]["available"] is True
    finally:
        gate.set()
        application.shutdown()


def test_cross_project_verification_switch_back_and_forth(tmp_path):
    """CD-02: Switching back and forth does not leak verification job state.

    After A's job reaches a terminal state, opening B must not show any active
    job, and B must be able to start its own verification run.
    """
    parent = tmp_path / "Projects"
    parent.mkdir()

    def quick_runner(project_path, output_dir):
        project = load_project(Path(project_path))
        from vouchreel.verification import build_verification_report, write_verification_report
        report = build_verification_report(project, [], source=str(project_path))
        write_verification_report(report, Path(output_dir) / "verification-report.json")
        return report

    application = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
        verification_runner=quick_runner,
    )
    application.start()
    try:
        # Project A: start and complete verification.
        status, payload = request(
            application, "POST", "/api/projects/create",
            {"name": "Project A", "parent": str(parent)},
        )
        assert status == 200
        project_a_dir = Path(payload["project"]["directory"])
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 200
        job_a_id = payload["job"]["id"]
        finished = wait_for_job(application, job_a_id)
        assert finished["state"] == "succeeded"

        # A's active state is cleared.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None

        # Switch to project B; no active job carried over.
        status, payload = request(
            application, "POST", "/api/projects/create",
            {"name": "Project B", "parent": str(parent)},
        )
        assert status == 200
        project_b_dir = Path(payload["project"]["directory"])

        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None
        assert payload["verification"]["available"] is False

        # B can start its own verification run.
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 200
        job_b_id = payload["job"]["id"]
        assert job_b_id != job_a_id
        finished_b = wait_for_job(application, job_b_id)
        assert finished_b["state"] == "succeeded"

        # Switch back to A; A's report is still available, no active job.
        status, payload = request(
            application, "POST", "/api/projects/open",
            {"path": str(project_a_dir / "workflow.yaml")},
        )
        assert status == 200

        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None
        assert payload["verification"]["available"] is True
    finally:
        application.shutdown()


def test_cross_project_verification_same_name_different_path(tmp_path):
    """CD-02: Two projects with the same display name but different paths
    must not leak verification job state between them.

    projectPath (not projectName) is the identity used for project-scoped
    active-job attribution, so same-named projects are correctly isolated.
    """
    parent = tmp_path / "Projects"
    parent.mkdir()
    gate = threading.Event()
    started = threading.Event()

    def blocking_runner(project_path, output_dir):
        started.set()
        assert gate.wait(timeout=10)
        project = load_project(Path(project_path))
        from vouchreel.verification import build_verification_report, write_verification_report
        report = build_verification_report(project, [], source=str(project_path))
        write_verification_report(report, Path(output_dir) / "verification-report.json")
        return report

    application = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
        verification_runner=blocking_runner,
    )
    application.start()
    try:
        def create_project_in(name: str, project_parent: Path) -> Path:
            project_parent.mkdir(parents=True, exist_ok=True)
            status, payload = request(
                application, "POST", "/api/projects/create",
                {"name": name, "parent": str(project_parent)},
            )
            assert status == 200, payload
            return Path(payload["project"]["directory"])

        project_a_dir = create_project_in("Same Name", parent / "Project A")
        project_b_dir = create_project_in("Same Name", parent / "Project B")

        assert project_a_dir != project_b_dir

        # Open project A (same name as B, different path).
        status, payload = request(
            application, "POST", "/api/projects/open",
            {"path": str(project_a_dir / "workflow.yaml")},
        )
        assert status == 200

        # Start verification on A.
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 200
        job_a_id = payload["job"]["id"]
        assert started.wait(timeout=10)

        # A's read model shows its own active job.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is not None
        assert payload["verification"]["activeJob"]["id"] == job_a_id

        # Open project B (same name, different path).
        status, payload = request(
            application, "POST", "/api/projects/open",
            {"path": str(project_b_dir / "workflow.yaml")},
        )
        assert status == 200

        # B's read model must NOT show A's job despite the same display name.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None, payload["verification"]

        # B's run attempt gets truthful conflict feedback under global policy.
        status, payload = request(
            application, "POST", "/api/projects/verification/run", {}
        )
        assert status == 409
        assert payload["error"]["code"] == "verification_already_running"

        # Switch back to A; A can still discover and reattach to its own job.
        status, payload = request(
            application, "POST", "/api/projects/open",
            {"path": str(project_a_dir / "workflow.yaml")},
        )
        assert status == 200

        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is not None
        assert payload["verification"]["activeJob"]["id"] == job_a_id

        # Release the gate; A's job completes.
        gate.set()
        finished = wait_for_job(application, job_a_id)
        assert finished["state"] == "succeeded"

        # Active state clears after terminal completion.
        status, payload = request(application, "GET", "/api/projects/verification")
        assert status == 200
        assert payload["verification"]["activeJob"] is None
        assert payload["verification"]["available"] is True
    finally:
        gate.set()
        application.shutdown()


def make_directory_link(link: Path, target: Path) -> bool:
    import os

    link.parent.mkdir(parents=True, exist_ok=True)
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


def test_verification_output_root_link_is_rejected_for_run_and_discovery(gui, tmp_path):
    outside = tmp_path / "outside-verification"
    outside.mkdir()
    link = gui.project_dir / "output" / "verification"
    if not make_directory_link(link, outside):
        pytest.skip("directory symlinks and junctions are not available")

    status, payload = request(gui, "POST", "/api/projects/verification/run", {})
    assert status == 500
    assert payload["error"]["code"] == "verification_output_error"
    assert not any(outside.iterdir())
    assert str(gui.project_dir) not in json.dumps(payload)
    assert "Traceback" not in json.dumps(payload)

    status, payload = request(gui, "GET", "/api/projects/verification")
    assert status == 200
    assert payload["verification"]["available"] is False


def test_verification_discovery_ignores_linked_run_directory(gui, tmp_path):
    outside = tmp_path / "outside-run"
    outside.mkdir()
    (outside / "verification-report.json").write_text(
        json.dumps({"not": "a verification report"}), encoding="utf-8"
    )
    link = gui.project_dir / "output" / "verification" / "run-escape"
    if not make_directory_link(link, outside):
        pytest.skip("directory symlinks and junctions are not available")
    status, payload = request(gui, "GET", "/api/projects/verification")
    assert status == 200
    assert payload["verification"]["available"] is False
