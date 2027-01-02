export interface AppInfo {
  name: string;
  version: string;
  platform: string;
  desktop: boolean;
  homeDirectory: string;
}

export interface RecentProject {
  path: string;
  name: string;
  lastOpenedAt: string | null;
  exists: boolean;
}

export interface WorkflowStep {
  index: number;
  action: string;
  selector: string | null;
  caption: string;
  chapter: string;
  assertions: number;
  hasNarration: boolean;
  zoom: number;
}

export interface CaptionCueEntry {
  text: string;
  start: number;
  end: number;
}

export interface AnnotationEntry {
  text: string;
  placement: string;
  start: number;
  end: number | null;
  offset: number;
}

export interface AssertionEntry {
  kind: string;
  selector: string | null;
  expected: string | null;
}

export interface WorkflowStepDetail {
  index: number;
  action: string;
  selector: string | null;
  text: string | null;
  url: string | null;
  scrollY: number;
  caption: string;
  chapter: string;
  cues: CaptionCueEntry[];
  annotations: AnnotationEntry[];
  pause: number;
  zoom: number;
  transition: number | null;
  highlight: boolean;
  keyframe: boolean;
  observe: string[];
  assertions: AssertionEntry[];
  narrationOffset: number;
  hasNarration: boolean;
}

export interface WorkflowCard {
  eyebrow: string;
  title: string;
  subtitle: string;
  duration: number;
}

export interface WorkflowProjectSettings {
  url: string;
  browserChannel: string | null;
  headless: boolean;
  viewportWidth: number;
  viewportHeight: number;
  timeoutMs: number;
  contextSelector: string;
  capture: { semantics: string; maxText: number };
  visuals: {
    cursor: boolean;
    clickIndicator: boolean;
    highlight: boolean;
    cursorDuration: number;
    transition: number;
    transitionStyle: string;
    easing: string;
    cameraMargin: number;
    cameraMinRatio: number;
    captionMaxLines: number;
  };
  audio: {
    hasBackground: boolean;
    backgroundVolume: number;
    narrationVolume: number;
  };
  branding: {
    name: string;
    accent: string;
    background: string;
    foreground: string;
    font: string;
    fontFile: string;
    hasFontFile: boolean;
    supportedFonts: string[];
    systemDefaultFont: string;
  };
  opening: WorkflowCard;
  closing: WorkflowCard;
}

/** Response of GET /api/projects/document when a project is open. */
export interface WorkflowDocument {
  name: string;
  path: string;
  directory: string;
  yamlName: string;
  sha256: string;
  project: WorkflowProjectSettings;
  /** Where the effective branding values come from. */
  brandingSource: {
    kind: "inline" | "sidecar";
    file: string | null;
    sha256: string | null;
  };
  workflow: WorkflowStepDetail[];
  /** Raw YAML mapping exactly as stored; edited copies are round-tripped. */
  source: Record<string, unknown>;
}

export interface ProjectDetail {
  name: string;
  path: string;
  directory: string;
  yamlName: string;
  url: string;
  stepCount: number;
  workflow: WorkflowStep[];
  opening: { title: string; subtitle: string };
  closing: { title: string; subtitle: string };
  branding: {
    name: string;
    accent: string;
    background: string;
    foreground: string;
  };
  validation: { valid: boolean; problems: string[] };
}

export interface StoredFont {
  /** Project-relative reference, e.g. fonts/MyFont.ttf. */
  path: string;
  name: string;
  originalName: string;
}

/** Typed result of a native file/folder dialog request. */
export type DialogOutcome =
  | { outcome: "selected"; path: string }
  | { outcome: "cancelled" }
  | { outcome: "failed"; code: string; message: string };

export interface NarrationGenerator {
  mode: "evidence" | "user" | "mixed";
  name: string;
}

export interface NarrationEvidenceRef {
  kind: string;
  source: string;
  event_index: number | null;
  time: number | null;
}

export interface NarrationProvenance {
  kind: "evidence" | "user" | "ai_assisted" | "uploaded_audio" | "existing_caption";
  generator: string | null;
  evidence: NarrationEvidenceRef[];
}

export interface NarrationSegment {
  id: string;
  step: number;
  text: string;
  status: "ready" | "needs_review";
  review_reasons: string[];
  overflow: "block" | "spill";
  provenance: NarrationProvenance;
  uploaded_audio: string | null;
  // Additive omission extension. Required segments keep their pre-omission
  // shape; omitted segments keep identity and are excluded from synthesis.
  disposition: "required" | "omitted";
  omission_reason:
    | "self_explanatory"
    | "transition_only"
    | "on_screen_text"
    | "other"
    | null;
  /** Effective review state after applying completeness rules to stored status. */
  review_state: "ready" | "needs_review" | "omitted";
  /** Reasons explaining the effective review state. */
  review_issues: string[];
}

export interface NarrationScriptPayload {
  schema_version: 1;
  generator: NarrationGenerator;
  segments: NarrationSegment[];
}

export interface NarrationApprovalState {
  state: "approved" | "not_approved" | "stale" | "invalid";
  reasons: string[];
}

