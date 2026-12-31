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
