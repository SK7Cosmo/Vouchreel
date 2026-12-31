import type { WorkflowDocument } from "../types";

/**
 * Local, editable Presentation Editor draft (GUI-03).
 *
 * The document is still the single source of truth: this module converts the
 * effective read model into editable text/boolean values, validates the same
 * constraints as `vouchreel/config.py`, and serializes only changed fields
 * back onto a deep clone of the raw YAML document. Everything the editor does
 * not own (assertions, observe selectors, narration, keyframe flags, capture
 * settings, sidecar references, unknown keys) stays untouched in `source`.
 *
 * Numbers are kept as the raw text typed by the user so blank or malformed
 * input is reported by validation instead of silently rewritten.
 */

export interface DraftCue {
  id: number;
  text: string;
  start: string;
  end: string;
}

export interface DraftAnnotation {
  id: number;
  text: string;
  placement: string;
  start: string;
  end: string;
  offset: string;
}

export interface DraftCard {
  eyebrow: string;
  title: string;
  subtitle: string;
  duration: string;
}

export interface DraftVisuals {
  cursor: boolean;
  clickIndicator: boolean;
  highlight: boolean;
  cursorDuration: string;
  transition: string;
  transitionStyle: string;
  easing: string;
  cameraMargin: string;
  cameraMinRatio: string;
  captionMaxLines: string;
}

export interface DraftAudio {
  backgroundVolume: string;
  narrationVolume: string;
}

export interface DraftBranding {
  name: string;
  accent: string;
  background: string;
  foreground: string;
  font: string;
  /** Optional raw custom font path; empty means use the system font. */
  fontFile: string;
}

export interface DraftScene {
  /** Stable identity from the saved raw workflow position (1-based). */
  key: number;
  action: string;
  selector: string;
  caption: string;
  chapter: string;
  cues: DraftCue[];
  annotations: DraftAnnotation[];
  pause: string;
  zoom: string;
  /** Empty string means "use the project default" (model value null). */
  transition: string;
  highlight: boolean;
  // Read-only metadata carried for storyboard labels and preserved untouched.
  keyframe: boolean;
  hasNarration: boolean;
  assertionCount: number;
}

export interface DraftPresentation {
  scenes: DraftScene[];
  visuals: DraftVisuals;
  audio: DraftAudio;
  branding: DraftBranding;
  opening: DraftCard;
  closing: DraftCard;
}

export const ANNOTATION_PLACEMENTS = ["above", "below", "left", "right"] as const;
export const TRANSITION_STYLES = ["fade", "cut"] as const;
export const CAMERA_EASINGS = ["cosine", "linear"] as const;

const HEX_COLOR = /^#[0-9a-fA-F]{6}$/;

/* ------------------------------------------------------------------ */
/* Branding font options and colour contrast helpers                   */
/* ------------------------------------------------------------------ */

/** Mirrors vouchreel/fonts.py. System Default maps to the schema default. */
export const SYSTEM_DEFAULT_FONT = "Arial";
export const SUPPORTED_FONT_FAMILIES = [
  "Arial",
  "Calibri",
  "Consolas",
  "Courier New",
  "Georgia",
  "Segoe UI",
  "Tahoma",
  "Times New Roman",
  "Trebuchet MS",
  "Verdana",
] as const;

/** UI sentinel values for the font selector; never written to YAML. */
export const FONT_SELECTION_SYSTEM = "__system__";
export const FONT_SELECTION_CUSTOM = "__custom__";
export const FONT_SELECTION_LEGACY = "__legacy__";

export function isSupportedFont(font: string): boolean {
  return (SUPPORTED_FONT_FAMILIES as readonly string[]).includes(font);
}

/**
 * Which font dropdown choice corresponds to the current branding values.
 * A project-managed custom font file takes precedence over the family name.
 */
export function brandingFontSelection(branding: DraftBranding): string {
  if (branding.fontFile.trim() !== "") return FONT_SELECTION_CUSTOM;
  if (branding.font === SYSTEM_DEFAULT_FONT) return FONT_SELECTION_SYSTEM;
  if (isSupportedFont(branding.font)) return branding.font;
  return FONT_SELECTION_LEGACY;
}

export function fontFileDisplayName(fontFile: string): string {
  const normalized = fontFile.trim().replace(/\\/g, "/");
  const parts = normalized.split("/").filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : "";
}

export function isAbsoluteFontPath(fontFile: string): boolean {
  const value = fontFile.trim();
  return (
    /^[A-Za-z]:[\\/]/.test(value) ||
    value.startsWith("\\\\") ||
    value.startsWith("/")
  );
}

export function isSupportedFontFileReference(fontFile: string): boolean {
  const lower = fontFile.trim().toLowerCase();
  return lower.endsWith(".ttf") || lower.endsWith(".otf");
}

