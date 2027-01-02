import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, errorMessage } from "../api";
import type {
  NarrationReview,
  NarrationScriptPayload,
  NarrationScriptState,
  NarrationSegment,
  WorkflowStep,
} from "../types";
import { Icon } from "../icons";
import {
  emptyReadyTextWarning,
  isNarrationDraftDirty,
  isSegmentDirty,
  mapNarrationBackendIssues,
  omitSegment,
  restoreSegment,
  revertSegment,
  updateSegmentText,
  type BackendIssue,
} from "./narrationDraft";
import { ConfirmDialog } from "./ConfirmDialog";
import { EditorActionBar } from "./EditorActionBar";
import { editorSaveDisabledReason, editorStatus } from "./editorChrome";
import { useInspectorScroll } from "./useInspectorScroll";
import { revealCollectionItem } from "./collectionScroll";

function approvalChip(review: NarrationReview | null): string {
  if (!review) return "Not available";
  switch (review.approval.state) {
    case "approved":
      return "Approved";
    case "stale":
      return "Stale";
    case "invalid":
      return "Invalid";
    default:
      return "Not approved";
  }
}

function approvalDetail(review: NarrationReview | null): string {
  if (!review) {
    return "Approval state is unavailable until a script exists.";
  }
  if (review.approval.state === "approved") {
    return "The saved approval matches the current script and workflow identity.";
  }
  if (review.approval.reasons.length > 0) {
    return review.approval.reasons.join(" ");
  }
  return "No approval has been recorded for this script.";
}

function scriptChip(
  script: NarrationScriptPayload | null,
  unsaved: boolean,
  review: NarrationReview | null,
): string {
  if (!script) return "Not drafted";
  if (unsaved) return "Unsaved changes";
  if (!review?.mapping_valid) return "Needs repair";
  if (review.summary.needs_review > 0) return "Needs review";
  return `${review.summary.segments} segment${review.summary.segments === 1 ? "" : "s"}`;
}

function approvalTone(review: NarrationReview | null): string {
  if (!review) return "";
  if (review.approval.state === "approved") return "chip-accent";
  if (review.approval.state === "stale" || review.approval.state === "not_approved") {
    return "chip-warn";
  }
  return "chip-error";
}

function scriptTone(review: NarrationReview | null): string {
  if (!review) return "";
  if (!review.mapping_valid) return "chip-error";
  if (review.summary.needs_review > 0) return "chip-warn";
  return "chip-accent";
}

function issueSegmentIndex(issue: BackendIssue): number | null {
  return typeof issue.segmentIndex === "number" ? issue.segmentIndex : null;
}

function issuesForSegment(
  issues: BackendIssue[],
  segment: NarrationSegment,
  position: number,
): BackendIssue[] {
  return issues.filter(
    (issue) =>
      issue.segmentId === segment.id || issueSegmentIndex(issue) === position,
  );
}

function classifyNarrationError(error: unknown): {
  message: string;
  issues: BackendIssue[];
  stale: boolean;
} {
  if (error instanceof ApiError) {
    const issues = mapNarrationBackendIssues(error.details);
    return {
      message: error.message,
      issues,
      stale: error.code === "stale_script",
    };
  }
  return {
    message: errorMessage(error),
    issues: [],
    stale: false,
  };
}

function cloneScript(script: NarrationScriptPayload): NarrationScriptPayload {
  return JSON.parse(JSON.stringify(script)) as NarrationScriptPayload;
}

interface Props {
  projectName: string;
  stepCount: number;
  narratedStepCount: number;
  workflow: WorkflowStep[];
  /** Notify the host when the editor holds unsaved script work. */
  onDirtyChange?: (dirty: boolean) => void;
  /** Notify the host after a confirmed save. */
  onSaved?: () => void;
}

