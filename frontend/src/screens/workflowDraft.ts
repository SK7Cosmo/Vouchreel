import type { WorkflowStepDetail } from "../types";

/**
 * Local, editable draft of one workflow step (GUI-02.3 / GUI-02.4).
 *
 * Only the properties the editor supports live here. Everything else (cues,
 * annotations, assertions, observe lists, narration) stays in the effective
 * read model and is never copied into, or mutated through, the draft.
 *
 * Numeric properties are kept as the raw text the user typed so the editor
 * never silently rewrites input (e.g. clearing a number stays clear and is
 * reported by validation instead of being replaced with a default).
 */
export interface DraftStep {
  index: number;
  action: string;
  selector: string;
  text: string;
  url: string;
  scrollY: string;
  caption: string;
  chapter: string;
  pause: string;
  zoom: string;
  /** Empty string means "use the project default" (model value null). */
  transition: string;
  highlight: boolean;
  keyframe: boolean;
}

export const WORKFLOW_ACTIONS = [
  "navigate",
  "click",
  "type",
  "scroll",
  "hover",
  "wait",
  "select",
] as const;

const SELECTOR_ACTIONS = new Set(["click", "type", "hover", "select"]);

export function actionNeedsSelector(action: string): boolean {
  return SELECTOR_ACTIONS.has(action);
}

export function actionNeedsText(action: string): boolean {
  return action === "type" || action === "select";
}

export function actionNeedsUrl(action: string): boolean {
  return action === "navigate";
}

export function actionNeedsScroll(action: string): boolean {
  return action === "scroll";
}

function numberText(value: number): string {
  return String(value);
}

/** Build the editable draft from the effective (model-validated) steps. */
export function toDraftSteps(workflow: WorkflowStepDetail[]): DraftStep[] {
  return workflow.map((step) => ({
    index: step.index,
    action: step.action,
    selector: step.selector ?? "",
    text: step.text ?? "",
    url: step.url ?? "",
    scrollY: numberText(step.scrollY),
    caption: step.caption,
    chapter: step.chapter,
    pause: numberText(step.pause),
    zoom: numberText(step.zoom),
    transition: step.transition === null ? "" : numberText(step.transition),
    highlight: step.highlight,
    keyframe: step.keyframe,
  }));
}

/**
 * Return a new draft array with one step patched. Other steps (and the
 * patched step's untouched fields) keep their identity, so editing one step
 * can never mutate another, and switching actions never clears a field that
 * is merely hidden for the new action.
 */
export function updateDraftStep(
  steps: DraftStep[],
  index: number,
  patch: Partial<DraftStep>,
): DraftStep[] {
  return steps.map((step) =>
    step.index === index ? { ...step, ...patch, index: step.index } : step,
  );
}

/* ------------------------------------------------------------------ */
/* Dirty-state tracking                                                */
/* ------------------------------------------------------------------ */

const EDITABLE_FIELDS: (keyof DraftStep)[] = [
  "action",
  "selector",
  "text",
  "url",
  "scrollY",
  "caption",
  "chapter",
  "pause",
  "zoom",
  "transition",
  "highlight",
  "keyframe",
];

/** Stable string form of a draft, used to compare against the saved baseline. */
export function draftSignature(steps: DraftStep[]): string {
  return JSON.stringify(steps);
}

/** True when the current draft differs from the saved baseline it was built from. */
export function isDraftDirty(steps: DraftStep[], baseline: DraftStep[]): boolean {
  return draftSignature(steps) !== draftSignature(baseline);
}

/** True when one step differs from its own saved baseline. */
export function isStepDirty(step: DraftStep, baseline: DraftStep | undefined): boolean {
  if (!baseline) return false;
  return draftSignature([step]) !== draftSignature([baseline]);
}