function hexToRgb(color: string): [number, number, number] | null {
  if (!HEX_COLOR.test(color)) return null;
  const value = color.slice(1);
  return [
    parseInt(value.slice(0, 2), 16),
    parseInt(value.slice(2, 4), 16),
    parseInt(value.slice(4, 6), 16),
  ];
}

function linearChannel(channel: number): number {
  const srgb = channel / 255;
  return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
}

export function relativeLuminance(color: string): number | null {
  const rgb = hexToRgb(color);
  if (!rgb) return null;
  const [red, green, blue] = rgb.map(linearChannel) as [
    number,
    number,
    number,
  ];
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/** WCAG contrast ratio, or null when either colour is not valid hex. */
export function contrastRatio(
  foreground: string,
  background: string,
): number | null {
  const first = relativeLuminance(foreground);
  const second = relativeLuminance(background);
  if (first === null || second === null) return null;
  const lighter = Math.max(first, second);
  const darker = Math.min(first, second);
  return (lighter + 0.05) / (darker + 0.05);
}

export const MIN_READABLE_CONTRAST = 4.5;

function numberText(value: number): string {
  return String(value);
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function toDraftPresentation(document: WorkflowDocument): DraftPresentation {
  return {
    scenes: document.workflow.map((step) => ({
      key: step.index,
      action: step.action,
      selector: step.selector ?? "",
      caption: step.caption,
      chapter: step.chapter,
      cues: step.cues.map((cue, index) => ({
        id: index + 1,
        text: cue.text,
        start: numberText(cue.start),
        end: numberText(cue.end),
      })),
      annotations: step.annotations.map((annotation, index) => ({
        id: index + 1,
        text: annotation.text,
        placement: annotation.placement,
        start: numberText(annotation.start),
        end: annotation.end === null ? "" : numberText(annotation.end),
        offset: numberText(annotation.offset),
      })),
      pause: numberText(step.pause),
      zoom: numberText(step.zoom),
      transition: step.transition === null ? "" : numberText(step.transition),
      highlight: step.highlight,
      keyframe: step.keyframe,
      hasNarration: step.hasNarration,
      assertionCount: step.assertions.length,
    })),
    visuals: {
      cursor: document.project.visuals.cursor,
      clickIndicator: document.project.visuals.clickIndicator,
      highlight: document.project.visuals.highlight,
      cursorDuration: numberText(document.project.visuals.cursorDuration),
      transition: numberText(document.project.visuals.transition),
      transitionStyle: document.project.visuals.transitionStyle,
      easing: document.project.visuals.easing,
      cameraMargin: numberText(document.project.visuals.cameraMargin),
      cameraMinRatio: numberText(document.project.visuals.cameraMinRatio),
      captionMaxLines: numberText(document.project.visuals.captionMaxLines),
    },
    audio: {
      backgroundVolume: numberText(document.project.audio.backgroundVolume),
      narrationVolume: numberText(document.project.audio.narrationVolume),
    },
    branding: {
      name: document.project.branding.name,
      accent: document.project.branding.accent,
      background: document.project.branding.background,
      foreground: document.project.branding.foreground,
      font: document.project.branding.font,
      fontFile: document.project.branding.fontFile ?? "",
    },
    opening: {
      eyebrow: document.project.opening.eyebrow,
      title: document.project.opening.title,
      subtitle: document.project.opening.subtitle,
      duration: numberText(document.project.opening.duration),
    },
    closing: {
      eyebrow: document.project.closing.eyebrow,
      title: document.project.closing.title,
      subtitle: document.project.closing.subtitle,
      duration: numberText(document.project.closing.duration),
    },
  };
}

/** True when the raw project references an external branding sidecar file. */
export function brandingIsSidecar(source: Record<string, unknown>): boolean {
  return typeof source.branding === "string";
}

export function presentationSignature(draft: DraftPresentation): string {
  return JSON.stringify(draft);
}

export function isPresentationDirty(
  draft: DraftPresentation,
  baseline: DraftPresentation,
): boolean {
  return presentationSignature(draft) !== presentationSignature(baseline);
}

export function isSceneDirty(
  scene: DraftScene,
  baseline: DraftScene | undefined,
): boolean {
  if (!baseline) return false;
  return JSON.stringify(scene) !== JSON.stringify(baseline);
}

/** Restore one scene's saved values while keeping its current position. */
export function revertDraftScene(
  draft: DraftPresentation,
  baseline: DraftPresentation,
  key: number,
): DraftPresentation {
  const saved = baseline.scenes.find((scene) => scene.key === key);
  if (!saved) return draft;
  const next = clone(saved);
  return {
    ...draft,
    scenes: draft.scenes.map((scene) => (scene.key === key ? next : scene)),
  };
}

/** Restore the entire presentation draft from its saved baseline. */
export function revertDraftPresentation(baseline: DraftPresentation): DraftPresentation {
  return clone(baseline);
}

export function updateScene(
  draft: DraftPresentation,
  key: number,
  patch: Partial<DraftScene>,
): DraftPresentation {
  return {
    ...draft,
    scenes: draft.scenes.map((scene) =>
      scene.key === key ? { ...scene, ...patch, key: scene.key } : scene,
    ),
  };
}

/** Move a scene to a target zero-based position, keeping every field intact. */
export function moveScene(
  draft: DraftPresentation,
  key: number,
  toIndex: number,
): DraftPresentation {
  const from = draft.scenes.findIndex((scene) => scene.key === key);
  if (from < 0) return draft;
  const target = Math.min(Math.max(0, toIndex), draft.scenes.length - 1);
  if (target === from) return draft;
  const scenes = draft.scenes.slice();
  const [moved] = scenes.splice(from, 1);
  scenes.splice(target, 0, moved);
  return { ...draft, scenes };
}

export function moveSceneBy(
  draft: DraftPresentation,
  key: number,
  direction: -1 | 1,
): DraftPresentation {
  const from = draft.scenes.findIndex((scene) => scene.key === key);
  if (from < 0) return draft;
  return moveScene(draft, key, from + direction);
}

export function updateVisuals(
  draft: DraftPresentation,
  patch: Partial<DraftVisuals>,
): DraftPresentation {
  return { ...draft, visuals: { ...draft.visuals, ...patch } };
}

export function updateAudio(
  draft: DraftPresentation,
  patch: Partial<DraftAudio>,
): DraftPresentation {
  return { ...draft, audio: { ...draft.audio, ...patch } };
}

export function updateBranding(
  draft: DraftPresentation,
  patch: Partial<DraftBranding>,
): DraftPresentation {
  return { ...draft, branding: { ...draft.branding, ...patch } };
}

export function updateCard(
  draft: DraftPresentation,
  which: "opening" | "closing",
  patch: Partial<DraftCard>,
): DraftPresentation {
  return { ...draft, [which]: { ...draft[which], ...patch } };
}

function maxId(items: { id: number }[]): number {
  return items.reduce((highest, item) => Math.max(highest, item.id), 0);
}

export function addCue(
  draft: DraftPresentation,
  baseline: DraftPresentation,
  key: number,
): DraftPresentation {
  const scene = draft.scenes.find((item) => item.key === key);
  if (!scene) return draft;
  const baseScene = baseline.scenes.find((item) => item.key === key);
  const id = Math.max(maxId(scene.cues), maxId(baseScene?.cues ?? [])) + 1;
  return updateScene(draft, key, {
    cues: [...scene.cues, { id, text: "", start: "0", end: "2" }],
  });
}

export function updateCue(
  draft: DraftPresentation,
  key: number,
  cueId: number,
  patch: Partial<Omit<DraftCue, "id">>,
): DraftPresentation {
  const scene = draft.scenes.find((item) => item.key === key);
  if (!scene) return draft;
  return updateScene(draft, key, {
    cues: scene.cues.map((cue) => (cue.id === cueId ? { ...cue, ...patch, id: cue.id } : cue)),
  });
}

export function removeCue(
  draft: DraftPresentation,
  key: number,
  cueId: number,
): DraftPresentation {
  const scene = draft.scenes.find((item) => item.key === key);
  if (!scene) return draft;
  return updateScene(draft, key, {
    cues: scene.cues.filter((cue) => cue.id !== cueId),
  });
}

export function addAnnotation(
  draft: DraftPresentation,
  baseline: DraftPresentation,
  key: number,
): DraftPresentation {
  const scene = draft.scenes.find((item) => item.key === key);
  if (!scene) return draft;
  const baseScene = baseline.scenes.find((item) => item.key === key);
  const id = Math.max(
    maxId(scene.annotations),
    maxId(baseScene?.annotations ?? []),
  ) + 1;
  return updateScene(draft, key, {
    annotations: [
      ...scene.annotations,
      { id, text: "", placement: "above", start: "0", end: "", offset: "0" },
    ],
  });
}

export function updateAnnotation(
  draft: DraftPresentation,
  key: number,
  annotationId: number,
  patch: Partial<Omit<DraftAnnotation, "id">>,
): DraftPresentation {
  const scene = draft.scenes.find((item) => item.key === key);
  if (!scene) return draft;
  return updateScene(draft, key, {
    annotations: scene.annotations.map((annotation) =>
      annotation.id === annotationId
        ? { ...annotation, ...patch, id: annotation.id }
        : annotation,
    ),
  });
}

export function removeAnnotation(
  draft: DraftPresentation,
  key: number,
  annotationId: number,
): DraftPresentation {
  const scene = draft.scenes.find((item) => item.key === key);
  if (!scene) return draft;
  return updateScene(draft, key, {
    annotations: scene.annotations.filter((annotation) => annotation.id !== annotationId),
  });
}

/* ------------------------------------------------------------------ */
/* Validation (mirrors vouchreel/config.py; backend stays authoritative) */
/* ------------------------------------------------------------------ */

export type IssueSeverity = "error" | "warning" | "info";

export type SceneField =
  | "caption"
  | "chapter"
  | "cues"
  | "annotations"
  | "pause"
  | "zoom"
  | "transition"
  | "highlight";

export type ProjectField =
  | "visuals.cursorDuration"
  | "visuals.transition"
  | "visuals.transitionStyle"
  | "visuals.easing"
  | "visuals.cameraMargin"
  | "visuals.cameraMinRatio"
  | "visuals.captionMaxLines"
  | "audio.backgroundVolume"
  | "audio.narrationVolume"
  | "branding.name"
  | "branding.accent"
  | "branding.background"
  | "branding.foreground"
  | "branding.font"
  | "branding.fontFile"
  | "opening.eyebrow"
  | "opening.title"
  | "opening.subtitle"
  | "opening.duration"
  | "closing.eyebrow"
  | "closing.title"
  | "closing.subtitle"
  | "closing.duration";

export interface SceneDraftIssue {
  scope: "scene";
  sceneKey: number;
  field: SceneField;
  cueId?: number;
  annotationId?: number;
  severity: IssueSeverity;
  message: string;
}

export interface ProjectDraftIssue {
  scope: "project";
  field: ProjectField;
  severity: IssueSeverity;
  message: string;
}

export type DraftIssue = SceneDraftIssue | ProjectDraftIssue;

function parseNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

function validateSceneLocal(scene: DraftScene): SceneDraftIssue[] {
  const issues: SceneDraftIssue[] = [];
  const push = (
    field: SceneField,
    severity: IssueSeverity,
    message: string,
    extra: { cueId?: number; annotationId?: number } = {},
  ) => {
    issues.push({ scope: "scene", sceneKey: scene.key, field, severity, message, ...extra });
  };

  const pause = parseNumber(scene.pause);
  if (pause === null || pause < 0 || pause > 90) {
    push("pause", "error", "Pause must be a number between 0 and 90 seconds.");
  }

  const zoom = parseNumber(scene.zoom);
  if (zoom === null || zoom < 1 || zoom > 1.65) {
    push("zoom", "error", "Zoom must be between 1.00 and 1.65.");
  }

  if (scene.transition.trim() !== "") {
    const transition = parseNumber(scene.transition);
    if (transition === null || transition < 0.1 || transition > 2) {
      push(
        "transition",
        "error",
        "Transition must be empty (project default) or between 0.1 and 2 seconds.",
      );
    }
  }

  for (const cue of scene.cues) {
    if (cue.text.trim() === "") {
      push("cues", "error", "Caption cue text must not be empty.", { cueId: cue.id });
    }
    const start = parseNumber(cue.start);
    const end = parseNumber(cue.end);
    if (start === null) {
      push("cues", "error", "Cue start must be a number of seconds.", { cueId: cue.id });
    } else if (start < 0) {
      push("cues", "error", "Cue start must be 0 or greater.", { cueId: cue.id });
    }
    if (end === null) {
      push("cues", "error", "Cue end must be a number of seconds.", { cueId: cue.id });
    } else if (start !== null && end <= start) {
      push("cues", "error", "Cue end must be greater than its start.", { cueId: cue.id });
    }
  }

  for (const annotation of scene.annotations) {
    if (annotation.text.trim() === "") {
      push("annotations", "error", "Annotation text must not be empty.", {
        annotationId: annotation.id,
      });
    }
    if (!ANNOTATION_PLACEMENTS.includes(annotation.placement as never)) {
      push("annotations", "error", "Choose a placement: above, below, left or right.", {
        annotationId: annotation.id,
      });
    }
    const start = parseNumber(annotation.start);
    const end = annotation.end.trim() === "" ? null : parseNumber(annotation.end);
    if (start === null) {
      push("annotations", "error", "Annotation start must be a number of seconds.", {
        annotationId: annotation.id,
      });
    } else if (start < 0) {
      push("annotations", "error", "Annotation start must be 0 or greater.", {
        annotationId: annotation.id,
      });
    }
    if (annotation.end.trim() !== "") {
      if (end === null) {
        push("annotations", "error", "Annotation end must be a number of seconds.", {
          annotationId: annotation.id,
        });
      } else if (start !== null && end <= start) {
        push("annotations", "error", "Annotation end must be greater than its start.", {
          annotationId: annotation.id,
        });
      }
    }
    if (parseNumber(annotation.offset) === null) {
      push("annotations", "error", "Annotation offset must be a number.", {
        annotationId: annotation.id,
      });
    }
  }

  if (scene.cues.length > 0) {
    push(
      "cues",
      "info",
      "Timed cues replace this scene's caption while it plays.",
    );
  }
  if (zoom !== null && zoom > 1) {
    push(
      "zoom",
      "info",
      "Zoom is applied at render against the captured target element; framing is computed then.",
    );
  }

  return issues;
}

function validateProjectLocal(draft: DraftPresentation): ProjectDraftIssue[] {
  const issues: ProjectDraftIssue[] = [];
  const push = (field: ProjectField, severity: IssueSeverity, message: string) => {
    issues.push({ scope: "project", field, severity, message });
  };
  const range = (
    field: ProjectField,
    raw: string,
    min: number,
    max: number,
    message: string,
    whole = false,
  ) => {
    const value = parseNumber(raw);
    if (
      value === null ||
      value < min ||
      value > max ||
      (whole && !Number.isInteger(value))
    ) {
      push(field, "error", message);
    }
  };

  const { visuals, audio, branding, opening, closing } = draft;

  range(
    "visuals.cursorDuration",
    visuals.cursorDuration,
    0.1,
    3,
    "Cursor duration must be between 0.1 and 3 seconds.",
  );
  range(
    "visuals.transition",
    visuals.transition,
    0.1,
    2,
    "Transition must be between 0.1 and 2 seconds.",
  );
  if (!TRANSITION_STYLES.includes(visuals.transitionStyle as never)) {
    push("visuals.transitionStyle", "error", "Transition style must be fade or cut.");
  }
  if (!CAMERA_EASINGS.includes(visuals.easing as never)) {
    push("visuals.easing", "error", "Easing must be cosine or linear.");
  }
  range(
    "visuals.cameraMargin",
    visuals.cameraMargin,
    0,
    0.4,
    "Camera margin must be between 0 and 0.4.",
  );
  range(
    "visuals.cameraMinRatio",
    visuals.cameraMinRatio,
    0.1,
    1,
    "Camera minimum ratio must be between 0.1 and 1.",
  );
  range(
    "visuals.captionMaxLines",
    visuals.captionMaxLines,
    1,
    4,
    "Maximum caption lines must be a whole number between 1 and 4.",
    true,
  );
  range(
    "audio.backgroundVolume",
    audio.backgroundVolume,
    0,
    1,
    "Background volume must be between 0 and 1.",
  );
  range(
    "audio.narrationVolume",
    audio.narrationVolume,
    0,
    1,
    "Narration volume must be between 0 and 1.",
  );

  if (!HEX_COLOR.test(branding.accent)) {
    push("branding.accent", "error", "Accent must be a 6-digit hex color like #40D6A4.");
  }
  if (!HEX_COLOR.test(branding.background)) {
    push(
      "branding.background",
      "error",
      "Background must be a 6-digit hex color like #101C2B.",
    );
  }
  if (!HEX_COLOR.test(branding.foreground)) {
    push(
      "branding.foreground",
      "error",
      "Foreground must be a 6-digit hex color like #FFFFFF.",
    );
  }
  if (!isSupportedFont(branding.font)) {
    push(
      "branding.font",
      "warning",
      `Font family '${branding.font}' is not in the supported list; choose a supported family or a custom font file.`,
    );
  }
  const fontFile = branding.fontFile.trim();
  if (fontFile !== "") {
    const problems: string[] = [];
    if (isAbsoluteFontPath(fontFile)) {
      problems.push("use a project-relative path, not an absolute machine path");
    }
    if (!isSupportedFontFileReference(fontFile)) {
      problems.push("use a .ttf or .otf file inside the project");
    }
    if (problems.length > 0) {
      push(
        "branding.fontFile",
        "warning",
        `Font file reference: ${problems.join("; ")}.`,
      );
    }
  }
  const contrast = contrastRatio(branding.foreground, branding.background);
  if (contrast !== null && contrast < MIN_READABLE_CONTRAST) {
    push(
      "branding.foreground",
      "warning",
      `Low contrast (${contrast.toFixed(2)}:1) between foreground and background; text may be hard to read.`,
    );
  }

  range(
    "opening.duration",
    opening.duration,
    2,
    20,
    "Opening card duration must be between 2 and 20 seconds.",
  );
  range(
    "closing.duration",
    closing.duration,
    2,
    20,
    "Closing card duration must be between 2 and 20 seconds.",
  );

  return issues;
}

export function validateScene(scene: DraftScene): SceneDraftIssue[] {
  return validateSceneLocal(scene);
}

export function validateProject(draft: DraftPresentation): ProjectDraftIssue[] {
  return validateProjectLocal(draft);
}

export function validateDraft(draft: DraftPresentation): DraftIssue[] {
  return [
    ...draft.scenes.flatMap((scene) => validateSceneLocal(scene)),
    ...validateProjectLocal(draft),
  ];
}

export function countIssues(
  issues: DraftIssue[],
): { errors: number; warnings: number; info: number } {
  let errors = 0;
  let warnings = 0;
  let info = 0;
  for (const issue of issues) {
    if (issue.severity === "error") errors += 1;
    else if (issue.severity === "warning") warnings += 1;
    else info += 1;
  }
  return { errors, warnings, info };
}

/* ------------------------------------------------------------------ */
/* Serialization back into the raw project document                    */
/* ------------------------------------------------------------------ */

type RawRecord = Record<string, unknown>;

function isRecord(value: unknown): value is RawRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function cuesEqual(left: DraftCue[], right: DraftCue[]): boolean {
  if (left.length !== right.length) return false;
  return left.every((cue, index) => {
    const other = right[index];
    return (
      other !== undefined &&
      cue.text === other.text &&
      cue.start === other.start &&
      cue.end === other.end
    );
  });
}

function annotationsEqual(
  left: DraftAnnotation[],
  right: DraftAnnotation[],
): boolean {
  if (left.length !== right.length) return false;
  return left.every((annotation, index) => {
    const other = right[index];
    return (
      other !== undefined &&
      annotation.text === other.text &&
      annotation.placement === other.placement &&
      annotation.start === other.start &&
      annotation.end === other.end &&
      annotation.offset === other.offset
    );
  });
}

export interface SerializedPresentationDraft {
  patch: Record<string, unknown>;
  /** 1-based scene positions in draft order that have edited field values. */
  changedScenes: number[];
  orderChanged: boolean;
  changedProject: boolean;
}

export function serializeDraft(
  source: Record<string, unknown>,
  draft: DraftPresentation,
  baseline: DraftPresentation,
): SerializedPresentationDraft {
  const cloneSource = clone(source);
  const patch: RawRecord = {};
  const baselineByKey = new Map(
    baseline.scenes.map((scene) => [scene.key, scene] as const),
  );
  const orderChanged =
    draft.scenes.length !== baseline.scenes.length ||
    draft.scenes.some((scene, index) => scene.key !== baseline.scenes[index]?.key);
  const rawWorkflow = Array.isArray(cloneSource.workflow) ? cloneSource.workflow : [];
  const nextWorkflow: RawRecord[] = [];
  const changedScenes: number[] = [];

  draft.scenes.forEach((scene, position) => {
    const baseScene = baselineByKey.get(scene.key);
    const rawIndex = scene.key - 1;
    const original = rawIndex >= 0 && rawIndex < rawWorkflow.length
      ? rawWorkflow[rawIndex]
      : undefined;
    const raw: RawRecord = isRecord(original) ? original : {};
    let changed = false;

    if (baseScene) {
      if (scene.caption !== baseScene.caption) {
        raw.caption = scene.caption;
        changed = true;
      }
      if (scene.chapter !== baseScene.chapter) {
        raw.chapter = scene.chapter;
        changed = true;
      }
      if (scene.pause !== baseScene.pause) {
        const value = parseNumber(scene.pause);
        if (value !== null) {
          raw.pause = value;
          changed = true;
        }
      }
      if (scene.zoom !== baseScene.zoom) {
        const value = parseNumber(scene.zoom);
        if (value !== null) {
          raw.zoom = value;
          changed = true;
        }
      }
      if (scene.transition !== baseScene.transition) {
        if (scene.transition.trim() === "") {
          raw.transition = null;
          changed = true;
        } else {
          const value = parseNumber(scene.transition);
          if (value !== null) {
            raw.transition = value;
            changed = true;
          }
        }
      }
      if (scene.highlight !== baseScene.highlight) {
        raw.highlight = scene.highlight;
        changed = true;
      }

      if (!cuesEqual(scene.cues, baseScene.cues)) {
        const rawCues = Array.isArray(raw.cues) ? raw.cues : [];
        raw.cues = scene.cues.map((cue) => {
          const baseCue = baseScene.cues.find((item) => item.id === cue.id);
          const rawCueIndex = cue.id - 1;
          const entry: RawRecord =
            baseCue &&
            rawCueIndex >= 0 &&
            rawCueIndex < rawCues.length &&
            isRecord(rawCues[rawCueIndex])
              ? { ...(rawCues[rawCueIndex] as RawRecord) }
              : {};
          const start = parseNumber(cue.start);
          const end = parseNumber(cue.end);
          if (!baseCue) {
            entry.text = cue.text;
            if (start !== null) entry.start = start;
            if (end !== null) entry.end = end;
          } else {
            if (cue.text !== baseCue.text) entry.text = cue.text;
            if (cue.start !== baseCue.start && start !== null) entry.start = start;
            if (cue.end !== baseCue.end && end !== null) entry.end = end;
          }
          return entry;
        });
        changed = true;
      }

      if (!annotationsEqual(scene.annotations, baseScene.annotations)) {
        const rawAnnotations = Array.isArray(raw.annotations) ? raw.annotations : [];
        raw.annotations = scene.annotations.map((annotation) => {
          const baseAnnotation = baseScene.annotations.find(
            (item) => item.id === annotation.id,
          );
          const rawAnnotationIndex = annotation.id - 1;
          const entry: RawRecord =
            baseAnnotation &&
            rawAnnotationIndex >= 0 &&
            rawAnnotationIndex < rawAnnotations.length &&
            isRecord(rawAnnotations[rawAnnotationIndex])
              ? { ...(rawAnnotations[rawAnnotationIndex] as RawRecord) }
              : {};
          const start = parseNumber(annotation.start);
          const end =
            annotation.end.trim() === "" ? null : parseNumber(annotation.end);
          const offset = parseNumber(annotation.offset);
          if (!baseAnnotation) {
            entry.text = annotation.text;
            entry.placement = annotation.placement;
            if (start !== null) entry.start = start;
            entry.end = end;
            if (offset !== null) entry.offset = offset;
          } else {
            if (annotation.text !== baseAnnotation.text) entry.text = annotation.text;
            if (annotation.placement !== baseAnnotation.placement) {
              entry.placement = annotation.placement;
            }
            if (annotation.start !== baseAnnotation.start && start !== null) {
              entry.start = start;
            }
            if (annotation.end !== baseAnnotation.end) entry.end = end;
            if (annotation.offset !== baseAnnotation.offset && offset !== null) {
              entry.offset = offset;
            }
          }
          return entry;
        });
        changed = true;
      }
    }

    if (changed) changedScenes.push(position + 1);
    nextWorkflow.push(raw);
  });

  if (orderChanged || changedScenes.length > 0) {
    patch.workflow = nextWorkflow;
  }

  let changedProject = false;

  /* Visuals */
  const rawVisuals: RawRecord = isRecord(cloneSource.visuals)
    ? (cloneSource.visuals as RawRecord)
    : {};
  let visualsChanged = false;
  const setVisualNumber = (key: string, current: string, base: string) => {
    if (current === base) return;
    const value = parseNumber(current);
    if (value !== null) {
      rawVisuals[key] = value;
      visualsChanged = true;
    }
  };
  const setVisualString = (key: string, current: string, base: string) => {
    if (current === base) return;
    rawVisuals[key] = current;
    visualsChanged = true;
  };
  const setVisualBool = (key: string, current: boolean, base: boolean) => {
    if (current === base) return;
    rawVisuals[key] = current;
    visualsChanged = true;
  };
  setVisualBool("cursor", draft.visuals.cursor, baseline.visuals.cursor);
  setVisualBool("click_indicator", draft.visuals.clickIndicator, baseline.visuals.clickIndicator);
  setVisualBool("highlight", draft.visuals.highlight, baseline.visuals.highlight);
  setVisualNumber("cursor_duration", draft.visuals.cursorDuration, baseline.visuals.cursorDuration);
  setVisualNumber("transition", draft.visuals.transition, baseline.visuals.transition);
  setVisualString("transition_style", draft.visuals.transitionStyle, baseline.visuals.transitionStyle);
  setVisualString("easing", draft.visuals.easing, baseline.visuals.easing);
  setVisualNumber("camera_margin", draft.visuals.cameraMargin, baseline.visuals.cameraMargin);
  setVisualNumber("camera_min_ratio", draft.visuals.cameraMinRatio, baseline.visuals.cameraMinRatio);
  setVisualNumber("caption_max_lines", draft.visuals.captionMaxLines, baseline.visuals.captionMaxLines);
  if (visualsChanged) {
    patch.visuals = rawVisuals;
    changedProject = true;
  }

  /* Audio (the background path stays untouched in the cloned raw mapping) */
  const rawAudio: RawRecord = isRecord(cloneSource.audio)
    ? (cloneSource.audio as RawRecord)
    : {};
  let audioChanged = false;
  const setAudioNumber = (key: string, current: string, base: string) => {
    if (current === base) return;
    const value = parseNumber(current);
    if (value !== null) {
      rawAudio[key] = value;
      audioChanged = true;
    }
  };
  setAudioNumber("background_volume", draft.audio.backgroundVolume, baseline.audio.backgroundVolume);
  setAudioNumber("narration_volume", draft.audio.narrationVolume, baseline.audio.narrationVolume);
  if (audioChanged) {
    patch.audio = rawAudio;
    changedProject = true;
  }

  /* Cards */
  const serializeCard = (which: "opening" | "closing"): boolean => {
    const rawCard: RawRecord = isRecord(cloneSource[which])
      ? (cloneSource[which] as RawRecord)
      : {};
    const current = draft[which];
    const base = baseline[which];
    let cardChanged = false;
    const setString = (key: string, value: string, baseValue: string) => {
      if (value === baseValue) return;
      rawCard[key] = value;
      cardChanged = true;
    };
    setString("eyebrow", current.eyebrow, base.eyebrow);
    setString("title", current.title, base.title);
    setString("subtitle", current.subtitle, base.subtitle);
    if (current.duration !== base.duration) {
      const value = parseNumber(current.duration);
      if (value !== null) {
        rawCard.duration = value;
        cardChanged = true;
      }
    }
    if (cardChanged) patch[which] = rawCard;
    return cardChanged;
  };
  if (serializeCard("opening")) changedProject = true;
  if (serializeCard("closing")) changedProject = true;

  /* Inline branding only: a sidecar reference must never be rewritten here.
     Sidecar branding changes are serialized separately for the branding
     endpoint (see serializeBrandingDraft). */
  if (!brandingIsSidecar(cloneSource)) {
    const rawBranding: RawRecord = isRecord(cloneSource.branding)
      ? (cloneSource.branding as RawRecord)
      : {};
    const changedBranding = serializeBrandingDraft(draft.branding, baseline.branding);
    if (Object.keys(changedBranding).length > 0) {
      patch.branding = { ...rawBranding, ...changedBranding };
      changedProject = true;
    }
  }

  return { patch, changedScenes, orderChanged, changedProject };
}

/** Changed branding fields mapped to their YAML keys (empty when clean). */
export function serializeBrandingDraft(
  current: DraftBranding,
  baseline: DraftBranding,
): Record<string, unknown> {
  const patch: Record<string, unknown> = {};
  if (current.name !== baseline.name) patch.name = current.name;
  if (current.accent !== baseline.accent) patch.accent = current.accent;
  if (current.background !== baseline.background) patch.background = current.background;
  if (current.foreground !== baseline.foreground) patch.foreground = current.foreground;
  if (current.font !== baseline.font) patch.font = current.font;
  if (current.fontFile !== baseline.fontFile) {
    patch.font_file = current.fontFile.trim() === "" ? null : current.fontFile;
  }
  return patch;
}

/* ------------------------------------------------------------------ */
/* Backend validation error mapping                                    */
/* ------------------------------------------------------------------ */

export interface BackendIssue {
  /** 1-based scene position in the draft order when the error is step-scoped. */
  scenePosition: number | null;
  field: SceneField | ProjectField | null;
  path: string;
  message: string;
}

interface BackendErrorEntry {
  loc?: unknown;
  message?: unknown;
  type?: unknown;
}

const SCENE_YAML_TO_FIELD: Record<string, SceneField> = {
  caption: "caption",
  chapter: "chapter",
  cues: "cues",
  annotations: "annotations",
  pause: "pause",
  zoom: "zoom",
  transition: "transition",
  highlight: "highlight",
};

const VISUAL_YAML_TO_FIELD: Record<string, ProjectField> = {
  cursor_duration: "visuals.cursorDuration",
  transition: "visuals.transition",
  transition_style: "visuals.transitionStyle",
  easing: "visuals.easing",
  camera_margin: "visuals.cameraMargin",
  camera_min_ratio: "visuals.cameraMinRatio",
  caption_max_lines: "visuals.captionMaxLines",
};

const AUDIO_YAML_TO_FIELD: Record<string, ProjectField> = {
  background_volume: "audio.backgroundVolume",
  narration_volume: "audio.narrationVolume",
};

const CARD_YAML_TO_FIELD: Record<string, string> = {
  eyebrow: "eyebrow",
  title: "title",
  subtitle: "subtitle",
  duration: "duration",
};

const BRANDING_YAML_TO_FIELD: Record<string, ProjectField> = {
  name: "branding.name",
  accent: "branding.accent",
  background: "branding.background",
  foreground: "branding.foreground",
  font: "branding.font",
  font_file: "branding.fontFile",
};

export function mapBackendValidationErrors(details: unknown): BackendIssue[] {
  if (!details || typeof details !== "object") return [];
  const errors = (details as { errors?: unknown }).errors;
  if (!Array.isArray(errors)) return [];
  const issues: BackendIssue[] = [];
  for (const entry of errors as BackendErrorEntry[]) {
    if (!entry || typeof entry !== "object") continue;
    const message =
      typeof entry.message === "string" && entry.message.trim()
        ? entry.message
        : "The server rejected this value.";
    const loc = Array.isArray(entry.loc) ? entry.loc : [];
    const path = loc.map((part) => String(part)).join(".");
    let scenePosition: number | null = null;
    let field: SceneField | ProjectField | null = null;

    if (loc[0] === "workflow" && typeof loc[1] === "number") {
      scenePosition = loc[1] + 1;
      if (typeof loc[2] === "string") {
        field = SCENE_YAML_TO_FIELD[loc[2]] ?? null;
      }
    } else if (loc[0] === "visuals" && typeof loc[1] === "string") {
      field = VISUAL_YAML_TO_FIELD[loc[1]] ?? null;
    } else if (loc[0] === "audio" && typeof loc[1] === "string") {
      field = AUDIO_YAML_TO_FIELD[loc[1]] ?? null;
    } else if (
      (loc[0] === "opening" || loc[0] === "closing") &&
      typeof loc[1] === "string"
    ) {
      const cardField = CARD_YAML_TO_FIELD[loc[1]];
      if (cardField) {
        field = `${loc[0]}.${cardField}` as ProjectField;
      }
    } else if (loc[0] === "branding" && typeof loc[1] === "string") {
      field = BRANDING_YAML_TO_FIELD[loc[1]] ?? null;
    }

    issues.push({ scenePosition, field, path, message });
  }
  return issues;
}
