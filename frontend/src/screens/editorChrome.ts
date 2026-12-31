/** Shared status and disabled-state logic for the sticky editor action bar. */

export type EditorStatus = "saved" | "dirty" | "saving" | "failed";

export function editorStatus(input: {
  saving: boolean;
  failed: boolean;
  dirty: boolean;
}): EditorStatus {
  if (input.saving) return "saving";
  if (input.failed) return "failed";
  return input.dirty ? "dirty" : "saved";
}

export function editorStatusLabel(status: EditorStatus): string {
  switch (status) {
    case "saved":
      return "Saved";
    case "dirty":
      return "Unsaved changes";
    case "saving":
      return "Saving…";
    default:
      return "Save failed";
  }
}

export function editorSaveDisabledReason(input: {
  saving: boolean;
  stale: boolean;
  errorCount: number;
  dirty: boolean;
}): string | null {
  if (input.saving) return "Saving is already in progress.";
  if (input.stale) return "Reload the latest document before saving.";
  if (input.errorCount > 0) {
    return `Fix ${input.errorCount} validation error${input.errorCount === 1 ? "" : "s"} before saving.`;
  }
  if (!input.dirty) return "There are no unsaved changes.";
  return null;
}
