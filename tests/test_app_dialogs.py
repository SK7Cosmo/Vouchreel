"""GUI File/Dialog Foundation: dialog service contract and UI dispatch tests."""

from __future__ import annotations

import threading

import pytest

import vouchreel.app.dialogs as dialogs_module
from vouchreel.app.dialogs import (
    DIALOG_BUSY_MESSAGE,
    DIALOG_FAILED_MESSAGE,
    DIALOG_UNAVAILABLE_MESSAGE,
    DialogOutcome,
    DialogUnavailableError,
    FileDialogService,
    WinFormsUiDispatcher,
)


def test_dialog_service_selection_variants():
    logs: list[str] = []
    service = FileDialogService(log=logs.append)
    service.configure(
        folder=lambda: "C:/chosen/folder",
        project=lambda: DialogOutcome.selected("C:/chosen/workflow.yaml"),
        font=lambda: ("C:/chosen/font.ttf",),
    )
    assert service.choose_folder() == DialogOutcome.selected("C:/chosen/folder")
    assert service.choose_project() == DialogOutcome.selected("C:/chosen/workflow.yaml")
    assert service.choose_font() == DialogOutcome.selected("C:/chosen/font.ttf")
    assert logs == []


def test_dialog_service_cancellation_is_not_failure():
    logs: list[str] = []
    service = FileDialogService(log=logs.append)
    service.configure(
        folder=lambda: None,
        project=lambda: "",
        font=lambda: DialogOutcome.cancelled(),
    )
    assert service.choose_folder() == DialogOutcome.cancelled()
    assert service.choose_project() == DialogOutcome.cancelled()
    assert service.choose_font() == DialogOutcome.cancelled()
    assert logs == []


def test_dialog_provider_exception_is_failed_without_leaking_paths():
    secret = r"C:\Users\Private Person\Documents\secret.yaml"
    logs: list[str] = []

    def broken():
        raise RuntimeError(f"provider exploded at {secret}")

    service = FileDialogService(project=broken, log=logs.append)
    outcome = service.choose_project()
    assert outcome.outcome == "failed"
    assert outcome.code == "dialog_failed"
    assert outcome.message == DIALOG_FAILED_MESSAGE
    text = repr(outcome.to_dict()) + repr(logs)
    assert secret not in text
    assert "provider exploded" not in text
    assert "Traceback" not in text
    assert any(
        "project dialog failed" in line and "RuntimeError" in line for line in logs
    )

    # Recovery: the single-flight lock was released after the failure.
    service.configure(project=lambda: "C:/recovered/workflow.yaml")
    assert service.choose_project() == DialogOutcome.selected(
        "C:/recovered/workflow.yaml"
    )


def test_dialog_provider_unavailable_is_explicit_failure():
    logs: list[str] = []

    def unavailable():
        raise DialogUnavailableError("no interactive desktop")

    service = FileDialogService(font=unavailable, log=logs.append)
    outcome = service.choose_font()
    assert outcome == DialogOutcome.failed(
        "dialog_unavailable", DIALOG_UNAVAILABLE_MESSAGE
    )
    assert any(
        "font dialog unavailable" in line and "DialogUnavailableError" in line
        for line in logs
    )


def test_tk_provider_unavailable_is_not_swallowed(monkeypatch):
    def unavailable():
        raise DialogUnavailableError("tkinter missing")

    monkeypatch.setattr(dialogs_module, "_prepare_tk", unavailable)
    with pytest.raises(DialogUnavailableError):
        dialogs_module.tk_choose_folder()

    logs: list[str] = []
    service = FileDialogService(project=dialogs_module.tk_choose_project, log=logs.append)
    assert service.choose_project() == DialogOutcome.failed(
        "dialog_unavailable", DIALOG_UNAVAILABLE_MESSAGE
    )
    assert any("DialogUnavailableError" in line for line in logs)


def test_dialog_invalid_provider_result_is_failure_not_cancel():
    logs: list[str] = []
    service = FileDialogService(folder=lambda: 123, log=logs.append)
    outcome = service.choose_folder()
    assert outcome.code == "dialog_failed"
    assert outcome.message == DIALOG_FAILED_MESSAGE
    assert any("folder dialog failed" in line for line in logs)


