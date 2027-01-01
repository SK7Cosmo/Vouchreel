"""GUI-1 local API security and endpoint tests."""

from __future__ import annotations

import http.client
import json
import shutil
import socket
from pathlib import Path

import pytest

from vouchreel.app.runtime import Application


@pytest.fixture
def app(tmp_path):
    application = Application(
        recent_path=tmp_path / "state" / "recent.json",
        static_dir=tmp_path / "static",
    )
    application.start()
    try:
        yield application
    finally:
        application.shutdown()


def request(
    application,
    method,
    path,
    *,
    body=None,
    token="__default__",
    headers=None,
    raw=None,
):
    connection = http.client.HTTPConnection("127.0.0.1", application.api.port, timeout=10)
    outgoing = dict(headers or {})
    if token == "__default__":
        outgoing["Authorization"] = f"Bearer {application.token}"
    elif token is not None:
        outgoing["Authorization"] = f"Bearer {token}"
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        outgoing.setdefault("Content-Type", "application/json")
    connection.request(method, path, body=data, headers=outgoing)
    response = connection.getresponse()
    payload = response.read()
    response_headers = {key.lower(): value for key, value in response.getheaders()}
    connection.close()
    if response_headers.get("content-type", "").startswith("application/json"):
        parsed = json.loads(payload.decode("utf-8")) if payload else None
    else:
        parsed = payload
    return response.status, response_headers, parsed


def raw_http(port, text):
    with socket.create_connection(("127.0.0.1", port), timeout=10) as connection:
        connection.sendall(text.encode("ascii"))
        return connection.recv(65536).decode("utf-8", errors="replace")


def test_app_info_requires_valid_token(app):
    status, _, payload = request(app, "GET", "/api/app/info", token=None)
    assert status == 401
    assert payload["error"]["code"] == "unauthorized"

    status, _, payload = request(app, "GET", "/api/app/info", token="wrong")
    assert status == 401

    status, _, payload = request(app, "GET", "/api/app/info")
    assert status == 200
    assert payload["name"] == "Vouchreel"
    assert payload["version"]
    assert "homeDirectory" in payload


def test_origin_validation_and_preflight_never_wildcard(app):
    origin = f"http://127.0.0.1:{app.api.port}"
    status, headers, _ = request(
        app, "POST", "/api/projects/close", body={}, headers={"Origin": origin}
    )
    assert status == 200
    assert headers["access-control-allow-origin"] == origin
    assert headers["access-control-allow-origin"] != "*"

    status, _, payload = request(
        app,
        "GET",
        "/api/app/info",
        headers={"Origin": "http://evil.example"},
    )
    assert status == 403
    assert payload["error"]["code"] == "invalid_origin"
    assert "access-control-allow-origin" not in payload

    status, headers, _ = request(
        app, "OPTIONS", "/api/app/info", token=None, headers={"Origin": origin}
    )
    assert status == 204
    assert headers["access-control-allow-origin"] == origin


def test_host_header_is_validated(app):
    port = app.api.port
    response = raw_http(
        port,
        (
            "GET /api/app/info HTTP/1.1\r\n"
            "Host: evil.example\r\n"
            f"Authorization: Bearer {app.token}\r\n"
            "Connection: close\r\n\r\n"
        ),
    )
    assert "403" in response.splitlines()[0]

    response = raw_http(
        port,
        (
            "GET /api/app/info HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Authorization: Bearer {app.token}\r\n"
            "Connection: close\r\n\r\n"
        ),
    )
    assert "200" in response.splitlines()[0]


def test_selected_external_folder_reaches_create_unchanged(app, tmp_path, monkeypatch):
    installation = tmp_path / "installation"
    installation.mkdir()
    monkeypatch.chdir(installation)
    parent = tmp_path / "External projects"
    parent.mkdir()
    app.configure_dialogs(folder=lambda: (str(parent),))
    status, _, picked = request(app, "POST", "/api/dialogs/folder", body={})
    assert status == 200 and picked["path"] == str(parent)
    body = {"name": "Client Demo", "parent": picked["path"]}
    status, _, preview = request(app, "POST", "/api/projects/preview", body=body)
    assert status == 200 and preview["ok"]
    status, _, result = request(app, "POST", "/api/projects/create", body=body)
    assert status == 200
    workflow = parent.resolve() / "Client Demo" / "workflow.yaml"
    assert Path(preview["destination"]) == workflow.parent
    assert Path(result["project"]["path"]) == workflow
    assert workflow.is_file() and not list(installation.iterdir())


