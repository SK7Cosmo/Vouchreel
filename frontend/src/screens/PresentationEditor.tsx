import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type ReactNode,
} from "react";
import { api, ApiError, errorMessage } from "../api";
import { DialogRequestGate, resolveDialogOutcome } from "../dialogRequest";
import type { WorkflowDocument } from "../types";
import { Icon } from "../icons";
import { ConfirmDialog } from "./ConfirmDialog";
import { EditorActionBar } from "./EditorActionBar";
import { editorSaveDisabledReason, editorStatus } from "./editorChrome";
import { useInspectorScroll } from "./useInspectorScroll";
import { revealCollectionItem } from "./collectionScroll";
import {
  ANNOTATION_PLACEMENTS,
  CAMERA_EASINGS,
  FONT_SELECTION_CUSTOM,
  FONT_SELECTION_LEGACY,
  FONT_SELECTION_SYSTEM,
  MIN_READABLE_CONTRAST,
  SUPPORTED_FONT_FAMILIES,
  SYSTEM_DEFAULT_FONT,
  TRANSITION_STYLES,
  addAnnotation,
  addCue,
  brandingFontSelection,
  brandingIsSidecar,
  contrastRatio,
  countIssues,
  fontFileDisplayName,
  isSupportedFont,
  isPresentationDirty,
  isSceneDirty,
  mapBackendValidationErrors,
  moveScene,
  removeAnnotation,
  removeCue,
  revertDraftPresentation,
  revertDraftScene,
  serializeBrandingDraft,
  serializeDraft,
  toDraftPresentation,
  updateAnnotation,
  updateAudio,
  updateBranding,
  updateCard,
  updateCue,
  updateScene,
  updateVisuals,
  validateDraft,
  validateProject,
  validateScene,
  type BackendIssue,
  type DraftAnnotation,
  type DraftAudio,
  type DraftBranding,
  type DraftCard,
  type DraftCue,
  type DraftIssue,
  type DraftPresentation,
  type DraftScene,
  type DraftVisuals,
  type ProjectField,
  type SceneDraftIssue,
  type SceneField,
} from "./presentationDraft";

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

function sceneHeadline(scene: DraftScene): string {
  if (scene.caption.trim()) return scene.caption;
  if (scene.chapter.trim()) return scene.chapter;
  if (scene.selector.trim()) return scene.selector;
  return "No caption yet";
}

function authored(raw: string, suffix: string): string {
  const trimmed = raw.trim();
  return trimmed === "" ? "—" : `${trimmed}${suffix}`;
}

function positiveNumber(raw: string): number {
  const trimmed = raw.trim();
  if (trimmed === "") return 1;
  const value = Number(trimmed);
  return Number.isFinite(value) && value > 0 ? value : 1;
}

function prettyField(field: string): string {
  const labels: Record<string, string> = {
    "visuals.cursorDuration": "visuals · cursor duration",
    "visuals.transition": "visuals · transition",
    "visuals.transitionStyle": "visuals · transition style",
    "visuals.easing": "visuals · easing",
    "visuals.cameraMargin": "visuals · camera margin",
    "visuals.cameraMinRatio": "visuals · camera min ratio",
    "visuals.captionMaxLines": "visuals · caption max lines",
    "audio.backgroundVolume": "audio · background volume",
    "audio.narrationVolume": "audio · narration volume",
    "branding.name": "branding · name",
    "branding.accent": "branding · accent",
    "branding.background": "branding · background",
    "branding.foreground": "branding · foreground",
    "branding.font": "branding · font",
    "branding.fontFile": "branding · font file",
    "opening.eyebrow": "opening · eyebrow",
    "opening.title": "opening · title",
    "opening.subtitle": "opening · subtitle",
    "opening.duration": "opening · duration",
    "closing.eyebrow": "closing · eyebrow",
    "closing.title": "closing · title",
    "closing.subtitle": "closing · subtitle",
    "closing.duration": "closing · duration",
  };
  return labels[field] ?? field;
}

function fieldElementId(field: ProjectField): string {
  return `presentation-${field.replace(".", "-")}`;
}

const HEX_COLOR = /^#[0-9a-fA-F]{6}$/;

type SaveFailureKind =
  | "stale_document"
  | "invalid_project"
  | "invalid_request"
  | "no_project"
  | "partial_success"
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
          message: "The project document changed on disk since this screen loaded it.",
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

interface ProjectFieldAccess {
  errors: (field: ProjectField) => string[];
  warning: (field: ProjectField) => string | null;
  info: (field: ProjectField) => string | null;
}

