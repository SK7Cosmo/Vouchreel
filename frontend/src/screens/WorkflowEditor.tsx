import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, errorMessage } from "../api";
import type { WorkflowDocument, WorkflowStepDetail } from "../types";
import { Icon } from "../icons";
import { ConfirmDialog } from "./ConfirmDialog";
import { EditorActionBar } from "./EditorActionBar";
import {
  editorSaveDisabledReason,
  editorStatus,
} from "./editorChrome";
import { useInspectorScroll } from "./useInspectorScroll";
import { revealCollectionItem } from "./collectionScroll";
import {
  WORKFLOW_ACTIONS,
  actionNeedsScroll,
  actionNeedsSelector,
  actionNeedsText,
  actionNeedsUrl,
  countIssues,
  isDraftDirty,
  isStepDirty,
  issuesFor,
  mapBackendValidationErrors,
  revertDraftStep,
  revertDraftSteps,
  serializeDraft,
  toDraftSteps,
  updateDraftStep,
  validateDraftStep,
  type BackendIssue,
  type DraftIssue,
  type DraftStep,
} from "./workflowDraft";

function actionTone(action: string): string {
  switch (action) {
    case "click":
      return "tone-mint";
    case "navigate":
      return "tone-sky";
    case "type":
    case "select":
      return "tone-amber";
    case "wait":
      return "tone-neutral";
    default:
      return "tone-violet";
  }
}

/** A short, honest label for one step — never invented execution state. */
function stepHeadline(step: DraftStep): string {
  if (step.caption.trim()) return step.caption;
  if (step.chapter.trim()) return step.chapter;
  if (step.selector.trim()) return step.selector;
  if (step.url.trim()) return step.url;
  return "No caption yet";
}

function formatSeconds(value: number): string {
  return `${Number.isInteger(value) ? value : value.toFixed(1)}s`;
}

type SaveFailureKind =
  | "stale_document"
  | "invalid_project"
  | "invalid_request"
  | "no_project"
  | "other";

interface SaveFailure {
  kind: SaveFailureKind;
  message: string;
}

interface SaveFailureInfo {
  failure: SaveFailure;
  issues: BackendIssue[];
}

function classifySaveError(error: unknown): SaveFailureInfo {
  if (error instanceof ApiError) {
    if (error.code === "stale_document") {
      return {
        failure: {
          kind: "stale_document",
          message:
            "The project document changed on disk since this screen loaded it.",
        },
        issues: [],
      };
    }
    if (error.code === "invalid_project") {
      return {
        failure: {
          kind: "invalid_project",
          message:
            "The project document was not saved because the server rejected the configuration.",
        },
        issues: mapBackendValidationErrors(error.details),
      };
    }
    if (error.code === "invalid_request" || error.code === "invalid_update") {
      return {
        failure: {
          kind: "invalid_request",
          message:
            "The save request was rejected before it reached the project file. Your draft is intact.",
        },
        issues: [],
      };
    }
    if (error.code === "no_project") {
      return {
        failure: {
          kind: "no_project",
          message:
            "No project is open in the application, so the changes could not be saved.",
        },
        issues: [],
      };
    }
    return {
      failure: { kind: "other", message: error.message },
      issues: [],
    };
  }
  return {
    failure: { kind: "other", message: errorMessage(error) },
    issues: [],
  };
}

function clampSelection(index: number, length: number): number {
  if (length <= 0) return 1;
  return Math.min(Math.max(1, index), length);
}

