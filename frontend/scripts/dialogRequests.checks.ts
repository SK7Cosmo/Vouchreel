/**
 * Focused checks for the typed native dialog outcome reducer and single-flight
 * request guard. Compiled and executed by scripts/check-dialog-requests.mjs.
 */
import { DialogRequestGate, resolveDialogOutcome } from "../src/dialogRequest";
import { api } from "../src/api";
import type { DialogOutcome } from "../src/types";

function assert(condition: unknown, label: string): void {
  if (!condition) throw new Error(`FAILED: ${label}`);
}

function assertEqual<T>(actual: T, expected: T, label: string): void {
  if (actual !== expected) {
    throw new Error(`FAILED: ${label} (expected ${String(expected)}, got ${String(actual)})`);
  }
}

// Selected outcome carries the path.
const selected = resolveDialogOutcome({ outcome: "selected", path: "C:/work/demo" });
assertEqual(selected.kind, "selected", "selected outcome kind");
assert(selected.kind === "selected" && selected.path === "C:/work/demo", "selected path");

// A selected outcome with no path is a failure, not a cancellation.
const emptySelected = resolveDialogOutcome({ outcome: "selected", path: "   " });
assertEqual(emptySelected.kind, "failed", "empty selected path fails");

// Cancellation is a normal, non-error outcome.
const cancelled = resolveDialogOutcome({ outcome: "cancelled" });
assertEqual(cancelled.kind, "cancelled", "cancelled outcome");

// Backend failure code and safe message are preserved for UI feedback.
const failed = resolveDialogOutcome({
  outcome: "failed",
  code: "dialog_unavailable",
  message: "Native file dialogs are not available in this environment.",
});
assert(failed.kind === "failed", "failed outcome kind");
assert(failed.kind === "failed" && failed.code === "dialog_unavailable", "failed code");
assert(
  failed.kind === "failed" &&
    failed.message === "Native file dialogs are not available in this environment.",
  "failed message",
);

// Missing/blank failure metadata falls back to a safe message.
const blankFailed = resolveDialogOutcome({
  outcome: "failed",
  code: "",
  message: "",
});
assert(
  blankFailed.kind === "failed" &&
    blankFailed.code === "dialog_failed" &&
    blankFailed.message.length > 0,
  "blank failure fields fall back safely",
);

// Unexpected/malformed responses are failures, never cancellations.
const malformed = resolveDialogOutcome({ outcome: "unknown" } as unknown as DialogOutcome);
assertEqual(malformed.kind, "failed", "malformed outcome fails");
const missing = resolveDialogOutcome(null);
assertEqual(missing.kind, "failed", "missing outcome fails");

// Single-flight gate: duplicate start is refused while pending, and the gate
// recovers after cancellation, failure, or completion.
const gate = new DialogRequestGate();
assertEqual(gate.pending, false, "gate starts idle");
assertEqual(gate.begin(), true, "first request starts");
assertEqual(gate.pending, true, "gate is pending");
assertEqual(gate.begin(), false, "duplicate request is refused");
gate.end();
assertEqual(gate.pending, false, "gate clears after request");

// Simulated flow: failure clears pending state and allows a retry.
let pending = false;
let error: string | null = null;
let parent = "C:/home";
async function choose(outcome: DialogOutcome): Promise<void> {
  if (!gate.begin()) return;
  pending = true;
  error = null;
  try {
    const resolution = resolveDialogOutcome(outcome);
    if (resolution.kind === "selected") {
      parent = resolution.path;
    } else if (resolution.kind === "failed") {
      error = resolution.message;
    }
  } finally {
    gate.end();
    pending = false;
  }
}

// In-flight state: a second trigger while the picker is open is ignored, and
// the control recovers once the pending dialog settles (even on failure).
async function main(): Promise<void> {
  Object.defineProperty(globalThis, "window", { value: { location: { search: "" } } });
  const originalFetch = globalThis.fetch;
  try {
    for (const [endpoint, choose] of [
      ["project", api.chooseProject],
      ["folder", api.chooseFolder],
      ["font", api.chooseFont],
    ] as const) {
      globalThis.fetch = async (url, options) => {
        assertEqual(String(url), `/api/dialogs/${endpoint}`, "picker URL");
        assertEqual(options?.method, "POST", "picker method");
        assertEqual(new Headers(options?.headers).get("Content-Type"), "application/json", "JSON header");
        assertEqual(options?.body, "{}", "empty JSON object");
        return new Response(JSON.stringify({ outcome: "selected", path: "C:/demo.ttf" }));
      };
      const result = resolveDialogOutcome(await choose());
      assert(result.kind === "selected" && result.path === "C:/demo.ttf", "picker response");
    }
  } finally {
    globalThis.fetch = originalFetch;
  }

  let finishDialog: (outcome: DialogOutcome) => void = () => {};
  const inFlight = new Promise<DialogOutcome>((resolvePromise) => {
    finishDialog = resolvePromise;
  });
  let duplicateStarts = 0;
  const startPendingRequest = async (): Promise<void> => {
    if (!gate.begin()) return;
    duplicateStarts += 1;
    pending = true;
    error = null;
    try {
      const resolution = resolveDialogOutcome(await inFlight);
      if (resolution.kind === "failed") error = resolution.message;
    } finally {
      gate.end();
      pending = false;
    }
  };
  const firstRequest = startPendingRequest();
  assertEqual(pending, true, "pending is set while the dialog is open");
  assertEqual(gate.pending, true, "gate is held while the dialog is open");
  await startPendingRequest();
  assertEqual(duplicateStarts, 1, "duplicate in-flight trigger is ignored");
  finishDialog({ outcome: "failed", code: "dialog_failed", message: "Dialog failed." });
  await firstRequest;
  assertEqual(pending, false, "pending clears after in-flight failure");
  assertEqual(error, "Dialog failed.", "in-flight failure surfaces");
  assertEqual(gate.begin(), true, "control recovers after in-flight failure");
  gate.end();

  await choose({ outcome: "failed", code: "dialog_failed", message: "Dialog failed." });
  assertEqual(pending, false, "pending clears after failure");
  assertEqual(error, "Dialog failed.", "failure message surfaces");
  assertEqual(parent, "C:/home", "failure preserves previous parent");
  assertEqual(gate.begin(), true, "retry allowed after failure");
  gate.end();

  await choose({ outcome: "cancelled" });
  assertEqual(error, null, "cancel is not an error");
  assertEqual(parent, "C:/home", "cancel preserves previous parent");

  await choose({ outcome: "selected", path: "C:/Users/me/Projects" });
  assertEqual(parent, "C:/Users/me/Projects", "selected path updates parent");
  assertEqual(pending, false, "pending clears after selection");
}

void main().then(
  () => console.log("dialog request checks passed"),
  (error) => {
    console.error(error);
    throw error;
  },
);