export interface NarrationReviewSegment extends NarrationSegment {
  /** Workflow action at the same 1-based step, or null when out of range. */
  action: string | null;
}

/** Narration review payload from the engine, copied verbatim plus blockers. */
export interface NarrationReview {
  project: string;
  script: string;
  schema_version: 1;
  generator: NarrationGenerator;
  approval: NarrationApprovalState;
  mapping_valid: boolean;
  validation_errors: string[];
  blockers: string[];
  summary: {
    segments: number;
    ready: number;
    needs_review: number;
    omitted: number;
  };
  segments: NarrationReviewSegment[];
}

/** GET/POST state for narration/script.yaml. */
export interface NarrationScriptState {
  available: boolean;
  scriptPath: string;
  /** SHA-256 of the script file, or null when no file exists. */
  scriptSha256: string | null;
  script: NarrationScriptPayload | null;
  review: NarrationReview | null;
}

/** Draft and preview responses include the candidate script and review. */
export interface NarrationCandidateResponse {
  script: NarrationScriptPayload;
  review: NarrationReview;
}

/** TTS engine configuration persisted in the project document. */
export interface TtsConfig {
  engine: "sapi" | "sherpa" | "provider";
  provider_spec: string | null;
  voice: string | null;
  model_dir: string | null;
  speaker_id: number | null;
  lexicon: string[] | null;
  options: Record<string, unknown>;
  settings_sha256: string | null;
}

/** Current TTS configuration state for the active project. */
export interface NarrationTtsState {
  tts: TtsConfig | null;
  settings_sha256: string | null;
  /** Project document hash used as the optimistic-concurrency token on save. */
  documentSha256: string | null;
}

/** Available TTS engine with availability diagnostics. */
export interface EngineInfo {
  engine: "sapi" | "sherpa" | "provider";
  available: boolean;
  diagnostic: string | null;
  install_hint: string | null;
}

/** SAPI5 voice reported by the local Windows driver. */
export interface SapiVoice {
  id: string;
  name: string;
  /** Canonical identity to submit back: the driver id, or the name when the driver reports no id. */
  value: string;
  languages: string[];
  gender: string | null;
}

/** Available engines response. */
export interface NarrationEnginesResponse {
  engines: EngineInfo[];
}

/** Available voices response. */
export interface NarrationVoicesResponse {
  voices: SapiVoice[];
  error?: string;
}

/** Validated TTS configuration response. */
export interface NarrationValidateTtsResponse {
  config: TtsConfig;
}

/** Saved TTS configuration response (same shape as the current-TTS read). */
export type NarrationSaveTtsResponse = NarrationTtsState;

/** Response of POST /api/projects/narration/approve. */
export interface NarrationApproveResponse {
  approval: NarrationApprovalState;
  tts: TtsConfig | null;
  script_sha256: string;
  workflow_sha256: string;
  settings_sha256: string | null;
  /** Canonical synthesis-configuration digest (same value as settings_sha256). */
  synthesis_settings_sha256?: string | null;
  blockers: string[];
}

/** Per-segment audio read model (GUI-06.3.3). */
export interface NarrationAudioSegment {
  id: string;
  step: number;
  disposition: string;
  omissionReason: string | null;
  uploadedAudio: string | null;
  available: boolean;
  freshness: "current" | "stale" | "missing" | "omitted";
  source: string | null;
  audio: string | null;
  durationSeconds: number | null;
  codec: string | null;
  sampleRate: number | null;
  channels: number | null;
  engine: string | null;
  voice: string | null;
  settingsSha256: string | null;
  error: string | null;
}

/** Grounded audio state for the saved script (GUI-06.3.3). */
export interface NarrationAudioState {
  scriptAvailable: boolean;
  approval: NarrationApprovalState;
  blockers: string[];
  tts: TtsConfig | null;
  settingsSha256: string | null;
  engineAvailable: boolean;
  engineDiagnostic: string | null;
  canSynthesize: boolean;
  readyReasons: string[];
  manifestError: string | null;
  segments: NarrationAudioSegment[];
}

/** Synthesis counts from the engine result (GUI-06.3.3). */
export interface NarrationSynthesisCounts {
  generated: number;
  uploaded: number;
  reused_cache: number;
  omitted: number;
}

/** Response of GET /api/projects/narration/synthesis. */
export interface NarrationSynthesisStatus {
  job: JobSummary | null;
  result: {
    manifest?: string;
    approval_sha256?: string;
    engine?: string | null;
    voice?: string | null;
    counts?: NarrationSynthesisCounts;
    segments?: Array<Record<string, unknown>>;
  } | null;
  audio: NarrationAudioState;
}

export interface ProjectPreview {
  ok: boolean;
  name: string;
  parent: string;
  destination: string | null;
  problems: string[];
}

/** Closed report-level statuses from vouchreel.verification.REPORT_STATUSES. */
export type VerificationStatus =
  | "PASS"
  | "FAIL"
  | "UNVERIFIED"
  | "OBSERVED"
  | "NOT_ASSERTED";

/**
 * Field names below mirror verification-report.json exactly (snake_case):
 * the API copies the engine's report verbatim rather than re-mapping it.
 */