/** Restore only one step from the baseline, leaving every other step untouched. */
export function revertDraftStep(
  steps: DraftStep[],
  baseline: DraftStep[],
  index: number,
): DraftStep[] {
  const base = baseline.find((step) => step.index === index);
  const current = steps.find((step) => step.index === index);
  if (!base || !current) return steps;
  if (!isStepDirty(current, base)) return steps;
  return steps.map((step) => (step.index === index ? { ...base } : step));
}

/** Restore the entire draft from the baseline. */
export function revertDraftSteps(baseline: DraftStep[]): DraftStep[] {
  return baseline.map((step) => ({ ...step }));
}

/* ------------------------------------------------------------------ */
/* Validation                                                          */
/* ------------------------------------------------------------------ */

export type IssueSeverity = "error" | "warning" | "info";

export interface DraftIssue {
  field: keyof DraftStep;
  severity: IssueSeverity;
  message: string;
}

function parseNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

/**
 * Client validation (GUI-02.3 / GUI-02.4).
 *
 * ERROR   — established by the pydantic model (config.py), blocks saving.
 * WARNING — model-valid but could produce an unintended result; save allowed.
 * INFO    — contextual explanation of actual behaviour; never blocks.
 *
 * Nothing here invents a rule: warnings/info describe behaviour established in
 * the existing code (browser.py action handlers) or clearly-identified
 * uncertainty. The backend remains authoritative on save.
 */
export function validateDraftStep(step: DraftStep): DraftIssue[] {
  const issues: DraftIssue[] = [];

  if (!WORKFLOW_ACTIONS.includes(step.action as (typeof WORKFLOW_ACTIONS)[number])) {
    issues.push({
      field: "action",
      severity: "error",
      message: "Choose a workflow action.",
    });
  }
  if (actionNeedsSelector(step.action) && step.selector.trim() === "") {
    issues.push({
      field: "selector",
      severity: "error",
      message: `${step.action} steps need a selector that identifies the element.`,
    });
  }

  const pause = parseNumber(step.pause);
  if (pause === null || pause < 0 || pause > 90) {
    issues.push({
      field: "pause",
      severity: "error",
      message: "Pause must be a number between 0 and 90 seconds.",
    });
  }

  const zoom = parseNumber(step.zoom);
  if (zoom === null || zoom < 1 || zoom > 1.65) {
    issues.push({
      field: "zoom",
      severity: "error",
      message: "Zoom must be between 1.00 and 1.65.",
    });
  }

  if (step.transition.trim() !== "") {
    const transition = parseNumber(step.transition);
    if (transition === null || transition < 0.1 || transition > 2) {
      issues.push({
        field: "transition",
        severity: "error",
        message: "Transition must be empty (project default) or between 0.1 and 2 seconds.",
      });
    }
  }

  // scroll_y is a required integer in the model (default 500) for every
  // action, not only scroll. A blank value cannot be serialized (skipping it
  // would silently keep the old value), so it is always an error — including
  // when the field is hidden for the current action.
  if (step.scrollY.trim() === "") {
    issues.push({
      field: "scrollY",
      severity: "error",
      message: "Enter a whole number of pixels to scroll.",
    });
  } else if (!/^-?\d+$/.test(step.scrollY.trim())) {
    issues.push({
      field: "scrollY",
      severity: "error",
      message: "Scroll distance must be a whole number of pixels.",
    });
  }

  /* ---------------- warnings (model-valid, possible surprise) -------- */

  if (
    actionNeedsSelector(step.action) &&
    step.selector.trim() !== "" &&
    step.selector !== step.selector.trim()
  ) {
    issues.push({
      field: "selector",
      severity: "warning",
      message: "The selector has leading or trailing whitespace and may not match the element.",
    });
  }

  if (actionNeedsText(step.action)) {
    if (step.action === "select" && step.text === "") {
      issues.push({
        field: "text",
        severity: "warning",
        message:
          "The option value is empty; check that an option with an empty value attribute exists.",
      });
    } else if (step.text !== "" && step.text.trim() === "") {
      issues.push({
        field: "text",
        severity: "warning",
        message: "The text contains only whitespace, which is probably unintended.",
      });
    }
  }

  if (actionNeedsScroll(step.action) && /^-?\d+$/.test(step.scrollY.trim())) {
    if (Number.parseInt(step.scrollY.trim(), 10) === 0) {
      issues.push({
        field: "scrollY",
        severity: "warning",
        message: "A scroll distance of 0 does not move the page.",
      });
    }
  }

  /* ---------------- information (behaviour, never blocks) ------------ */

  if (actionNeedsUrl(step.action) && step.url.trim() === "") {
    issues.push({
      field: "url",
      severity: "info",
      message: "An empty URL navigates to the project's starting URL.",
    });
  }

  if (step.action === "type" && step.text === "") {
    issues.push({
      field: "text",
      severity: "info",
      message: "Empty text clears the field before typing.",
    });
  }

  if (actionNeedsSelector(step.action) && step.selector.trim() !== "") {
    issues.push({
      field: "selector",
      severity: "info",
      message: "Not verified against the target page until Verification runs.",
    });
  }

  return issues;
}

