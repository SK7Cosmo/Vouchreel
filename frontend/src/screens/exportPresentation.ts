import type {
  JobSummary,
  RenderArtifact,
  RenderLatest,
  RenderOutput,
  RenderPreflight,
  RenderProgress,
  RenderStage,
} from "../types";

/**
 * GUI-05.4 Export Workspace presentation logic.
 *
 * Pure helpers shared by the workspace component and the focused checks.
 * They describe backend facts only: missing progress stays neutral, failed or
 * unavailable preflight never permanently disables rendering, and no
 * percentage or ETA is ever derived.
 */

export const RENDER_STAGES: ReadonlyArray<{ id: RenderStage; label: string }> = [
  { id: "preflight", label: "Preflight" },
  { id: "capture", label: "Capture" },
  { id: "compose", label: "Compose" },
  { id: "encode", label: "Encode" },
  { id: "validate", label: "Validate" },
];

export type PreflightState = "loading" | "ready" | "not_ready" | "unavailable";

export interface PreflightView {
  state: PreflightState;
  canRender: boolean;
  label: string;
  detail: string;
}

export function evaluatePreflight(
  preflight: RenderPreflight | null,
  loading: boolean,
  error: string | null,
): PreflightView {
  if (loading) {
    return {
      state: "loading",
      canRender: false,
      label: "Checking render readiness",
      detail: "Inspecting FFmpeg, browser and narration readiness.",
    };
  }
  if (error !== null || preflight === null) {
    return {
      state: "unavailable",
      canRender: true,
      label: "Preflight unavailable",
      detail:
        "Readiness could not be checked. You can still start a render; failures will be reported by the render itself.",
    };
  }
  if (!preflight.ready) {
    const blocking = preflight.blockingCount;
    return {
      state: "not_ready",
      canRender: false,
      label: "New render blocked",
      detail:
        blocking > 0
          ? `${blocking} blocking check${blocking === 1 ? "" : "s"} must be resolved first.`
          : "Managed narration is not ready for rendering.",
    };
  }
  return {
    state: "ready",
    canRender: true,
    label: "Ready to render",
    detail: "The saved project can be captured, composed and encoded.",
  };
}

export function preflightCheckTone(status: string): string {
  switch (status) {
    case "PASS":
      return "verif-pass";
    case "FAIL":
      return "verif-fail";
    case "WARNING":
      return "verif-unverified";
    default:
      return "verif-observed";
  }
}

export type StageState = "done" | "current" | "upcoming";

export function stageStateList(
  current: RenderStage | null,
): Array<{ id: RenderStage; label: string; state: StageState }> {
  const currentIndex = current
    ? RENDER_STAGES.findIndex((stage) => stage.id === current)
    : -1;
  return RENDER_STAGES.map((stage, index) => ({
    ...stage,
    state:
      currentIndex < 0
        ? "upcoming"
        : index < currentIndex
          ? "done"
          : index === currentIndex
            ? "current"
            : "upcoming",
  }));
}

export function captureStepText(progress: RenderProgress | null): string | null {
  if (
    progress === null ||
    progress.stage !== "capture" ||
    progress.captureStep === null
  ) {
    return null;
  }
  if (progress.captureTotal !== null) {
    return `Step ${progress.captureStep} of ${progress.captureTotal}`;
  }
  return `Step ${progress.captureStep}`;
}

export function activeRenderMessage(
  progress: RenderProgress | null,
  activeJob: JobSummary | null,
): string {
  if (progress !== null && progress.message) return progress.message;
  if (activeJob !== null && activeJob.message) return activeJob.message;
  if (activeJob !== null || (progress !== null && progress.state === "active")) {
    return "Preparing render…";
  }
  return "";
}

export function shouldPollRender(latest: RenderLatest | null): boolean {
  if (latest === null || latest.activeJob === null) return false;
  return (
    latest.activeJob.state === "pending" ||
    latest.activeJob.state === "running"
  );
}

export type RenderActionState = {
  disabled: boolean;
  label: string;
  busy: boolean;
};

export function renderActionState({
  preflight,
  submitting,
  active,
}: {
  preflight: PreflightView;
  submitting: boolean;
  active: boolean;
}): RenderActionState {
  if (submitting) {
    return { disabled: true, label: "Starting render…", busy: true };
  }
  if (active) {
    return { disabled: true, label: "Rendering…", busy: true };
  }
  if (!preflight.canRender) {
    return {
      disabled: true,
      label:
        preflight.state === "loading"
          ? "Checking readiness…"
          : "Render unavailable",
      busy: false,
    };
  }
  return { disabled: false, label: "Render walkthrough", busy: false };
}

export function renderStartErrorMessage(error: {
  code?: string;
  message?: string;
}): string {
  if (error.code === "render_already_running") {
    return "Another render is already in progress. Wait for it to finish before starting a new render.";
  }
  if (error.code === "no_project") {
    return "Open a project before starting a render.";
  }
  if (error.code === "network_error") {
    return "Vouchreel's local service is not reachable. Restart the application.";
  }
  return error.message || "The render could not be started.";
}

