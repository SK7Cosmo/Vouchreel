import { Icon } from "../icons";
import {
  editorStatusLabel,
  type EditorStatus,
} from "./editorChrome";

/**
 * Sticky bottom save/revert bar shared by the Workflow and Presentation
 * editors so saving stays reachable while editing long inspector sections.
 */
export function EditorActionBar({
  status,
  dirty,
  saving,
  saveDisabledReason,
  onSave,
  onRevertAll,
  saveTitle,
  revertTitle,
  revertLabel = "Revert all",
}: {
  status: EditorStatus;
  dirty: boolean;
  saving: boolean;
  saveDisabledReason: string | null;
  onSave: () => void;
  onRevertAll: () => void;
  saveTitle: string;
  revertTitle: string;
  revertLabel?: string;
}) {
  return (
    <div className="editor-action-bar" role="region" aria-label="Editor actions">
      <div className="editor-action-status">
        <span
          className={`chip ${
            status === "saved"
              ? "chip-accent"
              : status === "dirty"
                ? "chip-warn"
                : status === "failed"
                  ? "chip-error"
                  : ""
          }`}
          aria-live="polite"
          role="status"
        >
          <Icon
            name={
              status === "saved"
                ? "check"
                : status === "dirty"
                  ? "alert"
                  : status === "failed"
                    ? "alert"
                    : "refresh"
            }
            size={12}
          />
          {editorStatusLabel(status)}
        </span>
        <span className="editor-action-hint muted">
          {status === "saved"
            ? "All changes are saved to disk."
            : status === "dirty"
              ? "Save to write your changes."
              : status === "saving"
                ? "Writing changes…"
                : "Your draft is intact."}
        </span>
      </div>
      <div className="editor-action-buttons">
        {dirty && (
          <button
            type="button"
            className="btn btn-ghost btn-small workflow-revert-btn"
            onClick={onRevertAll}
            disabled={saving}
            title={revertTitle}
          >
            <Icon name="refresh" size={14} /> {revertLabel}
          </button>
        )}
        <button
          type="button"
          className="btn btn-primary btn-small workflow-save-btn"
          onClick={onSave}
          disabled={saveDisabledReason !== null}
          title={saveDisabledReason ?? saveTitle}
        >
          <Icon name="check" size={14} />
          {saving ? "Saving…" : "Save changes"}
        </button>
      </div>
    </div>
  );
}
