import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, errorMessage } from "../api";
import type {
  EngineInfo,
  NarrationReview,
  NarrationScriptPayload,
  NarrationScriptState,
  NarrationSegment,
  NarrationSynthesisStatus,
  RenderPreflight,
  SapiVoice,
  TtsConfig,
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
  SAPI5_DEFAULT_RATE_WPM,
  SAPI5_DEFAULT_VOLUME,
  updateSegmentText,
  type BackendIssue,
} from "./narrationDraft";
import { ConfirmDialog } from "./ConfirmDialog";
import { EditorActionBar } from "./EditorActionBar";
import { editorSaveDisabledReason, editorStatus } from "./editorChrome";
import { useInspectorScroll } from "./useInspectorScroll";
import { revealCollectionItem } from "./collectionScroll";

import {
  approvalActionEnabled,
  approvalActionHint,
  approvalBannerIcon,
  approvalBannerKind,
  approvalBannerText,
  approvalButtonLabel,
  approvalChip,
  approvalClearNote,
  approvalTone,
  freshnessChipClass,
  freshnessLabel,
  synthesisActionEnabled,
  synthesisActionHint,
  synthesisActionLabel,
  synthesisJobPresentation,
  synthesisOverall,
  ttsEngineLabel,
  computeOverviewReadiness,
} from "./narrationApprovalPresentation";

