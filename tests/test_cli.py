"""CLI tests for M2.6 Slice 4: recording, inspect and generate commands.

These tests exercise the CLI as a thin adapter over the existing recording,
aggregation, conversion and YAML generation APIs. Browser-based recording is
covered by a stubbed RecordingSession; inspect/generate use real aggregation
over a written events.jsonl.
"""

import json
from pathlib import Path
from urllib.parse import quote
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

import vouchreel.cli as cli
from vouchreel import __version__
from vouchreel.cli import app
from vouchreel.events import Event, read_events
from vouchreel.recording import (
    INTERACTION_CLICKED,
    INTERACTION_TEXT_ENTERED,
    INTERACTION_SELECTED,
    INTERACTION_NAVIGATED,
    RecordingSession,
)


def _write_event_log(directory: Path, events) -> Path:
    log_path = directory / "events.jsonl"
    with log_path.open("w", encoding="utf-8") as file:
        for event in events:
            file.write(json.dumps({"kind": event.kind, "time": event.time,
                                   "step": event.step, "data": event.data})
                       + "\n")
    return log_path


def _make_events():
    return [
        Event(INTERACTION_CLICKED, 1.0, None, {"session": "s",
                                               "selector": "#save-btn",
                                               "tag": "button"}),
        Event(INTERACTION_TEXT_ENTERED, 2.0, None, {"session": "s",
                                                    "selector": "#task-title",
                                                    "tag": "input",
                                                    "value": "Buy milk"}),
        Event(INTERACTION_SELECTED, 3.0, None, {"session": "s",
                                                "selector": "#task-owner",
                                                "tag": "select",
                                                "value": "maya"}),
        Event(INTERACTION_NAVIGATED, 4.0, None, {"session": "s",
                                                 "url": "https://example.com/confirm"}),
    ]


runner = CliRunner()


# ---------------------------------------------------------------------------
# Help / compatibility
# ---------------------------------------------------------------------------


def test_help_lists_new_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("record", "inspect", "generate"):
        assert command in result.output


def test_each_command_has_help():
    for command in (["record"], ["inspect"], ["generate"]):
        result = runner.invoke(app, command + ["--help"])
        assert result.exit_code == 0, result.output
        assert command[0] in result.output


def test_demoforge_alias_still_available():
    from vouchreel.cli import app as demoforge_app
    assert demoforge_app is app


def test_version_option_prints_package_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == __version__ == "0.2.0"


def test_help_includes_version_option_and_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "--version" in result.output
    for command in ("init", "validate", "render", "verify", "doctor",
                    "record", "inspect", "generate", "narrate"):
        assert command in result.output


# ---------------------------------------------------------------------------
# Record
# ---------------------------------------------------------------------------


def test_record_passes_url_and_output_to_session(tmp_path):
    output = tmp_path / "recordings" / "session-001"
    captured = {}

    class FakeSession:
        def __init__(self, *, directory, start_url, **kwargs):
            captured["directory"] = directory
            captured["start_url"] = start_url
            self.events = []
            self._entered = False
            self._stopped = False

        def __enter__(self):
            self._entered = True
            return self

        def __exit__(self, *exc):
            self._stopped = True
            return False

        def wait_for_interactions(self):
            raise KeyboardInterrupt()

    with patch.object(cli, "RecordingSession", FakeSession):
        result = runner.invoke(app, ["record", "https://example.com",
                                     "--output", str(output)])

    assert result.exit_code == 0, result.output
    assert captured["start_url"] == "https://example.com"
    assert captured["directory"] == output
    assert "Recording finalized" in result.output
    assert "Events captured" in result.output


def test_record_refuses_existing_directory(tmp_path):
    output = tmp_path / "existing"
    output.mkdir(parents=True)
    result = runner.invoke(app, ["record", "https://example.com",
                                 "--output", str(output)])
    assert result.exit_code == 1
    assert "already exists" in result.output


def test_record_keyboard_interrupt_finalizes_cleanly(tmp_path):
    output = tmp_path / "recordings" / "session-001"
    captured = {}

    class FakeSession:
        def __init__(self, *, directory, start_url, **kwargs):
            self.events = []
            self.stopped = False

        def __enter__(self):
            captured["instance"] = self
            return self

        def __exit__(self, *exc):
            self.stopped = True
            return False

        def wait_for_interactions(self):
            raise KeyboardInterrupt()

    with patch.object(cli, "RecordingSession", FakeSession):
        result = runner.invoke(app, ["record", "https://example.com",
                                     "--output", str(output)])

    # Normal shutdown on user interruption: clean exit, finalized message,
    # and the session is stopped (recording finalized).
    assert result.exit_code == 0, result.output
    assert captured["instance"].stopped
    assert "Stopping recording" in result.output
    assert "Recording finalized" in result.output


