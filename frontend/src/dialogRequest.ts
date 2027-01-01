/**
 * Pure helpers for the native dialog request contract and single-flight UI
 * guards. Kept framework-free so they can be exercised by the Node checks.
 */
import type { DialogOutcome } from "./types";

export type DialogResolution =
  | { kind: "selected"; path: string }
  | { kind: "cancelled" }
  | { kind: "failed"; code: string; message: string };

const FALLBACK_FAILURE_MESSAGE =
  "The file dialog could not be opened. Please try again.";
const MISSING_PATH_MESSAGE =
  "The file dialog did not return a path. Please try again.";

export function resolveDialogOutcome(
  outcome: DialogOutcome | null | undefined,
): DialogResolution {
  if (!outcome || typeof outcome !== "object") {
    return {
      kind: "failed",
      code: "dialog_failed",
      message: FALLBACK_FAILURE_MESSAGE,
    };
  }
  if (outcome.outcome === "cancelled") {
    return { kind: "cancelled" };
  }
  if (outcome.outcome === "selected") {
    if (typeof outcome.path === "string" && outcome.path.trim() !== "") {
      return { kind: "selected", path: outcome.path };
    }
    return {
      kind: "failed",
      code: "dialog_failed",
      message: MISSING_PATH_MESSAGE,
    };
  }
  if (outcome.outcome === "failed") {
    const code =
      typeof outcome.code === "string" && outcome.code.trim() !== ""
        ? outcome.code
        : "dialog_failed";
    const message =
      typeof outcome.message === "string" && outcome.message.trim() !== ""
        ? outcome.message
        : FALLBACK_FAILURE_MESSAGE;
    return { kind: "failed", code, message };
  }
  return {
    kind: "failed",
    code: "dialog_failed",
    message: FALLBACK_FAILURE_MESSAGE,
  };
}

/**
 * Synchronous single-flight guard. `begin` returns false while a request is
 * active; `end` must be called in a finally block so failure and cancellation
 * both restore the control for the next attempt.
 */
export class DialogRequestGate {
  private active = false;

  get pending(): boolean {
    return this.active;
  }

  begin(): boolean {
    if (this.active) return false;
    this.active = true;
    return true;
  }

  end(): void {
    this.active = false;
  }
}
