import type {
  JobSummary,
  NarrationAudioSegment,
  NarrationAudioState,
  NarrationReview,
  NarrationScriptPayload,
  NarrationSynthesisStatus,
  RenderPreflight,
  TtsConfig,
} from "../types";

/** Icon names used in overview next-action buttons. */
type OverviewIconName = "settings" | "check" | "refresh" | "mic" | "export" | "file";

/** Backend approval states presented by the Approval card. */
export type ApprovalState = "approved" | "not_approved" | "stale" | "invalid";

export interface ApprovalCardView {
  state: ApprovalState;
  chip: string;
  tone: string;
  banner: { heading: string; body: string };
  bannerKind: string;
  bannerIcon: string;
  buttonLabel: string;
  actionEnabled: boolean;
  actionHint: string;
  eligible: boolean;
  reapproval: boolean;
  blocked: boolean;
  current: boolean;
}

function stateOf(review: NarrationReview | null): ApprovalState {
  if (!review) return "not_approved";
  switch (review.approval.state) {
    case "approved":
      return "approved";
    case "stale":
      return "stale";
    case "invalid":
      return "invalid";
    default:
      return "not_approved";
  }
}

export function approvalChip(review: NarrationReview | null): string {
  switch (stateOf(review)) {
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

export function approvalTone(review: NarrationReview | null): string {
  switch (stateOf(review)) {
    case "approved":
      return "chip-accent";
    case "stale":
      return "chip-warn";
    case "invalid":
      return "chip-error";
    default:
      return "chip-warn";
  }
}

export function approvalBannerText(review: NarrationReview | null): {
  heading: string;
  body: string;
} {
  switch (stateOf(review)) {
    case "approved":
      return {
        heading: "Narration approved",
        body: "The current saved narration script is approved for this workflow.",
      };
    case "stale":
      return {
        heading: "Previous approval is stale",
        body: "The saved narration or relevant workflow content has changed since approval. Review the current script and approve it again.",
      };
    case "invalid":
      return {
        heading: "Previous approval is invalid",
        body: "The saved approval no longer matches the narration script. Review the current script and approve it again.",
      };
    default:
      return {
        heading: "Narration not yet approved",
        body: "Review the current script and approve it when ready.",
      };
  }
}

export function approvalBannerKind(review: NarrationReview | null): string {
  switch (stateOf(review)) {
    case "approved":
      return "alert-success";
    case "stale":
      return "alert-warn";
    case "invalid":
      return "alert-error";
    default:
      return "alert-neutral";
  }
}

export function approvalBannerIcon(review: NarrationReview | null): "check" | "refresh" | "alert" | "info" {
  switch (stateOf(review)) {
    case "approved":
      return "check";
    case "stale":
      return "refresh";
    case "invalid":
      return "alert";
    default:
      return "info";
  }
}

export function approvalButtonLabel(review: NarrationReview | null): string {
  switch (stateOf(review)) {
    case "approved":
      return "Already approved";
    case "stale":
      return "Re-approve narration";
    default:
      return "Approve narration";
  }
}

/** Whether the Approve narration action must be enabled for this state. */
export function approvalActionEnabled(
  review: NarrationReview | null,
  hasUnsavedScript: boolean,
  approving: boolean,
): boolean {
  if (!review) return false;
  if (hasUnsavedScript || approving) return false;
  if (review.blockers.length > 0) return false;
  // A stale approval must never prevent a new approval; only a current
  // approval of identical content has nothing to do.
  return stateOf(review) !== "approved";
}

export function approvalActionHint(
  review: NarrationReview | null,
  hasUnsavedScript: boolean,
): string {
  if (!review) return "";
  if (hasUnsavedScript) {
    return "Save your script changes before approving — unsaved text is never approved.";
  }
  if (review.blockers.length > 0) {
    return "Approval is blocked until the review findings above are resolved.";
  }
  switch (stateOf(review)) {
    case "approved":
      return "This script already has a valid approval.";
    case "stale":
    case "invalid":
      return "Approving creates a fresh approval bound to the current saved script and workflow.";
    default:
      return "Approving accepts the saved script exactly as it is now.";
  }
}

/** Review/Approval relationship states (§5). */
export function approvalRelationship(review: NarrationReview | null): {
  eligible: boolean;
  reapproval: boolean;
  blocked: boolean;
  current: boolean;
} {
  if (!review) {
    return { eligible: false, reapproval: false, blocked: false, current: false };
  }
  const blocked = review.blockers.length > 0;
  const state = stateOf(review);
  return {
    eligible: !blocked && state !== "approved",
    reapproval: !blocked && (state === "stale" || state === "invalid"),
    blocked,
    current: state === "approved" && !blocked,
  };
}

export function approvalClearNote(review: NarrationReview | null): string {
  if (!review) return "";
  const relationship = approvalRelationship(review);
  if (relationship.blocked) return "";
  if (relationship.current) {
    return "The saved script is eligible for approval and already approved.";
  }
  if (relationship.reapproval) {
    return "The saved script is eligible for re-approval.";
  }
  return "The saved script is eligible for approval.";
}

export function buildApprovalCardView(
  review: NarrationReview | null,
  hasUnsavedScript: boolean,
  approving: boolean,
): ApprovalCardView {
  const state = stateOf(review);
  const relationship = approvalRelationship(review);
  return {
    state,
    chip: approvalChip(review),
    tone: approvalTone(review),
    banner: approvalBannerText(review),
    bannerKind: approvalBannerKind(review),
    bannerIcon: approvalBannerIcon(review),
    buttonLabel: approvalButtonLabel(review),
    actionEnabled: approvalActionEnabled(review, hasUnsavedScript, approving),
    actionHint: approvalActionHint(review, hasUnsavedScript),
    eligible: relationship.eligible,
    reapproval: relationship.reapproval,
    blocked: relationship.blocked,
    current: relationship.current,
  };
}

// ---------------------------------------------------------------------------
// Synthesis presentation (GUI-06.3.3)
// ---------------------------------------------------------------------------

export type AudioFreshness = NarrationAudioSegment["freshness"];

export function freshnessChipClass(freshness: AudioFreshness): string {
  switch (freshness) {
    case "current":
      return "chip chip-accent";
    case "stale":
      return "chip chip-warn";
    case "missing":
      return "chip chip-warn";
    case "omitted":
      return "chip";
    default:
      return "chip";
  }
}

export function freshnessLabel(freshness: AudioFreshness): string {
  switch (freshness) {
    case "current":
      return "Current";
    case "stale":
      return "Stale";
    case "missing":
      return "Missing";
    case "omitted":
      return "Omitted";
    default:
      return freshness;
  }
}

export interface SynthesisOverall {
  current: number;
  stale: number;
  missing: number;
  omitted: number;
  /** Non-omitted segments that require audio in the render. */
  required: number;
  /** Non-omitted segments whose audio file is present on disk. */
  available: number;
  /** "current" only when every non-omitted segment has current audio. */
  allCurrent: boolean;
  anyStaleOrMissing: boolean;
  /** True when every segment is legitimately omitted (no audio needed). */
  noneRequired: boolean;
  /** True when no narration audio is required or all required audio is current. */
  satisfied: boolean;
}

export function synthesisOverall(audio: NarrationAudioState | null): SynthesisOverall {
  const segments = audio?.segments ?? [];
  const current = segments.filter((s) => s.freshness === "current").length;
  const stale = segments.filter((s) => s.freshness === "stale").length;
  const missing = segments.filter((s) => s.freshness === "missing").length;
  const omitted = segments.filter((s) => s.freshness === "omitted").length;
  const required = segments.filter((s) => s.freshness !== "omitted").length;
  const available = segments.filter(
    (s) => s.available && s.freshness !== "omitted",
  ).length;
  const allCurrent = required > 0 && stale === 0 && missing === 0;
  const noneRequired = segments.length > 0 && required === 0;
  return {
    current,
    stale,
    missing,
    omitted,
    required,
    available,
    allCurrent,
    anyStaleOrMissing: stale > 0 || missing > 0,
    noneRequired,
    satisfied: allCurrent || noneRequired,
  };
}

export function ttsEngineLabel(tts: TtsConfig | null | undefined): string {
  if (!tts) return "Not configured";
  if (tts.engine === "sapi") {
    return tts.voice ? `SAPI5 · ${tts.voice}` : "SAPI5";
  }
  if (tts.engine === "sherpa") {
    return "Kokoro (sherpa)";
  }
  return tts.voice ? `Provider · ${tts.voice}` : "Provider";
}

export function synthesisActionLabel(audio: NarrationAudioState | null): string {
  const overall = synthesisOverall(audio);
  if (overall.current > 0 || overall.anyStaleOrMissing) return "Regenerate audio";
  return "Synthesize audio";
}

export function synthesisActionEnabled(
  audio: NarrationAudioState | null,
  hasUnsavedScript: boolean,
  synthesizing: boolean,
  hasUnsavedConfiguration = false,
): boolean {
  if (!audio || hasUnsavedScript || synthesizing || hasUnsavedConfiguration) {
    return false;
  }
  return audio.canSynthesize;
}

export function synthesisActionHint(
  audio: NarrationAudioState | null,
  hasUnsavedScript: boolean,
  hasUnsavedConfiguration: boolean,
  synthesizing: boolean,
): string {
  if (hasUnsavedConfiguration) {
    return "Save your configuration changes before synthesizing. Synthesis always uses the saved engine settings.";
  }
  if (hasUnsavedScript) {
    return "Save your script changes before synthesizing.";
  }
  if (synthesizing) {
    return "Synthesis is running; wait for completion.";
  }
  if (!audio) return "Checking synthesis readiness.";
  if (audio.approval.state !== "approved") {
    return "Approve the saved script before synthesizing.";
  }
  if (audio.blockers.length > 0) {
    return "Resolve the review blockers in the script section before synthesizing.";
  }
  if (!audio.canSynthesize) {
    return (
      audio.engineDiagnostic ??
      audio.readyReasons[0] ??
      "Synthesis is not ready yet."
    );
  }
  const overall = synthesisOverall(audio);
  if (overall.satisfied) {
    return "All required narration audio is current. Regenerating reuses current clips.";
  }
  return "Synthesis uses the saved engine and voice settings for every generated segment.";
}

export interface SynthesisJobPresentation {
  heading: string;
  toneClass: string;
  icon: "alert" | "check" | "refresh" | "info";
}

export function synthesisJobPresentation(
  job: JobSummary | null | undefined,
): SynthesisJobPresentation | null {
  if (!job) return null;
  switch (job.state) {
    case "pending":
      return {
        heading: "Synthesis queued.",
        toneClass: "alert-warn",
        icon: "refresh",
      };
    case "running":
      return {
        heading: "Synthesis running…",
        toneClass: "alert-warn",
        icon: "refresh",
      };
    case "succeeded":
      return {
        heading: "Synthesis complete.",
        toneClass: "alert-success",
        icon: "check",
      };
    case "failed":
      return {
        heading: "Synthesis failed.",
        toneClass: "alert-error",
        icon: "alert",
      };
    case "cancelled":
      return {
        heading: "Synthesis cancelled.",
        toneClass: "alert-neutral",
        icon: "info",
      };
    default:
      return null;
  }
}

// ---------------------------------------------------------------------------
// Overview & Readiness (GUI-06.3.3 Part A)
// ---------------------------------------------------------------------------

export interface ReadinessGroup {
  status: string;
  detail: string;
  tone: string;
  ready: boolean;
}

export type OverviewActionKind =
  | "edit"
  | "configure"
  | "approve"
  | "reapprove"
  | "synthesize"
  | "export";

export interface OverviewNextAction {
  kind: OverviewActionKind;
  label: string;
  icon: OverviewIconName;
  onClick: () => void;
  disabled: boolean;
  hint: string;
}

export interface OverviewActions {
  editScript: () => void;
  configureEngine: () => void;
  approve: () => void;
  synthesize: () => void;
  openExport: () => void;
}

export interface OverviewInput {
  stepCount: number;
  script: NarrationScriptPayload | null;
  review: NarrationReview | null;
  blockers: string[];
  synthesisState: NarrationSynthesisStatus | null;
  synthesizing: boolean;
  hasUnsavedScript: boolean;
  hasUnsavedConfiguration: boolean;
  actions: OverviewActions;
  exportPreflight?: RenderPreflight | null;
  exportPreflightError?: string | null;
}

export interface OverviewReadiness {
  workflowStepCount: number;
  segmentCount: number;
  readyCount: number;
  omittedCount: number;
  needsReviewCount: number;
  mappingValid: boolean;
  configuration: ReadinessGroup;
  approval: ReadinessGroup;
  audio: ReadinessGroup;
  nextAction: OverviewNextAction | null;
}

function exportActionHint(
  preflight: RenderPreflight | null | undefined,
  error: string | null | undefined,
): string {
  if (error) {
    return "Export readiness could not be checked. Open Export Workspace to review render readiness.";
  }
  if (!preflight) {
    return "Open Export Workspace to review render readiness.";
  }
  if (preflight.ready) {
    return "Render readiness checks pass. Open Export Workspace to render.";
  }
  const blocking = preflight.checks.find((check) => check.status === "FAIL");
  if (blocking) {
    return `Export is blocked: ${blocking.message}. Open Export Workspace for guidance.`;
  }
  if (!preflight.narration.ready) {
    return "Export is blocked by narration readiness. Open Export Workspace for guidance.";
  }
  const count = preflight.blockingCount;
  return `Export is blocked by ${count} check${count === 1 ? "" : "s"}. Open Export Workspace for guidance.`;
}

export function computeOverviewReadiness(input: OverviewInput): OverviewReadiness {
  const {
    stepCount,
    script,
    review,
    blockers,
    synthesisState,
    synthesizing,
    hasUnsavedScript,
    hasUnsavedConfiguration,
    actions,
    exportPreflight,
    exportPreflightError,
  } = input;

  const audio = synthesisState?.audio ?? null;
  const overall = synthesisOverall(audio);
  const summary = review?.summary ?? null;
  const segmentCount = summary?.segments ?? script?.segments.length ?? 0;
  const readyCount = summary?.ready ?? 0;
  const omittedCount = summary?.omitted ?? 0;
  const needsReviewCount = summary?.needs_review ?? 0;
  const mappingValid = review?.mapping_valid ?? false;
  const approvalState = review?.approval.state ?? "not_approved";

  const requiresGeneratedAudio = Boolean(
    script &&
      script.segments.some(
        (segment) =>
          segment.disposition !== "omitted" && !segment.uploaded_audio,
      ),
  );

  // Configuration readiness group.
  let configuration: ReadinessGroup;
  if (!synthesisState) {
    configuration = {
      status: "Checking…",
      detail: "Loading engine configuration.",
      tone: "",
      ready: false,
    };
  } else if (script && !requiresGeneratedAudio) {
    configuration = {
      status: "Not required",
      detail: script.segments.some((segment) => segment.disposition === "omitted")
        ? "Omitted segments need no narration audio."
        : "All narration uses uploaded audio.",
      tone: "",
      ready: true,
    };
  } else if (!audio?.tts) {
    configuration = {
      status: "Not configured",
      detail: "No narration engine is configured yet.",
      tone: "chip-warn",
      ready: false,
    };
  } else if (!audio.engineAvailable) {
    const invalid = Boolean(
      audio.engineDiagnostic && /invalid/i.test(audio.engineDiagnostic),
    );
    configuration = {
      status: invalid ? "Invalid configuration" : "Engine unavailable",
      detail:
        audio.engineDiagnostic ?? "The configured narration engine is not available.",
      tone: "chip-error",
      ready: false,
    };
  } else {
    configuration = {
      status: "Ready",
      detail: ttsEngineLabel(audio.tts),
      tone: "chip-accent",
      ready: true,
    };
  }

  // Approval readiness group.
  let approval: ReadinessGroup;
  if (blockers.length > 0) {
    approval = {
      status: "Blocked",
      detail: `${blockers.length} review blocker${blockers.length === 1 ? "" : "s"} must be resolved.`,
      tone: "chip-error",
      ready: false,
    };
  } else {
    const detail = !script
      ? "No saved narration script yet."
      : approvalState === "approved"
        ? "Saved script approved for this workflow."
        : approvalState === "stale"
          ? "Saved script changed since approval."
          : approvalState === "invalid"
            ? "Saved approval does not match the script."
            : "Review and approve the saved script.";
    approval = {
      status: approvalChip(review),
      detail,
      tone: approvalTone(review),
      ready: approvalState === "approved",
    };
  }

  // Audio availability/freshness group.
  let audioGroup: ReadinessGroup;
  if (!synthesisState) {
    audioGroup = {
      status: "Checking…",
      detail: "Loading audio status.",
      tone: "",
      ready: false,
    };
  } else if (!script) {
    audioGroup = {
      status: "Not available",
      detail: "0 audio files available",
      tone: "",
      ready: false,
    };
  } else if (overall.noneRequired) {
    audioGroup = {
      status: "Not required",
      detail: "No narration audio required.",
      tone: "",
      ready: true,
    };
  } else if (overall.allCurrent) {
    audioGroup = {
      status: "Current",
      detail: `${overall.available} audio file${overall.available === 1 ? "" : "s"} available · all current`,
      tone: "chip-accent",
      ready: true,
    };
  } else if (overall.stale > 0) {
    audioGroup = {
      status: "Stale",
      detail: `${overall.available} audio file${overall.available === 1 ? "" : "s"} available · ${overall.stale} stale${overall.missing > 0 ? ` · ${overall.missing} missing` : ""}`,
      tone: "chip-warn",
      ready: false,
    };
  } else if (overall.missing > 0) {
    audioGroup = {
      status: "Missing",
      detail:
        overall.available === 0
          ? "0 audio files available"
          : `${overall.available} audio file${overall.available === 1 ? "" : "s"} available · ${overall.missing} missing`,
      tone: "chip-warn",
      ready: false,
    };
  } else {
    audioGroup = {
      status: "Not available",
      detail: "0 audio files available",
      tone: "",
      ready: false,
    };
  }

  // Next recommended action derived from authoritative state.
  let nextAction: OverviewNextAction | null = null;
  const scriptIncomplete =
    !script ||
    !mappingValid ||
    needsReviewCount > 0 ||
    blockers.length > 0;

  if (scriptIncomplete) {
    nextAction = {
      kind: "edit",
      label: "Edit narration",
      icon: "file",
      onClick: actions.editScript,
      disabled: false,
      hint: !script
        ? "Draft the narration script from your workflow evidence."
        : !mappingValid
          ? "Repair the script mapping to the current workflow."
          : needsReviewCount > 0
            ? "Review and complete the remaining script segments."
            : "Resolve the remaining review blockers.",
    };
  } else if (requiresGeneratedAudio && !configuration.ready) {
    nextAction = {
      kind: "configure",
      label: "Configure narration engine",
      icon: "settings",
      onClick: actions.configureEngine,
      disabled: false,
      hint:
        configuration.status === "Not configured"
          ? "Choose and save a narration engine before synthesizing."
          : `${configuration.detail} Choose a working engine and save the configuration.`,
    };
  } else if (
    approvalState === "not_approved" ||
    approvalState === "stale" ||
    approvalState === "invalid"
  ) {
    const reapprove = approvalState === "stale" || approvalState === "invalid";
    nextAction = {
      kind: reapprove ? "reapprove" : "approve",
      label: reapprove ? "Review and re-approve" : "Approve narration",
      icon: reapprove ? "refresh" : "check",
      onClick: actions.approve,
      disabled: hasUnsavedScript,
      hint: hasUnsavedScript
        ? reapprove
          ? "Save your script changes before re-approving."
          : "Save your script changes before approving."
        : reapprove
          ? "Review the current saved script and approve it again."
          : "Approval accepts the saved script exactly as it is now.",
    };
  } else if (approvalState === "approved" && !overall.satisfied) {
    const disabled =
      synthesizing || hasUnsavedScript || hasUnsavedConfiguration || !audio?.canSynthesize;
    nextAction = {
      kind: "synthesize",
      label: "Synthesize audio",
      icon: "mic",
      onClick: actions.synthesize,
      disabled,
      hint: hasUnsavedConfiguration
        ? "Save your configuration changes before synthesizing — synthesis uses the saved settings."
        : hasUnsavedScript
          ? "Save your script changes before synthesizing."
          : synthesizing
            ? "Synthesis is running; wait for completion."
            : !audio?.canSynthesize
              ? (audio?.engineDiagnostic ??
                audio?.readyReasons[0] ??
                "Synthesis is not ready yet.")
              : overall.stale > 0
                ? "Existing narration audio is stale and should be regenerated."
                : "Synthesize the approved script with the saved settings.",
    };
  } else if (approvalState === "approved" && overall.satisfied) {
    nextAction = {
      kind: "export",
      label: "Proceed to Export",
      icon: "export",
      onClick: actions.openExport,
      disabled: synthesizing || hasUnsavedScript,
      hint:
        synthesizing
          ? "Synthesis is running; wait for completion."
          : hasUnsavedScript
            ? "Save your script changes before proceeding to export."
            : exportActionHint(exportPreflight, exportPreflightError),
    };
  }

  return {
    workflowStepCount: stepCount,
    segmentCount,
    readyCount,
    omittedCount,
    needsReviewCount,
    mappingValid,
    configuration,
    approval,
    audio: audioGroup,
    nextAction,
  };
}