def test_record_cli_lifecycle_captures_interactions(tmp_path):
    """The record CLI captures interactions performed on its own session page."""
    html = """<!doctype html>
<html><body>
<button id="btn">Click</button>
<input id="text" type="text">
<select id="sel"><option value="a">A</option><option value="b">B</option></select>
</body></html>
"""
    data_url = "data:text/html," + quote(html)
    output = tmp_path / "recordings" / "session-001"

    class HeadlessRecordingSession(RecordingSession):
        def __init__(self, *args, **kwargs):
            kwargs["headless"] = True
            super().__init__(*args, **kwargs)

        def wait_for_interactions(self):
            self._page.evaluate("""() => {
                setTimeout(() => {
                    const text = document.querySelector("#text");
                    text.focus();
                    text.value = "external";
                    text.blur();
                    const select = document.querySelector("#sel");
                    select.value = "b";
                    select.dispatchEvent(new Event("change"));
                    document.querySelector("#btn").click();
                }, 50);
            }""")
            super().wait_for_interactions()
            assert len(self.events) == 4
            raise KeyboardInterrupt

    with patch.object(cli, "RecordingSession", HeadlessRecordingSession):
        result = runner.invoke(app, ["record", data_url,
                                     "--output", str(output)])

    assert result.exit_code == 0, result.output
    assert "Events captured: 5" in result.output
    events = read_events(output / "events.jsonl")
    kinds = [e.kind for e in events]
    assert INTERACTION_CLICKED in kinds, kinds
    assert INTERACTION_TEXT_ENTERED in kinds, kinds
    assert INTERACTION_SELECTED in kinds, kinds


# ---------------------------------------------------------------------------
# Inspect
# ---------------------------------------------------------------------------