def test_create_reports_denied_parent_without_registering_project(app, tmp_path, monkeypatch):
    body = {"name": "Blocked", "parent": str(tmp_path)}
    destination = tmp_path / "Blocked"
    original = Path.mkdir

    def denied(path, *args, **kwargs):
        if path == destination.resolve():
            raise PermissionError("private OS message")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", denied)
    status, _, result = request(app, "POST", "/api/projects/create", body=body)
    assert status == 403 and result["error"]["code"] == "project_access_denied"
    assert "write access" in result["error"]["message"]
    assert "private OS message" not in result["error"]["message"]
    assert not destination.exists()
    assert app.projects.current() is None and app.projects.recent() == []


def test_project_endpoints_lifecycle(app, tmp_path):
    parent = tmp_path / "Projects"
    parent.mkdir()

    status, _, payload = request(
        app, "POST", "/api/projects/preview", body={"name": "Demo", "parent": str(parent)}
    )
    assert status == 200
    assert payload["ok"] is True

    status, _, payload = request(
        app, "POST", "/api/projects/create", body={"name": "Demo", "parent": str(parent)}
    )
    assert status == 200
    project = payload["project"]
    assert project["name"] == "Demo"

    status, _, payload = request(app, "GET", "/api/projects/current")
    assert payload["project"]["path"] == project["path"]

    status, _, payload = request(app, "GET", "/api/projects/recent")
    assert payload["projects"][0]["path"] == project["path"]

    status, _, payload = request(app, "POST", "/api/projects/close", body={})
    assert payload == {"project": None}
    status, _, payload = request(app, "GET", "/api/projects/current")
    assert payload["project"] is None

    status, _, payload = request(
        app, "POST", "/api/projects/open", body={"path": project["directory"]}
    )
    assert status == 200
    assert payload["project"]["path"] == project["path"]