/** Issues belong to the editor's visible field set; hidden values are still validated. */
export function issuesFor(step: DraftStep, field: keyof DraftStep): DraftIssue[] {
  const rank: Record<IssueSeverity, number> = { error: 0, warning: 1, info: 2 };
  return validateDraftStep(step)
    .filter((entry) => entry.field === field)
    .sort((left, right) => rank[left.severity] - rank[right.severity]);
}

export function issueFor(step: DraftStep, field: keyof DraftStep): string | null {
  const issue = validateDraftStep(step).find(
    (entry) => entry.field === field && entry.severity === "error",
  );
  return issue ? issue.message : null;
}

export function countIssues(
  steps: DraftStep[],
): { errors: number; warnings: number; info: number } {
  let errors = 0;
  let warnings = 0;
  let info = 0;
  for (const step of steps) {
    for (const issue of validateDraftStep(step)) {
      if (issue.severity === "error") errors += 1;
      else if (issue.severity === "warning") warnings += 1;
      else info += 1;
    }
  }
  return { errors, warnings, info };
}

/* ------------------------------------------------------------------ */
/* Serialization back into the project document                        */
/* ------------------------------------------------------------------ */

const YAML_KEYS: Record<keyof DraftStep, string | null> = {
  index: null,
  action: "action",
  selector: "selector",
  text: "text",
  url: "url",
  scrollY: "scroll_y",
  caption: "caption",
  chapter: "chapter",
  pause: "pause",
  zoom: "zoom",
  transition: "transition",
  highlight: "highlight",
  keyframe: "keyframe",
};

const YAML_TO_FIELD: Record<string, keyof DraftStep> = {
  action: "action",
  selector: "selector",
  text: "text",
  url: "url",
  scroll_y: "scrollY",
  caption: "caption",
  chapter: "chapter",
  pause: "pause",
  zoom: "zoom",
  transition: "transition",
  highlight: "highlight",
  keyframe: "keyframe",
};

/** Map a backend pydantic error location key (snake_case YAML) to a draft field. */
export function draftFieldFromYamlKey(key: string): keyof DraftStep | null {
  return YAML_TO_FIELD[key] ?? null;
}