export function NarrationStudio({
  projectName,
  stepCount,
  narratedStepCount,
  workflow,
  onDirtyChange,
  onSaved,
}: Props) {
  const [state, setState] = useState<NarrationScriptState | null>(null);
  const [script, setScript] = useState<NarrationScriptPayload | null>(null);
  const [baseline, setBaseline] = useState<NarrationScriptPayload | null>(null);
  const [candidateReview, setCandidateReview] = useState<NarrationReview | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [operationError, setOperationError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [staleDocument, setStaleDocument] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [backendIssues, setBackendIssues] = useState<BackendIssue[]>([]);
  const [confirmReload, setConfirmReload] = useState(false);
  const [confirmRevertAll, setConfirmRevertAll] = useState(false);
  const [confirmRevertSegment, setConfirmRevertSegment] = useState<string | null>(null);
  const [confirmOmitSegment, setConfirmOmitSegment] = useState<string | null>(null);
  const [confirmRestoreSegment, setConfirmRestoreSegment] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const requestId = useRef(0);
  const savingRef = useRef(false);
  const segmentListRef = useRef<HTMLOListElement | null>(null);
  const { ref: inspectorRef, requestScroll: requestInspectorScroll } =
    useInspectorScroll(selectedId ?? "");

  const dirty = isNarrationDraftDirty(script, baseline);
  const hasUnsavedScript = Boolean(script && !state?.scriptSha256) || dirty;
  const staleSave = staleDocument;

  const selectSegment = useCallback(
    (id: string) => {
      setSelectedId(id);
      requestInspectorScroll();
    },
    [requestInspectorScroll],
  );

  const applyState = useCallback((nextState: NarrationScriptState) => {
    const nextScript = nextState.script ? cloneScript(nextState.script) : null;
    const nextBaseline = nextState.script ? cloneScript(nextState.script) : null;
    setState(nextState);
    setScript(nextScript);
    setBaseline(nextBaseline);
    setCandidateReview(null);
    setBackendIssues([]);
    setOperationError(null);
    setStaleDocument(false);
    setLoaded(true);
    // Overview first: do not auto-select a segment.  The user explicitly
    // selects a segment to open its editor.
    setSelectedId(null);
  }, []);

  const load = useCallback(async () => {
    const current = ++requestId.current;
    setLoading(true);
    setLoadError(null);
    try {
      const result = await api.narration();
      if (current !== requestId.current) return;
      applyState(result.narration);
    } catch (error) {
      if (current !== requestId.current) return;
      setLoaded(false);
      setLoadError(errorMessage(error));
    } finally {
      if (current === requestId.current) setLoading(false);
    }
  }, [applyState]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    onDirtyChange?.(hasUnsavedScript);
  }, [hasUnsavedScript, onDirtyChange]);

  useEffect(() => {
    return () => onDirtyChange?.(false);
  }, [onDirtyChange]);

  useEffect(() => {
    if (!hasUnsavedScript) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [hasUnsavedScript]);

  useEffect(() => {
    revealCollectionItem(
      segmentListRef.current,
      ".narration-segment.is-selected",
      "vertical",
    );
  }, [selectedId, script?.segments.length]);

  const selected = script
    ? script.segments.find((segment) => segment.id === selectedId) ??
      script.segments[0] ??
      null
    : null;
  const selectedPosition = selected && script
    ? script.segments.findIndex((segment) => segment.id === selected.id) + 1
    : null;
  const selectedWorkflow = selected
    ? workflow.find((step) => step.index === selected.step) ?? null
    : null;
  const review = candidateReview ?? state?.review ?? null;
  const reviewDirtyNotice = hasUnsavedScript && state?.available;
  const displayIssues = selected && selectedPosition
    ? issuesForSegment(backendIssues, selected, selectedPosition)
    : backendIssues;
  const readyWarning = selected ? emptyReadyTextWarning(selected) : null;

  const clearSegmentIssues = useCallback((segmentId: string) => {
    setBackendIssues((previous) =>
      previous.filter((issue) => issue.segmentId !== segmentId),
    );
    setOperationError(null);
    setCandidateReview(null);
  }, []);

  const patchSegment = useCallback(
    (segmentId: string, patch: Partial<Pick<NarrationSegment, "text">>) => {
      setScript((previous) =>
        previous ? updateSegmentText(previous, segmentId, patch.text ?? previous.segments.find((s) => s.id === segmentId)?.text ?? "") : previous,
      );
      clearSegmentIssues(segmentId);
      setStaleDocument(false);
    },
    [clearSegmentIssues],
  );

  const revertSelected = useCallback((segmentId: string) => {
    setScript((previous) =>
      previous && baseline ? revertSegment(previous, baseline, segmentId) : previous,
    );
    setBackendIssues([]);
    setOperationError(null);
    setCandidateReview(null);
    setStaleDocument(false);
  }, [baseline]);

  const omitSelected = useCallback(
    (
      segmentId: string,
      reason:
        | "self_explanatory"
        | "transition_only"
        | "on_screen_text"
        | "other"
        | null,
    ) => {
      setScript((previous) =>
        previous ? omitSegment(previous, segmentId, reason) : previous,
      );
      setConfirmOmitSegment(null);
      setBackendIssues([]);
      setOperationError(null);
      setCandidateReview(null);
      setStaleDocument(false);
    },
    []
  );

  const restoreSelected = useCallback((segmentId: string) => {
    setScript((previous) =>
      previous ? restoreSegment(previous, segmentId) : previous,
    );
    setConfirmRestoreSegment(null);
    setBackendIssues([]);
    setOperationError(null);
    setCandidateReview(null);
    setStaleDocument(false);
  }, []);

  const revertAll = useCallback(() => {
    if (!script) return;
    if (!state?.scriptSha256) {
      setScript(null);
      setBaseline(null);
      setState({
        available: false,
        scriptPath: "narration/script.yaml",
        scriptSha256: null,
        script: null,
        review: null,
      });
      setSelectedId(null);
    } else if (baseline) {
      setScript(cloneScript(baseline));
    }
    setCandidateReview(null);
    setBackendIssues([]);
    setOperationError(null);
    setStaleDocument(false);
  }, [baseline, script, state?.scriptSha256]);

  const reloadLatest = useCallback(async () => {
    const current = ++requestId.current;
    setLoading(true);
    setLoadError(null);
    try {
      const result = await api.narration();
      if (current !== requestId.current) return;
      applyState(result.narration);
      onSaved?.();
    } catch (error) {
      if (current !== requestId.current) return;
      setOperationError(errorMessage(error));
    } finally {
      if (current === requestId.current) setLoading(false);
    }
  }, [applyState, onSaved]);

  const draftScript = useCallback(async () => {
    setDrafting(true);
    setOperationError(null);
    setBackendIssues([]);
    try {
      const candidate = await api.narrationDraft();
      setState(null);
      setScript(candidate.script);
      setBaseline(cloneScript(candidate.script));
      setCandidateReview(candidate.review);
      setLoaded(true);
      setSelectedId(candidate.script.segments[0]?.id ?? null);
      setStaleDocument(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "narration_script_exists") {
        setOperationError(error.message);
        await reloadLatest();
      } else {
        setOperationError(errorMessage(error));
      }
    } finally {
      setDrafting(false);
    }
  }, [reloadLatest]);

  const reviewDraft = useCallback(async () => {
    if (!script) return;
    setReviewing(true);
    setOperationError(null);
    setBackendIssues([]);
    try {
      const candidate = await api.narrationPreview(script);
      setCandidateReview(candidate.review);
    } catch (error) {
      const classified = classifyNarrationError(error);
      setOperationError(classified.message);
      setBackendIssues(classified.issues);
    } finally {
      setReviewing(false);
    }
  }, [script]);

  const save = useCallback(async () => {
    if (!script || savingRef.current) return;
    if (!hasUnsavedScript || staleSave) return;
    savingRef.current = true;
    setSaving(true);
    setOperationError(null);
    setBackendIssues([]);
    try {
      const result = await api.narrationSave(
        script,
        state?.scriptSha256 ?? null,
      );
      applyState(result.narration);
      onSaved?.();
    } catch (error) {
      const classified = classifyNarrationError(error);
      setOperationError(classified.message);
      setBackendIssues(classified.issues);
      setStaleDocument(classified.stale);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }, [applyState, hasUnsavedScript, onSaved, script, staleSave, state?.scriptSha256]);

  const status = editorStatus({
    saving,
    failed: Boolean(operationError && !staleSave) || backendIssues.length > 0,
    dirty: hasUnsavedScript,
  });

  const saveDisabledReason = editorSaveDisabledReason({
    saving,
    stale: staleSave,
    errorCount: backendIssues.length,
    dirty: hasUnsavedScript,
  });

  const scriptFileLabel = state?.scriptPath ?? "narration/script.yaml";
  const reviewSummary = review?.summary ?? null;
  const blockers = review?.blockers ?? [];
  const mappingErrors = review?.validation_errors ?? [];

  if (loading && !loaded) {
    return (
      <section className="narration-studio" aria-busy="true">
        <div className="narration-loading card">
          <span className="card-kicker">Narration</span>
          <p className="narration-loading-text">
            Loading the narration script for {projectName}...
          </p>
          <div className="boot-bar" aria-hidden="true" />
        </div>
      </section>
    );
  }

  if (loadError) {
    return (
      <section className="narration-studio">
        <header className="narration-head narration-head-simple">
          <div>
            <span className="eyebrow">
              <span className="eyebrow-rule" /> Voice
            </span>
            <h1 className="overview-title">Narration Studio</h1>
          </div>
        </header>
        <div className="alert alert-error" role="alert">
          <Icon name="alert" size={18} />
          <div className="alert-body">
            <strong>The narration script could not be loaded.</strong>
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

  const isNewScript = Boolean(script && !state?.scriptSha256);
  const stepWord = stepCount === 1 ? "step" : "steps";

  return (
    <div className="narration-studio">
      <div className="overview-head narration-head">
        <div className="verif-head-copy">
          <div className="eyebrow">
            <span className="eyebrow-rule" />
            Voice
          </div>
          <h1 className="overview-title">Narration Studio</h1>
          <p className="verif-lede">
            Shape the spoken track for <strong>{projectName}</strong>. Draft,
            inspect and edit one script segment per workflow step here. Approval,
            voice selection, synthesis and playback are not available yet.
          </p>
        </div>
        <ul className="narration-context" aria-label="Project context from the saved workflow">
          <li>
            <Icon name="list" size={13} />
            {stepCount} workflow {stepWord}
          </li>
          <li>
            <Icon name="mic" size={13} />
            {narratedStepCount} {stepWord} with narration audio
          </li>
        </ul>
      </div>

      {operationError && (
        <div
          className={`alert ${staleSave ? "alert-warn" : "alert-error"}`}
          role="alert"
        >
          <Icon name="alert" size={18} />
          <div className="alert-body">
            <strong>
              {staleSave
                ? "The narration script changed outside this editor."
                : "Your narration changes were not saved."}
            </strong>
            <span>{operationError}</span>
            {staleSave ? (
              <>
                <span className="muted">
                  Your draft is still here. Reloading will replace it with the
                  script currently on disk.
                </span>
                <button
                  className="link-btn"
                  onClick={() => setConfirmReload(true)}
                >
                  Reload latest script
                </button>
              </>
            ) : (
              <span>Your draft is intact.</span>
            )}
          </div>
        </div>
      )}

      {backendIssues.length > 0 && (
        <section className="card workflow-validation narration-validation"
          aria-label="Narration validation summary">
          <div className="workflow-validation-head">
            <div>
              <span className="card-kicker">Validation</span>
              <h2>Review before saving</h2>
            </div>
            <span className="chip chip-error">
              <Icon name="alert" size={12} />
              {backendIssues.length} issue{backendIssues.length === 1 ? "" : "s"}
            </span>
          </div>
          <ul className="workflow-validation-list scroll-collection">
            {backendIssues.map((issue, position) => (
              <li
                key={`${issue.segmentId ?? "script"}-${issue.field ?? "field"}-${position}`}
                className="workflow-validation-item is-error"
              >
                <span className="workflow-validation-severity">Error</span>
                <span className="workflow-validation-link">
                  {issue.segmentIndex !== null
                    ? `Segment ${String(issue.segmentIndex).padStart(2, "0")}${issue.field ? ` · ${issue.field}` : ""}`
                    : issue.field ?? "Script"}
                </span>
                <span className="workflow-validation-message">{issue.message}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="narration-grid">
        <div className="narration-main">
          <section className="card narration-card" aria-labelledby="narration-script-title">
            <div className="card-head">
              <div>
                <span className="card-kicker">Script workspace</span>
                <h2 id="narration-script-title">Narration script</h2>
              </div>
              <span className={`chip ${hasUnsavedScript ? "chip-warn" : scriptTone(review)}`}>
                {saving ? "Saving..." : scriptChip(script, hasUnsavedScript, review)}
              </span>
            </div>

            {!script ? (
              <div className="narration-draft-empty">
                <span className="upcoming-mark narration-draft-mark">
                  <Icon name="file" size={24} />
                </span>
                <div className="narration-draft-copy">
                  <h3>No narration script yet</h3>
                  <p>
                    Drafted copy comes from the saved workflow and explicit,
                    sanitized evidence only. Vouchreel does not guess labels,
                    outcomes or success claims, and any segment without usable
                    evidence is marked Needs review.
                  </p>
                  <ul className="narration-draft-notes">
                    <li>
                      <Icon name="check" size={13} /> One segment per workflow
                      step, in order
                    </li>
                    <li>
                      <Icon name="check" size={13} /> Existing captions and cues
                      are reused as ready copy
                    </li>
                    <li>
                      <Icon name="lock" size={13} /> Nothing is written until
                      you press Save changes
                    </li>
                  </ul>
                  <button
                    className="btn btn-primary"
                    onClick={() => void draftScript()}
                    disabled={drafting}
                  >
                    <Icon name="spark" size={16} />
                    {drafting ? "Drafting script..." : "Draft script from evidence"}
                  </button>
                </div>
              </div>
            ) : (
              <>
                <p className="narration-purpose">
                  Edit the narration text for each workflow step. Identity,
                  order, provenance and overflow policy are preserved. Review
                  status can only move from Needs review to Ready.
                </p>
                <div className="narration-script-layout">
                  <ol
                    className="narration-segments scroll-collection"
                    ref={segmentListRef}
                    aria-label="Script segments"
                  >
                    {script.segments.map((segment, arrayIndex) => {
                      const workflowStep = workflow.find(
                        (step) => step.index === segment.step,
                      );
                      const selectedSegment = segment.id === selected?.id;
                      const segmentNeedsReview = segment.status === "needs_review";
                      const segmentIssues = issuesForSegment(
                        backendIssues,
                        segment,
                        arrayIndex + 1,
                      );
                      return (
                        <li key={segment.id} className="narration-segment-item">
                          <button
                            type="button"
                            className={`narration-segment ${selectedSegment ? "is-selected" : ""}`}
                            onClick={() => selectSegment(segment.id)}
                            aria-current={selectedSegment ? "true" : undefined}
                            title={`Step ${segment.step} segment ${segment.id}`}
                          >
                            <span className="narration-segment-index mono">
                              {String(segment.step).padStart(2, "0")}
                            </span>
                            <span
                              className={`action-badge ${segmentNeedsReview ? "tone-amber" : "tone-mint"}`}
                            >
                              {workflowStep?.action ?? "out of range"}
                            </span>
                            <span className="narration-segment-copy">
                              <span
                                className={`narration-segment-text ${segment.text.trim() ? "" : "is-empty"}`}
                              >
                                {segment.text.trim() || "No narration text yet"}
                              </span>
                              <span className="narration-segment-meta">
                              {segment.review_state === "omitted" ? (
                                <span className="mini-tag mini-tag-accent">
                                  Omitted
                                </span>
                              ) : segment.review_state === "needs_review" ? (
                                <span className="mini-tag workflow-flag-warn">
                                  Needs review
                                </span>
                              ) : (
                                <span className="mini-tag mini-tag-accent">Ready</span>
                              )}
                              <span className="mini-tag">{segment.overflow}</span>
                              {workflowStep?.caption && (
                                <span className="mini-tag">caption</span>
                              )}
                              {segmentIssues.length > 0 && (
                                <span className="mini-tag workflow-flag-error">
                                  {segmentIssues.length} issue
                                  {segmentIssues.length === 1 ? "" : "s"}
                                </span>
                              )}
                            </span>
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ol>

                  {selected && (
                    <div className="narration-segment-editor" ref={inspectorRef}>
                      <div className="narration-segment-editor-head">
                        <div>
                          <span className="card-kicker">
                            Step {String(selected.step).padStart(2, "0")}
                          </span>
                          <div className="narration-segment-editor-title">
                            <span
                              className={`action-badge ${selected.status === "needs_review" ? "tone-amber" : "tone-mint"}`}
                            >
                              {selectedWorkflow?.action ?? "Out-of-range step"}
                            </span>
                            <h3>{selected.id}</h3>
                            {baseline && isSegmentDirty(
                              selected,
                              baseline.segments.find((item) => item.id === selected.id),
                            ) && (
                              <span className="chip chip-warn">Edited</span>
                            )}
                          </div>
                          {selectedWorkflow?.caption && (
                            <p className="narration-step-caption">
                              “{selectedWorkflow.caption}”
                            </p>
                          )}
                        </div>
                        {baseline && isSegmentDirty(
                          selected,
                          baseline.segments.find((item) => item.id === selected.id),
                        ) && (
                          <button
                            className="btn btn-ghost btn-small"
                            onClick={() => setConfirmRevertSegment(selected.id)}
                          >
                            <Icon name="refresh" size={14} /> Revert step
                          </button>
                        )}
                      </div>

                      {!selectedWorkflow && (
                        <div className="alert alert-warn narration-mismatch" role="alert">
                          <Icon name="alert" size={16} />
                          <div className="alert-body">
                            <strong>Step {selected.step} is not in the workflow.</strong>
                            <span>
                              This segment cannot map to a current workflow step.
                              Saving keeps it in place so no identity is lost.
                            </span>
                          </div>
                        </div>
                      )}

                      <dl className="narration-segment-facts">
                        <div>
                          <dt>Review status</dt>
                          <dd>
                            {selected.review_state === "omitted" ? (
                              <span className="chip chip-accent">Omitted</span>
                            ) : selected.review_state === "needs_review" ? (
                              <span className="chip chip-warn">Needs review</span>
                            ) : (
                              <span className="chip chip-accent">Ready</span>
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt>Reasons</dt>
                          <dd>
                            {selected.review_issues.length > 0 ? (
                              <ul className="narration-reasons">
                                {selected.review_issues.map((reason) => (
                                  <li key={reason} className="mono">{reason}</li>
                                ))}
                              </ul>
                            ) : selected.review_reasons.length > 0 ? (
                              <ul className="narration-reasons">
                                {selected.review_reasons.map((reason) => (
                                  <li key={reason} className="mono">{reason}</li>
                                ))}
                              </ul>
                            ) : (
                              <span className="muted">None recorded</span>
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt>Provenance</dt>
                          <dd>
                            <span className="mono">{selected.provenance.kind}</span>
                            {selected.provenance.generator && (
                              <span className="muted"> · {selected.provenance.generator}</span>
                            )}
                            {selected.provenance.evidence.length > 0 && (
                              <span className="muted"> · {selected.provenance.evidence.length} evidence ref</span>
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt>Overflow</dt>
                          <dd className="mono">{selected.overflow}</dd>
                        </div>
                        <div>
                          <dt>Disposition</dt>
                          <dd className="mono">
                            {selected.disposition === "omitted"
                              ? "Omitted"
                              : "Required"}
                            {selected.omission_reason && (
                              <span className="muted"> · {selected.omission_reason}</span>
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt>Audio</dt>
                          <dd>
                            {selected.uploaded_audio ? (
                              <span className="mono break-all">{selected.uploaded_audio}</span>
                            ) : (
                              <span className="muted">None attached</span>
                            )}
                          </dd>
                        </div>
                      </dl>

                      <div className="field workflow-field narration-text-field">
                        <label htmlFor={`narration-text-${selected.id}`}>
                          Narration text
                        </label>
                        <textarea
                          id={`narration-text-${selected.id}`}
                          className="input workflow-textarea narration-textarea"
                          rows={5}
                          value={selected.text}
                          onChange={(event) =>
                            patchSegment(selected.id, { text: event.target.value })
                          }
                          aria-invalid={displayIssues.some(
                            (issue) => issue.field === "text",
                          )}
                          placeholder="Write what the narrator should say for this step..."
                        />
                        {readyWarning && (
                          <span className="workflow-field-warning">
                            <Icon name="alert" size={12} /> {readyWarning}
                          </span>
                        )}
                        {displayIssues
                          .filter((issue) => issue.field === "text")
                          .map((issue, position) => (
                            <span
                              key={position}
                              className="workflow-field-error"
                              role="alert"
                            >
                              {issue.message}
                            </span>
                          ))}
                        {displayIssues
                          .filter((issue) => issue.field !== "text")
                          .map((issue, position) => (
                            <span
                              key={position}
                              className="workflow-field-error"
                              role="alert"
                            >
                              {issue.field ? `${issue.field}: ` : ""}{issue.message}
                            </span>
                          ))}
                        <span className="field-help">
                          One segment per workflow step. Editing text invalidates a
                          previous approval when saved.
                        </span>
                      </div>

                      {selected.disposition === "required" && (
                        <div className="narration-review-actions">
                          <button
                            className="btn btn-ghost btn-small"
                            onClick={() =>
                              setConfirmOmitSegment(selected.id)
                            }
                            title="Mark this step as intentionally omitted"
                          >
                            <Icon name="close" size={14} /> Omit narration
                          </button>
                        </div>
                      )}
                      {selected.disposition === "omitted" && (
                        <div className="narration-review-actions narration-omitted">
                          <div>
                            <strong>Intentionally omitted</strong>
                            <p>
                              No narration will be spoken for this step. This is
                              an explicit, reversible decision; the segment keeps
                              its place in the script and is excluded from
                              synthesis.
                            </p>
                            {selected.omission_reason && (
                              <p className="narration-omitted-reason">
                                Reason: {selected.omission_reason}
                              </p>
                            )}
                          </div>
                          <button
                            className="btn btn-ghost btn-small"
                            onClick={() => setConfirmRestoreSegment(selected.id)}
                            title="Restore this step to required narration"
                          >
                            <Icon name="refresh" size={14} /> Restore as required
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}

            {review && (
              <section className="narration-review" aria-labelledby="narration-review-title">
                <div className="narration-review-head">
                  <div>
                    <span className="card-kicker">Review</span>
                    <h3 id="narration-review-title">Current findings</h3>
                  </div>
                  <button
                    className="btn btn-ghost btn-small"
                    onClick={() => void reviewDraft()}
                    disabled={reviewing || !script}
                    title="Run the engine review against the current draft"
                  >
                    <Icon name="refresh" size={14} />
                    {reviewing ? "Reviewing..." : "Review draft"}
                  </button>
                </div>
                {reviewDirtyNotice && (
                  <p className="narration-review-note">
                    Unsaved edits are not included below. Review reflects the last
                    engine check; save changes to refresh it.
                  </p>
                )}
                {reviewSummary && (
                  <div className="narration-review-summary">
                    <span className="chip">
                      {reviewSummary.segments} segment{reviewSummary.segments === 1 ? "" : "s"}
                    </span>
                    <span className="chip chip-accent">
                      {reviewSummary.ready} ready
                    </span>
                    {reviewSummary.omitted > 0 && (
                      <span className="chip chip-accent">
                        {reviewSummary.omitted} omitted
                      </span>
                    )}
                    {reviewSummary.needs_review > 0 && (
                      <span className="chip chip-warn">
                        {reviewSummary.needs_review} needs review
                      </span>
                    )}
                    {!review.mapping_valid && (
                      <span className="chip chip-error">Mapping incomplete</span>
                    )}
                  </div>
                )}
                {mappingErrors.length > 0 && (
                  <div className="narration-review-block">
                    <strong>Workflow/script mismatch</strong>
                    <ul>
                      {mappingErrors.map((error) => (
                        <li key={error}>{error}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {blockers.length > 0 && (
                  <div className="narration-review-block">
                    <strong>Approval blockers</strong>
                    <ul>
                      {blockers.map((blocker) => (
                        <li key={blocker}>{blocker}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {mappingErrors.length === 0 && blockers.length === 0 && (
                  <p className="narration-review-clear">
                    The current review reports no mapping errors or approval
                    blockers. Script review is separate from approval.
                  </p>
                )}
              </section>
            )}
          </section>

          <section className="card narration-card" aria-labelledby="narration-timeline-title">
            <div className="card-head">
              <div>
                <span className="card-kicker">Timeline &amp; preview</span>
                <h2 id="narration-timeline-title">Timing and audio preview</h2>
              </div>
              <span className="chip">Unavailable</span>
            </div>
            <p className="narration-purpose">
              This region is reserved for narration timing and audio playback,
              with segment bars, scene windows and a playhead once real timing
              and preview audio data exist.
            </p>
            <div className="narration-empty">
              <span className="upcoming-mark">
                <Icon name="clock" size={24} />
              </span>
              <div>
                <h3>No timing or audio preview yet</h3>
                <p>
                  Timing plans and audio preview are not connected to this
                  workspace yet. No waveform, duration, playback state or
                  timeline segment is shown until real data is available.
                </p>
              </div>
            </div>
          </section>
        </div>

        <aside className="narration-side">
          <section className="card narration-card" aria-labelledby="narration-config-title">
            <div className="card-head">
              <div>
                <span className="card-kicker">Configuration</span>
                <h2 id="narration-config-title">Narration configuration</h2>
              </div>
              <span className="chip">Reserved</span>
            </div>
            <p className="narration-purpose">
              Reserved for voice, engine and synthesis settings. Script drafting
              never reads or changes those values, and no controls are active in
              this workspace yet.
            </p>
            <ul className="narration-reserved-list">
              <li>
                <Icon name="mic" size={15} />
                <span>Voice and engine</span>
              </li>
              <li>
                <Icon name="settings" size={15} />
                <span>Synthesis settings</span>
              </li>
              <li>
                <Icon name="file" size={15} />
                <span>Uploaded audio management</span>
              </li>
            </ul>
            <p className="narration-note">
              <Icon name="lock" size={13} />
              <span>
                Configuration arrives with narration synthesis controls. It is
                intentionally absent from script drafting and editing.
              </span>
            </p>
          </section>

          <section className="card narration-card" aria-labelledby="narration-readiness-title">
            <div className="card-head">
              <div>
                <span className="card-kicker">Status</span>
                <h2 id="narration-readiness-title">Readiness</h2>
              </div>
            </div>
            <ul className="narration-status-list" aria-label="Narration readiness">
              <li className="narration-status-row">
                <div className="narration-status-copy">
                  <span className="narration-status-label">Script</span>
                  <p className="narration-status-detail">
                    {!script
                      ? "No script has been drafted or loaded."
                      : isNewScript
                        ? "A candidate draft exists but has not been saved."
                        : review
                          ? `${review.summary.segments} segments · ${review.summary.ready} ready · ${review.summary.needs_review} needs review · ${review.summary.omitted} omitted`
                          : "The saved script is loaded."}
                  </p>
                </div>
                <span className={`chip ${hasUnsavedScript ? "chip-warn" : scriptTone(review)}`}>
                  {!script
                    ? "Not drafted"
                    : hasUnsavedScript
                      ? "Unsaved"
                      : scriptChip(script, false, review)}
                </span>
              </li>
              <li className="narration-status-row">
                <div className="narration-status-copy">
                  <span className="narration-status-label">Review</span>
                  <p className="narration-status-detail">
                    {review
                      ? review.mapping_valid
                        ? `${review.summary.needs_review} segment${review.summary.needs_review === 1 ? "" : "s"} needs review; blockers are listed above.`
                        : "The script does not map exactly once to the workflow."
                      : "Review results appear after a draft or saved script exists."}
                  </p>
                </div>
                <span className={`chip ${review?.mapping_valid ? (reviewSummary && reviewSummary.needs_review > 0 ? "chip-warn" : "chip-accent") : review ? "chip-error" : ""}`}>
                  {review ? (review.mapping_valid ? (reviewSummary?.needs_review ? "Needs review" : "Clear") : "Mismatch") : "Pending"}
                </span>
              </li>
              <li className="narration-status-row">
                <div className="narration-status-copy">
                  <span className="narration-status-label">Approval</span>
                  <p className="narration-status-detail">{approvalDetail(review)}</p>
                </div>
                <span className={`chip ${approvalTone(review)}`}>
                  {approvalChip(review)}
                </span>
              </li>
              <li className="narration-status-row">
                <div className="narration-status-copy">
                  <span className="narration-status-label">Audio</span>
                  <p className="narration-status-detail">
                    Audio generation, import and playback are not connected to
                    this workspace yet.
                  </p>
                </div>
                <span className="chip">Not reported</span>
              </li>
            </ul>
            <p className="narration-note">
              <Icon name="shield" size={13} />
              <span>
                Approval is shown read-only and stays separate from script edits;
                saving text changes invalidates a previous approval. No approval
                action exists here.
              </span>
            </p>
          </section>
        </aside>
      </div>

      {script && (
        <EditorActionBar
          status={status}
          dirty={hasUnsavedScript}
          saving={saving}
          saveDisabledReason={saveDisabledReason}
          onSave={() => void save()}
          onRevertAll={() => setConfirmRevertAll(true)}
          saveTitle={`Save changes to ${scriptFileLabel}`}
          revertTitle={
            isNewScript
              ? "Discard the unsaved draft entirely"
              : "Discard all unsaved narration edits"
          }
          revertLabel={isNewScript ? "Discard draft" : "Revert all"}
        />
      )}

      {confirmReload && (
        <ConfirmDialog
          title="Reload the latest narration script?"
          body="The script changed on disk. Reloading replaces your unsaved draft with narration/script.yaml as it currently exists. This cannot be undone."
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

      {confirmRevertSegment && (
        <ConfirmDialog
          title="Revert this segment?"
          body="This restores the last saved (or freshly drafted) text and review status for this segment only. Changes to other segments are preserved."
          confirmLabel="Revert segment"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            revertSelected(confirmRevertSegment);
            setConfirmRevertSegment(null);
          }}
          onCancel={() => setConfirmRevertSegment(null)}
        />
      )}

      {confirmRevertAll && (
        <ConfirmDialog
          title={isNewScript ? "Discard this draft?" : "Revert all narration edits?"}
          body={
            isNewScript
              ? "This deletes the unsaved candidate draft from this workspace. Nothing was written to disk."
              : "This restores narration/script.yaml from the last saved state and discards every unsaved edit. This cannot be undone."
          }
          confirmLabel={isNewScript ? "Discard draft" : "Revert all changes"}
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            setConfirmRevertAll(false);
            revertAll();
          }}
          onCancel={() => setConfirmRevertAll(false)}
        />
      )}

      {confirmOmitSegment && (
        <ConfirmDialog
          title="Omit narration for this step?"
          body="No narration will be spoken for this step. The segment keeps its place in the script and is excluded from synthesis. This is explicit and reversible."
          confirmLabel="Omit narration"
          cancelLabel="Keep required"
          danger
          onConfirm={() => {
            omitSelected(confirmOmitSegment as string, null);
            setConfirmOmitSegment(null);
          }}
          onCancel={() => setConfirmOmitSegment(null)}
        />
      )}

      {confirmRestoreSegment && (
        <ConfirmDialog
          title="Restore narration for this step?"
          body="This restores the step to required narration. It will need review before it can be marked ready. No narration will be spoken until text or audio is added and reviewed."
          confirmLabel="Restore as required"
          cancelLabel="Keep omitted"
          danger
          onConfirm={() => {
            restoreSelected(confirmRestoreSegment as string);
            setConfirmRestoreSegment(null);
          }}
          onCancel={() => setConfirmRestoreSegment(null)}
        />
      )}
    </div>
  );
}