def test_dialog_service_prevents_concurrent_stacked_requests():
    started = threading.Event()
    release = threading.Event()
    logs: list[str] = []

    def blocking_folder():
        started.set()
        assert release.wait(timeout=5)
        return "C:/chosen/folder"

    service = FileDialogService(
        folder=blocking_folder,
        project=lambda: "C:/chosen/workflow.yaml",
        log=logs.append,
    )
    results: dict[str, DialogOutcome] = {}

    def first_request():
        results["first"] = service.choose_folder()

    worker = threading.Thread(target=first_request)
    worker.start()
    try:
        assert started.wait(timeout=5)
        second = service.choose_folder()
        assert second == DialogOutcome.failed("dialog_busy", DIALOG_BUSY_MESSAGE)
        # A different dialog request is also refused while one modal is open.
        other = service.choose_project()
        assert other.code == "dialog_busy"
    finally:
        release.set()
        worker.join(timeout=5)
    assert not worker.is_alive()
    assert results["first"] == DialogOutcome.selected("C:/chosen/folder")

    # The guard recovers after the first dialog completes.
    assert service.choose_project() == DialogOutcome.selected(
        "C:/chosen/workflow.yaml"
    )


def test_dialog_service_uses_injected_ui_dispatcher():
    state = {"dispatching": False, "observed": None}
    calls: list[str] = []

    def fake_dispatcher(action):
        calls.append("ui-thread")
        state["dispatching"] = True
        try:
            return action()
        finally:
            state["dispatching"] = False

    def provider():
        state["observed"] = state["dispatching"]
        return "C:/chosen/workflow.yaml"

    service = FileDialogService(project=provider, dispatcher=fake_dispatcher)
    assert service.choose_project() == DialogOutcome.selected(
        "C:/chosen/workflow.yaml"
    )
    assert calls == ["ui-thread"]
    assert state["observed"] is True


def test_dialog_service_dispatcher_failure_is_failed():
    logs: list[str] = []

    def broken_dispatcher(action):
        raise RuntimeError("dispatch failed for C:/secret/path")

    service = FileDialogService(
        folder=lambda: "C:/chosen/folder",
        dispatcher=broken_dispatcher,
        log=logs.append,
    )
    outcome = service.choose_folder()
    assert outcome.code == "dialog_failed"
    assert "C:/secret/path" not in outcome.message
    assert all("C:/secret/path" not in line for line in logs)


class _FakeNative:
    def __init__(self, *, invoke_required=True):
        self.InvokeRequired = invoke_required
        self.invoke_count = 0
        self.on_ui_thread = False
        self.observed_on_ui_thread: list[bool] = []

    def Invoke(self, delegate):
        self.invoke_count += 1
        self.on_ui_thread = True
        try:
            return delegate()
        finally:
            self.on_ui_thread = False


def test_winforms_dispatcher_marshals_through_invoke():
    native = _FakeNative(invoke_required=True)
    dispatcher = WinFormsUiDispatcher(
        lambda: native, delegate_factory=lambda action: action
    )

    def action():
        native.observed_on_ui_thread.append(native.on_ui_thread)
        return "result"

    assert dispatcher(action) == "result"
    assert native.invoke_count == 1
    assert native.observed_on_ui_thread == [True]


def test_winforms_dispatcher_runs_directly_when_already_on_ui_thread():
    native = _FakeNative(invoke_required=False)
    dispatcher = WinFormsUiDispatcher(
        lambda: native, delegate_factory=lambda action: action
    )
    assert dispatcher(lambda: "direct") == "direct"
    assert native.invoke_count == 0


def test_winforms_dispatcher_fails_explicitly_when_unavailable():
    dispatcher = WinFormsUiDispatcher(
        lambda: None, delegate_factory=lambda action: action
    )
    with pytest.raises(DialogUnavailableError):
        dispatcher(lambda: "never")

    class BrokenNative:
        InvokeRequired = True

    with pytest.raises(DialogUnavailableError):
        WinFormsUiDispatcher(
            lambda: BrokenNative(), delegate_factory=lambda action: action
        )(lambda: "never")

    native = _FakeNative(invoke_required=True)

    def explode(_delegate):
        raise RuntimeError("window closed")

    native.Invoke = explode  # type: ignore[method-assign]
    with pytest.raises(DialogUnavailableError):
        WinFormsUiDispatcher(
            lambda: native, delegate_factory=lambda action: action
        )(lambda: "never")


def test_winforms_dispatcher_propagates_ui_action_exception():
    native = _FakeNative(invoke_required=True)
    dispatcher = WinFormsUiDispatcher(
        lambda: native, delegate_factory=lambda action: action
    )

    def action():
        raise ValueError("dialog raised")

    with pytest.raises(ValueError, match="dialog raised"):
        dispatcher(action)


def test_desktop_font_filter_is_valid_for_pywebview():
    webview = pytest.importorskip("webview.util")
    from vouchreel.app.desktop import FONT_FILE_TYPES

    assert [webview.parse_file_type(item)[1] for item in FONT_FILE_TYPES] == [
        "*.ttf;*.otf", "*.ttf", "*.otf"
    ]