def test_api_error_shapes_are_safe(app, tmp_path):
    status, _, payload = request(
        app, "POST", "/api/projects/create", body={"name": "Bad/Name", "parent": str(tmp_path)}
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_project_name"
    assert "traceback" not in json.dumps(payload).lower()

    status, _, payload = request(
        app,
        "POST",
        "/api/projects/open",
        body={"path": str(tmp_path / "missing")},
    )
    assert status == 404
    assert payload["error"]["code"] == "project_not_found"

    status, _, payload = request(
        app,
        "POST",
        "/api/projects/create",
        raw=b"{broken",
        headers={"Content-Type": "application/json"},
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_json"

    status, _, payload = request(app, "GET", "/api/does-not-exist")
    assert status == 404
    assert payload["error"]["code"] == "endpoint_not_found"

    status, _, payload = request(
        app, "POST", "/api/projects/close", raw=b"{}", headers={"Content-Type": "text/plain"}
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_content_type"


def test_jobs_endpoints_require_auth_and_report_empty_registry(app):
    status, _, _ = request(app, "GET", "/api/jobs", token=None)
    assert status == 401
    status, _, payload = request(app, "GET", "/api/jobs")
    assert status == 200
    assert payload == {"jobs": []}


@pytest.mark.parametrize("kind", ["folder", "project", "font"])
@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/plain"}])
def test_dialog_requires_json(app, kind, headers):
    status, _, payload = request(app, "POST", f"/api/dialogs/{kind}", headers=headers, raw=b"{}")
    assert status == 400
    assert payload["error"]["code"] == "invalid_content_type"


@pytest.mark.parametrize("delete_folder", [False, True])
def test_current_after_external_deletion(app, tmp_path, delete_folder):
    other = app.projects.create_project("Other", tmp_path)
    active = app.projects.create_project("Active", tmp_path)
    if delete_folder:
        shutil.rmtree(active["directory"])
    else:
        Path(active["path"]).unlink()

    for _ in range(2):  # Return to the window, then reload the frontend.
        status, _, data = request(app, "GET", "/api/projects/current")
        assert status == 200 and data == {"project": None, "missingPath": active["path"]}
    assert not app.projects.has_project
    assert request(app, "GET", "/api/projects/document")[2] == {"document": None}
    assert [entry["exists"] for entry in app.projects.recent()] == [False, True]
    status, _, opened = request(app, "POST", "/api/projects/open", body={"path": other["path"]})
    assert status == 200
    assert request(app, "GET", "/api/projects/current")[2] == opened


def test_remove_recent_keeps_files_and_active_session(app, tmp_path):
    missing = app.projects.create_project("Missing", tmp_path)
    Path(missing["path"]).unlink()
    active = app.projects.create_project("Available", tmp_path)
    original = Path(active["path"]).read_bytes()
    for entry, count in [(missing, 1), (active, 0)]:
        status, _, result = request(
            app, "POST", "/api/projects/recent/remove", body={"path": entry["path"]}
        )
        assert status == 200 and len(result["projects"]) == count
    assert Path(active["path"]).read_bytes() == original
    assert app.projects.current_detail() == active
    app.projects.update_branding({"name": "New brand"})
    assert app.projects.recent() == []


def test_dialog_endpoints_use_injected_callbacks(app):
    app.configure_dialogs(
        folder=lambda: "C:/chosen",
        project=lambda: "C:/chosen/workflow.yaml",
        font=lambda: "C:/chosen/font.ttf",
    )
    status, _, payload = request(app, "POST", "/api/dialogs/folder", body={})
    assert status == 200 and payload == {"outcome": "selected", "path": "C:/chosen"}
    status, _, payload = request(app, "POST", "/api/dialogs/project", body={})
    assert status == 200 and payload == {
        "outcome": "selected",
        "path": "C:/chosen/workflow.yaml",
    }
    status, _, payload = request(app, "POST", "/api/dialogs/font", body={})
    assert status == 200 and payload == {
        "outcome": "selected",
        "path": "C:/chosen/font.ttf",
    }


def test_dialog_endpoints_report_cancelled_and_failed_outcomes(app):
    def broken():
        raise RuntimeError("secret C:/Users/private/workflow.yaml exploded")

    app.configure_dialogs(folder=lambda: None, project=broken, font=lambda: "")
    status, _, payload = request(app, "POST", "/api/dialogs/folder", body={})
    assert status == 200 and payload == {"outcome": "cancelled"}
    status, _, payload = request(app, "POST", "/api/dialogs/font", body={})
    assert status == 200 and payload == {"outcome": "cancelled"}
    status, _, payload = request(app, "POST", "/api/dialogs/project", body={})
    assert status == 200
    assert payload["outcome"] == "failed"
    assert payload["code"] == "dialog_failed"
    assert payload["message"]
    dump = json.dumps(payload)
    assert "secret" not in dump
    assert "C:/Users/private" not in dump
    assert "Traceback" not in dump


def test_font_upload_endpoint_requires_open_project(app):
    status, _, payload = request(
        app, "POST", "/api/projects/branding/font", body={"path": "C:/chosen/font.ttf"}
    )
    assert status == 409
    assert payload["error"]["code"] == "no_project"

    status, _, payload = request(
        app, "POST", "/api/projects/branding/font", body={"path": 123}
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_request"


def test_font_upload_endpoint_copies_and_saves_relative_reference(app, tmp_path):
    source = Path("C:/Windows/Fonts/arial.ttf")
    if not source.is_file():
        pytest.skip("no Windows Arial font available for API upload test")
    parent = tmp_path / "Projects"
    parent.mkdir()
    status, _, _ = request(
        app, "POST", "/api/projects/create", body={"name": "Font API", "parent": str(parent)}
    )
    assert status == 200
    status, _, payload = request(app, "GET", "/api/projects/document")
    assert status == 200
    document = payload["document"]
    project_dir = Path(document["directory"])

    app.configure_dialogs(font=lambda: str(source))
    status, _, picked = request(app, "POST", "/api/dialogs/font", body={})
    assert status == 200 and picked == {"outcome": "selected", "path": str(source)}
    status, _, payload = request(
        app, "POST", "/api/projects/branding/font", body={"path": picked["path"]}
    )
    assert status == 200
    stored = payload["font"]
    assert stored["path"] == "fonts/arial.ttf"
    assert (project_dir / stored["path"]).read_bytes() == source.read_bytes()

    status, _, payload = request(
        app,
        "POST",
        "/api/projects/branding",
        body={
            "documentSha256": document["sha256"],
            "values": {"font": "Arial", "font_file": stored["path"]},
        },
    )
    assert status == 200
    assert payload["document"]["project"]["branding"]["fontFile"] == "fonts/arial.ttf"
    assert (project_dir / "workflow.yaml").read_text(encoding="utf-8").count(
        "fonts/arial.ttf"
    ) == 1


def test_static_frontend_serves_bootstrap_and_blocks_traversal(tmp_path):
    static = tmp_path / "static"
    assets = static / "assets"
    assets.mkdir(parents=True)
    (static / "index.html").write_text(
        "<html><!--VOUCHREEL_BOOTSTRAP--><body>app</body></html>", encoding="utf-8"
    )
    (assets / "app.js").write_text("console.log('ok')", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("do not serve", encoding="utf-8")

    application = Application(
        recent_path=tmp_path / "state" / "recent.json", static_dir=static
    )
    application.start()
    try:
        status, headers, body = request(application, "GET", "/", token=None)
        assert status == 200
        html = body.decode("utf-8")
        assert application.token in html
        assert "<!--VOUCHREEL_BOOTSTRAP-->" not in html
        assert headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" in headers

        status, headers, body = request(application, "GET", "/assets/app.js", token=None)
        assert status == 200
        assert "javascript" in headers["content-type"]

        status, _, _ = request(application, "GET", "/../secret.txt", token=None)
        assert status == 404
        status, _, _ = request(application, "GET", "/%2e%2e/secret.txt", token=None)
        assert status == 404
    finally:
        application.shutdown()


def test_lifecycle_start_and_shutdown(app, tmp_path):
    assert app.is_running is True
    port = app.api.port
    assert port is not None
    app.shutdown()
    assert app.is_running is False

    with pytest.raises(OSError):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            connection.request("GET", "/api/app/info")
            connection.getresponse()
        finally:
            connection.close()


def test_token_is_unique_per_application(tmp_path):
    first = Application(recent_path=tmp_path / "a.json", static_dir=tmp_path / "s")
    second = Application(recent_path=tmp_path / "b.json", static_dir=tmp_path / "s")
    assert first.token != second.token
    assert len(first.token) >= 32


def test_project_document_endpoints(app, tmp_path):
    parent = tmp_path / "Projects"
    parent.mkdir()

    status, _, payload = request(
        app, "POST", "/api/projects/create", body={"name": "Doc Demo", "parent": str(parent)}
    )
    assert status == 200

    status, _, payload = request(app, "GET", "/api/projects/document")
    assert status == 200
    document = payload["document"]
    assert document["name"] == "Doc Demo"
    assert document["workflow"][0]["action"] == "wait"
    assert document["workflow"][0]["pause"] == 5
    assert document["sha256"]
    assert "source" in document

    workflow = document["source"]["workflow"]
    workflow[0] = {**workflow[0], "caption": "Edited through the API"}
    status, _, payload = request(
        app,
        "POST",
        "/api/projects/update",
        body={"documentSha256": document["sha256"], "patch": {"workflow": workflow}},
    )
    assert status == 200
    updated = payload["document"]
    assert updated["workflow"][0]["caption"] == "Edited through the API"
    assert updated["sha256"] != document["sha256"]

    # The session reloaded and the saved change survives close/reopen.
    request(app, "POST", "/api/projects/close", body={})
    status, _, payload = request(
        app, "POST", "/api/projects/open", body={"path": document["directory"]}
    )
    assert status == 200
    status, _, payload = request(app, "GET", "/api/projects/document")
    assert payload["document"]["workflow"][0]["caption"] == "Edited through the API"

    # A stale concurrency token is refused.
    status, _, payload = request(
        app,
        "POST",
        "/api/projects/update",
        body={"documentSha256": document["sha256"], "patch": {"workflow": workflow}},
    )
    assert status == 409
    assert payload["error"]["code"] == "stale_document"

    # An invalid edit is a 400 carrying field-addressable details.
    bad = [*workflow]
    bad[0] = {**bad[0], "pause": 999}
    status, _, payload = request(
        app,
        "POST",
        "/api/projects/update",
        body={"documentSha256": updated["sha256"], "patch": {"workflow": bad}},
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_project"
    assert payload["error"]["details"]["errors"]

    # A patch that is not an object is rejected before persistence.
    status, _, payload = request(
        app, "POST", "/api/projects/update", body={"patch": []}
    )
    assert status == 400
    assert payload["error"]["code"] == "invalid_request"

    # With no project open the document is null and updates conflict.
    request(app, "POST", "/api/projects/close", body={})
    status, _, payload = request(app, "GET", "/api/projects/document")
    assert status == 200 and payload == {"document": None}
    status, _, payload = request(
        app, "POST", "/api/projects/update", body={"patch": {}}
    )
    assert status == 409
    assert payload["error"]["code"] == "no_project"

    status, _, _ = request(app, "GET", "/api/projects/document", token=None)
    assert status == 401
