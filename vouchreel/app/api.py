"""Loopback-only authenticated local API for the Vouchreel desktop app.

Security model:
- binds only to 127.0.0.1 on an ephemeral port;
- requires a random per-launch bearer token on every ``/api`` request;
- validates the ``Host`` header and, when present, the ``Origin`` header;
- never enables wildcard CORS;
- exposes only fixed application endpoints, never arbitrary file access;
- turns exceptions into safe error payloads without tracebacks or secrets.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hmac
import json
import re
import threading
from urllib.parse import parse_qs, unquote, urlsplit

from .. import __version__
from .errors import (
    AppError,
    AuthenticationError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)

MAX_BODY_BYTES = 1_000_000
BOOTSTRAP_PLACEHOLDER = "<!--VOUCHREEL_BOOTSTRAP-->"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".txt": "text/plain; charset=utf-8",
    ".map": "application/json; charset=utf-8",
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
_RANGE_PATTERN = re.compile(r"^bytes=([0-9]*)-([0-9]*)$", re.IGNORECASE)
_RANGE_MAX_DIGITS = 20
_ARTIFACT_CHUNK_SIZE = 64 * 1024


def _parse_artifact_path(path: str) -> tuple[str, str] | None:
    """Return ``(run_id, artifact_key)`` for the typed artifact route."""
    parts = path.split("/")
    if (
        len(parts) != 8
        or parts[1:5] != ["api", "projects", "render", "runs"]
        or parts[6] != "artifacts"
    ):
        return None
    return unquote(parts[5]), unquote(parts[7])


def _range_number(text: str) -> int | None:
    """Parse a bounded non-negative decimal range component.

    ``None`` means invalid or too large to convert safely; callers decide
    whether that is unsatisfiable (start) or should saturate (end/suffix).
    """
    if not text or len(text) > _RANGE_MAX_DIGITS:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _parse_byte_range(header: str, size: int) -> tuple[int, int] | None:
    """Parse a single ``bytes=start-end`` range, or return ``None``."""
    match = _RANGE_PATTERN.fullmatch(header.strip())
    if match is None or size <= 0:
        return None
    start_text, end_text = match.groups()
    if not start_text and not end_text:
        return None
    if not start_text:
        suffix = _range_number(end_text)
        if suffix is None:
            return 0, size - 1
        if suffix <= 0:
            return None
        start = max(0, size - suffix)
        return start, size - 1
    start = _range_number(start_text)
    if start is None or start >= size:
        return None
    if not end_text:
        return start, size - 1
    end = _range_number(end_text)
    if end is None:
        return start, size - 1
    if end < start:
        return None
    return start, min(end, size - 1)


class _LocalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _Handler(BaseHTTPRequestHandler):
    server_version = "VouchreelLocal/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        # Never log request lines by default: they can contain tokens.
        return

    # ------------------------------------------------------------------
    # HTTP methods
    # ------------------------------------------------------------------

    def do_OPTIONS(self):  # noqa: N802 - stdlib naming
        self._dispatch("OPTIONS")

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self):  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    def _dispatch(self, method: str) -> None:
        try:
            self._check_host()
            origin = self._check_origin()
            if method == "OPTIONS":
                self._send_preflight(origin)
                return
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                self._require_token()
                artifact = _parse_artifact_path(path)
                if artifact is not None:
                    if method not in {"GET", "HEAD"}:
                        raise AppError(
                            "method not allowed",
                            code="method_not_allowed",
                            status=405,
                        )
                    self._serve_artifact(
                        method, artifact[0], artifact[1], origin
                    )
                    return
                payload = self._read_json() if method in {"POST", "PUT"} else {}
                result = self._route_api(method, path, payload)
                self._send_json(200, result, origin, head_only=(method == "HEAD"))
                return
            if method == "GET":
                self._serve_static(path)
                return
            self._send_error_json(405, AppError("method not allowed", code="method_not_allowed", status=405))
        except AppError as error:
            self._send_error_json(error.status, error, head_only=(method == "HEAD"))
        except Exception as error:  # pragma: no cover - defensive boundary
            # Log only the exception type, never messages that may include data.
            print(f"[vouchreel] internal API error: {type(error).__name__}", flush=True)
            self._send_error_json(
                500,
                AppError(
                    "An unexpected error occurred.",
                    code="internal_error",
                    status=500,
                ),
                head_only=(method == "HEAD"),
            )

    # ------------------------------------------------------------------
    # Security
    # ------------------------------------------------------------------

    def _check_host(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts:
            raise ForbiddenError("invalid Host header", code="invalid_host")

    def _check_origin(self) -> str | None:
        origin = self.headers.get("Origin")
        if origin is None:
            return None
        origin = origin.strip().lower()
        if origin not in self.server.allowed_origins:
            raise ForbiddenError("origin is not allowed", code="invalid_origin")
        return origin

    def _require_token(self) -> None:
        header = self.headers.get("Authorization") or ""
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "bearer" or not value:
            raise AuthenticationError("authentication required", code="unauthorized")
        if not hmac.compare_digest(value.strip(), self.server.application.token):
            raise AuthenticationError("invalid application token", code="unauthorized")

    # ------------------------------------------------------------------
    # API routing
    # ------------------------------------------------------------------

    def _route_api(self, method: str, path: str, payload: dict) -> dict:
        app = self.server.application
        if method == "GET" and path == "/api/app/info":
            return {
                "name": "Vouchreel",
                "version": __version__,
                "platform": "windows",
                "desktop": bool(getattr(app, "desktop_shell", False)),
                "homeDirectory": str(Path.home()),
            }
        if method == "GET" and path == "/api/jobs":
            return {"jobs": [job.to_dict() for job in app.jobs.list()]}
        if method == "GET" and path.startswith("/api/jobs/") and path.count("/") == 3:
            job_id = unquote(path.rsplit("/", 1)[-1])
            return {"job": app.jobs.get(job_id).to_dict()}

        if method == "GET" and path == "/api/projects/recent":
            return {"projects": app.projects.recent()}
        if method == "GET" and path == "/api/projects/current":
            return app.projects.current_status()
        if method == "POST" and path == "/api/projects/recent/remove":
            app.projects.forget_recent(self._text(payload, "path"))
            return {"projects": app.projects.recent()}
        if method == "GET" and path == "/api/projects/document":
            return {"document": app.projects.current_document()}
        if method == "POST" and path == "/api/projects/update":
            patch = payload.get("patch")
            if not isinstance(patch, dict):
                raise ValidationError("patch must be an object", code="invalid_request")
            expected = payload.get("documentSha256")
            if expected is not None and not isinstance(expected, str):
                raise ValidationError(
                    "documentSha256 must be a string", code="invalid_request"
                )
            return {"document": app.projects.update_document(patch, expected)}
        if method == "POST" and path == "/api/projects/branding":
            values = payload.get("values")
            if not isinstance(values, dict):
                raise ValidationError("values must be an object", code="invalid_request")
            expected = payload.get("documentSha256")
            if expected is not None and not isinstance(expected, str):
                raise ValidationError(
                    "documentSha256 must be a string", code="invalid_request"
                )
            branding_expected = payload.get("brandingSha256")
            if branding_expected is not None and not isinstance(branding_expected, str):
                raise ValidationError(
                    "brandingSha256 must be a string", code="invalid_request"
                )
            return {
                "document": app.projects.update_branding(
                    values, expected, branding_expected
                )
            }
        if method == "GET" and path == "/api/projects/narration":
            return {"narration": app.narration.current()}
        if method == "POST" and path == "/api/projects/narration/draft":
            return app.narration.draft()
        if method == "POST" and path == "/api/projects/narration/preview":
            script = payload.get("script")
            if not isinstance(script, dict):
                raise ValidationError("script must be an object", code="invalid_request")
            return app.narration.preview(script)
        if method == "POST" and path == "/api/projects/narration/save":
            script = payload.get("script")
            if not isinstance(script, dict):
                raise ValidationError("script must be an object", code="invalid_request")
            if "scriptSha256" not in payload:
                raise ValidationError(
                    "scriptSha256 is required (use null for a new script)",
                    code="invalid_request",
                )
            expected = payload.get("scriptSha256")
            if expected is not None and not isinstance(expected, str):
                raise ValidationError(
                    "scriptSha256 must be a string or null", code="invalid_request"
                )
            return {"narration": app.narration.save(script, expected)}
        if method == "GET" and path == "/api/projects/narration/tts":
            return app.narration.current_tts()
        if method == "GET" and path == "/api/projects/narration/engines":
            return {"engines": app.narration.available_engines()["engines"]}
        if method == "GET" and path == "/api/projects/narration/voices":
            return app.narration.sapi_voices()
        if method == "POST" and path == "/api/projects/narration/tts/validate":
            config = payload.get("config")
            if not isinstance(config, dict):
                raise ValidationError(
                    "config must be an object", code="invalid_request"
                )
            return {"config": app.narration.validate_tts_config(config)}
        if method == "POST" and path == "/api/projects/narration/tts/save":
            config = payload.get("config")
            if not isinstance(config, dict):
                raise ValidationError(
                    "config must be an object", code="invalid_request"
                )
            if "documentSha256" not in payload:
                raise ValidationError(
                    "documentSha256 is required (use null for a new project)",
                    code="invalid_request",
                )
            expected = payload.get("documentSha256")
            if expected is not None and not isinstance(expected, str):
                raise ValidationError(
                    "documentSha256 must be a string or null",
                    code="invalid_request",
                )
            return app.narration.save_tts_config(config, expected)
        if method == "POST" and path == "/api/projects/narration/approve":
            return app.narration.approve_narration()
        if method == "GET" and path == "/api/projects/narration/synthesis":
            return app.narration.synthesis_status()
        if method == "POST" and path == "/api/projects/narration/synthesize":
            return app.narration.start_synthesis()
        if method == "GET" and path == "/api/projects/verification":
            return {"verification": app.verification.latest()}
        if method == "POST" and path == "/api/projects/verification/run":
            return {"job": app.verification.start_run()}
        if method == "GET" and path == "/api/projects/render":
            return {"render": app.render.latest()}
        if method == "POST" and path == "/api/projects/render/run":
            return app.render.start_run()
        if method == "GET" and path == "/api/projects/render/preflight":
            return {"preflight": app.render.preflight()}
        if method == "POST" and path == "/api/projects/render/open-folder":
            return app.render.open_folder(self._text(payload, "runId"))
        if method == "POST" and path == "/api/projects/branding/font":
            return {
                "font": app.projects.store_font_file(self._text(payload, "path"))
            }
        if method == "POST" and path == "/api/projects/preview":
            return app.projects.preview_project_name(
                self._text(payload, "name"), self._text(payload, "parent")
            )
        if method == "POST" and path == "/api/projects/create":
            return {
                "project": app.projects.create_project(
                    self._text(payload, "name"), self._text(payload, "parent")
                )
            }
        if method == "POST" and path == "/api/projects/open":
            return {"project": app.projects.open_project(self._text(payload, "path"))}
        if method == "POST" and path == "/api/projects/close":
            app.projects.close_project()
            return {"project": None}

        if method == "POST" and path == "/api/dialogs/folder":
            return app.choose_folder().to_dict()
        if method == "POST" and path == "/api/dialogs/project":
            return app.choose_project_file().to_dict()
        if method == "POST" and path == "/api/dialogs/font":
            return app.choose_font_file().to_dict()

        raise NotFoundError(f"unknown endpoint: {path}", code="endpoint_not_found")

    @staticmethod
    def _text(payload: dict, key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str):
            raise ValidationError(f"{key} must be a string", code="invalid_request")
        return value

    # ------------------------------------------------------------------
    # Request/response helpers
    # ------------------------------------------------------------------

    def _read_json(self) -> dict:
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise ValidationError(
                "requests must use application/json", code="invalid_content_type"
            )
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length is not None else 0
        except ValueError as error:
            raise ValidationError("invalid Content-Length", code="invalid_request") from error
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValidationError("request body is too large", code="payload_too_large", status=413)
        if length == 0:
            return {}
        body = self.rfile.read(length)
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValidationError("request body must be valid JSON", code="invalid_json") from error
        if not isinstance(data, dict):
            raise ValidationError("request body must be a JSON object", code="invalid_json")
        return data

    def _cors_headers(self, origin: str | None) -> dict[str, str]:
        if origin is None:
            return {}
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type, Range",
            "Access-Control-Max-Age": "600",
            "Vary": "Origin",
        }

    def _send_preflight(self, origin: str | None) -> None:
        headers = self._cors_headers(origin)
        self.send_response(204)
        for key, value in {**SECURITY_HEADERS, **headers}.items():
            self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_json(
        self,
        status: int,
        payload: dict,
        origin: str | None = None,
        *,
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for key, value in {**SECURITY_HEADERS, **self._cors_headers(origin)}.items():
            self.send_header(key, value)
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _send_error_json(
        self,
        status: int,
        error: AppError,
        *,
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        try:
            self._send_json(
                status,
                {"error": error.to_dict()},
                extra_headers=extra_headers,
                head_only=head_only,
            )
        except Exception:  # pragma: no cover - connection may be gone
            pass

    # ------------------------------------------------------------------
    # Typed render artifact streaming
    # ------------------------------------------------------------------

    def _serve_artifact(
        self, method: str, run_id: str, key: str, origin: str | None
    ) -> None:
        descriptor = self.server.application.render.artifact(run_id, key)
        size = descriptor.bytes
        range_header = self.headers.get("Range")
        if range_header is None:
            start, end = 0, size - 1
            status = 200
            partial = False
        else:
            parsed = _parse_byte_range(range_header, size)
            if parsed is None:
                self._send_error_json(
                    416,
                    AppError(
                        "requested byte range is not satisfiable",
                        code="range_not_satisfiable",
                        status=416,
                    ),
                    extra_headers={"Content-Range": f"bytes */{size}"},
                    head_only=(method == "HEAD"),
                )
                return
            start, end = parsed
            status = 206
            partial = True
        length = max(0, end - start + 1)
        try:
            stream = descriptor.path.open("rb")
        except OSError as error:
            raise NotFoundError(
                "the requested render artifact was not found",
                code="render_artifact_not_found",
            ) from error
        try:
            self.send_response(status)
            self.send_header("Content-Type", descriptor.media_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Disposition",
                f'inline; filename="{descriptor.filename}"',
            )
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            for header, value in {
                **SECURITY_HEADERS,
                **self._cors_headers(origin),
            }.items():
                self.send_header(header, value)
            self.end_headers()
            if method == "HEAD" or length == 0:
                return
            stream.seek(start)
            remaining = length
            while remaining > 0:
                chunk = stream.read(min(_ARTIFACT_CHUNK_SIZE, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
        except (BrokenPipeError, ConnectionError):
            return
        finally:
            stream.close()

    # ------------------------------------------------------------------
    # Static frontend serving
    # ------------------------------------------------------------------

    def _serve_static(self, path: str) -> None:
        static_dir = self.server.static_dir
        if static_dir is None or not Path(static_dir).is_dir():
            self._send_error_json(
                503,
                AppError(
                    "The Vouchreel frontend bundle is not installed.",
                    code="frontend_unavailable",
                    status=503,
                ),
            )
            return
        relative = "index.html" if path in {"", "/"} else unquote(path.lstrip("/"))
        base = Path(static_dir).resolve()
        target = (base / relative).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            self._send_error_json(404, AppError("not found", code="not_found", status=404))
            return
        if not target.is_file():
            self._send_error_json(404, AppError("not found", code="not_found", status=404))
            return
        content_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        try:
            if target.name == "index.html":
                html = target.read_text(encoding="utf-8")
                bootstrap = {
                    "token": self.server.application.token,
                    "apiBase": "",
                }
                html = html.replace(
                    BOOTSTRAP_PLACEHOLDER,
                    "<script>window.__VOUCHREEL_BOOTSTRAP__="
                    + json.dumps(bootstrap)
                    + ";</script>",
                )
                body = html.encode("utf-8")
                cache = "no-store"
            else:
                body = target.read_bytes()
                cache = "public, max-age=3600"
        except OSError:
            self._send_error_json(500, AppError("could not read frontend asset", code="internal_error", status=500))
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        csp = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'"
        )
        self.send_header("Content-Security-Policy", csp)
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


class LocalApiServer:
    """Owns the loopback HTTP server lifecycle for one application instance."""

    def __init__(
        self,
        application,
        *,
        static_dir: str | Path | None = None,
        extra_origins: tuple[str, ...] | list[str] = (),
    ) -> None:
        self.application = application
        self.static_dir = Path(static_dir) if static_dir is not None else None
        self.extra_origins = {origin.rstrip("/").lower() for origin in extra_origins}
        self._server: _LocalHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int | None = None

    @property
    def is_running(self) -> bool:
        return self._server is not None

    @property
    def base_url(self) -> str:
        if self.port is None:
            raise RuntimeError("API server is not running")
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "LocalApiServer":
        if self._server is not None:
            return self
        server = _LocalHTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        server.application = self.application  # type: ignore[attr-defined]
        server.static_dir = self.static_dir  # type: ignore[attr-defined]
        server.allowed_hosts = {  # type: ignore[attr-defined]
            f"127.0.0.1:{port}",
            f"localhost:{port}",
        }
        server.allowed_origins = {  # type: ignore[attr-defined]
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            *self.extra_origins,
        }
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.1},
            daemon=True,
            name="vouchreel-api",
        )
        thread.start()
        self._server = server
        self._thread = thread
        self.port = port
        return self

    def stop(self) -> None:
        server = self._server
        if server is None:
            return
        self._server = None
        try:
            server.shutdown()
        finally:
            server.server_close()
            if self._thread is not None:
                self._thread.join(timeout=5)
            self._thread = None
            self.port = None