export interface VerificationEventRef {
  event_index: number;
  kind: string | null;
  time: number | null;
  step: number | null;
  role: string;
}

export interface VerificationActual {
  field: string;
  value: unknown;
}

export interface VerificationAssertionEvidence {
  actual_available: boolean;
  unavailable_reason: string | null;
  observation_source: string | null;
  target_present: boolean | null;
  outcome_id: string;
  keyframe: string | null;
  event_refs: VerificationEventRef[];
}

export interface VerificationAssertionResult {
  id: string;
  index: number;
  kind: string;
  selector: string | null;
  expected: string | null;
  status: VerificationStatus;
  reason: string;
  raw_status: string | null;
  raw_reason: string | null;
  duration_ms: number | null;
  actual: VerificationActual | null;
  evidence: VerificationAssertionEvidence;
}

export interface VerificationStepEvidence {
  outcome_id: string;
  contradictions: Record<string, unknown>[];
  unverified_changes: unknown[];
  warnings: unknown[];
  stability: Record<string, unknown> | null;
  url: { before: string | null; after: string | null } | null;
  keyframe: string | null;
  event_refs: VerificationEventRef[];
}

export interface VerificationStepResult {
  step: number;
  action: string;
  status: VerificationStatus;
  reason: string;
  raw_status: string | null;
  raw_reason: string | null;
  assertions: VerificationAssertionResult[];
  evidence: VerificationStepEvidence;
}

/** Shape of verification-report.json (schema 1), copied verbatim by the API. */
export interface VerificationReport {
  schema: number;
  project: { source: string | null; url: string | null; sha256: string };
  events: {
    count: number;
    capture_complete: boolean;
    capture_meta: Record<string, unknown> | null;
  };
  execution: {
    stopped: boolean;
    step: number | null;
    error: { category: string | null; reason: string | null } | null;
  };
  summary: {
    status: VerificationStatus;
    reason: string;
    has_assertions: boolean;
    steps: { total: number; passed: number; failed: number; unverified: number; observed: number };
    assertions: { total: number; passed: number; failed: number; unverified: number };
  };
  steps: VerificationStepResult[];
  warnings: string[];
}

/** Response of GET /api/projects/verification. */
export interface VerificationLatest {
  available: boolean;
  runId: string | null;
  /** Project-relative path of the report file, when available. */
  reportPath: string | null;
  /** Whether the report's project hash matches the currently loaded project. */
  matchesCurrentProject: boolean | null;
  report: VerificationReport | null;
  /** Active verification job for the current project only (null for another project's job). */
  activeJob: JobSummary | null;
}

export interface JobSummary {
  id: string;
  kind: string;
  title: string;
  state: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  progress: number;
  message: string;
  error: { code: string; message: string } | null;
}

/** Render preflight check from GET /api/projects/render/preflight. */
export type RenderPreflightStatus = "PASS" | "WARNING" | "FAIL" | "INFO";

export interface RenderPreflightCheck {
  name: string;
  status: RenderPreflightStatus;
  message: string;
  remediation: string | null;
}

export interface RenderPreflightNarration {
  managed: boolean;
  state: string;
  ready: boolean;
  reasons: string[];
  message: string | null;
}

export interface RenderPreflight {
  checkedAt: string;
  projectSha256: string;
  ready: boolean;
  blockingCount: number;
  warningCount: number;
  checks: RenderPreflightCheck[];
  narration: RenderPreflightNarration;
}

/** Live render progress from GET /api/projects/render (GUI-05.3). */
export type RenderStage =
  | "preflight"
  | "capture"
  | "compose"
  | "encode"
  | "validate";

export interface RenderProgress {
  jobId: string;
  runId: string;
  state: "active" | "completed" | "failed";
  stage: RenderStage | null;
  stageLabel: string | null;
  message: string;
  captureStep: number | null;
  captureTotal: number | null;
}

export interface RenderArtifact {
  key: string;
  label: string;
  filename: string;
  mediaType: string;
  kind: string;
  path: string;
  bytes: number;
}

export interface RenderOutput {
  filename: string;
  durationSeconds: number;
  resolution: [number, number];
  fps: number;
  decode: string;
  bytes: number;
  audio: { codec: string; decode: string } | null;
  stepsPassed: number | null;
  assertionsPassed: number | null;
  visual: {
    summary: Record<string, unknown> | null;
    warnings: string[];
    notes: string[];
    report: string;
  } | null;
}

export interface RenderRun {
  runId: string;
  runPath: string;
  jobId: string | null;
  status: "succeeded" | "failed" | "incomplete";
  projectSha256: string | null;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  outputPath: string | null;
  output: RenderOutput | null;
  error: { code: string; message: string } | null;
  artifacts: RenderArtifact[];
}

/** Response of GET /api/projects/render. */
export interface RenderLatest {
  available: boolean;
  runId: string | null;
  runPath: string | null;
  matchesCurrentProject: boolean | null;
  run: RenderRun | null;
  activeJob: JobSummary | null;
  progress: RenderProgress | null;
}

export interface RenderStartResponse {
  job: JobSummary;
  runId: string;
  runPath: string;
}