def test_inspect_displays_candidate_workflow(tmp_path):
    log_path = _write_event_log(tmp_path, _make_events())
    result = runner.invoke(app, ["inspect", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Candidates: 4" in result.output
    # Order preserved: parse the action token from each numbered line.
    import re
    actions = [
        match.group(1)
        for line in result.output.splitlines()
        if (match := re.match(r"\d+\.\s+(\w+)", line))
    ]
    assert actions == ["click", "type", "select", "navigate"]
    # Redacted-value safe summary (text present here, so shown).
    assert "#task-title" in result.output


def test_inspect_uses_events_jsonl_inside_directory(tmp_path):
    log_path = _write_event_log(tmp_path, _make_events())
    # Point inspect at the directory (should resolve events.jsonl inside).
    result = runner.invoke(app, ["inspect", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Candidates: 4" in result.output


def test_inspect_shows_unresolved_and_redacted_safely(tmp_path):
    events = [
        Event(INTERACTION_TEXT_ENTERED, 1.0, None, {"session": "s",
                                                    "selector": "#password",
                                                    "tag": "input",
                                                    "value": None}),
    ]
    _write_event_log(tmp_path, events)
    result = runner.invoke(app, ["inspect", str(tmp_path / "events.jsonl")])
    assert result.exit_code == 0, result.output
    assert "[redacted]" in result.output
    assert "unresolved" in result.output.lower() or "not executable" in result.output
    # No secret leaks: value is None so nothing to leak.


def test_inspect_invalid_path_handled_cleanly(tmp_path):
    result = runner.invoke(app, ["inspect", str(tmp_path / "missing.jsonl")])
    assert result.exit_code == 1
    assert "Vouchreel:" in result.output


# ---------------------------------------------------------------------------
# Generate
# ---------------------------------------------------------------------------


def test_generate_produces_loadable_yaml(tmp_path):
    log_path = _write_event_log(tmp_path, _make_events())
    output = tmp_path / "project.yaml"
    result = runner.invoke(app, [
        "generate", str(tmp_path), "--output", str(output),
        "--url", "https://example.com/",
        "--opening-title", "Open",
        "--opening-subtitle", "Opening card.",
        "--closing-title", "Close",
        "--closing-subtitle", "Closing card.",
    ])
    assert result.exit_code == 0, result.output
    assert "Project written to" in result.output
    assert "Workflow steps: 4" in result.output

    from vouchreel.config import load_project
    loaded = load_project(output)
    assert len(loaded.workflow) == 4
    assert loaded.url == "https://example.com/"
    assert loaded.opening.title == "Open"
    assert loaded.closing.title == "Close"


def test_generate_round_trips_through_load_project(tmp_path):
    log_path = _write_event_log(tmp_path, _make_events())
    output = tmp_path / "project.yaml"
    runner.invoke(app, [
        "generate", str(tmp_path), "--output", str(output),
        "--url", "https://example.com/", "--opening-title", "Open",
        "--opening-subtitle", "Sub", "--closing-title", "Close",
        "--closing-subtitle", "Sub",
    ])
    from vouchreel.config import load_project
    loaded = load_project(output)
    assert loaded.model_dump() == load_project(output).model_dump()


def test_generate_rejects_unresolved_candidates(tmp_path):
    events = [
        Event(INTERACTION_TEXT_ENTERED, 1.0, None, {"session": "s",
                                                    "selector": "#password",
                                                    "tag": "input",
                                                    "value": None}),
    ]
    _write_event_log(tmp_path, events)
    output = tmp_path / "project.yaml"
    result = runner.invoke(app, [
        "generate", str(tmp_path), "--output", str(output),
        "--url", "https://example.com/", "--opening-title", "Open",
        "--opening-subtitle", "Sub", "--closing-title", "Close",
        "--closing-subtitle", "Sub",
    ])
    assert result.exit_code == 1
    assert "not executable" in result.output
    assert not output.exists()


def test_generate_refuses_overwrite(tmp_path):
    log_path = _write_event_log(tmp_path, _make_events())
    output = tmp_path / "project.yaml"
    output.write_text("existing", encoding="utf-8")
    result = runner.invoke(app, [
        "generate", str(tmp_path), "--output", str(output),
        "--url", "https://example.com/", "--opening-title", "Open",
        "--opening-subtitle", "Sub", "--closing-title", "Close",
        "--closing-subtitle", "Sub",
    ])
    assert result.exit_code == 1
    assert "overwrite" in result.output


def test_generate_non_interactive_missing_metadata_fails(tmp_path):
    log_path = _write_event_log(tmp_path, _make_events())
    result = runner.invoke(app, ["generate", str(tmp_path)])
    assert result.exit_code == 1
    assert "project metadata is required" in result.output


def test_generate_invalid_recording_path_fails(tmp_path):
    result = runner.invoke(app, [
        "generate", str(tmp_path / "missing.jsonl"),
        "--url", "https://example.com/", "--opening-title", "Open",
        "--opening-subtitle", "Sub", "--closing-title", "Close",
        "--closing-subtitle", "Sub",
    ])
    assert result.exit_code == 1
    assert "Vouchreel:" in result.output


# ---------------------------------------------------------------------------
# Metadata collection (unit-level, no CliRunner tty complications)
# ---------------------------------------------------------------------------


def test_collect_metadata_uses_provided_values():
    metadata = cli._collect_metadata(
        url="https://example.com/",
        opening_title="Open", opening_subtitle="Sub",
        closing_title="Close", closing_subtitle="Sub",
        branding_name=None, interactive=False,
    )
    assert metadata.url == "https://example.com/"
    assert metadata.opening_title == "Open"
    assert metadata.branding_name is None


def test_collect_metadata_non_interactive_missing_returns_none():
    metadata = cli._collect_metadata(
        url=None, opening_title=None, opening_subtitle=None,
        closing_title=None, closing_subtitle=None,
        branding_name=None, interactive=False,
    )
    assert metadata is None


def test_collect_metadata_interactive_prompts_missing():
    with patch.object(cli.typer, "prompt", side_effect=[
        "https://example.com/", "Open", "Sub", "Close", "Sub",
    ]):
        metadata = cli._collect_metadata(
            url=None, opening_title=None, opening_subtitle=None,
            closing_title=None, closing_subtitle=None,
            branding_name="MyApp", interactive=True,
        )
    assert metadata.url == "https://example.com/"
    assert metadata.opening_title == "Open"
    assert metadata.closing_title == "Close"
    assert metadata.branding_name == "MyApp"


def test_collect_metadata_interactive_uses_provided_when_given():
    with patch.object(cli.typer, "prompt") as mock_prompt:
        metadata = cli._collect_metadata(
            url="https://example.com/",
            opening_title="Open", opening_subtitle="Sub",
            closing_title="Close", closing_subtitle="Sub",
            branding_name=None, interactive=True,
        )
    mock_prompt.assert_not_called()
    assert metadata.url == "https://example.com/"