export function openFolderErrorMessage(error: {
  code?: string;
  message?: string;
}): string {
  if (error.code === "open_folder_unsupported") {
    return "Opening folders is not supported on this platform. Use the system file manager instead.";
  }
  if (error.code === "render_run_not_found") {
    return "The render folder is no longer available.";
  }
  return error.message || "The render folder could not be opened.";
}

/**
 * Turns the backend's managed-narration preflight data into an
 * understandable, actionable explanation of why a new render is blocked.
 *
 * The backend reports state/reasons/message from `check_approval` and
 * `preflight_managed_narration`. This helper translates those into plain
 * language and tells the user what to do next. Approval and synthesis are
 * available in Narration Studio (GUI-06.3.2 / GUI-06.3.3) with the CLI
 * retained as a fallback; audio import, timing correction and mapping repair
 * remain CLI-only where no GUI action exists yet.
 */
export function narrationBlockerExplanation(narration: {
  state: string;
  ready: boolean;
  reasons: string[];
  message: string | null;
}): {
  heading: string;
  body: string;
  action: string;
} {
  const { state, reasons, message } = narration;
  const reasonText = reasons.join(" ");

  // Not approved: no approval has been recorded yet. Approval can now be
  // created in Narration Studio (GUI-06.3.2); the CLI workflow remains
  // supported as an alternative.
  if (state === "not_approved") {
    return {
      heading: "Narration script is not approved.",
      body:
        "The narration script exists but has not been approved. " +
        "Review and approve it in Narration Studio, or use the supported " +
        "CLI workflow (`vouchreel narration approve`) before starting " +
        "a managed narration render.",
      action: "Approve the narration script in Narration Studio.",
    };
  }

  // Stale: script or workflow changed after approval. Re-approval can be
  // done in Narration Studio (GUI-06.3.2); the CLI remains supported.
  if (state === "stale") {
    return {
      heading: "Narration approval is stale.",
      body:
        "The narration script or workflow changed since it was approved. " +
        "Review and re-approve the updated script in Narration Studio, " +
        "or use `vouchreel narration approve` before rendering.",
      action: "Re-approve the narration script in Narration Studio.",
    };
  }

  // Invalid: approval digest doesn't match contents. Re-approval can be
  // done in Narration Studio (GUI-06.3.2); the CLI remains supported.
  if (state === "invalid") {
    return {
      heading: "Narration approval is invalid.",
      body:
        "The saved approval no longer matches the narration script. " +
        "Review and re-approve the script in Narration Studio, or use " +
        "`vouchreel narration approve` before rendering.",
      action: "Re-approve the narration script in Narration Studio.",
    };
  }

  // Message-driven blockers from preflight_managed_narration (manifest,
  // audio, timing, mapping). Synthesis can now be run from Narration Studio
  // (GUI-06.3.3); audio import remains CLI-only.
  if (message) {
    const lower = message.toLowerCase();
    if (
      lower.includes("manifest") ||
      lower.includes("audio manifest") ||
      reasonText.includes("manifest")
    ) {
      return {
        heading: "Narration audio has not been synthesized.",
        body:
          "The narration audio manifest is missing or incomplete. " +
          "Synthesize narration in Narration Studio, or complete narration " +
          "synthesis with the CLI (`vouchreel narration synthesize`), " +
          "before rendering.",
        action: "Synthesize narration audio in Narration Studio.",
      };
    }
    if (
      lower.includes("missing") &&
      (lower.includes("audio") || lower.includes("file"))
    ) {
      return {
        heading: "Narration audio files are missing.",
        body:
          "One or more narration audio files referenced by the manifest " +
          "are missing or unreadable. Regenerate the narration audio in " +
          "Narration Studio, or import or regenerate the required " +
          "audio with the CLI before rendering.",
        action: "Regenerate narration audio in Narration Studio.",
      };
    }
    if (
      lower.includes("hash") ||
      lower.includes("stale") ||
      lower.includes("modified")
    ) {
      return {
        heading: "Narration audio has changed.",
        body:
          "A narration audio file no longer matches its recorded " +
          "fingerprint. Re-synthesize narration in Narration Studio, or " +
          "regenerate or re-import the affected audio with the CLI before " +
          "rendering.",
        action: "Re-synthesize narration audio in Narration Studio.",
      };
    }
    if (
      lower.includes("duration") ||
      lower.includes("overflow") ||
      lower.includes("window")
    ) {
      return {
        heading: "Narration timing is blocked.",
        body:
          "Narration audio does not fit within its scene window. " +
          "Review timing and overflow settings using `vouchreel narration " +
          "review`, then correct the script or audio before rendering.",
        action: "Correct narration timing via the CLI.",
      };
    }
    if (lower.includes("mapping") || lower.includes("segment")) {
      return {
        heading: "Narration script mapping is incomplete.",
        body:
          "The narration script does not map to every workflow step. " +
          "Draft or repair the script using `vouchreel narration draft` " +
          "and review it with `vouchreel narration review` before rendering.",
        action: "Repair the narration script mapping via the CLI.",
      };
    }
    // Fall back to the backend message.
    return {
      heading: "Managed narration is not ready for rendering.",
      body: message,
      action: "Review the narration script and approval state via the CLI, then recheck readiness.",
    };
  }

  // Generic fallback.
  return {
    heading: "Managed narration is not ready for rendering.",
    body: "Review the narration script and approval state before rendering.",
    action: "Resolve the reported issues via the CLI, then recheck readiness.",
  };
}