function draftValueToYaml(step: DraftStep, field: keyof DraftStep): unknown {
  switch (field) {
    case "action":
      return step.action;
    // selector/text/url are str | None in the model, and "" is distinct from
    // null. An intentional empty string (e.g. clearing a type field) must stay
    // "", never become null. Unchanged absent/null values are never written
    // because only baseline-different fields are serialized.
    case "selector":
      return step.selector;
    case "text":
      return step.text;
    case "url":
      return step.url;
    case "scrollY": {
      if (!/^-?\d+$/.test(step.scrollY.trim())) return undefined;
      return Number.parseInt(step.scrollY.trim(), 10);
    }
    case "caption":
      return step.caption;
    case "chapter":
      return step.chapter;
    case "pause": {
      const value = parseNumber(step.pause);
      return value === null ? undefined : value;
    }
    case "zoom": {
      const value = parseNumber(step.zoom);
      return value === null ? undefined : value;
    }
    case "transition": {
      if (step.transition.trim() === "") return null;
      const value = parseNumber(step.transition);
      return value === null ? undefined : value;
    }
    case "highlight":
      return step.highlight;
    case "keyframe":
      return step.keyframe;
    default:
      return undefined;
  }
}

export interface SerializedDraft {
  /** Patch to send to api.updateDocument (empty when nothing changed). */
  patch: Record<string, unknown>;
  /** Step indices that contain at least one changed field. */
  changedSteps: number[];
}

/**
 * Build the update patch from the raw project document.
 *
 * The raw document (`source`) is deep-cloned and only the edited fields of the
 * edited steps are written onto it. Untouched project settings, workflow
 * properties (cues, annotations, assertions, observe, narration) and any
 * unknown keys survive because they are copied verbatim, never rebuilt from
 * the effective read model. Only fields whose draft value differs from the
 * saved baseline are written, so no unrelated key is added or normalized.
 */
export function serializeDraft(
  source: Record<string, unknown>,
  draft: DraftStep[],
  baseline: DraftStep[],
): SerializedDraft {
  const clone = JSON.parse(JSON.stringify(source)) as Record<string, unknown>;
  const rawWorkflow = Array.isArray(clone.workflow) ? clone.workflow : [];
  const nextWorkflow: Record<string, unknown>[] = rawWorkflow.map((entry) =>
    entry && typeof entry === "object" && !Array.isArray(entry)
      ? { ...(entry as Record<string, unknown>) }
      : {},
  );

  const baselineByIndex = new Map(baseline.map((step) => [step.index, step] as const));
  const changedSteps: number[] = [];

  for (const step of draft) {
    const base = baselineByIndex.get(step.index);
    if (!base) continue;
    const raw = nextWorkflow[step.index - 1];
    if (!raw) continue;
    let changed = false;
    for (const field of EDITABLE_FIELDS) {
      if (step[field] === base[field]) continue;
      const yamlKey = YAML_KEYS[field];
      if (!yamlKey) continue;
      const value = draftValueToYaml(step, field);
      if (value === undefined) continue;
      raw[yamlKey] = value;
      changed = true;
    }
    if (changed) changedSteps.push(step.index);
  }

  if (changedSteps.length === 0) {
    return { patch: {}, changedSteps: [] };
  }
  return { patch: { workflow: nextWorkflow }, changedSteps };
}

/* ------------------------------------------------------------------ */
/* Backend validation error mapping                                    */
/* ------------------------------------------------------------------ */

export interface BackendIssue {
  /** 1-based workflow step index, when the error maps to a step. */
  stepIndex: number | null;
  /** Draft field, when the error maps to an editable field. */
  field: keyof DraftStep | null;
  message: string;
}

interface BackendErrorEntry {
  loc?: unknown;
  message?: unknown;
  type?: unknown;
}

/**
 * Convert `error.details.errors` (pydantic field locations) into issues that
 * can be attached to a workflow step and field. Anything that cannot be mapped
 * precisely becomes a project-level issue rather than being dropped.
 */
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
    let stepIndex: number | null = null;
    let field: keyof DraftStep | null = null;
    if (loc[0] === "workflow" && typeof loc[1] === "number") {
      stepIndex = loc[1] + 1;
      if (typeof loc[2] === "string") {
        field = draftFieldFromYamlKey(loc[2]);
      }
    }
    issues.push({ stepIndex, field, message });
  }
  return issues;
}