function approvalBannerBody(review: NarrationReview | null): ReactNode {
  const text = approvalBannerText(review);
  return (
    <>
      <strong>{text.heading}</strong>
      <span>{text.body}</span>
    </>
  );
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


/** Editable TTS draft. All engine fields are retained in memory so switching
 * engines and back preserves each engine's values; only the selected
 * engine's fields are sent on save (see {@link ttsSavePayload}). */
interface TtsDraft {
  engine: "sapi" | "sherpa" | "provider";
  provider_spec: string | null;
  voice: string | null;
  model_dir: string | null;
  speaker_id: number | null;
  lexicon: string[] | null;
  options: Record<string, unknown>;
}

function ttsDraftFromConfig(tts: TtsConfig | null | undefined): TtsDraft {
  if (!tts) {
    return {
      engine: "sapi",
      provider_spec: null,
      voice: null,
      model_dir: null,
      speaker_id: null,
      lexicon: null,
      options: {},
    };
  }
  return {
    engine: tts.engine,
    provider_spec: tts.provider_spec ?? null,
    voice: tts.voice ?? null,
    model_dir: tts.model_dir ?? null,
    speaker_id: tts.speaker_id ?? null,
    lexicon: tts.lexicon ? [...tts.lexicon] : null,
    options: { ...(tts.options ?? {}) },
  };
}

/** Build the save/validate payload carrying only the selected engine's fields. */
function ttsSavePayload(draft: TtsDraft): Record<string, unknown> {
  if (draft.engine === "sapi") {
    return { engine: "sapi", voice: draft.voice ?? null, options: draft.options };
  }
  if (draft.engine === "sherpa") {
    return {
      engine: "sherpa",
      model_dir: draft.model_dir ?? null,
      speaker_id: draft.speaker_id ?? null,
      lexicon: draft.lexicon ? [...draft.lexicon] : null,
      options: {},
    };
  }
  return {
    engine: "provider",
    provider_spec: draft.provider_spec ?? null,
    voice: draft.voice ?? null,
    options: draft.options,
  };
}

interface Props {
  projectName: string;
  stepCount: number;
  workflow: WorkflowStep[];
  /** Notify the host when the editor holds unsaved script work. */
  onDirtyChange?: (dirty: boolean) => void;
  /** Notify the host after a confirmed save. */
  onSaved?: () => void;
  /** Existing state-driven workspace navigation (Export Workspace). */
  onNavigate?: (section: "export") => void;
}

export function NarrationStudio({
  projectName,
  stepCount,
  workflow,
  onDirtyChange,
  onSaved,
  onNavigate,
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

  // TTS engine configuration state.
  const [ttsState, setTtsState] = useState<{
    tts: TtsConfig | null;
    settings_sha256: string | null;
    documentSha256: string | null;
  } | null>(null);
  const [ttsLoading, setTtsLoading] = useState(true);
  const [ttsError, setTtsError] = useState<string | null>(null);
  const [ttsSaved, setTtsSaved] = useState(false);
  const [engines, setEngines] = useState<EngineInfo[] | null>(null);
  const [voices, setVoices] = useState<SapiVoice[] | null>(null);
  const [voicesError, setVoicesError] = useState<string | null>(null);
  const [draftTts, setDraftTts] = useState<TtsDraft | null>(null);
  const [ttsSaving, setTtsSaving] = useState(false);

  // Approval lifecycle state.
  const [approving, setApproving] = useState(false);
  const [approvalError, setApprovalError] = useState<string | null>(null);

  // Synthesis lifecycle state (GUI-06.3.3).
  const [synthesisState, setSynthesisState] = useState<NarrationSynthesisStatus | null>(null);
  const [synthesisError, setSynthesisError] = useState<string | null>(null);
  const [synthesisStarting, setSynthesisStarting] = useState(false);

  // Authoritative export readiness (used to explain Proceed to Export state).
  const [exportPreflight, setExportPreflight] = useState<RenderPreflight | null>(null);
  const [exportPreflightError, setExportPreflightError] = useState<string | null>(null);

  const scriptSectionRef = useRef<HTMLElement | null>(null);
  const configurationSectionRef = useRef<HTMLElement | null>(null);

  // Discard any stale approval-result snapshot whenever authoritative state
  // refreshes so presentation always follows the backend.
  const clearApprovalResult = useCallback(() => {
    setApprovalError(null);
  }, []);

  const hasTtsDraft = draftTts !== null && ttsState !== null
    ? JSON.stringify(ttsSavePayload(draftTts)) !==
      JSON.stringify(ttsSavePayload(ttsDraftFromConfig(ttsState.tts)))
    : draftTts !== null;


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
    // A refreshed authoritative state supersedes any previous approval
    // result snapshot; the card must re-derive presentation from the
    // backend state, never from an outdated success message.
    clearApprovalResult();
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

  // Load the current TTS configuration from the backend.
  const loadTtsConfig = useCallback(async (options?: { preserveDraft?: boolean }) => {
    setTtsLoading(true);
    setTtsError(null);
    try {
      const result = await api.narrationTts();
      setTtsState({
        tts: result.tts ?? null,
        settings_sha256: result.settings_sha256 ?? null,
        documentSha256: result.documentSha256 ?? null,
      });
      if (!options?.preserveDraft) {
        setDraftTts(ttsDraftFromConfig(result.tts ?? null));
      }
    } catch (error) {
      setTtsError(errorMessage(error));
    } finally {
      setTtsLoading(false);
    }
  }, []);

  // Load available TTS engines with availability diagnostics.
  const loadEngines = useCallback(async () => {
    try {
      const result = await api.narrationEngines();
      setEngines(result.engines);
    } catch (error) {
      setTtsError(errorMessage(error));
    }
  }, []);

  // Load SAPI5 voices when SAPI5 is the selected engine.
  const loadVoices = useCallback(async () => {
    if (!engines) return;
    const sapi = engines.find((e) => e.engine === "sapi");
    if (!sapi?.available) {
      setVoices([]);
      setVoicesError(
        sapi?.diagnostic ?? "SAPI5 is not available on this system.",
      );
      return;
    }
    try {
      const result = await api.narrationVoices();
      setVoices(result.voices);
      setVoicesError(result.error ?? null);
    } catch (error) {
      setVoices([]);
      setVoicesError(errorMessage(error));
    }
  }, [engines]);

  // Switch the selected engine. Per-engine values are kept in the draft so
  // switching away and back restores them; only the selected engine's fields
  // are sent on save (see ttsSavePayload).
  const handleEngineChange = useCallback((engine: "sapi" | "sherpa" | "provider") => {
    setDraftTts((previous) => {
      if (!previous) return previous;
      return { ...previous, engine };
    });
    setTtsSaved(false);
  }, []);

  // Update a draft TTS field.
  const setTtsField = useCallback(<K extends keyof TtsDraft>(
    field: K,
    value: TtsDraft[K],
  ) => {
    setDraftTts((previous) => {
      if (!previous) return previous;
      return { ...previous, [field]: value };
    });
    setTtsSaved(false);
  }, []);

  // Save the current draft TTS configuration.
  const handleSaveTts = useCallback(async () => {
    if (!draftTts || ttsSaving) return;
    setTtsSaving(true);
    setTtsError(null);
    try {
      const result = await api.narrationSaveTts(
        ttsSavePayload(draftTts),
        ttsState?.documentSha256 ?? null,
      );
      setTtsState({
        tts: result.tts ?? null,
        settings_sha256: result.settings_sha256 ?? null,
        documentSha256: result.documentSha256 ?? null,
      });
      const saved = ttsDraftFromConfig(result.tts ?? null);
      // Reflect the normalized saved values for the selected engine while
      // preserving in-memory drafts for the other engines.
      setDraftTts((previous) => {
        if (!previous) return saved;
        const merged: TtsDraft = { ...previous, engine: saved.engine };
        if (saved.engine === "sapi") {
          merged.voice = saved.voice;
          merged.options = saved.options;
        } else if (saved.engine === "sherpa") {
          merged.model_dir = saved.model_dir;
          merged.speaker_id = saved.speaker_id;
          merged.lexicon = saved.lexicon;
          merged.options = saved.options;
        } else {
          merged.provider_spec = saved.provider_spec;
          merged.voice = saved.voice;
          merged.options = saved.options;
        }
        return merged;
      });
      setTtsSaved(true);
    } catch (error) {
      setTtsError(errorMessage(error));
    } finally {
      setTtsSaving(false);
    }
  }, [draftTts, ttsSaving, ttsState?.documentSha256]);

  // Revert the draft to the last saved configuration.
  const handleRevertTts = useCallback(() => {
    if (!ttsState) return;
    setDraftTts(ttsDraftFromConfig(ttsState.tts));
    setTtsError(null);
    setTtsSaved(false);
  }, [ttsState]);

  // Approve the saved narration script with the saved TTS configuration.
  // The backend owns the approval decision; the frontend only triggers it and
  // reports the authoritative result refreshed from the backend.
  const handleApprove = useCallback(async () => {
    if (!script || approving) return;
    setApproving(true);
    setApprovalError(null);
    try {
      await api.narrationApprove();
      // Refresh the authoritative approval state from the backend; the card
      // re-derives its presentation from the refreshed state only.
      await reloadLatest();
    } catch (error) {
      const classified = classifyNarrationError(error);
      setApprovalError(classified.message);
      if (classified.issues.length > 0) {
        setBackendIssues(classified.issues);
      }
    } finally {
      setApproving(false);
    }
  }, [script, approving, reloadLatest]);

  // --- Synthesis (GUI-06.3.3) -------------------------------------------
  const loadSynthesis = useCallback(async () => {
    try {
      const status = await api.narrationSynthesis();
      setSynthesisState(status);
    } catch (error) {
      setSynthesisError(errorMessage(error));
    }
  }, []);

  const loadExportPreflight = useCallback(async () => {
    try {
      const result = await api.renderPreflight();
      setExportPreflight(result.preflight);
      setExportPreflightError(null);
    } catch (error) {
      setExportPreflight(null);
      setExportPreflightError(errorMessage(error));
    }
  }, []);

  useEffect(() => {
    void loadSynthesis();
  }, [loadSynthesis]);

  const synthesisJob = synthesisState?.job ?? null;
  const synthesizing =
    synthesisStarting ||
    synthesisJob?.state === "pending" ||
    synthesisJob?.state === "running";

  // Poll only while an actual backend job is active; no fabricated progress.
  useEffect(() => {
    if (!synthesizing || synthesisStarting) return;
    const timer = window.setInterval(() => {
      void loadSynthesis();
    }, 1000);
    return () => window.clearInterval(timer);
  }, [synthesizing, synthesisStarting, loadSynthesis]);

  // Refresh the audio read model whenever the saved script or the saved
  // synthesis configuration changes, so freshness is always authoritative.
  useEffect(() => {
    void loadSynthesis();
  }, [loadSynthesis, state?.scriptSha256, ttsState?.documentSha256]);

  // Refresh authoritative export readiness whenever the saved narration inputs
  // change, so the Proceed to Export explanation reflects real preflight state.
  useEffect(() => {
    void loadExportPreflight();
  }, [loadExportPreflight, state?.scriptSha256, ttsState?.documentSha256]);

  // When a job reaches a terminal state, refresh the narration review too
  // (project narration paths may have been updated atomically by synthesis).
  const observedJobState = synthesisJob?.state ?? null;
  const observedJobId = synthesisJob?.id ?? null;
  useEffect(() => {
    if (
      observedJobState === "succeeded" ||
      observedJobState === "failed" ||
      observedJobState === "cancelled"
    ) {
      void reloadLatest();
      // Synthesis updates workflow.yaml atomically (narration paths); refresh
      // the TTS configuration/document token so later saves stay current,
      // preserving any unsaved TTS draft the user still has in the form.
      void loadTtsConfig({ preserveDraft: true });
      void loadExportPreflight();
      onSaved?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [observedJobId, observedJobState]);

  const handleSynthesize = useCallback(async () => {
    if (!script || synthesizing || hasTtsDraft) return;
    setSynthesisStarting(true);
    setSynthesisError(null);
    try {
      const started = await api.narrationSynthesize();
      setSynthesisState((previous) => ({
        job: started.job,
        result: previous?.result ?? null,
        audio:
          previous?.audio ?? {
            scriptAvailable: false,
            approval: { state: "not_approved", reasons: [] },
            blockers: [],
            tts: null,
            settingsSha256: null,
            engineAvailable: false,
            engineDiagnostic: null,
            canSynthesize: false,
            readyReasons: [],
            manifestError: null,
            segments: [],
          },
      }));
      await loadSynthesis();
    } catch (error) {
      setSynthesisError(errorMessage(error));
      await loadSynthesis();
    } finally {
      setSynthesisStarting(false);
    }
  }, [script, synthesizing, hasTtsDraft, loadSynthesis]);

  // Load SAPI5 voices when SAPI5 is the selected engine and available.
  useEffect(() => {
    if (!engines?.some((e) => e.engine === "sapi" && e.available)) return;
    void loadVoices();
  }, [engines, loadVoices]);

  // Load TTS configuration and available engines when the workspace mounts.
  useEffect(() => {
    void loadTtsConfig();
    void loadEngines();
  }, [loadTtsConfig, loadEngines]);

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

  const focusScriptSection = useCallback(() => {
    if (script) {
      const target =
        script.segments.find((segment) => segment.review_state === "needs_review") ??
        script.segments.find((segment) => segment.review_state !== "omitted") ??
        script.segments[0];
      if (target) {
        setSelectedId(target.id);
        requestInspectorScroll();
      }
    }
    window.requestAnimationFrame(() => {
      scriptSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }, [script, requestInspectorScroll]);

  const focusConfigurationSection = useCallback(() => {
    window.requestAnimationFrame(() => {
      configurationSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }, []);

  const openExportSection = useCallback(() => {
    onNavigate?.("export");
  }, [onNavigate]);

  const scriptFileLabel = state?.scriptPath ?? "narration/script.yaml";
  const reviewSummary = review?.summary ?? null;
  const blockers = review?.blockers ?? [];
  const mappingErrors = review?.validation_errors ?? [];
  const synthesisSummary = synthesisOverall(synthesisState?.audio ?? null);

  // Overview & Readiness computed state (GUI-06.3.3 Part A).
  const overviewReadiness = computeOverviewReadiness({
    stepCount,
    script,
    review,
    blockers,
    synthesisState,
    synthesizing,
    hasUnsavedScript,
    hasUnsavedConfiguration: hasTtsDraft,
    actions: {
      editScript: focusScriptSection,
      configureEngine: focusConfigurationSection,
      approve: () => void handleApprove(),
      synthesize: () => void handleSynthesize(),
      openExport: openExportSection,
    },
    exportPreflight,
    exportPreflightError,
  });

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
            Shape the spoken track for <strong>{projectName}</strong>. Draft and
            edit one script segment per workflow step, approve the saved script,
            configure the narration engine and synthesize audio. Playback and
            audio management are not part of this workspace yet.
          </p>
        </div>
      </div>

      <section
        id="narration-overview"
        className="card narration-card narration-section"
        aria-labelledby="narration-overview-title"
      >
        <div className="card-head">
          <div>
            <span className="card-kicker">Overview</span>
            <h2 id="narration-overview-title">Overview &amp; Readiness</h2>
          </div>
        </div>

        <div className="narration-overview-summary" aria-label="Narration project counts">
          <span className="narration-count-chip">
            <strong>{overviewReadiness.workflowStepCount}</strong>{" "}
            workflow {overviewReadiness.workflowStepCount === 1 ? "step" : "steps"}
          </span>
          <span className="narration-count-chip">
            <strong>{overviewReadiness.segmentCount}</strong> script{" "}
            {overviewReadiness.segmentCount === 1 ? "segment" : "segments"}
          </span>
          <span className="narration-count-chip narration-count-ok">
            <strong>{overviewReadiness.readyCount}</strong> ready to approve
          </span>
          <span className="narration-count-chip">
            <strong>{overviewReadiness.omittedCount}</strong> omitted
          </span>
          {overviewReadiness.needsReviewCount > 0 && (
            <span className="chip chip-warn">
              {overviewReadiness.needsReviewCount} needs review
            </span>
          )}
          {script && !overviewReadiness.mappingValid && (
            <span className="chip chip-error">Mapping incomplete</span>
          )}
        </div>

        <div className="narration-readiness-groups">
          {(
            [
              ["Configuration", overviewReadiness.configuration],
              ["Approval", overviewReadiness.approval],
              ["Audio", overviewReadiness.audio],
            ] as const
          ).map(([label, group]) => (
            <div key={label} className="narration-readiness-group">
              <span className="narration-readiness-group-label">{label}</span>
              <span className={`chip ${group.tone}`}>{group.status}</span>
              <span className="narration-readiness-group-detail">{group.detail}</span>
            </div>
          ))}
        </div>

        {overviewReadiness.nextAction && (
          <div className="narration-overview-next-action">
            <div className="narration-overview-next-action-row">
              <span className="narration-overview-next-label">Next step</span>
              <button
                type="button"
                className="btn btn-primary"
                onClick={overviewReadiness.nextAction.onClick}
                disabled={overviewReadiness.nextAction.disabled}
              >
                <Icon name={overviewReadiness.nextAction.icon} size={16} />
                {overviewReadiness.nextAction.label}
              </button>
            </div>
            <p className="narration-overview-next-action-hint">
              {overviewReadiness.nextAction.hint}
            </p>
          </div>
        )}
      </section>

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

      <section
        ref={scriptSectionRef}
        id="narration-script-approval"
        className="card narration-card narration-section"
        aria-labelledby="narration-script-title"
      >
        <div className="card-head">
          <div>
            <span className="card-kicker">Script &amp; approval</span>
            <h2 id="narration-script-title">Narration Script &amp; Approval</h2>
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
                {mappingErrors.length === 0 && (
                  <p className="narration-review-clear">
                    The current review reports no workflow mapping errors.
                    Approval status and blockers are shown below.
                  </p>
                )}
              </section>
            )}

            {script && state?.scriptSha256 && (
              <section
                className="narration-approval-block"
                aria-labelledby="narration-approval-title"
              >
                <div className="narration-review-head">
                  <div>
                    <span className="card-kicker">Approval</span>
                    <h3 id="narration-approval-title">Narration approval</h3>
                  </div>
                  <span
                    className={`chip ${approving ? "chip-warn" : approvalTone(review)}`}
                  >
                    {approving ? "Approving…" : approvalChip(review)}
                  </span>
                </div>

                {approvalError && (
                  <div className="alert alert-error" role="alert">
                    <Icon name="alert" size={16} />
                    <div className="alert-body">{approvalError}</div>
                  </div>
                )}

                {review && !approving && (
                  <div
                    className={`alert ${approvalBannerKind(review)}`}
                    role="status"
                  >
                    <Icon name={approvalBannerIcon(review)} size={16} />
                    <div className="alert-body">
                      {approvalBannerBody(review)}
                    </div>
                  </div>
                )}

                <div className="narration-approval-status">
                  <p className="narration-purpose narration-approval-purpose">
                    Approval accepts the saved narration text and its workflow
                    mapping. Voice, speech rate, volume and model settings decide
                    how approved text is spoken — they can change later without
                    re-approving, and audio made with the old settings simply
                    becomes stale.
                  </p>
                </div>

                {review && (
                  <>
                    <p className="narration-approval-omitted" role="status">
                      {review.summary.omitted > 0 ? (
                        <>
                          <strong>
                            {review.summary.omitted} omitted segment
                            {review.summary.omitted === 1 ? "" : "s"}
                          </strong>{" "}
                          {review.summary.omitted === 1 ? "is" : "are"} intentional,
                          excluded from synthesis and not an approval blocker.
                        </>
                      ) : (
                        "No segments are omitted from narration."
                      )}
                    </p>

                    {review.blockers.length > 0 ? (
                      <div className="narration-review-block narration-approval-blockers">
                        <strong>What&apos;s preventing approval</strong>
                        <ul>
                          {review.blockers.map((blocker) => (
                            <li key={blocker}>{blocker}</li>
                          ))}
                        </ul>
                        <p className="narration-blocker-help">
                          Resolve each blocker above, then approve. Omitted
                          segments are intentional and are not approval blockers.
                        </p>
                      </div>
                    ) : (
                      <p className="narration-approval-clear" role="status">
                        <strong>No blockers.</strong> {approvalClearNote(review)}
                      </p>
                    )}

                    <div className="narration-approval-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => void handleApprove()}
                        disabled={!approvalActionEnabled(review, hasUnsavedScript, approving)}
                      >
                        {approving
                          ? "Approving…"
                          : approvalButtonLabel(review)}
                      </button>
                      <p className="narration-approval-action-hint" role="status">
                        {approvalActionHint(review, hasUnsavedScript)}
                      </p>
                    </div>
                  </>
                )}
              </section>
            )}
          </section>

      <section
        ref={configurationSectionRef}
        id="narration-configuration"
        className="card narration-card narration-section"
        aria-labelledby="narration-configuration-title"
      >
        <div className="card-head">
          <div>
            <span className="card-kicker">Configuration &amp; synthesis</span>
            <h2 id="narration-configuration-title">
              Narration Configuration &amp; Synthesis
            </h2>
          </div>
        </div>
        <div className="narration-config-synthesis-layout">
          <div className="narration-config-pane">
            <div className="narration-subhead">
              <div>
                <span className="card-kicker">Configuration</span>
                <h3 id="narration-config-title">Engine configuration</h3>
              </div>
              <span className={`chip ${
                ttsSaving ? "chip-warn" : ttsError ? "chip-error" : hasTtsDraft ? "chip-warn" : "chip-accent"
              }`}>
                {ttsSaving ? "Saving…" : ttsError ? "Save failed" : hasTtsDraft ? "Unsaved" : "Configured"}
              </span>
            </div>

            {ttsError && (
              <div className="alert alert-error" role="alert">
                <Icon name="alert" size={16} />
                <div className="alert-body">{ttsError}</div>
              </div>
            )}

            {ttsLoading && !ttsState && (
              <p className="narration-purpose">Loading engine configuration…</p>
            )}

            {!ttsLoading && ttsState && engines && (
              <>
                <p className="narration-purpose">
                  Choose the narration engine and its settings. Saving applies
                  these settings to future synthesis; approval of unchanged
                  script content stays valid, while previously generated audio
                  becomes stale.
                </p>

                {/* Engine selection */}
                <div className="narration-config-group">
                  <h3 className="narration-config-group-title">Engine</h3>
                  <p className="narration-config-hint">
                    SAPI5 is the built-in Windows voice engine. Kokoro runs
                    entirely on this computer with a model you supply.
                  </p>
                  <div className="narration-config-field">
                  <label>Engine</label>
                  <div className="narration-engine-select">
                    {engines.map((engine) => {
                      const selected = draftTts?.engine === engine.engine;
                      return (
                        <button
                          key={engine.engine}
                          type="button"
                          className={`engine-chip ${
                            selected ? "is-selected" : ""
                          } ${!engine.available ? "is-disabled" : ""}`}
                          onClick={() => void handleEngineChange(engine.engine)}
                          disabled={!engine.available}
                          title={!engine.available ? engine.diagnostic ?? undefined : undefined}
                        >
                          <span className="engine-name">
                            {engine.engine === "sapi" ? "SAPI5" :
                            engine.engine === "sherpa" ? "Kokoro (sherpa)" : "Provider"}
                          </span>
                          {!engine.available && (
                            <span className="engine-unavailable">unavailable</span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                  {(() => {
                    const selected = engines.find(
                      (e) => e.engine === (draftTts?.engine ?? "sapi"),
                    );
                    if (!selected) {
                      return (
                        <p className="narration-config-hint narration-config-hint-warn" role="status">
                          The selected engine is not available on this system.
                        </p>
                      );
                    }
                    if (!selected.available) {
                      return (
                        <p className="narration-config-hint narration-config-hint-warn" role="status">
                          {selected.diagnostic}
                          {selected.install_hint ? ` ${selected.install_hint}` : ""}
                        </p>
                      );
                    }
                    return null;
                  })()}
                  </div>
                </div>

                {/* SAPI5-specific fields */}
                {draftTts?.engine === "sapi" && (
                  <div className="narration-config-group">
                    <h3 className="narration-config-group-title">Voice</h3>
                    <div className="narration-config-field">
                      <label htmlFor="narration-sapi-voice">Voice</label>
                      <select
                        id="narration-sapi-voice"
                        className="input narration-config-select"
                        value={draftTts?.voice ?? ""}
                        disabled={voices === null}
                        onChange={(event) =>
                          setTtsField("voice", event.target.value || null)
                        }
                      >
                        <option value="">
                          {voices === null
                            ? "Loading voices…"
                            : "Select a voice"}
                        </option>
                        {draftTts?.voice &&
                          !(voices ?? []).some(
                            (voice) => voice.value === draftTts.voice,
                          ) && (
                            <option value={draftTts.voice}>
                              {draftTts.voice} (saved)
                            </option>
                          )}
                        {(voices ?? []).map((voice, index) => {
                          const meta = [
                            voice.gender,
                            voice.languages.join(", "),
                          ]
                            .filter(Boolean)
                            .join(" · ");
                          return (
                            <option
                              key={`${voice.value}-${index}`}
                              value={voice.value}
                            >
                              {voice.name}
                              {meta ? ` (${meta})` : ""}
                            </option>
                          );
                        })}
                      </select>
                      {voicesError && (
                        <span
                          className="narration-config-hint narration-config-hint-warn"
                          role="alert"
                        >
                          {voicesError}
                        </span>
                      )}
                      {voices !== null && voices.length === 0 && !voicesError && (
                        <span className="narration-config-hint narration-config-hint-warn" role="status">
                          No SAPI5 voices are installed on this computer.
                        </span>
                      )}
                      {!draftTts?.voice && !voicesError && (
                        <span className="narration-config-hint">
                          SAPI5 requires an explicit voice identity.
                        </span>
                      )}
                    </div>

                    <div className="narration-config-grid-2">
                    <div className="narration-config-field">
                      <label htmlFor="narration-sapi-rate">Rate (WPM)</label>
                      <input
                        id="narration-sapi-rate"
                        className="input"
                        type="number"
                        min="0"
                        max="500"
                        value={
                          draftTts?.options.rate != null
                            ? String(draftTts.options.rate)
                            : String(SAPI5_DEFAULT_RATE_WPM)
                        }
                        onChange={(event) => {
                          const options = { ...draftTts.options };
                          if (event.target.value === "") {
                            delete options.rate;
                          } else {
                            options.rate = parseInt(event.target.value, 10);
                          }
                          setTtsField("options", options);
                        }}
                      />
                      <span className="narration-config-hint">
                        {`${draftTts?.options.rate != null ? "Set to" : "Provider default"} ${draftTts?.options.rate != null ? draftTts.options.rate : SAPI5_DEFAULT_RATE_WPM} words per minute (0 to 500).`}
                      </span>
                    </div>

                    <div className="narration-config-field">
                      <label htmlFor="narration-sapi-volume">Volume</label>
                      <input
                        id="narration-sapi-volume"
                        className="input"
                        type="number"
                        min="0"
                        max="1"
                        step="0.1"
                        value={
                          draftTts?.options.volume != null
                            ? String(draftTts.options.volume)
                            : String(SAPI5_DEFAULT_VOLUME)
                        }
                        onChange={(event) => {
                          const options = { ...draftTts.options };
                          if (event.target.value === "") {
                            delete options.volume;
                          } else {
                            options.volume = parseFloat(event.target.value);
                          }
                          setTtsField("options", options);
                        }}
                      />
                      <span className="narration-config-hint">
                        {`${draftTts?.options.volume != null ? "Set to" : "Provider default"} ${draftTts?.options.volume != null ? draftTts.options.volume : SAPI5_DEFAULT_VOLUME} (0 to 1 gain).`}
                      </span>
                    </div>
                    </div>
                  </div>
                )}

                {/* Sherpa/Kokoro-specific fields */}
                {draftTts?.engine === "sherpa" && (
                  <div className="narration-config-group">
                    <h3 className="narration-config-group-title">
                      Model configuration
                    </h3>
                    <p className="narration-config-hint">
                      Kokoro runs locally with models you supply — nothing is
                      downloaded automatically. See the Kokoro setup guide
                      (docs/guides/KOKORO_SETUP.md).
                    </p>
                    <div className="narration-config-field">
                      <label htmlFor="narration-sherpa-model-dir">Model directory</label>
                      <input
                        id="narration-sherpa-model-dir"
                        className="input"
                        type="text"
                        value={draftTts?.model_dir ?? ""}
                        placeholder="models/kokoro"
                        onChange={(event) =>
                          setTtsField("model_dir", event.target.value || null)
                        }
                      />
                      <span className="narration-config-hint">
                        Relative to the project directory. No model is downloaded
                        automatically.
                      </span>
                    </div>

                    <div className="narration-config-field">
                      <label htmlFor="narration-sherpa-speaker">Speaker ID</label>
                      <input
                        id="narration-sherpa-speaker"
                        className="input"
                        type="number"
                        min="0"
                        value={
                          draftTts?.speaker_id != null
                            ? String(draftTts.speaker_id)
                            : ""
                        }
                        onChange={(event) =>
                          setTtsField(
                            "speaker_id",
                            event.target.value === ""
                              ? null
                              : parseInt(event.target.value, 10),
                          )
                        }
                      />
                      <span className="narration-config-hint">
                        Numeric Kokoro speaker ID.
                      </span>
                    </div>

                    <div className="narration-config-field">
                      <label htmlFor="narration-sherpa-lexicon">Lexicon files</label>
                      <input
                        id="narration-sherpa-lexicon"
                        className="input"
                        type="text"
                        value={draftTts?.lexicon?.join(", ") ?? ""}
                        placeholder="lexicon-us-en.txt"
                        onChange={(event) => {
                          const raw = event.target.value;
                          const lexicon = raw
                            .split(",")
                            .map((s) => s.trim())
                            .filter((s) => s.length > 0);
                          setTtsField(
                            "lexicon",
                            lexicon.length > 0 ? lexicon : null,
                          );
                        }}
                      />
                      <span className="narration-config-hint">
                        Comma-separated lexicon file names inside the model
                        directory.
                      </span>
                    </div>
                  </div>
                )}

                {/* Provider-specific fields */}
                {draftTts?.engine === "provider" && (
                  <div className="narration-config-group">
                    <h3 className="narration-config-group-title">
                      Provider configuration (advanced)
                    </h3>
                    <div className="narration-config-field">
                    <label htmlFor="narration-provider-spec">Provider import spec</label>
                    <input
                      id="narration-provider-spec"
                      className="input"
                      type="text"
                      value={draftTts?.provider_spec ?? ""}
                      placeholder="module:attribute"
                      onChange={(event) =>
                        setTtsField(
                          "provider_spec",
                          event.target.value || null,
                        )
                      }
                    />
                    <span className="narration-config-hint">
                      Explicit narration provider import spec (module:attribute).
                    </span>
                    </div>
                  </div>
                )}

                <div className="narration-config-group">
                  <h3 className="narration-config-group-title">
                    Validation and save
                  </h3>
                  <p
                    className={`narration-config-status ${
                      hasTtsDraft ? "is-unsaved" : ttsSaved ? "is-saved" : ""
                    }`}
                    role="status"
                  >
                    {ttsSaving
                      ? "Saving configuration…"
                      : ttsError
                        ? "Configuration could not be saved. Correct the highlighted problem and try again."
                        : hasTtsDraft
                          ? "You have unsaved configuration changes."
                          : ttsSaved
                            ? "Configuration saved."
                            : "Saved configuration is in use."}
                  </p>
                  <div className="narration-config-actions">
                  <button
                    type="button"
                    className="btn btn-primary btn-small"
                    onClick={() => void handleSaveTts()}
                    disabled={!hasTtsDraft || ttsSaving}
                  >
                    {ttsSaving ? "Saving…" : "Save configuration"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => void handleRevertTts()}
                    disabled={!hasTtsDraft || ttsSaving}
                  >
                    Revert
                  </button>
                  </div>
                </div>
              </>
            )}

            {!ttsLoading && ttsState && !engines && (
              <p className="narration-purpose">
                Engine information unavailable.
              </p>
            )}
          </div>
          <div className="narration-synthesis-pane">
            <div className="narration-subhead">
              <div>
                <span className="card-kicker">Synthesis</span>
                <h3 id="narration-synthesis-title">Narration audio</h3>
              </div>
              <span
                className={`chip ${
                  synthesizing
                    ? "chip-warn"
                    : synthesisState?.job?.state === "failed"
                      ? "chip-error"
                      : synthesisSummary.satisfied
                        ? "chip-accent"
                        : synthesisState?.audio?.canSynthesize
                          ? "chip-warn"
                          : ""
                }`}
              >
                {synthesizing
                  ? "Synthesizing…"
                  : synthesisState?.job?.state === "failed"
                    ? "Failed"
                    : synthesisSummary.satisfied
                      ? synthesisSummary.noneRequired
                        ? "Not required"
                        : "Audio current"
                      : !synthesisState?.audio?.scriptAvailable
                        ? "No script"
                        : synthesisState.audio.approval.state !== "approved"
                          ? approvalChip(review)
                          : synthesisState.audio.canSynthesize
                            ? "Ready"
                            : "Not ready"}
              </span>
            </div>

            {synthesisError && (
              <div className="alert alert-error" role="alert">
                <Icon name="alert" size={16} />
                <div className="alert-body">
                  <strong>Synthesis could not be started.</strong>
                  <span>{synthesisError}</span>
                </div>
              </div>
            )}

            {(() => {
              const jobView = synthesisJobPresentation(synthesisJob);
              if (!jobView || !synthesisState?.job) return null;
              return (
                <div className={`alert ${jobView.toneClass}`} role="status">
                  <Icon name={jobView.icon} size={16} />
                  <div className="alert-body">
                    <strong>{jobView.heading}</strong>
                    <span>
                      {synthesisJob?.error?.message ??
                        (synthesisJob?.state === "succeeded" &&
                        synthesisState.result?.counts
                          ? `Generated ${synthesisState.result.counts.generated}, uploaded ${synthesisState.result.counts.uploaded}, reused ${synthesisState.result.counts.reused_cache}, omitted ${synthesisState.result.counts.omitted}.`
                          : synthesisJob?.message) ??
                        "Synthesizing approved narration."}
                    </span>
                  </div>
                </div>
              );
            })()}

            <p className="narration-purpose">
              Synthesis renders the approved script with the saved engine
              configuration. Changing voice, rate, volume or model settings
              keeps approval valid but makes previously generated audio stale;
              regenerating uses the current saved settings. Previous audio is
              preserved until a synthesis completes.
            </p>

            {synthesisState?.audio && (
              <>
                <div className="narration-approval-summary-row">
                  <span className="narration-approval-row-label">Readiness</span>
                  <div className="narration-approval-summary">
                    <span className="chip">
                      {ttsEngineLabel(synthesisState.audio.tts)}
                    </span>
                    <span
                      className={`chip ${
                        hasTtsDraft
                          ? "chip-warn"
                          : synthesisState.audio.tts
                            ? "chip-accent"
                            : ""
                      }`}
                    >
                      {hasTtsDraft
                        ? "Configuration unsaved"
                        : synthesisState.audio.tts
                          ? "Configuration saved"
                          : "No saved configuration"}
                    </span>
                    <span
                      className={`chip ${synthesisState.audio.engineAvailable ? "chip-accent" : "chip-error"}`}
                    >
                      {synthesisState.audio.engineAvailable ? "Engine available" : "Engine unavailable"}
                    </span>
                    <span
                      className={`chip ${
                        synthesisState.audio.approval.state === "approved"
                          ? "chip-accent"
                          : "chip-warn"
                      }`}
                    >
                      {approvalChip(review)}
                    </span>
                    {(() => {
                      const o = synthesisSummary;
                      return (
                        <>
                          {o.current > 0 && (
                            <span className="chip chip-accent">{o.current} current</span>
                          )}
                          {o.stale > 0 && (
                            <span className="chip chip-warn">{o.stale} stale</span>
                          )}
                          {o.missing > 0 && (
                            <span className="chip chip-warn">{o.missing} missing</span>
                          )}
                          {o.omitted > 0 && (
                            <span className="chip">{o.omitted} omitted</span>
                          )}
                        </>
                      );
                    })()}
                  </div>
                </div>

                {synthesisState.audio.engineDiagnostic && (
                  <p className="narration-config-hint narration-config-hint-warn" role="alert">
                    {synthesisState.audio.engineDiagnostic}
                  </p>
                )}

                {synthesisState.audio.readyReasons.length > 0 &&
                  !synthesisState.audio.canSynthesize && (
                    <ul className="narration-approval-details">
                      {synthesisState.audio.readyReasons.map((reason) => (
                        <li key={reason}>{reason}</li>
                      ))}
                    </ul>
                  )}

                <div className="narration-approval-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => void handleSynthesize()}
                    disabled={
                      !synthesisActionEnabled(
                        synthesisState.audio,
                        hasUnsavedScript,
                        synthesizing,
                        hasTtsDraft,
                      )
                    }
                  >
                    <Icon name="mic" size={16} />
                    {synthesizing
                      ? "Synthesizing…"
                      : synthesisActionLabel(synthesisState.audio)}
                  </button>
                  <p className="narration-approval-action-hint" role="status">
                    {synthesisActionHint(
                      synthesisState.audio,
                      hasUnsavedScript,
                      hasTtsDraft,
                      synthesizing,
                    )}
                  </p>
                </div>

                {synthesisState.audio.segments.length > 0 && (
                  <div className="narration-synthesis-segments">
                    <span className="narration-approval-row-label">Per segment</span>
                    <ul className="narration-synthesis-list scroll-collection">
                      {synthesisState.audio.segments.map((segment) => (
                        <li key={segment.id} className="narration-synthesis-row">
                          <span className="mono">
                            {String(segment.step).padStart(2, "0")} · {segment.id}
                          </span>
                          <span className={freshnessChipClass(segment.freshness)}>
                            {freshnessLabel(segment.freshness)}
                          </span>
                          {segment.freshness !== "omitted" && segment.source && (
                            <span className="mini-tag">
                              {segment.source === "uploaded"
                                ? "imported"
                                : segment.source === "generated" || segment.source === "cached"
                                  ? "generated"
                                  : segment.source}
                            </span>
                          )}
                          {segment.durationSeconds != null && (
                            <span className="muted">{segment.durationSeconds.toFixed(2)}s</span>
                          )}
                          {segment.error && (
                            <span className="narration-config-hint narration-config-hint-warn">
                              {segment.error}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      </section>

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