export type ArtifactViewKind = "video" | "image" | "text" | "binary";

export function artifactViewKind(artifact: RenderArtifact): ArtifactViewKind {
  if (artifact.key === "video" || artifact.kind === "video") return "video";
  if (artifact.kind === "image" || artifact.mediaType.startsWith("image/")) {
    return "image";
  }
  if (
    artifact.kind === "report" ||
    artifact.kind === "log" ||
    artifact.kind === "subtitles" ||
    artifact.mediaType.startsWith("text/") ||
    artifact.mediaType.includes("json") ||
    /\.(json|jsonl|srt|txt|log)$/i.test(artifact.filename)
  ) {
    return "text";
  }
  return "binary";
}

export function isKeyframeArtifact(artifact: RenderArtifact): boolean {
  return (
    artifact.key.startsWith("keyframe-") ||
    artifact.path.startsWith("keyframes/") ||
    /^step-\d+\.png$/i.test(artifact.filename)
  );
}

export function sortKeyframes(
  artifacts: RenderArtifact[],
): RenderArtifact[] {
  const order = (artifact: RenderArtifact): number => {
    const match =
      /keyframe-(\d+)/.exec(artifact.key) ??
      /step-(\d+)/.exec(artifact.filename);
    return match ? Number(match[1]) : Number.MAX_SAFE_INTEGER;
  };
  return [...artifacts].sort((left, right) => {
    const difference = order(left) - order(right);
    return difference !== 0 ? difference : left.key.localeCompare(right.key);
  });
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  const whole = Math.floor(seconds);
  const minutes = Math.floor(whole / 60);
  const remainder = whole % 60;
  if (minutes === 0) return `${seconds.toFixed(1)}s`;
  return `${minutes}:${String(remainder).padStart(2, "0")}`;
}

export interface OutputFactRow {
  label: string;
  value: string;
  muted?: boolean;
  audio?: boolean;
}

export function outputAudioFactText(audio: RenderOutput["audio"]): string {
  if (audio == null) return "No audio track";
  return `${audio.codec} · decode ${audio.decode}`;
}

export function outputNoticeLists(
  visual: RenderOutput["visual"],
): { warnings: string[]; notes: string[] } {
  if (!visual) return { warnings: [], notes: [] };
  const warnings: string[] = [];
  const seenWarnings = new Set<string>();
  for (const warning of visual.warnings ?? []) {
    if (typeof warning !== "string" || warning.trim() === "") continue;
    if (seenWarnings.has(warning)) continue;
    seenWarnings.add(warning);
    warnings.push(warning);
  }
  const notes: string[] = [];
  const seenNotes = new Set<string>();
  for (const note of visual.notes ?? []) {
    if (typeof note !== "string" || note.trim() === "") continue;
    if (seenNotes.has(note) || seenWarnings.has(note)) continue;
    seenNotes.add(note);
    notes.push(note);
  }
  return { warnings, notes };
}

export function outputFactRows(output: RenderOutput): OutputFactRow[] {
  const [width, height] = output.resolution;
  const rows: OutputFactRow[] = [
    { label: "Duration", value: formatDuration(output.durationSeconds) },
    { label: "Resolution", value: `${width}×${height}` },
    { label: "Frame rate", value: `${output.fps} fps` },
    { label: "File size", value: formatBytes(output.bytes) },
    {
      label: "Audio",
      value: outputAudioFactText(output.audio),
      muted: output.audio == null,
      audio: true,
    },
  ];
  if (output.stepsPassed !== null) {
    rows.push({ label: "Steps passed", value: String(output.stepsPassed) });
  }
  if (output.assertionsPassed !== null) {
    rows.push({
      label: "Assertions passed",
      value: String(output.assertionsPassed),
    });
  }
  return rows;
}

export function runIsStale(latest: RenderLatest | null): boolean {
  return latest?.matchesCurrentProject === false;
}

export function renderArtifactPath(runId: string, key: string): string {
  return `/api/projects/render/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(key)}`;
}

/**
 * Owns one object URL at a time and revokes obsolete URLs. Used by the video
 * preview and artifact viewer so blob URLs are released on change or unmount.
 */
export class BlobUrlStore {
  private url: string | null = null;

  constructor(
    private readonly create: (blob: Blob) => string = (blob) =>
      URL.createObjectURL(blob),
    private readonly revoke: (url: string) => void = (url) =>
      URL.revokeObjectURL(url),
  ) {}

  replace(blob: Blob): string {
    this.release();
    this.url = this.create(blob);
    return this.url;
  }

  release(): void {
    if (this.url !== null) {
      this.revoke(this.url);
      this.url = null;
    }
  }

  get current(): string | null {
    return this.url;
  }
}
