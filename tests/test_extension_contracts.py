"""Focused contract tests for M2.9 Slice 3 extension seams.

These tests use in-process stubs and temporary directories only. They verify
the documented interfaces and orchestration contracts without launching a real
browser or invoking FFmpeg.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import vouchreel.browser as browser_module
from vouchreel.browser import PlaywrightCapture
from vouchreel.cli import render_project, verify_project
from vouchreel.config import Action, Assertion, Card, Project
from vouchreel.effects import DOMEffects
from vouchreel.events import Event
from vouchreel.interfaces import (
    CaptureResult,
    NarrationProvider,
    VerificationResult,
)
from vouchreel.providers import (
    resolve_capture_provider,
    resolve_narration_provider,
    resolve_renderer,
    resolve_verification_capture_provider,
)
from vouchreel.render import FFmpegRenderer


def _project(*actions) -> Project:
    return Project(
        url="https://example.test/app",
        opening=Card(title="Open", subtitle="Start"),
        closing=Card(title="Close", subtitle="Done"),
        workflow=list(actions),
    )


def _pass_events() -> list[Event]:
    descriptor = {
        "selector": "#status",
        "count": 1,
        "present": True,
        "visible": True,
        "box": {"x": 1.0, "y": 2.0, "width": 10.0, "height": 10.0},
        "tag": "div",
        "role": None,
        "label": None,
        "text": None,
        "value": None,
    }
    return [
        Event("capture_meta", 0.0, None, {"schema": 2, "tool": "vouchreel"}),
        Event("step_started", 0.1, 1, {"action": "wait", "selector": "#status"}),
        Event("assertion_passed", 1.0, 1, {
            "id": "step-1-a1",
            "status": "passed",
            "reason": "expectation_met",
            "assertion": {
                "kind": "visible", "selector": "#status", "expected": None,
            },
            "observed": {
                "field": "visible",
                "available": True,
                "value": True,
                "target_present": True,
                "source": "assertion_target",
                "unavailable_reason": None,
            },
        }),
        Event("outcome_captured", 1.5, 1, {
            "outcome_id": "step-1",
            "phase": "completed",
            "target": {"before": None, "after": None},
            "assertions": [{
                "index": 1,
                "kind": "visible",
                "selector": "#status",
                "expected": None,
                "before": None,
                "after": descriptor,
                "id": "step-1-a1",
                "status": "passed",
            }],
            "observed": [],
            "context": {"before": None, "after": None},
            "url": {
                "before": "https://example.test/app",
                "after": "https://example.test/app",
            },
        }),
        Event("outcome_concluded", 2.0, 1, {
            "step": 1,
            "status": "verified",
            "reason": "all_assertions_passed",
            "assertions": [{
                "id": "step-1-a1",
                "status": "passed",
                "kind": "visible",
                "selector": "#status",
            }],
            "verified_claims": [],
            "unverified_changes": [],
            "contradictions": [],
            "warnings": [],
            "stability": {"status": "unknown", "changed": []},
        }),
        Event("story_end", 2.1, 1, {}),
        Event("step_passed", 2.2, 1, {"url": "https://example.test/app"}),
        Event("capture_complete", 2.3, None, {}),
    ]


def _verify_project_with_assertion() -> Project:
    return _project(Action(
        action="wait",
        selector="#status",
        pause=0,
        assertions=[Assertion(kind="visible", selector="#status")],
    ))


# ---------------------------------------------------------------------------
# Default implementations and protocol method requirements
# ---------------------------------------------------------------------------


def test_default_implementations_satisfy_documented_protocol_methods():
    capture = PlaywrightCapture()
    verification = PlaywrightCapture(verification=True)
    renderer = FFmpegRenderer()
    effects = DOMEffects()

    assert callable(capture.capture)
    assert callable(verification.capture)
    assert callable(renderer.render)
    for method in ("install", "move", "highlight", "click"):
        assert callable(getattr(effects, method))

    assert isinstance(capture.effects, DOMEffects)
    assert resolve_capture_provider(capture) is capture
    assert resolve_verification_capture_provider(verification) is verification
    assert resolve_renderer(renderer) is renderer


# ---------------------------------------------------------------------------
# Renderer contract
# ---------------------------------------------------------------------------


class _CaptureStub:
    def __init__(self, result: CaptureResult):
        self.result = result
        self.captured_with = None

    def capture(self, project, directory):
        self.captured_with = (project, directory)
        return self.result


class _RendererStub:
    def __init__(
        self,
        *,
        write_diagnostics: bool = True,
        include_required_keys: bool = True,
    ):
        self.write_diagnostics = write_diagnostics
        self.include_required_keys = include_required_keys
        self.artifact: Path | None = None
        self.rendered_with = None

    def render(self, project, capture, directory) -> Path:
        self.rendered_with = (project, capture, directory)
        self.artifact = directory / "custom.mp4"
        self.artifact.write_bytes(b"renderer-artifact")
        if self.write_diagnostics:
            visual = {
                "summary": {"scenes": 1},
                "warnings": ["visual warning"],
                "notes": ["visual note"],
            }
            if not self.include_required_keys:
                del visual["notes"]
            (directory / "visual-report.json").write_text(
                json.dumps(visual), encoding="utf-8"
            )
        return self.artifact


def test_custom_renderer_returns_path_and_render_project_consumes_diagnostics(
    tmp_path,
):
    project = _project(Action(action="wait"))
    result = CaptureResult(
        footage=tmp_path / "source.webm",
        events=[
            Event("step_passed", 1.0, 1, {}),
            Event("assertion_passed", 1.1, 1, {}),
        ],
        duration=1.2,
    )
    capture = _CaptureStub(result)
    renderer = _RendererStub()
    output = tmp_path / "output"

    with patch(
        "vouchreel.cli.validate_output",
        return_value={"path": "validated", "decode": "passed"},
    ) as validate:
        evidence = render_project(
            project,
            output,
            capture_provider=capture,
            renderer=renderer,
        )

    assert isinstance(renderer.artifact, Path)
    assert capture.captured_with == (project, output.resolve())
    assert renderer.rendered_with == (project, result, output.resolve())
    validate.assert_called_once_with(renderer.artifact)
    assert evidence["decode"] == "passed"
    assert evidence["steps_passed"] == 1
    assert evidence["assertions_passed"] == 1
    assert evidence["visual"] == {
        "scenes": 1,
        "warnings": ["visual warning"],
        "notes": ["visual note"],
        "report": "visual-report.json",
    }


def test_render_project_fails_when_visual_report_is_missing(tmp_path):
    result = CaptureResult(
        footage=tmp_path / "source.webm", events=[], duration=0.0
    )
    output = tmp_path / "output"

    with patch(
        "vouchreel.cli.validate_output",
        return_value={"path": "validated", "decode": "passed"},
    ):
        with pytest.raises(FileNotFoundError, match="visual-report.json"):
            render_project(
                _project(Action(action="wait")),
                output,
                capture_provider=_CaptureStub(result),
                renderer=_RendererStub(write_diagnostics=False),
            )

    assert (output / "custom.mp4").exists()


def test_render_project_fails_when_visual_report_is_incomplete(tmp_path):
    result = CaptureResult(
        footage=tmp_path / "source.webm", events=[], duration=0.0
    )
    output = tmp_path / "output"

    with patch(
        "vouchreel.cli.validate_output",
        return_value={"path": "validated", "decode": "passed"},
    ):
        with pytest.raises(KeyError, match="notes"):
            render_project(
                _project(Action(action="wait")),
                output,
                capture_provider=_CaptureStub(result),
                renderer=_RendererStub(include_required_keys=False),
            )


# ---------------------------------------------------------------------------
# Verification capture contract
# ---------------------------------------------------------------------------


class _VerificationCaptureStub:
    def __init__(self, events: list[Event], *, write_event_log: bool = False):
        self.events = events
        self.write_event_log = write_event_log
        self.captured_with = None

    def capture(self, project, directory):
        self.captured_with = (project, directory)
        if self.write_event_log:
            (directory / "events.jsonl").write_text(
                '{"kind": "custom_verification_evidence"}\n',
                encoding="utf-8",
            )
        return VerificationResult(events=list(self.events), duration=2.3)


def test_injected_verification_capture_events_generate_report_without_event_log(
    tmp_path,
):
    project = _verify_project_with_assertion()
    capture = _VerificationCaptureStub(_pass_events())
    output = tmp_path / "verify"

    report = verify_project(
        project, output, capture_provider=capture, source="project.yaml"
    )

    assert capture.captured_with == (project, output.resolve())
    assert report["summary"]["status"] == "PASS"
    assert report["steps"][0]["status"] == "PASS"
    assert (output / "verification-report.json").is_file()
    assert json.loads(
        (output / "verification-report.json").read_text(encoding="utf-8")
    ) == report
    assert not (output / "events.jsonl").exists()


def test_verify_project_accepts_duck_typed_result_with_events(tmp_path):
    class MinimalCapture:
        def capture(self, project, directory):
            return SimpleNamespace(events=_pass_events())

    output = tmp_path / "verify"
    report = verify_project(
        _verify_project_with_assertion(),
        output,
        capture_provider=MinimalCapture(),
    )

    assert report["summary"]["status"] == "PASS"
    assert (output / "verification-report.json").is_file()
    assert not (output / "events.jsonl").exists()


def test_custom_verification_provider_owns_events_jsonl(tmp_path):
    capture = _VerificationCaptureStub(_pass_events(), write_event_log=True)
    output = tmp_path / "verify"

    report = verify_project(
        _verify_project_with_assertion(),
        output,
        capture_provider=capture,
    )

    assert report["summary"]["status"] == "PASS"
    assert (output / "verification-report.json").is_file()
    assert (output / "events.jsonl").read_text(encoding="utf-8") == (
        '{"kind": "custom_verification_evidence"}\n'
    )


class _FakeSyncPlaywright:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeContext:
    def __init__(self, page):
        self.page = page
        self.closed = False
        self.timeout = None

    def set_default_timeout(self, timeout):
        self.timeout = timeout

    def new_page(self):
        return self.page

    def close(self):
        self.closed = True


class _FakeBrowser:
    def __init__(self, context):
        self.context = context
        self.closed = False
        self.context_kwargs = None

    def new_context(self, **kwargs):
        self.context_kwargs = kwargs
        return self.context

    def close(self):
        self.closed = True


class _FakeVerificationPage:
    def __init__(self):
        self.url = "https://example.test/app"

    def goto(self, url, wait_until=None):
        self.url = url

    def is_closed(self):
        return False


def test_default_verification_provider_writes_events_jsonl(monkeypatch, tmp_path):
    page = _FakeVerificationPage()
    context = _FakeContext(page)
    browser = _FakeBrowser(context)
    monkeypatch.setattr(
        browser_module, "sync_playwright", lambda: _FakeSyncPlaywright()
    )
    monkeypatch.setattr(
        browser_module, "launch", lambda playwright, project: browser
    )
    monkeypatch.setattr(
        browser_module,
        "perform",
        lambda page, step, project, effects, log, index, *, verification=False:
            SimpleNamespace(records=[], error=None),
    )
    output = tmp_path / "verify"

    report = verify_project(
        _project(Action(action="wait", pause=0)),
        output,
    )

    assert (output / "verification-report.json").is_file()
    assert (output / "events.jsonl").is_file()
    assert report["events"]["capture_complete"] is True
    assert "record_video_dir" not in browser.context_kwargs
    assert browser.closed and context.closed


# ---------------------------------------------------------------------------
# Narration provider contract and resolver compatibility
# ---------------------------------------------------------------------------


class _DuckTypedNarrationProvider:
    def synthesize(self, text, directory):
        output = Path(directory) / "voice.wav"
        output.write_bytes(text.encode("utf-8"))
        return output


def test_narration_provider_conformance_and_explicit_resolution():
    provider = _DuckTypedNarrationProvider()

    assert isinstance(provider, NarrationProvider)
    assert not isinstance(object(), NarrationProvider)
    assert resolve_narration_provider(provider) is provider
    resolved_class = resolve_narration_provider(_DuckTypedNarrationProvider)
    assert isinstance(resolved_class, _DuckTypedNarrationProvider)

    calls = []

    def factory():
        calls.append("called")
        return provider

    assert resolve_narration_provider(factory) is provider
    assert calls == ["called"]


# ---------------------------------------------------------------------------
# BrowserEffects injection
# ---------------------------------------------------------------------------


class _RecordingEffects:
    def __init__(self):
        self.installed_with = None
        self.moves = []
        self.highlights = []
        self.clicks = 0

    def install(self, context, project) -> None:
        self.installed_with = (context, project)

    def move(self, page, x: float, y: float) -> None:
        self.moves.append((x, y))

    def highlight(self, page, box: dict) -> None:
        self.highlights.append(box)

    def click(self, page) -> None:
        self.clicks += 1


class _FakeVideo:
    def __init__(self, path: Path):
        self._path = path

    def path(self) -> str:
        return str(self._path)


class _FakeRenderPage:
    def __init__(self, video_path: Path):
        self.url = "https://example.test/app"
        self.video = _FakeVideo(video_path)

    def goto(self, url, wait_until=None):
        self.url = url


def test_browser_effects_injection_is_used_by_render_capture(
    monkeypatch, tmp_path
):
    effects = _RecordingEffects()
    page = _FakeRenderPage(tmp_path / "output" / "raw" / "source.webm")
    context = _FakeContext(page)
    browser = _FakeBrowser(context)
    monkeypatch.setattr(
        browser_module, "sync_playwright", lambda: _FakeSyncPlaywright()
    )
    monkeypatch.setattr(
        browser_module, "launch", lambda playwright, project: browser
    )
    performed_with = []

    def fake_perform(page, step, project, effects_arg, log, index):
        performed_with.append(effects_arg)

    monkeypatch.setattr(browser_module, "perform", fake_perform)
    project = _project(Action(action="wait", pause=0))
    output = tmp_path / "output"
    capture = PlaywrightCapture(effects=effects)

    result = capture.capture(project, output)

    assert capture.effects is effects
    assert effects.installed_with == (context, project)
    assert performed_with == [effects]
    assert isinstance(result, CaptureResult)
    assert result.footage == output / "raw" / "source.webm"
    assert browser.closed and context.closed