export function WorkflowEditor({
  projectName,
  focusStep = null,
  onFocusApplied,
  onDirtyChange,
  onSaved,
}: {
  projectName: string;
  /** Optional step requested by contextual navigation (e.g. from Verification). */
  focusStep?: number | null;
  /** Called once the requested step has been applied or rejected. */
  onFocusApplied?: () => void;
  onDirtyChange?: (dirty: boolean) => void;
  /** Notify the host so shared project views refresh after a confirmed save. */
  onSaved?: () => void;
}) {
  const [document, setDocument] = useState<WorkflowDocument | null>(null);
  const [draftSteps, setDraftSteps] = useState<DraftStep[]>([]);
  const [baselineSteps, setBaselineSteps] = useState<DraftStep[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedIndex, setSelectedIndex] = useState(1);
  const [saving, setSaving] = useState(false);
  const [saveFailure, setSaveFailure] = useState<SaveFailure | null>(null);
  const [backendIssues, setBackendIssues] = useState<BackendIssue[]>([]);
  const [confirmReload, setConfirmReload] = useState(false);
  const [confirmRevertStep, setConfirmRevertStep] = useState<number | null>(null);
  const [confirmRevertAll, setConfirmRevertAll] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [reloadError, setReloadError] = useState<string | null>(null);
  const requestId = useRef(0);
  const savingRef = useRef(false);
  const pipelineListRef = useRef<HTMLOListElement | null>(null);
  const { ref: inspectorRef, requestScroll: requestInspectorScroll } =
    useInspectorScroll(selectedIndex);
  const selectStep = useCallback(
    (index: number) => {
      setSelectedIndex(index);
      requestInspectorScroll();
    },
    [requestInspectorScroll],
  );

  // Keep the selected row visible inside the bounded step list, including
  // when selection arrives from contextual navigation or validation links.
  useEffect(() => {
    revealCollectionItem(
      pipelineListRef.current,
      ".workflow-node.is-selected",
      "vertical",
    );
  }, [selectedIndex, draftSteps.length]);

  const dirty = useMemo(
    () => isDraftDirty(draftSteps, baselineSteps),
    [draftSteps, baselineSteps],
  );
  const issueCounts = useMemo(() => countIssues(draftSteps), [draftSteps]);
  const staleDocument = saveFailure?.kind === "stale_document";

  const applyDocument = useCallback((nextDocument: WorkflowDocument | null) => {
    const nextDraft = toDraftSteps(nextDocument?.workflow ?? []);
    setDocument(nextDocument);
    setDraftSteps(nextDraft);
    setBaselineSteps(nextDraft);
    setBackendIssues([]);
    setSaveFailure(null);
    setReloadError(null);
    setLoaded(true);
    setSelectedIndex((previous) =>
      nextDocument
        ? clampSelection(previous, nextDocument.workflow.length)
        : 1,
    );
  }, []);

  const load = useCallback(async () => {
    const current = ++requestId.current;
    setLoading(true);
    setLoadError(null);
    try {
      const result = await api.document();
      if (current !== requestId.current) return;
      applyDocument(result.document);
    } catch (error) {
      if (current !== requestId.current) return;
      setLoaded(false);
      setLoadError(errorMessage(error));
    } finally {
      if (current === requestId.current) setLoading(false);
    }
  }, [applyDocument]);

  useEffect(() => {
    void load();
  }, [load]);

  // Contextual navigation target (for example a failed verification step).
  // Apply it only against a loaded document and hand control back exactly once.
  useEffect(() => {
    if (focusStep === null || focusStep === undefined) return;
    if (!document) return;
    if (focusStep >= 1 && focusStep <= document.workflow.length) {
      setSelectedIndex(focusStep);
      requestInspectorScroll();
    }
    onFocusApplied?.();
  }, [focusStep, document, onFocusApplied, requestInspectorScroll]);

  // Report dirty state upward so application navigation can protect the draft.
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
    };
  }, [onDirtyChange]);

  // Browser-level guard for refresh/close (the app itself uses in-app dialogs).
  useEffect(() => {
    if (!dirty) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  const documentPath = document?.path ?? null;

  /**
   * Explicit stale recovery: reopen the project from disk through the existing
   * open API (which re-reads the file) and only then read the document. The
   * freshly loaded document becomes the new baseline for both revert actions.
   */
  const reloadLatest = useCallback(async () => {
    if (!documentPath) return;
    const current = ++requestId.current;
    setReloading(true);
    setReloadError(null);
    try {
      await api.open(documentPath);
      const result = await api.document();
      if (current !== requestId.current) return;
      applyDocument(result.document);
      onSaved?.();
    } catch (error) {
      if (current !== requestId.current) return;
      setReloadError(errorMessage(error));
    } finally {
      if (current === requestId.current) setReloading(false);
    }
  }, [applyDocument, documentPath, onSaved]);

  const patchStep = useCallback((index: number, patch: Partial<DraftStep>) => {
    setDraftSteps((previous) => updateDraftStep(previous, index, patch));
    // A field change resolves any server error attached to that step.
    setBackendIssues((previous) => previous.filter((issue) => issue.stepIndex !== index));
    setSaveFailure((previous) =>
      previous && previous.kind !== "stale_document" && previous.kind !== "no_project"
        ? null
        : previous,
    );
  }, []);

  const revertStep = useCallback((index: number) => {
    setDraftSteps((previous) => revertDraftStep(previous, baselineSteps, index));
    setBackendIssues((previous) => previous.filter((issue) => issue.stepIndex !== index));
    setSaveFailure((previous) =>
      previous && previous.kind !== "stale_document" && previous.kind !== "no_project"
        ? null
        : previous,
    );
  }, [baselineSteps]);

  const revertAll = useCallback(() => {
    setDraftSteps(revertDraftSteps(baselineSteps));
    setBackendIssues([]);
    setSaveFailure((previous) =>
      previous && previous.kind !== "stale_document" && previous.kind !== "no_project"
        ? null
        : previous,
    );
  }, [baselineSteps]);

  const save = useCallback(async () => {
    if (!document || savingRef.current || !dirty) return;
    if (issueCounts.errors > 0 || staleDocument) return;
    savingRef.current = true;
    setSaving(true);
    setSaveFailure(null);
    setBackendIssues([]);
    try {
      const { patch, changedSteps } = serializeDraft(
        document.source,
        draftSteps,
        baselineSteps,
      );
      if (changedSteps.length === 0) {
        // Dirty only in a way that does not map to any stored field.
        const nextBaseline = toDraftSteps(document.workflow);
        setBaselineSteps(nextBaseline);
        setDraftSteps(nextBaseline);
        return;
      }
      const result = await api.updateDocument(patch, document.sha256);
      const saved = result.document;
      const nextDraft = toDraftSteps(saved.workflow);
      setDocument(saved);
      setDraftSteps(nextDraft);
      setBaselineSteps(nextDraft);
      setBackendIssues([]);
      setSaveFailure(null);
      setSelectedIndex((previous) =>
        clampSelection(previous, saved.workflow.length),
      );
      onSaved?.();
    } catch (error) {
      const { failure, issues } = classifySaveError(error);
      setSaveFailure(failure);
      setBackendIssues(issues);
      // Draft and baseline are untouched: the user can correct and retry.
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }, [
    document,
    draftSteps,
    baselineSteps,
    dirty,
    issueCounts.errors,
    staleDocument,
    onSaved,
  ]);

  if (loading && !loaded) {
    return (
      <section className="workflow-editor" aria-busy="true">
        <div className="workflow-loading card">
          <span className="eyebrow">
            <span className="card-kicker">Workflow</span>
          </span>
          <p className="workflow-loading-text">Loading the workflow for {projectName}…</p>
          <div className="boot-bar" aria-hidden="true" />
        </div>
      </section>
    );
  }

  if (loadError) {
    return (
      <section className="workflow-editor">
        <header className="workflow-head">
          <div>
            <span className="eyebrow">
              <span className="eyebrow-rule" /> Direct
            </span>
            <h1 className="workflow-title">Workflow Editor</h1>
          </div>
        </header>
        <div className="alert" role="alert">
          <Icon name="alert" size={18} />
          <div className="alert-body">
            <strong>The workflow could not be loaded.</strong>
            <span>{loadError}</span>
            <span>Your project file was not changed.</span>
          </div>
          <button className="btn btn-ghost btn-small" onClick={() => void load()}>
            <Icon name="refresh" size={14} /> Try again
          </button>
        </div>
      </section>
    );
  }

  if (!document) {
    return (
      <section className="workflow-editor">
        <div className="card workflow-empty">
          <span className="card-kicker">Workflow</span>
          <h2>No project is open</h2>
          <p className="muted">
            Open a project from the Dashboard, then return here to inspect its workflow.
          </p>
        </div>
      </section>
    );
  }

  const effectiveByIndex = new Map(
    document.workflow.map((step) => [step.index, step] as const),
  );
  const steps = draftSteps;
  const selectedDraft =
    steps.find((step) => step.index === selectedIndex) ?? steps[0] ?? null;
  const selectedEffective = selectedDraft
    ? (effectiveByIndex.get(selectedDraft.index) ?? null)
    : null;
  const assertionTotal = document.workflow.reduce(
    (total, step) => total + step.assertions.length,
    0,
  );
  const narrated = document.workflow.filter((step) => step.hasNarration).length;
  const selectedBackendIssues = selectedDraft
    ? backendIssues.filter((issue) => issue.stepIndex === selectedDraft.index)
    : [];

  const status = editorStatus({
    saving,
    failed: Boolean(saveFailure),
    dirty,
  });

  const summaryItems: {
    severity: "error" | "warning";
    stepIndex: number | null;
    label: string;
    message: string;
  }[] = [];
  for (const issue of backendIssues) {
    summaryItems.push({
      severity: "error",
      stepIndex: issue.stepIndex,
      label:
        issue.stepIndex !== null
          ? `Step ${String(issue.stepIndex).padStart(2, "0")}${issue.field ? ` · ${issue.field}` : ""}`
          : "Server",
      message: issue.message,
    });
  }
  for (const step of steps) {
    for (const issue of validateDraftStep(step)) {
      if (issue.severity === "info") continue;
      summaryItems.push({
        severity: issue.severity,
        stepIndex: step.index,
        label: `Step ${String(step.index).padStart(2, "0")} · ${String(issue.field)}`,
        message: issue.message,
      });
    }
  }
  summaryItems.sort((left, right) =>
    left.severity === right.severity ? 0 : left.severity === "error" ? -1 : 1,
  );

  const saveDisabledReason = editorSaveDisabledReason({
    saving,
    stale: staleDocument,
    errorCount: issueCounts.errors,
    dirty,
  });

  return (
    <section className="workflow-editor">
      <header className="workflow-head">
        <div className="workflow-head-main">
          <span className="eyebrow">
            <span className="eyebrow-rule" /> Direct
          </span>
          <h1 className="workflow-title">{document.name}</h1>
          <p className="workflow-context mono" title={document.project.url}>
            {document.project.url}
          </p>
          <p className="workflow-context-sub">
            <span className="mono">{document.yamlName}</span> · {steps.length}{" "}
            step{steps.length === 1 ? "" : "s"}
            {assertionTotal > 0 && (
              <>
                {" "}· {assertionTotal} assertion{assertionTotal === 1 ? "" : "s"}
              </>
            )}
            {narrated > 0 && <> · {narrated} narrated</>}
          </p>
        </div>
      </header>

      {saveFailure && (
        <div
          className={`alert ${staleDocument ? "alert-warn" : "alert-error"}`}
          role="alert"
        >
          <Icon name="alert" size={18} />
          <div className="alert-body">
            {staleDocument ? (
              <>
                <strong>The project document changed outside this editor.</strong>
                <span>
                  Your unsaved changes are still here and were not written. Saving is
                  paused so another writer&apos;s changes are not overwritten.
                </span>
                <span className="muted">
                  Reload the latest document to continue. Local unsaved changes will be
                  lost if you reload.
                </span>
                {reloadError && (
                  <span role="alert">
                    The latest document could not be loaded: {reloadError} Your draft is
                    still intact.
                  </span>
                )}
              </>
            ) : (
              <>
                <strong>Your changes were not saved.</strong>
                <span>{saveFailure.message}</span>
                <span>Your draft is intact.</span>
              </>
            )}
          </div>
          {staleDocument && (
            <div className="alert-actions">
              <button
                className="btn btn-ghost btn-small"
                onClick={() => setConfirmReload(true)}
                disabled={reloading}
              >
                <Icon name="refresh" size={14} />{" "}
                {reloading ? "Reloading…" : "Reload latest document"}
              </button>
            </div>
          )}
        </div>
      )}

      {summaryItems.length > 0 && (
        <section className="card workflow-validation" aria-label="Validation summary">
          <div className="workflow-validation-head">
            <div>
              <span className="card-kicker">Validation summary</span>
              <h2>Review before saving</h2>
            </div>
            <div className="workflow-validation-chips">
              {summaryItems.filter((item) => item.severity === "error").length > 0 && (
                <span className="chip chip-error">
                  <Icon name="alert" size={12} />
                  {summaryItems.filter((item) => item.severity === "error").length}{" "}
                  error{summaryItems.filter((item) => item.severity === "error").length === 1 ? "" : "s"}
                </span>
              )}
              {summaryItems.filter((item) => item.severity === "warning").length > 0 && (
                <span className="chip chip-warn">
                  {summaryItems.filter((item) => item.severity === "warning").length}{" "}
                  warning{summaryItems.filter((item) => item.severity === "warning").length === 1 ? "" : "s"}
                </span>
              )}
            </div>
          </div>
          <ul className="workflow-validation-list scroll-collection">
            {summaryItems.map((item, position) => (
              <li
                key={`${item.severity}-${item.stepIndex ?? "project"}-${position}`}
                className={`workflow-validation-item is-${item.severity}`}
              >
                <span className="workflow-validation-severity">
                  {item.severity === "error" ? "Error" : "Warning"}
                </span>
                {item.stepIndex !== null ? (
                  <button
                    type="button"
                    className="link-btn workflow-validation-link"
                    onClick={() => selectStep(item.stepIndex as number)}
                  >
                    {item.label}
                  </button>
                ) : (
                  <span className="workflow-validation-link">{item.label}</span>
                )}
                <span className="workflow-validation-message">{item.message}</span>
              </li>
            ))}
          </ul>
          <p className="workflow-pipeline-note">
            Errors block saving. Warnings are allowed — save when the configuration is
            intended.
          </p>
        </section>
      )}

      {steps.length === 0 ? (
        <div className="card workflow-empty">
          <span className="card-kicker">Workflow</span>
          <h2>This project has no steps yet</h2>
          <p className="muted">
            A Vouchreel project needs at least one workflow step before it can be
            verified or rendered. Steps can be added in a later editing step.
          </p>
        </div>
      ) : (
        <div className="workflow-body">
          <div className="card workflow-pipeline-card">
            <div className="card-head">
              <div>
                <span className="card-kicker">Pipeline</span>
                <h2>Ordered steps</h2>
              </div>
              <span className="chip">
                {steps.length} step{steps.length === 1 ? "" : "s"}
              </span>
            </div>
            <ol className="workflow-pipeline scroll-collection" ref={pipelineListRef}>
              {steps.map((step) => {
                const effective = effectiveByIndex.get(step.index);
                const issues = validateDraftStep(step);
                const errors = issues.filter((issue) => issue.severity === "error");
                const warnings = issues.filter((issue) => issue.severity === "warning");
                const isSelected =
                  selectedDraft !== null && step.index === selectedDraft.index;
                return (
                  <li key={step.index} className="workflow-pipeline-item">
                    <button
                      type="button"
                      className={`workflow-node ${isSelected ? "is-selected" : ""}`}
                      onClick={() => selectStep(step.index)}
                      aria-current={isSelected ? "true" : undefined}
                      title={`Step ${step.index} — ${step.action}`}
                    >
                      <span className="workflow-node-rail" aria-hidden="true">
                        <span className="workflow-node-dot" />
                      </span>
                      <span className="workflow-node-index mono">
                        {String(step.index).padStart(2, "0")}
                      </span>
                      <span className={`action-badge ${actionTone(step.action)}`}>
                        {step.action}
                      </span>
                      <span className="workflow-node-copy">
                        <span className="workflow-node-caption" title={stepHeadline(step)}>
                          {stepHeadline(step)}
                        </span>
                        <span className="workflow-node-flags">
                          {errors.length > 0 && (
                            <span
                              className="mini-tag workflow-flag-error"
                              title={errors.map((issue) => issue.message).join(" ")}
                            >
                              {errors.length} error{errors.length === 1 ? "" : "s"}
                            </span>
                          )}
                          {warnings.length > 0 && (
                            <span
                              className="mini-tag workflow-flag-warn"
                              title={warnings.map((issue) => issue.message).join(" ")}
                            >
                              {warnings.length} warning{warnings.length === 1 ? "" : "s"}
                            </span>
                          )}
                          {effective && effective.assertions.length > 0 && (
                            <span className="mini-tag">
                              {effective.assertions.length} check
                              {effective.assertions.length === 1 ? "" : "s"}
                            </span>
                          )}
                          {effective && effective.cues.length > 0 && (
                            <span className="mini-tag">{effective.cues.length} cue
                              {effective.cues.length === 1 ? "" : "s"}</span>
                          )}
                          {effective && effective.annotations.length > 0 && (
                            <span className="mini-tag">
                              {effective.annotations.length} annotation
                              {effective.annotations.length === 1 ? "" : "s"}
                            </span>
                          )}
                          {effective?.hasNarration && (
                            <span className="mini-tag mini-tag-accent">narrated</span>
                          )}
                          {step.keyframe && <span className="mini-tag">keyframe</span>}
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
            <p className="workflow-pipeline-note">
              Steps run in order, one after another. Select a step to configure it.
            </p>
          </div>

          {selectedDraft && selectedEffective && (
            <div className="editor-inspector-anchor" ref={inspectorRef}>
              <StepEditor
                key={selectedDraft.index}
                draft={selectedDraft}
                effective={selectedEffective}
                project={document.project}
                total={steps.length}
                backendIssues={selectedBackendIssues}
                stepDirty={isStepDirty(
                  selectedDraft,
                  baselineSteps.find((step) => step.index === selectedDraft.index),
                )}
                onRevert={() => setConfirmRevertStep(selectedDraft.index)}
                onChange={(patch) => patchStep(selectedDraft.index, patch)}
              />
            </div>
          )}
        </div>
      )}

      <EditorActionBar
        status={status}
        dirty={dirty}
        saving={saving}
        saveDisabledReason={saveDisabledReason}
        onSave={() => void save()}
        onRevertAll={() => setConfirmRevertAll(true)}
        saveTitle="Save changes to workflow.yaml"
        revertTitle="Discard all unsaved workflow edits"
      />

      {confirmReload && (
        <ConfirmDialog
          title="Reload the latest project document?"
          body="The document changed on disk. Reloading replaces your unsaved local edits with the file currently on disk. This cannot be undone."
          confirmLabel="Discard and reload"
          cancelLabel="Stay on draft"
          danger
          onConfirm={() => {
            setConfirmReload(false);
            void reloadLatest();
          }}
          onCancel={() => setConfirmReload(false)}
        />
      )}

      {confirmRevertStep !== null && (
        <ConfirmDialog
          title="Revert this step?"
          body="This will discard unsaved changes to this step and restore its last saved values. Changes to other steps will be preserved."
          confirmLabel="Revert step"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            revertStep(confirmRevertStep);
            setConfirmRevertStep(null);
          }}
          onCancel={() => setConfirmRevertStep(null)}
        />
      )}

      {confirmRevertAll && (
        <ConfirmDialog
          title="Revert all workflow changes?"
          body="This will discard all unsaved workflow edits and restore the workflow to its last saved state. This action cannot be undone."
          confirmLabel="Revert all changes"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            revertAll();
            setConfirmRevertAll(false);
          }}
          onCancel={() => setConfirmRevertAll(false)}
        />
      )}
    </section>
  );
}

function Field({
  label,
  htmlFor,
  help,
  errors,
  warning,
  info,
  children,
}: {
  label: string;
  htmlFor: string;
  help?: string;
  errors?: string[];
  warning?: string | null;
  info?: string | null;
  children: React.ReactNode;
}) {
  const hasErrors = (errors?.length ?? 0) > 0;
  return (
    <div className="field workflow-field">
      <label htmlFor={htmlFor}>{label}</label>
      {children}
      {hasErrors &&
        errors!.map((message, position) => (
          <span key={position} className="workflow-field-error" role="alert">
            {message}
          </span>
        ))}
      {!hasErrors && warning && (
        <span className="workflow-field-warning">
          <Icon name="alert" size={12} /> {warning}
        </span>
      )}
      {!hasErrors && !warning && info && (
        <span className="workflow-field-info">{info}</span>
      )}
      {!hasErrors && !warning && !info && help ? (
        <span className="field-help">{help}</span>
      ) : null}
    </div>
  );
}

function StepEditor({
  draft,
  effective,
  project,
  total,
  backendIssues,
  stepDirty,
  onRevert,
  onChange,
}: {
  draft: DraftStep;
  effective: WorkflowStepDetail;
  project: WorkflowDocument["project"];
  total: number;
  backendIssues: BackendIssue[];
  stepDirty: boolean;
  onRevert: () => void;
  onChange: (patch: Partial<DraftStep>) => void;
}) {
  const id = `step-${draft.index}`;
  const [revealScroll, setRevealScroll] = useState(false);
  const issues: DraftIssue[] = validateDraftStep(draft);
  const showSelector = actionNeedsSelector(draft.action);
  const showText = actionNeedsText(draft.action);
  const showUrl = actionNeedsUrl(draft.action);
  const showScroll = actionNeedsScroll(draft.action) || revealScroll;
  const defaultTransition = formatSeconds(project.visuals.transition);
  const errorCount = issues.filter((issue) => issue.severity === "error").length;
  const warningCount = issues.filter((issue) => issue.severity === "warning").length;

  const visibleFields = new Set<keyof DraftStep>([
    "action",
    "caption",
    "chapter",
    "pause",
    "zoom",
    "transition",
    "highlight",
    "keyframe",
  ]);
  if (showSelector) visibleFields.add("selector");
  if (showText) visibleFields.add("text");
  if (showUrl) visibleFields.add("url");
  if (showScroll) visibleFields.add("scrollY");
  const hiddenIssues = issues.filter(
    (issue) => issue.severity === "error" && !visibleFields.has(issue.field),
  );

  const fieldErrors = (field: keyof DraftStep): string[] => [
    ...issues
      .filter((issue) => issue.field === field && issue.severity === "error")
      .map((issue) => issue.message),
    ...backendIssues
      .filter((issue) => issue.field === field)
      .map((issue) => issue.message),
  ];
  const fieldWarning = (field: keyof DraftStep): string | null =>
    issuesFor(draft, field).find((issue) => issue.severity === "warning")?.message ?? null;
  const fieldInfo = (field: keyof DraftStep): string | null =>
    issuesFor(draft, field).find((issue) => issue.severity === "info")?.message ?? null;

  const stepLevelBackendIssues = backendIssues.filter((issue) => issue.field === null);

  return (
    <article className="card workflow-detail">
      <div className="card-head">
        <div>
          <span className="card-kicker">
            Step {String(draft.index).padStart(2, "0")} of {total} · Configure
          </span>
          <h2 className="workflow-detail-title">
            <span className={`action-badge ${actionTone(draft.action)}`}>{draft.action}</span>
            <span className="workflow-detail-caption">{stepHeadline(draft)}</span>
          </h2>
        </div>
        <div className="workflow-detail-badges">
          {stepDirty && (
            <button
              type="button"
              className="btn btn-ghost btn-small workflow-revert-btn"
              onClick={onRevert}
              title="Discard unsaved changes to this step"
            >
              <Icon name="refresh" size={13} /> Revert step
            </button>
          )}
          {errorCount > 0 && (
            <span className="chip chip-error" title="Errors must be fixed before saving.">
              <Icon name="alert" size={12} /> {errorCount} error{errorCount === 1 ? "" : "s"}
            </span>
          )}
          {warningCount > 0 && (
            <span className="chip chip-warn" title="Warnings do not block saving.">
              <Icon name="alert" size={12} /> {warningCount} warning{warningCount === 1 ? "" : "s"}
            </span>
          )}
          {effective.hasNarration && (
            <span className="chip">
              <Icon name="mic" size={12} /> Narration
            </span>
          )}
        </div>
      </div>

      {(stepLevelBackendIssues.length > 0 || hiddenIssues.length > 0) && (
        <div className="workflow-step-issues" role="alert">
          {stepLevelBackendIssues.map((issue, position) => (
            <span key={`server-${position}`} className="workflow-field-error">
              {issue.message}
            </span>
          ))}
          {hiddenIssues.map((issue, position) => (
            <span key={`hidden-${position}`} className="workflow-field-error">
              Hidden field {String(issue.field)}: {issue.message}
              {issue.field === "scrollY" && !showScroll && (
                <button
                  type="button"
                  className="link-btn workflow-reveal-btn"
                  onClick={() => setRevealScroll(true)}
                >
                  Show field
                </button>
              )}
            </span>
          ))}
        </div>
      )}

      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label={`Configure step ${draft.index}`}
      >
        <Field
          label="Action"
          htmlFor={`${id}-action`}
          help="What this step does in the walkthrough."
          errors={fieldErrors("action")}
          warning={fieldWarning("action")}
          info={fieldInfo("action")}
        >
          <select
            id={`${id}-action`}
            className="input workflow-select"
            value={draft.action}
            onChange={(event) => onChange({ action: event.target.value })}
          >
            {WORKFLOW_ACTIONS.map((action) => (
              <option key={action} value={action}>
                {action}
              </option>
            ))}
          </select>
        </Field>

        {showSelector && (
          <Field
            label="Selector"
            htmlFor={`${id}-selector`}
            help="CSS selector identifying the element this step acts on."
            errors={fieldErrors("selector")}
            warning={fieldWarning("selector")}
            info={fieldInfo("selector")}
          >
            <input
              id={`${id}-selector`}
              className="input mono workflow-input-mono"
              type="text"
              value={draft.selector}
              onChange={(event) => onChange({ selector: event.target.value })}
              placeholder="#element-id"
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
        )}

        {showText && (
          <Field
            label="Text"
            htmlFor={`${id}-text`}
            help={
              draft.action === "select"
                ? "The option value to choose."
                : "The text this step types. Leave empty to clear a field."
            }
            errors={fieldErrors("text")}
            warning={fieldWarning("text")}
            info={fieldInfo("text")}
          >
            <textarea
              id={`${id}-text`}
              className="input workflow-textarea"
              rows={2}
              value={draft.text}
              onChange={(event) => onChange({ text: event.target.value })}
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
        )}

        {showUrl && (
          <Field
            label="URL"
            htmlFor={`${id}-url`}
            help="Where this step navigates. Leave empty to reuse the project URL."
            errors={fieldErrors("url")}
            warning={fieldWarning("url")}
            info={fieldInfo("url")}
          >
            <input
              id={`${id}-url`}
              className="input mono workflow-input-mono"
              type="text"
              value={draft.url}
              onChange={(event) => onChange({ url: event.target.value })}
              placeholder="https://…"
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
        )}

        <Field
          label="Caption"
          htmlFor={`${id}-caption`}
          help="On-screen text shown while this step plays."
          errors={fieldErrors("caption")}
          warning={fieldWarning("caption")}
          info={fieldInfo("caption")}
        >
          <textarea
            id={`${id}-caption`}
            className="input workflow-textarea"
            rows={2}
            value={draft.caption}
            onChange={(event) => onChange({ caption: event.target.value })}
          />
        </Field>

        <Field
          label="Chapter"
          htmlFor={`${id}-chapter`}
          help="Optional section heading for this step."
          errors={fieldErrors("chapter")}
          warning={fieldWarning("chapter")}
          info={fieldInfo("chapter")}
        >
          <input
            id={`${id}-chapter`}
            className="input"
            type="text"
            value={draft.chapter}
            onChange={(event) => onChange({ chapter: event.target.value })}
            autoComplete="off"
          />
        </Field>

        <div className="workflow-field-grid">
          <Field
            label="Pause (seconds)"
            htmlFor={`${id}-pause`}
            help="Hold on this step before moving on."
            errors={fieldErrors("pause")}
            warning={fieldWarning("pause")}
            info={fieldInfo("pause")}
          >
            <input
              id={`${id}-pause`}
              className="input"
              type="number"
              min={0}
              max={90}
              step={0.5}
              value={draft.pause}
              onChange={(event) => onChange({ pause: event.target.value })}
            />
          </Field>

          <Field
            label="Camera zoom"
            htmlFor={`${id}-zoom`}
            help="1.00 shows the whole frame; higher zooms in."
            errors={fieldErrors("zoom")}
            warning={fieldWarning("zoom")}
            info={fieldInfo("zoom")}
          >
            <input
              id={`${id}-zoom`}
              className="input"
              type="number"
              min={1}
              max={1.65}
              step={0.05}
              value={draft.zoom}
              onChange={(event) => onChange({ zoom: event.target.value })}
            />
          </Field>

          <Field
            label="Transition (seconds)"
            htmlFor={`${id}-transition`}
            help={`Leave empty for the project default (${defaultTransition}).`}
            errors={fieldErrors("transition")}
            warning={fieldWarning("transition")}
            info={fieldInfo("transition")}
          >
            <input
              id={`${id}-transition`}
              className="input"
              type="number"
              min={0.1}
              max={2}
              step={0.1}
              value={draft.transition}
              onChange={(event) => onChange({ transition: event.target.value })}
              placeholder={defaultTransition}
            />
          </Field>

          {showScroll && (
            <Field
              label="Scroll distance (px)"
              htmlFor={`${id}-scroll`}
              help="How far this step scrolls the page."
              errors={fieldErrors("scrollY")}
              warning={fieldWarning("scrollY")}
              info={fieldInfo("scrollY")}
            >
              <input
                id={`${id}-scroll`}
                className="input"
                type="number"
                step={50}
                value={draft.scrollY}
                onChange={(event) => onChange({ scrollY: event.target.value })}
              />
            </Field>
          )}
        </div>

        <div className="workflow-toggles">
          <label className="workflow-toggle">
            <input
              type="checkbox"
              checked={draft.highlight}
              onChange={(event) => onChange({ highlight: event.target.checked })}
            />
            <span>
              <strong>Highlight element</strong>
              <small>Outline the target while this step plays.</small>
            </span>
          </label>
          <label className="workflow-toggle">
            <input
              type="checkbox"
              checked={draft.keyframe}
              onChange={(event) => onChange({ keyframe: event.target.checked })}
            />
            <span>
              <strong>Keyframe screenshot</strong>
              <small>Capture a still of this step during a render.</small>
            </span>
          </label>
        </div>
      </form>

      <dl className="detail-list workflow-detail-list">
        {effective.observe.length > 0 && (
          <div>
            <dt>Also observes</dt>
            <dd>
              {effective.observe.map((selector) => (
                <span key={selector} className="mono break-all workflow-observe">
                  {selector}
                </span>
              ))}
            </dd>
          </div>
        )}
        {effective.hasNarration && (
          <div>
            <dt>Narration offset</dt>
            <dd>
              {effective.narrationOffset > 0
                ? `Starts ${formatSeconds(effective.narrationOffset)} after this step begins`
                : "Starts with this step"}
            </dd>
          </div>
        )}
      </dl>

      {effective.assertions.length > 0 && (
        <div className="workflow-group">
          <span className="card-kicker">Assertions · preserved</span>
          <ul className="workflow-group-list">
            {effective.assertions.map((assertion, position) => (
              <li key={position}>
                <span className="action-badge tone-sky">{assertion.kind}</span>
                <span className="mono break-all">
                  {assertion.selector ?? "—"}
                  {assertion.expected !== null && assertion.expected !== ""
                    ? ` = ${assertion.expected}`
                    : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {effective.cues.length > 0 && (
        <div className="workflow-group">
          <span className="card-kicker">Timed captions · preserved</span>
          <ul className="workflow-group-list">
            {effective.cues.map((cue, position) => (
              <li key={position}>
                <span className="mono muted">
                  {formatSeconds(cue.start)}–{formatSeconds(cue.end)}
                </span>
                <span>{cue.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {effective.annotations.length > 0 && (
        <div className="workflow-group">
          <span className="card-kicker">Annotations · preserved</span>
          <ul className="workflow-group-list">
            {effective.annotations.map((annotation, position) => (
              <li key={position}>
                <span className="action-badge tone-violet">{annotation.placement}</span>
                <span>
                  {annotation.text}
                  <span className="muted">
                    {" "}· {formatSeconds(annotation.start)}
                    {annotation.end !== null ? `–${formatSeconds(annotation.end)}` : ""}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="detail-foot">
        <Icon name="list" size={15} />
        Changes are written to the project file when you save. Cues, annotations,
        assertions and narration stay as saved.
      </p>
    </article>
  );
}