export function PresentationEditor({
  projectName,
  onDirtyChange,
  onSaved,
}: {
  projectName: string;
  onDirtyChange?: (dirty: boolean) => void;
  /** Notify the host so shared project views refresh after a confirmed save. */
  onSaved?: () => void;
}) {
  const [doc, setDoc] = useState<WorkflowDocument | null>(null);
  const [draft, setDraft] = useState<DraftPresentation | null>(null);
  const [baseline, setBaseline] = useState<DraftPresentation | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState(1);
  const [draggedKey, setDraggedKey] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveFailure, setSaveFailure] = useState<SaveFailure | null>(null);
  const [backendIssues, setBackendIssues] = useState<BackendIssue[]>([]);
  const [confirmReload, setConfirmReload] = useState(false);
  const [confirmRevertScene, setConfirmRevertScene] = useState<number | null>(null);
  const [confirmRevertAll, setConfirmRevertAll] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [reloadError, setReloadError] = useState<string | null>(null);
  const requestId = useRef(0);
  const savingRef = useRef(false);
  const timelineScrollRef = useRef<HTMLDivElement | null>(null);
  const storyboardListRef = useRef<HTMLOListElement | null>(null);
  const hasDraft = draft !== null;
  const { ref: inspectorRef, requestScroll: requestInspectorScroll } =
    useInspectorScroll(selectedKey);
  const selectScene = useCallback(
    (key: number) => {
      setSelectedKey(key);
      requestInspectorScroll();
    },
    [requestInspectorScroll],
  );

  // Keep the selected scene visible in both the horizontal timeline strip and
  // the bounded story-order list without moving the page.
  useEffect(() => {
    if (!hasDraft) return;
    revealCollectionItem(
      timelineScrollRef.current,
      ".presentation-timeline-tile.is-selected",
      "horizontal",
    );
    revealCollectionItem(
      storyboardListRef.current,
      ".presentation-story-item.is-selected",
      "vertical",
    );
  }, [selectedKey, hasDraft]);

  const dirty = useMemo(
    () => (draft && baseline ? isPresentationDirty(draft, baseline) : false),
    [draft, baseline],
  );
  const issues = useMemo<DraftIssue[]>(
    () => (draft ? validateDraft(draft) : []),
    [draft],
  );
  const issueCounts = useMemo(() => countIssues(issues), [issues]);
  const projectIssues = useMemo(
    () => (draft ? validateProject(draft) : []),
    [draft],
  );
  const staleDocument = saveFailure?.kind === "stale_document";
  const partialSuccess = saveFailure?.kind === "partial_success";

  const applyDocument = useCallback((nextDocument: WorkflowDocument | null) => {
    if (!nextDocument) {
      setDoc(null);
      setDraft(null);
      setBaseline(null);
      setSelectedKey(1);
    } else {
      const nextDraft = toDraftPresentation(nextDocument);
      setDoc(nextDocument);
      setDraft(nextDraft);
      setBaseline(nextDraft);
      setSelectedKey((previous) =>
        nextDraft.scenes.some((scene) => scene.key === previous)
          ? previous
          : (nextDraft.scenes[0]?.key ?? 1),
      );
    }
    setBackendIssues([]);
    setSaveFailure(null);
    setReloadError(null);
    setLoaded(true);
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

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
    };
  }, [onDirtyChange]);

  useEffect(() => {
    if (!dirty) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  const documentPath = doc?.path ?? null;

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

  const clearSaveFailure = useCallback(() => {
    setSaveFailure((previous) =>
      previous && previous.kind !== "stale_document" && previous.kind !== "no_project"
        ? null
        : previous,
    );
  }, []);

  const clearBackendForScene = useCallback(
    (key: number) => {
      if (!draft) return;
      const position = draft.scenes.findIndex((scene) => scene.key === key) + 1;
      setBackendIssues((previous) =>
        previous.filter((issue) => issue.scenePosition !== position),
      );
    },
    [draft],
  );

  const editSceneWith = useCallback(
    (key: number, updater: (current: DraftPresentation) => DraftPresentation) => {
      setDraft((previous) => (previous ? updater(previous) : previous));
      clearBackendForScene(key);
      clearSaveFailure();
    },
    [clearBackendForScene, clearSaveFailure],
  );

  const editScene = useCallback(
    (key: number, patch: Partial<DraftScene>) => {
      editSceneWith(key, (current) => updateScene(current, key, patch));
    },
    [editSceneWith],
  );

  const editProject = useCallback(
    (
      field: ProjectField | undefined,
      updater: (current: DraftPresentation) => DraftPresentation,
    ) => {
      setDraft((previous) => (previous ? updater(previous) : previous));
      setBackendIssues((previous) =>
        previous.filter((issue) => {
          if (issue.scenePosition !== null) return true;
          if (field === undefined) return false;
          if (issue.field === null) return false;
          if (issue.field === field) return false;
          return true;
        }),
      );
      clearSaveFailure();
    },
    [clearSaveFailure],
  );

  const handleMoveScene = useCallback(
    (key: number, toIndex: number) => {
      setDraft((previous) => (previous ? moveScene(previous, key, toIndex) : previous));
      // Scene positions changed, so server error positions no longer map cleanly.
      setBackendIssues([]);
      clearSaveFailure();
    },
    [clearSaveFailure],
  );

  const handleRevertScene = useCallback(
    (key: number) => {
      if (!baseline) return;
      setDraft((previous) =>
        previous ? revertDraftScene(previous, baseline, key) : previous,
      );
      clearBackendForScene(key);
      clearSaveFailure();
    },
    [baseline, clearBackendForScene, clearSaveFailure],
  );

  const handleRevertAll = useCallback(() => {
    if (!baseline) return;
    setDraft(revertDraftPresentation(baseline));
    setBackendIssues([]);
    clearSaveFailure();
  }, [baseline, clearSaveFailure]);

  const save = useCallback(async () => {
    if (!doc || !draft || !baseline || savingRef.current || !dirty) return;
    if (issueCounts.errors > 0 || staleDocument) return;
    savingRef.current = true;
    setSaving(true);
    setSaveFailure(null);
    setBackendIssues([]);
    let saved: WorkflowDocument = doc;
    let brandingSucceeded = false;
    try {
      const { patch } = serializeDraft(doc.source, draft, baseline);
      const sidecar = brandingIsSidecar(doc.source);
      const brandingPatch = serializeBrandingDraft(draft.branding, baseline.branding);
      if (Object.keys(patch).length === 0 && (!sidecar || Object.keys(brandingPatch).length === 0)) {
        // Dirty only in a way that does not map to a stored change.
        const next = toDraftPresentation(doc);
        setDraft(next);
        setBaseline(next);
        return;
      }
      const selectedPosition = draft.scenes.findIndex(
        (scene) => scene.key === selectedKey,
      );
      if (sidecar && Object.keys(brandingPatch).length > 0) {
        const brandingResult = await api.updateBranding(
          brandingPatch,
          saved.sha256,
          doc.brandingSource?.sha256 ?? undefined,
        );
        saved = brandingResult.document;
        brandingSucceeded = true;
      }
      if (Object.keys(patch).length > 0) {
        const result = await api.updateDocument(patch, saved.sha256);
        saved = result.document;
      }
      const next = toDraftPresentation(saved);
      setDoc(saved);
      setDraft(next);
      setBaseline(next);
      setBackendIssues([]);
      setSaveFailure(null);
      const nextIndex = Math.min(
        Math.max(selectedPosition, 0),
        Math.max(next.scenes.length - 1, 0),
      );
      setSelectedKey(next.scenes[nextIndex]?.key ?? 1);
      onSaved?.();
    } catch (error) {
      // If the sidecar write succeeded but the document write failed, reconcile
      // the editor document with the persisted sidecar so the user can retry the
      // remaining document save without a stale-token error. The document draft
      // edits are preserved; only the branding baseline is reconciled.
      if (brandingSucceeded && saved !== doc) {
        setDoc(saved);
        setSaveFailure({
          kind: "partial_success",
          message:
            "Branding was saved, but the presentation document could not be " +
            "written. Your document edits are still pending; save again to complete.",
        });
      } else {
        const { failure, issues: serverIssues } = classifySaveError(error);
        setSaveFailure(failure);
        setBackendIssues(serverIssues);
      }
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }, [
    doc,
    draft,
    baseline,
    dirty,
    issueCounts.errors,
    staleDocument,
    selectedKey,
    onSaved,
  ]);

  if (loading && !loaded) {
    return (
      <section className="presentation-editor" aria-busy="true">
        <div className="workflow-loading card">
          <span className="eyebrow">
            <span className="card-kicker">Presentation</span>
          </span>
          <p className="workflow-loading-text">
            Loading the presentation for {projectName}…
          </p>
          <div className="boot-bar" aria-hidden="true" />
        </div>
      </section>
    );
  }

  if (loadError) {
    return (
      <section className="presentation-editor">
        <header className="workflow-head">
          <div>
            <span className="eyebrow">
              <span className="eyebrow-rule" /> Present
            </span>
            <h1 className="workflow-title">Presentation Editor</h1>
          </div>
        </header>
        <div className="alert" role="alert">
          <Icon name="alert" size={18} />
          <div className="alert-body">
            <strong>The presentation could not be loaded.</strong>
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

  if (!doc || !draft || !baseline) {
    return (
      <section className="presentation-editor">
        <div className="card workflow-empty">
          <span className="card-kicker">Presentation</span>
          <h2>No project is open</h2>
          <p className="muted">
            Open a project from the Dashboard, then return here to direct its
            storyboard, captions, camera motion and title cards.
          </p>
        </div>
      </section>
    );
  }

  const selectedScene =
    draft.scenes.find((scene) => scene.key === selectedKey) ??
    draft.scenes[0] ??
    null;
  const selectedBaselineScene = selectedScene
    ? baseline.scenes.find((scene) => scene.key === selectedScene.key)
    : undefined;
  const selectedPosition = selectedScene
    ? draft.scenes.findIndex((scene) => scene.key === selectedScene.key) + 1
    : 1;
  const selectedBackendIssues = backendIssues.filter(
    (issue) => issue.scenePosition === selectedPosition,
  );
  const projectBackendIssues = backendIssues.filter(
    (issue) => issue.scenePosition === null,
  );
  const unmappedProjectBackendIssues = projectBackendIssues.filter(
    (issue) => issue.field === null,
  );
  const brandingSidecar = brandingIsSidecar(doc.source);
  const brandingSidecarRef =
    typeof doc.source.branding === "string" ? doc.source.branding : null;

  const projectAccess: ProjectFieldAccess = {
    errors: (field) => [
      ...projectIssues
        .filter((issue) => issue.field === field && issue.severity === "error")
        .map((issue) => issue.message),
      ...projectBackendIssues
        .filter((issue) => issue.field === field)
        .map((issue) => issue.message),
    ],
    warning: (field) =>
      projectIssues.find(
        (issue) => issue.field === field && issue.severity === "warning",
      )?.message ?? null,
    info: (field) =>
      projectIssues.find(
        (issue) => issue.field === field && issue.severity === "info",
      )?.message ?? null,
  };

  const status = editorStatus({
    saving,
    failed: Boolean(saveFailure),
    dirty,
  });

  interface SummaryItem {
    severity: "error" | "warning";
    label: string;
    message: string;
    sceneKey: number | null;
    field: string | null;
  }
  const summaryItems: SummaryItem[] = [];
  for (const issue of backendIssues) {
    const sceneKey =
      issue.scenePosition !== null
        ? (draft.scenes[issue.scenePosition - 1]?.key ?? null)
        : null;
    summaryItems.push({
      severity: "error",
      sceneKey,
      field: issue.field,
      label:
        sceneKey !== null && issue.scenePosition !== null
          ? `Scene ${String(issue.scenePosition).padStart(2, "0")}${issue.field ? ` · ${prettyField(issue.field)}` : ""}`
          : `Show settings${issue.field ? ` · ${prettyField(issue.field)}` : ""}`,
      message: issue.message,
    });
  }
  for (const issue of issues) {
    if (issue.severity === "info") continue;
    if (issue.scope === "scene") {
      const position =
        draft.scenes.findIndex((scene) => scene.key === issue.sceneKey) + 1;
      summaryItems.push({
        severity: issue.severity,
        sceneKey: issue.sceneKey,
        field: issue.field,
        label: `Scene ${String(position).padStart(2, "0")} · ${prettyField(issue.field)}`,
        message: issue.message,
      });
    } else {
      summaryItems.push({
        severity: issue.severity,
        sceneKey: null,
        field: issue.field,
        label: `Show settings · ${prettyField(issue.field)}`,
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

  const handleSummaryClick = (item: SummaryItem) => {
    if (item.sceneKey !== null) {
      selectScene(item.sceneKey);
      return;
    }
    if (!item.field) return;
    const element = window.document.getElementById(
      fieldElementId(item.field as ProjectField),
    );
    if (!element) return;
    element.scrollIntoView({ behavior: "smooth", block: "center" });
    if (element instanceof HTMLElement) element.focus({ preventScroll: true });
  };

  const scrollToCard = (kind: "opening" | "closing") => {
    window.document
      .getElementById(fieldElementId(`${kind}.title` as ProjectField))
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  return (
    <section className="presentation-editor">
      <header className="workflow-head">
        <div className="workflow-head-main">
          <span className="eyebrow">
            <span className="eyebrow-rule" /> Present
          </span>
          <h1 className="workflow-title">Presentation Editor</h1>
          <p className="workflow-context">
            {doc.name} · <span className="mono">{doc.yamlName}</span>
          </p>
          <p className="workflow-context-sub">
            Opening {authored(draft.opening.duration, "s")} · {draft.scenes.length}{" "}
            scene{draft.scenes.length === 1 ? "" : "s"} · Closing{" "}
            {authored(draft.closing.duration, "s")} · authored holds, not
            capture timing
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
                  Your unsaved presentation changes are still here and were not
                  written. Saving is paused so another writer&apos;s changes are not
                  overwritten.
                </span>
                <span className="muted">
                  Reload the latest document to continue. Local unsaved changes will
                  be lost if you reload.
                </span>
                {reloadError && (
                  <span role="alert">
                    The latest document could not be loaded: {reloadError} Your draft
                    is still intact.
                  </span>
                )}
              </>
            ) : partialSuccess ? (
              <>
                <strong>Branding was saved, but document changes could not be written.</strong>
                <span>{saveFailure.message}</span>
                <span>Your draft is intact.</span>
              </>
            ) : (
              <>
                <strong>Your presentation changes were not saved.</strong>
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

      {unmappedProjectBackendIssues.length > 0 && (
        <div className="alert alert-error" role="alert">
          <Icon name="alert" size={18} />
          <div className="alert-body">
            <strong>The server rejected some values.</strong>
            {unmappedProjectBackendIssues.map((issue, position) => (
              <span key={`${issue.path}-${position}`}>{issue.message}</span>
            ))}
          </div>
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
                  error
                  {summaryItems.filter((item) => item.severity === "error").length ===
                  1
                    ? ""
                    : "s"}
                </span>
              )}
              {summaryItems.filter((item) => item.severity === "warning").length >
                0 && (
                <span className="chip chip-warn">
                  {summaryItems.filter((item) => item.severity === "warning").length}{" "}
                  warning
                  {summaryItems.filter((item) => item.severity === "warning")
                    .length === 1
                    ? ""
                    : "s"}
                </span>
              )}
            </div>
          </div>
          <ul className="workflow-validation-list scroll-collection">
            {summaryItems.map((item, position) => (
              <li
                key={`${item.severity}-${item.sceneKey ?? "project"}-${position}`}
                className={`workflow-validation-item is-${item.severity}`}
              >
                <span className="workflow-validation-severity">
                  {item.severity === "error" ? "Error" : "Warning"}
                </span>
                <button
                  type="button"
                  className="link-btn workflow-validation-link"
                  onClick={() => handleSummaryClick(item)}
                >
                  {item.label}
                </button>
                <span className="workflow-validation-message">{item.message}</span>
              </li>
            ))}
          </ul>
          <p className="workflow-pipeline-note">
            Errors block saving. Warnings are allowed — save when the configuration
            is intended. The server validates the final project file again.
          </p>
        </section>
      )}

      <section className="presentation-timeline card" aria-label="Authored timeline">
        <div className="card-head">
          <div>
            <span className="card-kicker">Running order</span>
            <h2>Storyboard timeline</h2>
          </div>
          <span className="chip">
            {draft.scenes.length} scene{draft.scenes.length === 1 ? "" : "s"}
          </span>
        </div>
        <p className="presentation-note">
          Bars show authored holds only: the opening and closing card durations and
          each scene's pause value. Real scene length also includes capture time
          that is measured when the workflow runs; no capture or rendered preview
          is generated here.
        </p>
        <div
          className="presentation-timeline-scroll scroll-collection-x"
          ref={timelineScrollRef}
        >
          <div className="presentation-timeline-track">
            <button
              type="button"
              className="presentation-timeline-tile is-card"
              style={{ flexGrow: positiveNumber(draft.opening.duration) }}
              onClick={() => scrollToCard("opening")}
              title="Jump to opening card settings"
            >
              <span className="presentation-timeline-kicker">Opening</span>
              <strong>{draft.opening.title || "Untitled opening"}</strong>
              <span className="presentation-timeline-meta mono">
                {authored(draft.opening.duration, "s")} hold
              </span>
            </button>
            {draft.scenes.map((scene, index) => {
              const isSelected = selectedScene?.key === scene.key;
              const cueCount = scene.cues.length;
              const annotationCount = scene.annotations.length;
              return (
                <button
                  key={scene.key}
                  type="button"
                  className={`presentation-timeline-tile ${isSelected ? "is-selected" : ""}`}
                  style={{ flexGrow: positiveNumber(scene.pause) }}
                  onClick={() => selectScene(scene.key)}
                  aria-current={isSelected ? "true" : undefined}
                  title={`Scene ${index + 1}: ${sceneHeadline(scene)}`}
                >
                  <span className="presentation-timeline-kicker mono">
                    Scene {String(index + 1).padStart(2, "0")}
                  </span>
                  <strong>{sceneHeadline(scene)}</strong>
                  <span className="presentation-timeline-meta mono">
                    {authored(scene.pause, "s")} hold
                    {cueCount > 0 ? ` · ${cueCount} cue${cueCount === 1 ? "" : "s"}` : ""}
                    {annotationCount > 0
                      ? ` · ${annotationCount} callout${annotationCount === 1 ? "" : "s"}`
                      : ""}
                  </span>
                </button>
              );
            })}
            <button
              type="button"
              className="presentation-timeline-tile is-card"
              style={{ flexGrow: positiveNumber(draft.closing.duration) }}
              onClick={() => scrollToCard("closing")}
              title="Jump to closing card settings"
            >
              <span className="presentation-timeline-kicker">Closing</span>
              <strong>{draft.closing.title || "Untitled closing"}</strong>
              <span className="presentation-timeline-meta mono">
                {authored(draft.closing.duration, "s")} hold
              </span>
            </button>
          </div>
        </div>
      </section>

      <div className="workflow-body presentation-body">
        <aside className="card workflow-pipeline-card presentation-storyboard">
          <div className="card-head">
            <div>
              <span className="card-kicker">Scene structure</span>
              <h2>Scene order</h2>
            </div>
            <span className="chip">
              {draft.scenes.length} scene{draft.scenes.length === 1 ? "" : "s"}
            </span>
          </div>
          <ol
            className="presentation-storyboard-list scroll-collection"
            ref={storyboardListRef}
          >
            {draft.scenes.map((scene, index) => {
              const isSelected = selectedScene?.key === scene.key;
              const sceneIssues = validateScene(scene);
              const errors = sceneIssues.filter(
                (issue: SceneDraftIssue) => issue.severity === "error",
              );
              const warnings = sceneIssues.filter(
                (issue: SceneDraftIssue) => issue.severity === "warning",
              );
              return (
                <li
                  key={scene.key}
                  className={`presentation-story-item ${isSelected ? "is-selected" : ""} ${draggedKey === scene.key ? "is-dragging" : ""}`}
                  onDragOver={(event) => {
                    event.preventDefault();
                    event.dataTransfer.dropEffect = "move";
                  }}
                  onDrop={(event: DragEvent<HTMLLIElement>) => {
                    event.preventDefault();
                    const raw = event.dataTransfer.getData("text/plain");
                    const fromKey = raw ? Number(raw) : draggedKey;
                    if (fromKey !== null && Number.isFinite(fromKey)) {
                      handleMoveScene(fromKey, index);
                    }
                    setDraggedKey(null);
                  }}
                >
                  <span
                    className="presentation-drag-handle"
                    draggable
                    onDragStart={(event: DragEvent<HTMLSpanElement>) => {
                      setDraggedKey(scene.key);
                      event.dataTransfer.effectAllowed = "move";
                      event.dataTransfer.setData("text/plain", String(scene.key));
                    }}
                    onDragEnd={() => setDraggedKey(null)}
                    title="Drag to reorder"
                    aria-hidden="true"
                  >
                    ⋮⋮
                  </span>
                  <button
                    type="button"
                    className="presentation-scene-button"
                    onClick={() => selectScene(scene.key)}
                    aria-current={isSelected ? "true" : undefined}
                    title={`Scene ${index + 1} — ${scene.action}`}
                  >
                    <span className="presentation-scene-index mono">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className={`action-badge ${actionTone(scene.action)}`}>
                      {scene.action}
                    </span>
                    <span className="presentation-scene-copy">
                      <span
                        className="presentation-scene-headline"
                        title={sceneHeadline(scene)}
                      >
                        {sceneHeadline(scene)}
                      </span>
                      <span className="presentation-scene-meta">
                        <span className="mini-tag">
                          pause {authored(scene.pause, "s")}
                        </span>
                        <span className="mini-tag">
                          zoom {authored(scene.zoom, "×")}
                        </span>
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
                            {warnings.length} warning
                            {warnings.length === 1 ? "" : "s"}
                          </span>
                        )}
                        {scene.cues.length > 0 && (
                          <span className="mini-tag">
                            {scene.cues.length} cue{scene.cues.length === 1 ? "" : "s"}
                          </span>
                        )}
                        {scene.annotations.length > 0 && (
                          <span className="mini-tag">
                            {scene.annotations.length} callout
                            {scene.annotations.length === 1 ? "" : "s"}
                          </span>
                        )}
                        {scene.assertionCount > 0 && (
                          <span className="mini-tag">
                            {scene.assertionCount} check
                            {scene.assertionCount === 1 ? "" : "s"}
                          </span>
                        )}
                        {scene.hasNarration && (
                          <span className="mini-tag mini-tag-accent">narrated</span>
                        )}
                        {scene.keyframe && <span className="mini-tag">keyframe</span>}
                        {!scene.highlight && (
                          <span className="mini-tag">no highlight</span>
                        )}
                      </span>
                    </span>
                  </button>
                  <span className="presentation-order-buttons">
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => handleMoveScene(scene.key, index - 1)}
                      disabled={index === 0}
                      aria-label={`Move scene ${index + 1} up`}
                      title="Move scene up"
                    >
                      <Icon
                        name="chevron"
                        size={14}
                        style={{ transform: "rotate(-90deg)" }}
                      />
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => handleMoveScene(scene.key, index + 1)}
                      disabled={index === draft.scenes.length - 1}
                      aria-label={`Move scene ${index + 1} down`}
                      title="Move scene down"
                    >
                      <Icon
                        name="chevron"
                        size={14}
                        style={{ transform: "rotate(90deg)" }}
                      />
                    </button>
                  </span>
                </li>
              );
            })}
          </ol>
          <p className="workflow-pipeline-note">
            Drag a handle or use the arrows to reorder. Each whole saved step moves
            with its scene, including assertions, observe selectors, narration and
            fields this editor does not edit. Scenes are never added or deleted here.
          </p>
        </aside>

        {selectedScene && (
          <div className="editor-inspector-anchor" ref={inspectorRef}>
            <SceneInspector
              key={selectedScene.key}
              scene={selectedScene}
              position={selectedPosition}
              total={draft.scenes.length}
              baselineScene={selectedBaselineScene}
              projectDefaultTransition={draft.visuals.transition}
              backendIssues={selectedBackendIssues}
              onEdit={(patch) => editScene(selectedScene.key, patch)}
              onAddCue={() => {
                editSceneWith(selectedScene.key, (current) =>
                  addCue(current, baseline, selectedScene.key),
                );
              }}
              onEditCue={(cueId, patch) =>
                editSceneWith(selectedScene.key, (current) =>
                  updateCue(current, selectedScene.key, cueId, patch),
                )
              }
              onRemoveCue={(cueId) =>
                editSceneWith(selectedScene.key, (current) =>
                  removeCue(current, selectedScene.key, cueId),
                )
              }
              onAddAnnotation={() => {
                editSceneWith(selectedScene.key, (current) =>
                  addAnnotation(current, baseline, selectedScene.key),
                );
              }}
              onEditAnnotation={(annotationId, patch) =>
                editSceneWith(selectedScene.key, (current) =>
                  updateAnnotation(current, selectedScene.key, annotationId, patch),
                )
              }
              onRemoveAnnotation={(annotationId) =>
                editSceneWith(selectedScene.key, (current) =>
                  removeAnnotation(current, selectedScene.key, annotationId),
                )
              }
              onRevert={() => setConfirmRevertScene(selectedScene.key)}
            />
          </div>
        )}
      </div>

      <section className="presentation-settings" id="presentation-settings">
        <div className="presentation-settings-head">
          <div>
            <span className="eyebrow">
              <span className="eyebrow-rule" /> Show design
            </span>
            <h2>Presentation settings</h2>
            <p className="muted">
              Title cards, brand palette, camera framing, caption layout and audio
              mix. These are the exact project values the CLI renderer reads.
            </p>
          </div>
        </div>

        <div className="presentation-settings-grid">
          <article className="card presentation-setting-card is-half">
            <CardEditor
              kind="opening"
              card={draft.opening}
              access={projectAccess}
              onChange={(patch, field) =>
                editProject(field, (current) =>
                  updateCard(current, "opening", patch),
                )
              }
            />
          </article>

          <article className="card presentation-setting-card is-half">
            <CardEditor
              kind="closing"
              card={draft.closing}
              access={projectAccess}
              onChange={(patch, field) =>
                editProject(field, (current) =>
                  updateCard(current, "closing", patch),
                )
              }
            />
          </article>

          <article className="card presentation-setting-card is-narrow">
            <BrandEditor
              branding={draft.branding}
              sidecarRef={brandingSidecarRef}
              opening={draft.opening}
              access={projectAccess}
              onChange={(patch, field) =>
                editProject(field, (current) =>
                  updateBranding(current, patch),
                )
              }
            />
          </article>

          <article className="card presentation-setting-card is-wide">
            <CameraMotionFields
              visuals={draft.visuals}
              access={projectAccess}
              onChange={(patch, field) =>
                editProject(field, (current) =>
                  updateVisuals(current, patch),
                )
              }
            />
          </article>

          <article className="card presentation-setting-card is-wide">
            <CaptionPointerFields
              visuals={draft.visuals}
              access={projectAccess}
              onChange={(patch, field) =>
                editProject(field, (current) =>
                  updateVisuals(current, patch),
                )
              }
            />
          </article>

          <article className="card presentation-setting-card is-narrow">
            <AudioFields
              audio={draft.audio}
              hasBackground={doc.project.audio.hasBackground}
              access={projectAccess}
              onChange={(patch, field) =>
                editProject(field, (current) =>
                  updateAudio(current, patch),
                )
              }
            />
          </article>
        </div>

        {brandingSidecar && (
          <p className="presentation-note presentation-sidecar-foot">
            <Icon name="presentation" size={13} /> Branding is edited in{" "}
            <span className="mono">{brandingSidecarRef}</span>. Saving writes
            only that file; the project YAML keeps its sidecar reference and is
            not duplicated.
          </p>
        )}
      </section>

      <EditorActionBar
        status={status}
        dirty={dirty}
        saving={saving}
        saveDisabledReason={saveDisabledReason}
        onSave={() => void save()}
        onRevertAll={() => setConfirmRevertAll(true)}
        saveTitle="Save presentation changes"
        revertTitle="Discard all unsaved presentation edits"
      />

      {confirmReload && (
        <ConfirmDialog
          title="Reload the latest project document?"
          body="The document changed on disk. Reloading replaces your unsaved presentation edits with the file currently on disk. This cannot be undone."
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

      {confirmRevertScene !== null && (
        <ConfirmDialog
          title="Revert this scene?"
          body="This discards unsaved presentation changes to this scene and restores its last saved values. Scene order and edits to other scenes are preserved."
          confirmLabel="Revert scene"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            handleRevertScene(confirmRevertScene);
            setConfirmRevertScene(null);
          }}
          onCancel={() => setConfirmRevertScene(null)}
        />
      )}

      {confirmRevertAll && (
        <ConfirmDialog
          title="Revert all presentation changes?"
          body="This discards all unsaved presentation edits, including scene order and show settings, and restores the last saved state. This action cannot be undone."
          confirmLabel="Revert all changes"
          cancelLabel="Keep editing"
          danger
          onConfirm={() => {
            handleRevertAll();
            setConfirmRevertAll(false);
          }}
          onCancel={() => setConfirmRevertAll(false)}
        />
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* Shared form field                                                   */
/* ------------------------------------------------------------------ */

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
  children: ReactNode;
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

/* ------------------------------------------------------------------ */
/* Scene inspector                                                     */
/* ------------------------------------------------------------------ */

const SCENE_FIELDS = new Set<string>([
  "caption",
  "chapter",
  "cues",
  "annotations",
  "pause",
  "zoom",
  "transition",
  "highlight",
]);

function SceneInspector({
  scene,
  position,
  total,
  baselineScene,
  projectDefaultTransition,
  backendIssues,
  onEdit,
  onAddCue,
  onEditCue,
  onRemoveCue,
  onAddAnnotation,
  onEditAnnotation,
  onRemoveAnnotation,
  onRevert,
}: {
  scene: DraftScene;
  position: number;
  total: number;
  baselineScene: DraftScene | undefined;
  projectDefaultTransition: string;
  backendIssues: BackendIssue[];
  onEdit: (patch: Partial<DraftScene>) => void;
  onAddCue: () => void;
  onEditCue: (cueId: number, patch: Partial<Omit<DraftCue, "id">>) => void;
  onRemoveCue: (cueId: number) => void;
  onAddAnnotation: () => void;
  onEditAnnotation: (
    annotationId: number,
    patch: Partial<Omit<DraftAnnotation, "id">>,
  ) => void;
  onRemoveAnnotation: (annotationId: number) => void;
  onRevert: () => void;
}) {
  const id = `presentation-scene-${scene.key}`;
  const issues = validateScene(scene);
  const sceneDirty = isSceneDirty(scene, baselineScene);
  const errorCount = issues.filter((issue) => issue.severity === "error").length;
  const warningCount = issues.filter((issue) => issue.severity === "warning").length;

  const fieldErrors = (field: SceneField): string[] => [
    ...issues
      .filter((issue) => issue.field === field && issue.severity === "error")
      .map((issue) => issue.message),
    ...backendIssues
      .filter((issue) => issue.field === field)
      .map((issue) => issue.message),
  ];
  const fieldWarning = (field: SceneField): string | null =>
    issues.find(
      (issue) => issue.field === field && issue.severity === "warning",
    )?.message ?? null;
  const fieldInfo = (field: SceneField): string | null =>
    issues.find((issue) => issue.field === field && issue.severity === "info")
      ?.message ?? null;

  const sceneLevelBackend = backendIssues
    .filter((issue) => issue.field === null || !SCENE_FIELDS.has(issue.field))
    .map((issue) => issue.message);
  const cueBackendErrors = backendIssues
    .filter((issue) => issue.field === "cues")
    .map((issue) => issue.message);
  const annotationBackendErrors = backendIssues
    .filter((issue) => issue.field === "annotations")
    .map((issue) => issue.message);

  const cueErrorsFor = (cueId: number): string[] =>
    issues
      .filter(
        (issue) =>
          issue.severity === "error" &&
          issue.field === "cues" &&
          issue.cueId === cueId,
      )
      .map((issue) => issue.message);
  const annotationErrorsFor = (annotationId: number): string[] =>
    issues
      .filter(
        (issue) =>
          issue.severity === "error" &&
          issue.field === "annotations" &&
          issue.annotationId === annotationId,
      )
      .map((issue) => issue.message);

  return (
    <article className="card workflow-detail presentation-inspector">
      <div className="card-head">
        <div>
          <span className="card-kicker">
            Scene {String(position).padStart(2, "0")} of {total} · Direct
          </span>
          <h2 className="workflow-detail-title">
            <span className={`action-badge ${actionTone(scene.action)}`}>
              {scene.action}
            </span>
            <span className="workflow-detail-caption">{sceneHeadline(scene)}</span>
          </h2>
        </div>
        <div className="workflow-detail-badges">
          {sceneDirty && (
            <button
              type="button"
              className="btn btn-ghost btn-small workflow-revert-btn"
              onClick={onRevert}
              title="Discard unsaved changes to this scene"
            >
              <Icon name="refresh" size={13} /> Revert scene
            </button>
          )}
          {errorCount > 0 && (
            <span className="chip chip-error" title="Errors must be fixed before saving.">
              <Icon name="alert" size={12} /> {errorCount} error
              {errorCount === 1 ? "" : "s"}
            </span>
          )}
          {warningCount > 0 && (
            <span className="chip chip-warn" title="Warnings do not block saving.">
              <Icon name="alert" size={12} /> {warningCount} warning
              {warningCount === 1 ? "" : "s"}
            </span>
          )}
          {scene.hasNarration && (
            <span className="chip">
              <Icon name="mic" size={12} /> Narration
            </span>
          )}
          {scene.assertionCount > 0 && (
            <span className="chip">
              <Icon name="shield" size={12} /> {scene.assertionCount} check
              {scene.assertionCount === 1 ? "" : "s"}
            </span>
          )}
          {scene.keyframe && <span className="chip">Keyframe</span>}
        </div>
      </div>

      {(sceneLevelBackend.length > 0) && (
        <div className="workflow-step-issues" role="alert">
          {sceneLevelBackend.map((message, index) => (
            <span key={index} className="workflow-field-error">
              {message}
            </span>
          ))}
        </div>
      )}

      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label={`Configure scene ${position}`}
      >
        <Field
          label="Caption"
          htmlFor={`${id}-caption`}
          help="On-screen caption shown while this scene plays when no timed cues are set."
          errors={fieldErrors("caption")}
          warning={fieldWarning("caption")}
          info={fieldInfo("caption")}
        >
          <textarea
            id={`${id}-caption`}
            className="input workflow-textarea"
            rows={2}
            value={scene.caption}
            onChange={(event) => onEdit({ caption: event.target.value })}
          />
        </Field>

        <Field
          label="Chapter"
          htmlFor={`${id}-chapter`}
          help="Optional chapter heading shown above the caption while this scene plays during render."
          errors={fieldErrors("chapter")}
          warning={fieldWarning("chapter")}
          info={fieldInfo("chapter")}
        >
          <input
            id={`${id}-chapter`}
            className="input"
            type="text"
            value={scene.chapter}
            onChange={(event) => onEdit({ chapter: event.target.value })}
            autoComplete="off"
          />
        </Field>

        <div className="workflow-field-grid">
          <Field
            label="Pause (seconds)"
            htmlFor={`${id}-pause`}
            help="Authored hold on this scene before moving on; capture time is added at runtime."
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
              value={scene.pause}
              onChange={(event) => onEdit({ pause: event.target.value })}
            />
          </Field>

          <Field
            label="Camera zoom"
            htmlFor={`${id}-zoom`}
            help="Requested zoom toward the captured target; 1.00 shows the whole frame. Effective zoom is computed from the captured framing at render."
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
              value={scene.zoom}
              onChange={(event) => onEdit({ zoom: event.target.value })}
            />
          </Field>

          <Field
            label="Camera transition (s)"
            htmlFor={`${id}-transition`}
            help={`Camera ramp duration for this scene; leave empty for the project default (${authored(projectDefaultTransition, "s")}).`}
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
              value={scene.transition}
              onChange={(event) => onEdit({ transition: event.target.value })}
              placeholder={authored(projectDefaultTransition, "s")}
            />
          </Field>
        </div>

        <div className="workflow-toggles">
          <label className="workflow-toggle">
            <input
              type="checkbox"
              checked={scene.highlight}
              onChange={(event) => onEdit({ highlight: event.target.checked })}
            />
            <span>
              <strong>Highlight captured element</strong>
              <small>
                Draws the spotlight outline around this scene&apos;s captured
                target during capture. The global Highlight targets toggle must
                also be on. Callouts below are separate explanatory labels.
              </small>
            </span>
          </label>
        </div>
      </form>

      <div className="presentation-subsection">
        <div className="presentation-subsection-head">
          <div>
            <span className="card-kicker">Timed captions</span>
            <h3>Caption cues</h3>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={onAddCue}
          >
            <Icon name="plus" size={13} /> Add cue
          </button>
        </div>
        {fieldInfo("cues") && scene.cues.length > 0 && (
          <p className="workflow-field-info">{fieldInfo("cues")}</p>
        )}
        {scene.cues.length === 0 ? (
          <p className="presentation-hint">
            No timed cues — the scene caption above is used for the whole scene.
            Cue times are scene-relative seconds.
          </p>
        ) : (
          <ul className="presentation-item-list scroll-collection">
            {scene.cues.map((cue, index) => {
              const cueId = `${id}-cue-${cue.id}`;
              const errors = cueErrorsFor(cue.id);
              return (
                <li key={cue.id} className="presentation-item-card">
                  <div className="presentation-item-head">
                    <span className="mono muted">
                      Cue {String(index + 1).padStart(2, "0")}
                    </span>
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => onRemoveCue(cue.id)}
                      aria-label={`Remove cue ${index + 1}`}
                      title="Remove cue"
                    >
                      <Icon name="close" size={14} />
                    </button>
                  </div>
                  <Field
                    label="Cue text"
                    htmlFor={`${cueId}-text`}
                    errors={errors.filter((message) =>
                      message.toLowerCase().includes("text"),
                    )}
                  >
                    <textarea
                      id={`${cueId}-text`}
                      className="input workflow-textarea"
                      rows={2}
                      value={cue.text}
                      onChange={(event) =>
                        onEditCue(cue.id, { text: event.target.value })
                      }
                    />
                  </Field>
                  <div className="workflow-field-grid">
                    <Field
                      label="Start (s)"
                      htmlFor={`${cueId}-start`}
                      errors={errors.filter(
                        (message) =>
                          message.toLowerCase().includes("start") &&
                          !message.toLowerCase().includes("end"),
                      )}
                    >
                      <input
                        id={`${cueId}-start`}
                        className="input"
                        type="number"
                        min={0}
                        step={0.1}
                        value={cue.start}
                        onChange={(event) =>
                          onEditCue(cue.id, { start: event.target.value })
                        }
                      />
                    </Field>
                    <Field
                      label="End (s)"
                      htmlFor={`${cueId}-end`}
                      errors={errors.filter((message) =>
                        message.toLowerCase().includes("end"),
                      )}
                    >
                      <input
                        id={`${cueId}-end`}
                        className="input"
                        type="number"
                        min={0}
                        step={0.1}
                        value={cue.end}
                        onChange={(event) =>
                          onEditCue(cue.id, { end: event.target.value })
                        }
                      />
                    </Field>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {cueBackendErrors.length > 0 && (
          <div className="workflow-step-issues" role="alert">
            {cueBackendErrors.map((message, index) => (
              <span key={index} className="workflow-field-error">
                {message}
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="presentation-subsection">
        <div className="presentation-subsection-head">
          <div>
            <span className="card-kicker">Callouts · saved as annotations</span>
            <h3>Element callouts</h3>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={onAddAnnotation}
          >
            <Icon name="plus" size={13} /> Add callout
          </button>
        </div>
        <p className="presentation-hint">
          A <strong>highlight</strong> spotlights the captured element; a{" "}
          <strong>callout</strong> is an explanatory label anchored beside that
          same captured target. Callouts use the existing annotation model and
          are placed relatively — no coordinates are invented. Start and
          optional end are scene-relative seconds; an empty end holds until the
          scene ends. Gap offset is added to the default 14 px label gap.
          {scene.selector.trim()
            ? <> Target selector: <span className="mono">{scene.selector}</span>.</>
            : " This scene has no captured target selector; the renderer uses its safe fallback position."}
        </p>
        {scene.annotations.length === 0 ? (
          <p className="presentation-hint">
            No callouts on this scene. Use <strong>Add callout</strong> to label
            part of the captured scene; callouts are optional and stay empty
            until you add one.
          </p>
        ) : (
          <ul className="presentation-item-list scroll-collection">
            {scene.annotations.map((annotation, index) => {
              const annotationId = `${id}-annotation-${annotation.id}`;
              const errors = annotationErrorsFor(annotation.id);
              return (
                <li key={annotation.id} className="presentation-item-card">
                  <div className="presentation-item-head">
                    <span className="mono muted">
                      Callout {String(index + 1).padStart(2, "0")}
                    </span>
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => onRemoveAnnotation(annotation.id)}
                      aria-label={`Remove callout ${index + 1}`}
                      title="Remove callout"
                    >
                      <Icon name="close" size={14} />
                    </button>
                  </div>
                  <Field
                    label="Callout text"
                    htmlFor={`${annotationId}-text`}
                    errors={errors.filter((message) =>
                      message.toLowerCase().includes("text"),
                    )}
                  >
                    <textarea
                      id={`${annotationId}-text`}
                      className="input workflow-textarea"
                      rows={2}
                      value={annotation.text}
                      onChange={(event) =>
                        onEditAnnotation(annotation.id, {
                          text: event.target.value,
                        })
                      }
                    />
                  </Field>
                  <div className="workflow-field-grid">
                    <Field
                      label="Placement"
                      htmlFor={`${annotationId}-placement`}
                      errors={errors.filter((message) =>
                        message.toLowerCase().includes("placement"),
                      )}
                    >
                      <select
                        id={`${annotationId}-placement`}
                        className="input workflow-select"
                        value={annotation.placement}
                        onChange={(event) =>
                          onEditAnnotation(annotation.id, {
                            placement: event.target.value,
                          })
                        }
                      >
                        {ANNOTATION_PLACEMENTS.map((placement) => (
                          <option key={placement} value={placement}>
                            {placement}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field
                      label="Gap offset (px)"
                      htmlFor={`${annotationId}-offset`}
                      help="Added to the default 14 px gap; negative values move the label closer."
                      errors={errors.filter((message) =>
                        message.toLowerCase().includes("offset"),
                      )}
                    >
                      <input
                        id={`${annotationId}-offset`}
                        className="input"
                        type="number"
                        step={1}
                        value={annotation.offset}
                        onChange={(event) =>
                          onEditAnnotation(annotation.id, {
                            offset: event.target.value,
                          })
                        }
                      />
                    </Field>
                    <Field
                      label="Start (s)"
                      htmlFor={`${annotationId}-start`}
                      errors={errors.filter(
                        (message) =>
                          message.toLowerCase().includes("start") &&
                          !message.toLowerCase().includes("end"),
                      )}
                    >
                      <input
                        id={`${annotationId}-start`}
                        className="input"
                        type="number"
                        min={0}
                        step={0.1}
                        value={annotation.start}
                        onChange={(event) =>
                          onEditAnnotation(annotation.id, {
                            start: event.target.value,
                          })
                        }
                      />
                    </Field>
                    <Field
                      label="End (s, optional)"
                      htmlFor={`${annotationId}-end`}
                      help="Leave empty to hold until the scene ends."
                      errors={errors.filter((message) =>
                        message.toLowerCase().includes("end"),
                      )}
                    >
                      <input
                        id={`${annotationId}-end`}
                        className="input"
                        type="number"
                        min={0}
                        step={0.1}
                        value={annotation.end}
                        onChange={(event) =>
                          onEditAnnotation(annotation.id, {
                            end: event.target.value,
                          })
                        }
                      />
                    </Field>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {annotationBackendErrors.length > 0 && (
          <div className="workflow-step-issues" role="alert">
            {annotationBackendErrors.map((message, index) => (
              <span key={index} className="workflow-field-error">
                {message}
              </span>
            ))}
          </div>
        )}
      </div>

      <p className="detail-foot">
        <Icon name="presentation" size={15} />
        Changes are written to the project file when you save. Assertions, observe
        selectors, narration, keyframe flags and other fields stay as saved.
        Callouts are stored in the workflow&apos;s existing annotations field.
      </p>
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* Project setting cards                                               */
/* ------------------------------------------------------------------ */

function CardEditor({
  kind,
  card,
  access,
  onChange,
}: {
  kind: "opening" | "closing";
  card: DraftCard;
  access: ProjectFieldAccess;
  onChange: (patch: Partial<DraftCard>, field?: ProjectField) => void;
}) {
  const prefix = kind;
  const label = kind === "opening" ? "Opening title card" : "Closing outro card";
  const idFor = (name: "eyebrow" | "title" | "subtitle" | "duration") =>
    fieldElementId(`${prefix}.${name}` as ProjectField);
  return (
    <>
      <div className="card-head">
        <div>
          <span className="card-kicker">{kind === "opening" ? "Opening" : "Closing"}</span>
          <h2>{label}</h2>
        </div>
      </div>
      <p className="presentation-note">
        {kind === "opening"
          ? "Shown before the walkthrough begins for the authored card duration."
          : "Shown after the final scene for the authored card duration."}
      </p>
      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label={label}
      >
        <Field
          label="Eyebrow"
          htmlFor={idFor("eyebrow")}
          help="Small overline above the title."
          errors={access.errors(`${prefix}.eyebrow` as ProjectField)}
          warning={access.warning(`${prefix}.eyebrow` as ProjectField)}
          info={access.info(`${prefix}.eyebrow` as ProjectField)}
        >
          <input
            id={idFor("eyebrow")}
            className="input"
            type="text"
            value={card.eyebrow}
            onChange={(event) =>
              onChange({ eyebrow: event.target.value }, `${prefix}.eyebrow` as ProjectField)
            }
            autoComplete="off"
          />
        </Field>
        <Field
          label="Title"
          htmlFor={idFor("title")}
          errors={access.errors(`${prefix}.title` as ProjectField)}
          warning={access.warning(`${prefix}.title` as ProjectField)}
          info={access.info(`${prefix}.title` as ProjectField)}
        >
          <input
            id={idFor("title")}
            className="input"
            type="text"
            value={card.title}
            onChange={(event) =>
              onChange({ title: event.target.value }, `${prefix}.title` as ProjectField)
            }
            autoComplete="off"
          />
        </Field>
        <Field
          label="Subtitle"
          htmlFor={idFor("subtitle")}
          errors={access.errors(`${prefix}.subtitle` as ProjectField)}
          warning={access.warning(`${prefix}.subtitle` as ProjectField)}
          info={access.info(`${prefix}.subtitle` as ProjectField)}
        >
          <textarea
            id={idFor("subtitle")}
            className="input workflow-textarea"
            rows={2}
            value={card.subtitle}
            onChange={(event) =>
              onChange(
                { subtitle: event.target.value },
                `${prefix}.subtitle` as ProjectField,
              )
            }
          />
        </Field>
        <div className="workflow-field-grid">
          <Field
            label="Duration (seconds)"
            htmlFor={idFor("duration")}
            help="Authored card length; valid range is 2 to 20 seconds."
            errors={access.errors(`${prefix}.duration` as ProjectField)}
            warning={access.warning(`${prefix}.duration` as ProjectField)}
            info={access.info(`${prefix}.duration` as ProjectField)}
          >
            <input
              id={idFor("duration")}
              className="input"
              type="number"
              min={2}
              max={20}
              step={0.5}
              value={card.duration}
              onChange={(event) =>
                onChange(
                  { duration: event.target.value },
                  `${prefix}.duration` as ProjectField,
                )
              }
            />
          </Field>
        </div>
      </form>
    </>
  );
}

function ColorField({
  field,
  label,
  value,
  description,
  access,
  onChange,
}: {
  field: ProjectField;
  label: string;
  value: string;
  description: string;
  access: ProjectFieldAccess;
  onChange: (value: string, field: ProjectField) => void;
}) {
  const id = fieldElementId(field);
  const valid = HEX_COLOR.test(value);
  return (
    <Field
      label={label}
      htmlFor={id}
      errors={access.errors(field)}
      warning={access.warning(field)}
      info={access.info(field)}
    >
      <div className="presentation-color-control">
        <span
          className="presentation-color-swatch"
          style={{ background: valid ? value : "transparent" }}
          aria-hidden="true"
        />
        <input
          type="color"
          className="presentation-color-picker"
          aria-label={`${label} color picker`}
          value={valid ? value.toLowerCase() : "#000000"}
          onChange={(event) => onChange(event.target.value, field)}
        />
        <input
          id={id}
          className="input mono"
          type="text"
          value={value}
          onChange={(event) => onChange(event.target.value, field)}
          placeholder="#40D6A4"
          autoComplete="off"
          spellCheck={false}
        />
      </div>
      <span className="field-help presentation-color-help">{description}</span>
    </Field>
  );
}

function BrandPreview({
  branding,
  eyebrow,
  title,
  subtitle,
}: {
  branding: DraftBranding;
  eyebrow: string;
  title: string;
  subtitle: string;
}) {
  const accentValid = HEX_COLOR.test(branding.accent);
  const backgroundValid = HEX_COLOR.test(branding.background);
  const foregroundValid = HEX_COLOR.test(branding.foreground);
  const accent = accentValid ? branding.accent : "#40D6A4";
  const background = backgroundValid ? branding.background : "#101C2B";
  const foreground = foregroundValid ? branding.foreground : "#FFFFFF";
  const contrast = contrastRatio(foreground, background);
  const safeFont = branding.font.replace(/["\\]/g, "").trim();
  const fontFamily = `"${safeFont || SYSTEM_DEFAULT_FONT}", "Segoe UI", sans-serif`;
  const lowContrast = contrast !== null && contrast < MIN_READABLE_CONTRAST;
  return (
    <div className="presentation-brand-preview">
      <div className="presentation-preview-head">
        <span className="card-kicker">Live preview</span>
        <span
          className={`presentation-preview-contrast${lowContrast ? " is-low" : ""}`}
        >
          {contrast !== null
            ? `${contrast.toFixed(2)}:1 contrast`
            : "Preview uses fallback colours"}
        </span>
      </div>
      <div
        className="presentation-preview-card"
        style={{ background, color: foreground, fontFamily }}
      >
        <div className="presentation-preview-brand-row">
          <span
            className="presentation-preview-mark"
            style={{ background: accent }}
            aria-hidden="true"
          >
            <span
              className="presentation-preview-check"
              style={{ borderColor: background }}
            />
          </span>
          <span className="presentation-preview-brand-name">
            {branding.name.trim() || "Brand name"}
          </span>
        </div>
        <div
          className="presentation-preview-rule"
          style={{ background: accent }}
        />
        <div
          className="presentation-preview-eyebrow"
          style={{ color: accent }}
        >
          {(eyebrow.trim() || "Opening").toUpperCase()}
        </div>
        <div className="presentation-preview-title">
          {title.trim() || "Opening title"}
        </div>
        <div className="presentation-preview-body">
          {subtitle.trim() ||
            "Body text uses the foreground colour on the background."}
        </div>
        <div
          className="presentation-preview-bar"
          style={{ background: accent }}
        />
      </div>
      {(!accentValid || !backgroundValid || !foregroundValid) && (
        <p className="field-help">
          Invalid colour values are shown with fallback colours until fixed.
        </p>
      )}
      {lowContrast && contrast !== null && (
        <p className="workflow-field-warning" role="status">
          <Icon name="alert" size={12} /> Low text contrast ({contrast.toFixed(2)}
          :1). Aim for at least {MIN_READABLE_CONTRAST}:1 between foreground and
          background so card and caption text stay readable.
        </p>
      )}
    </div>
  );
}

function BrandEditor({
  branding,
  sidecarRef,
  opening,
  access,
  onChange,
}: {
  branding: DraftBranding;
  sidecarRef: string | null;
  opening: DraftCard;
  access: ProjectFieldAccess;
  onChange: (patch: Partial<DraftBranding>, field?: ProjectField) => void;
}) {
  const [fontError, setFontError] = useState<string | null>(null);
  const [fontBusy, setFontBusy] = useState(false);
  const fontGate = useRef(new DialogRequestGate()).current;
  const selection = brandingFontSelection(branding);

  const chooseCustomFont = async () => {
    if (!fontGate.begin()) return;
    setFontBusy(true);
    setFontError(null);
    try {
      const picked = resolveDialogOutcome(await api.chooseFont());
      if (picked.kind === "cancelled") return;
      if (picked.kind === "failed") {
        setFontError(picked.message);
        return;
      }
      const stored = await api.uploadFont(picked.path);
      const patch: Partial<DraftBranding> = { fontFile: stored.font.path };
      if (!isSupportedFont(branding.font)) {
        patch.font = SYSTEM_DEFAULT_FONT;
      }
      onChange(patch, "branding.fontFile");
    } catch (error) {
      setFontError(errorMessage(error));
    } finally {
      fontGate.end();
      setFontBusy(false);
    }
  };

  const handleFontSelection = (value: string) => {
    setFontError(null);
    if (value === FONT_SELECTION_CUSTOM) {
      void chooseCustomFont();
      return;
    }
    if (value === FONT_SELECTION_LEGACY) return;
    if (value === FONT_SELECTION_SYSTEM) {
      onChange({ font: SYSTEM_DEFAULT_FONT, fontFile: "" }, "branding.font");
      return;
    }
    onChange({ font: value, fontFile: "" }, "branding.font");
  };

  const removeCustomFont = () => {
    setFontError(null);
    const patch: Partial<DraftBranding> = { fontFile: "" };
    if (!isSupportedFont(branding.font)) {
      patch.font = SYSTEM_DEFAULT_FONT;
    }
    onChange(patch, "branding.fontFile");
  };

  return (
    <>
      <div className="card-head">
        <div>
          <span className="card-kicker">Brand</span>
          <h2>Brand identity</h2>
        </div>
        <span className="chip">
          {sidecarRef !== null ? (
            <>
              <Icon name="presentation" size={12} /> branding.yaml
            </>
          ) : (
            "Inline"
          )}
        </span>
      </div>
      <p className="presentation-note">
        {sidecarRef !== null
          ? `Saved to ${sidecarRef}. The project YAML keeps its sidecar reference and is not changed.`
          : "Stored inline in the project document. These values are the colours and font the CLI renderer reads."}
      </p>
      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label="Brand identity"
      >
        <Field
          label="Brand name"
          htmlFor={fieldElementId("branding.name")}
          errors={access.errors("branding.name")}
          warning={access.warning("branding.name")}
          info={access.info("branding.name")}
        >
          <input
            id={fieldElementId("branding.name")}
            className="input"
            type="text"
            value={branding.name}
            onChange={(event) =>
              onChange({ name: event.target.value }, "branding.name")
            }
            autoComplete="off"
          />
        </Field>
        <ColorField
          field="branding.accent"
          label="Accent"
          value={branding.accent}
          description="Used for the card logo block, divider, eyebrow and bottom bar, chapter headings, and the capture pointer focus outline and click ripple."
          access={access}
          onChange={(value, field) => onChange({ accent: value }, field)}
        />
        <div className="workflow-field-grid">
          <ColorField
            field="branding.background"
            label="Background"
            value={branding.background}
            description="Used as the title-card canvas, the fade and letterbox fill around cards/video, and the callout box fill."
            access={access}
            onChange={(value, field) => onChange({ background: value }, field)}
          />
          <ColorField
            field="branding.foreground"
            label="Foreground"
            value={branding.foreground}
            description="Used for the card brand name, title and subtitle text, plus caption and callout text."
            access={access}
            onChange={(value, field) => onChange({ foreground: value }, field)}
          />
        </div>
        <BrandPreview
          branding={branding}
          eyebrow={opening.eyebrow}
          title={opening.title}
          subtitle={opening.subtitle}
        />
        <Field
          label="Font family"
          htmlFor={fieldElementId("branding.font")}
          help="Supported font families available to the renderer. System Default uses Arial."
          errors={access.errors("branding.font")}
          warning={access.warning("branding.font")}
          info={access.info("branding.font")}
        >
          <select
            id={fieldElementId("branding.font")}
            className="input workflow-select"
            value={selection}
            disabled={fontBusy}
            onChange={(event) => handleFontSelection(event.target.value)}
          >
            <option value={FONT_SELECTION_SYSTEM}>
              System Default ({SYSTEM_DEFAULT_FONT})
            </option>
            {SUPPORTED_FONT_FAMILIES.filter(
              (family) => family !== SYSTEM_DEFAULT_FONT,
            ).map((family) => (
              <option key={family} value={family}>
                {family}
              </option>
            ))}
            {selection === FONT_SELECTION_LEGACY && (
              <option value={FONT_SELECTION_LEGACY}>
                {branding.font} (not supported)
              </option>
            )}
            <option value={FONT_SELECTION_CUSTOM}>
              {branding.fontFile
                ? `Custom - ${fontFileDisplayName(branding.fontFile)}`
                : "Custom Font\u2026"}
            </option>
          </select>
        </Field>
        {fontError && (
          <span className="workflow-field-error" role="alert">{fontError}</span>
        )}
        {selection === FONT_SELECTION_CUSTOM && (
          <Field
            label="Custom font file"
            htmlFor={`${fieldElementId("branding.fontFile")}-choose`}
            help={`Save to use this file for opening and closing cards and text sizing. The live preview and ASS subtitles use the configured family (${branding.font}).`}
            errors={access.errors("branding.fontFile")}
            warning={access.warning("branding.fontFile")}
            info={access.info("branding.fontFile")}
          >
            <div className="presentation-font-control">
              {branding.fontFile.trim() !== "" ? (
                <div className="presentation-font-selected">
                  <span className="mono presentation-font-name">
                    {fontFileDisplayName(branding.fontFile)}
                  </span>
                  <span className="presentation-font-path mono">
                    {branding.fontFile}
                  </span>
                </div>
              ) : (
                <span className="field-help">
                  No font file selected yet. Choose a .ttf or .otf file.
                </span>
              )}
              <div className="presentation-font-actions">
                <button
                  id={`${fieldElementId("branding.fontFile")}-choose`}
                  type="button"
                  className="btn btn-small btn-ghost"
                  onClick={() => void chooseCustomFont()}
                  disabled={fontBusy}
                >
                  <Icon name="folder" size={14} />
                  {fontBusy
                    ? "Uploading…"
                    : branding.fontFile.trim() !== ""
                      ? "Replace font file"
                      : "Choose font file"}
                </button>
                {branding.fontFile.trim() !== "" && (
                  <button
                    type="button"
                    className="btn btn-small btn-ghost"
                    onClick={removeCustomFont}
                    disabled={fontBusy}
                  >
                    Remove custom font
                  </button>
                )}
              </div>
            </div>
          </Field>
        )}
      </form>
    </>
  );
}

function CameraMotionFields({
  visuals,
  access,
  onChange,
}: {
  visuals: DraftVisuals;
  access: ProjectFieldAccess;
  onChange: (patch: Partial<DraftVisuals>, field?: ProjectField) => void;
}) {
  return (
    <>
      <div className="card-head">
        <div>
          <span className="card-kicker">Camera &amp; motion</span>
          <h2>Framing and transitions</h2>
        </div>
      </div>
      <p className="presentation-note">
        Camera framing follows the captured target element. These settings shape
        that computed window and the motion between scenes; they do not invent a
        camera position or preview.
      </p>
      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label="Camera and motion settings"
      >
        <div className="workflow-field-grid">
          <Field
            label="Transition style"
            htmlFor={fieldElementId("visuals.transitionStyle")}
            help="Fade adds visual fades around cards and the body; Cut removes them."
            errors={access.errors("visuals.transitionStyle")}
            warning={access.warning("visuals.transitionStyle")}
            info={access.info("visuals.transitionStyle")}
          >
            <select
              id={fieldElementId("visuals.transitionStyle")}
              className="input workflow-select"
              value={visuals.transitionStyle}
              onChange={(event) =>
                onChange(
                  { transitionStyle: event.target.value },
                  "visuals.transitionStyle",
                )
              }
            >
              {TRANSITION_STYLES.map((style) => (
                <option key={style} value={style}>
                  {style}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Camera easing"
            htmlFor={fieldElementId("visuals.easing")}
            help="Curve used for camera zoom and focal-point ramps."
            errors={access.errors("visuals.easing")}
            warning={access.warning("visuals.easing")}
            info={access.info("visuals.easing")}
          >
            <select
              id={fieldElementId("visuals.easing")}
              className="input workflow-select"
              value={visuals.easing}
              onChange={(event) =>
                onChange({ easing: event.target.value }, "visuals.easing")
              }
            >
              {CAMERA_EASINGS.map((easing) => (
                <option key={easing} value={easing}>
                  {easing}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Default transition (s)"
            htmlFor={fieldElementId("visuals.transition")}
            help="Default fade and camera-ramp duration; used when a scene leaves its transition empty. 0.1 to 2 seconds."
            errors={access.errors("visuals.transition")}
            warning={access.warning("visuals.transition")}
            info={access.info("visuals.transition")}
          >
            <input
              id={fieldElementId("visuals.transition")}
              className="input"
              type="number"
              min={0.1}
              max={2}
              step={0.1}
              value={visuals.transition}
              onChange={(event) =>
                onChange({ transition: event.target.value }, "visuals.transition")
              }
            />
          </Field>
          <Field
            label="Camera margin"
            htmlFor={fieldElementId("visuals.cameraMargin")}
            help="Padding around the framed element, as a share of the smaller viewport dimension (0 to 0.4)."
            errors={access.errors("visuals.cameraMargin")}
            warning={access.warning("visuals.cameraMargin")}
            info={access.info("visuals.cameraMargin")}
          >
            <input
              id={fieldElementId("visuals.cameraMargin")}
              className="input"
              type="number"
              min={0}
              max={0.4}
              step={0.01}
              value={visuals.cameraMargin}
              onChange={(event) =>
                onChange({ cameraMargin: event.target.value }, "visuals.cameraMargin")
              }
            />
          </Field>
          <Field
            label="Minimum framing ratio"
            htmlFor={fieldElementId("visuals.cameraMinRatio")}
            help="Minimum framing width/height as a share of the viewport (0.1 to 1)."
            errors={access.errors("visuals.cameraMinRatio")}
            warning={access.warning("visuals.cameraMinRatio")}
            info={access.info("visuals.cameraMinRatio")}
          >
            <input
              id={fieldElementId("visuals.cameraMinRatio")}
              className="input"
              type="number"
              min={0.1}
              max={1}
              step={0.01}
              value={visuals.cameraMinRatio}
              onChange={(event) =>
                onChange(
                  { cameraMinRatio: event.target.value },
                  "visuals.cameraMinRatio",
                )
              }
            />
          </Field>
        </div>
      </form>
    </>
  );
}

function CaptionPointerFields({
  visuals,
  access,
  onChange,
}: {
  visuals: DraftVisuals;
  access: ProjectFieldAccess;
  onChange: (patch: Partial<DraftVisuals>, field?: ProjectField) => void;
}) {
  return (
    <>
      <div className="card-head">
        <div>
          <span className="card-kicker">Captions &amp; pointer</span>
          <h2>Caption layout and effects</h2>
        </div>
      </div>
      <p className="presentation-note">
        These toggles and timings control the in-page cursor, click ripple and
        focus highlight drawn during capture, plus caption line wrapping during
        render.
      </p>
      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label="Caption and pointer settings"
      >
        <div className="workflow-field-grid">
          <Field
            label="Maximum caption lines"
            htmlFor={fieldElementId("visuals.captionMaxLines")}
            help="Whole number from 1 to 4 used when captions are laid out."
            errors={access.errors("visuals.captionMaxLines")}
            warning={access.warning("visuals.captionMaxLines")}
            info={access.info("visuals.captionMaxLines")}
          >
            <input
              id={fieldElementId("visuals.captionMaxLines")}
              className="input"
              type="number"
              min={1}
              max={4}
              step={1}
              value={visuals.captionMaxLines}
              onChange={(event) =>
                onChange(
                  { captionMaxLines: event.target.value },
                  "visuals.captionMaxLines",
                )
              }
            />
          </Field>
          <Field
            label="Cursor duration (s)"
            htmlFor={fieldElementId("visuals.cursorDuration")}
            help="Pointer travel time; capture also waits this long before acting (0.1 to 3 seconds)."
            errors={access.errors("visuals.cursorDuration")}
            warning={access.warning("visuals.cursorDuration")}
            info={access.info("visuals.cursorDuration")}
          >
            <input
              id={fieldElementId("visuals.cursorDuration")}
              className="input"
              type="number"
              min={0.1}
              max={3}
              step={0.05}
              value={visuals.cursorDuration}
              onChange={(event) =>
                onChange(
                  { cursorDuration: event.target.value },
                  "visuals.cursorDuration",
                )
              }
            />
          </Field>
        </div>
        <div className="workflow-toggles">
          <label className="workflow-toggle">
            <input
              type="checkbox"
              checked={visuals.cursor}
              onChange={(event) => onChange({ cursor: event.target.checked })}
            />
            <span>
              <strong>Animated cursor</strong>
              <small>Draw the simulated pointer overlay while capturing.</small>
            </span>
          </label>
          <label className="workflow-toggle">
            <input
              type="checkbox"
              checked={visuals.clickIndicator}
              onChange={(event) =>
                onChange({ clickIndicator: event.target.checked })
              }
            />
            <span>
              <strong>Click ripple</strong>
              <small>Show a ripple when pointer actions click, type or select.</small>
            </span>
          </label>
          <label className="workflow-toggle">
            <input
              type="checkbox"
              checked={visuals.highlight}
              onChange={(event) => onChange({ highlight: event.target.checked })}
            />
            <span>
              <strong>Highlight targets</strong>
              <small>
                Allow the per-scene focus outline around captured targets.
              </small>
            </span>
          </label>
        </div>
      </form>
    </>
  );
}

function AudioFields({
  audio,
  hasBackground,
  access,
  onChange,
}: {
  audio: DraftAudio;
  hasBackground: boolean;
  access: ProjectFieldAccess;
  onChange: (patch: Partial<DraftAudio>, field?: ProjectField) => void;
}) {
  return (
    <>
      <div className="card-head">
        <div>
          <span className="card-kicker">Audio mix</span>
          <h2>Playback levels</h2>
        </div>
      </div>
      <p className="presentation-note">
        {hasBackground
          ? "Background audio is configured. Its file path is preserved and not edited here."
          : "No background audio is configured in the project file."}
      </p>
      <form
        className="workflow-form"
        onSubmit={(event) => event.preventDefault()}
        aria-label="Audio mix settings"
      >
        <div className="workflow-field-grid">
          <Field
            label="Background volume"
            htmlFor={fieldElementId("audio.backgroundVolume")}
            help="0 to 1 gain for the background track."
            errors={access.errors("audio.backgroundVolume")}
            warning={access.warning("audio.backgroundVolume")}
            info={access.info("audio.backgroundVolume")}
          >
            <input
              id={fieldElementId("audio.backgroundVolume")}
              className="input"
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={audio.backgroundVolume}
              onChange={(event) =>
                onChange(
                  { backgroundVolume: event.target.value },
                  "audio.backgroundVolume",
                )
              }
            />
          </Field>
          <Field
            label="Narration volume"
            htmlFor={fieldElementId("audio.narrationVolume")}
            help="0 to 1 gain for narrated clips."
            errors={access.errors("audio.narrationVolume")}
            warning={access.warning("audio.narrationVolume")}
            info={access.info("audio.narrationVolume")}
          >
            <input
              id={fieldElementId("audio.narrationVolume")}
              className="input"
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={audio.narrationVolume}
              onChange={(event) =>
                onChange(
                  { narrationVolume: event.target.value },
                  "audio.narrationVolume",
                )
              }
            />
          </Field>
        </div>
      </form>
    </>
  );
}
