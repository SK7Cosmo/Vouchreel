import type {
  NarrationScriptPayload,
  NarrationSegment,
} from "../types";

/**
 * SAPI5 provider defaults, as applied by pyttsx3 when no explicit rate/volume
 * is configured in the approved TTS options.  The GUI pre-fills these values
 * (still editable); unset options are not sent to the backend, so backend
 * semantics are unchanged.
 */
export const SAPI5_DEFAULT_RATE_WPM = 200;
export const SAPI5_DEFAULT_VOLUME = 1.0;

/** Backend issues are emitted with a 1-based segment position. */
export interface BackendIssue {
  segmentIndex: number | null;
  segmentId: string | null;
  field: string | null;
  message: string;
}

/** Map application-layer details onto the segment list. */
export function mapNarrationBackendIssues(details: unknown): BackendIssue[] {
  if (!details || typeof details !== "object") return [];
  const errors = (details as { errors?: unknown }).errors;
  if (!Array.isArray(errors)) return [];
  const issues: BackendIssue[] = [];
  for (const entry of errors) {
    if (!entry || typeof entry !== "object") continue;
    const record = entry as Record<string, unknown>;
    const segmentIndex =
      typeof record.segmentIndex === "number" && Number.isInteger(record.segmentIndex)
        ? record.segmentIndex
        : null;
    const segmentId =
      typeof record.segmentId === "string" && record.segmentId.trim()
        ? record.segmentId
        : null;
    const field =
      typeof record.field === "string" && record.field.trim()
        ? record.field
        : null;
    const message =
      typeof record.message === "string" && record.message.trim()
        ? record.message
        : "The server rejected this value.";
    issues.push({ segmentIndex, segmentId, field, message });
  }
  return issues;
}

export function scriptSignature(value: unknown): string {
  return JSON.stringify(value);
}

/**
 * Dirty means "the candidate differs from the saved baseline". A candidate
 * created by drafting has no baseline yet, so it is always unsaved until the
 * user explicitly saves or discards it.
 */
export function isNarrationDraftDirty(
  draft: NarrationScriptPayload | null,
  baseline: NarrationScriptPayload | null,
): boolean {
  if (!draft) return false;
  if (!baseline) return true;
  return scriptSignature(draft) !== scriptSignature(baseline);
}

export function isSegmentDirty(
  segment: NarrationSegment,
  baseline: NarrationSegment | undefined,
): boolean {
  if (!baseline) return true;
  return scriptSignature(segmentDraft(segment)) !==
    scriptSignature(segmentDraft(baseline));
}

function segmentDraft(segment: NarrationSegment): NarrationSegment {
  return {
    id: segment.id,
    step: segment.step,
    text: segment.text,
    status: segment.status,
    review_reasons: segment.review_reasons,
    overflow: segment.overflow,
    provenance: segment.provenance,
    uploaded_audio: segment.uploaded_audio,
    disposition: segment.disposition,
    omission_reason: segment.omission_reason,
    review_state: segment.review_state,
    review_issues: segment.review_issues,
  };
}

export function updateSegmentText(
  script: NarrationScriptPayload,
  segmentId: string,
  text: string,
): NarrationScriptPayload {
  return {
    ...script,
    segments: script.segments.map((segment) => {
      if (segment.id !== segmentId) return segment;
      const textChanged = text !== segment.text;
      if (!textChanged) return segment;
      // Editing narration text means the content has not been accepted yet;
      // saving valid text is the user's explicit acceptance.
      return {
        ...segment,
        text,
        status: "needs_review",
        review_reasons: ["narration_text_edited"],
        review_state: "needs_review",
        review_issues: ["narration_text_edited"],
      };
    }),
  };
}

export function canOmitSegment(segment: NarrationSegment): boolean {
  // Intentional omission is an explicit disposition independent of review
  // state; a user may decide no narration is needed for any required step.
  return segment.disposition !== "omitted";
}

export function canRestoreSegment(segment: NarrationSegment): boolean {
  return segment.disposition === "omitted";
}

export function omissionReasonChoices(): Array<{
  value: ("self_explanatory" | "transition_only" | "on_screen_text" | "other");
  label: string;
}> {
  return [
    { value: "self_explanatory", label: "Self-explanatory (no narration needed)" },
    { value: "transition_only", label: "Transition-only step" },
    { value: "on_screen_text", label: "On-screen text carries the message" },
    { value: "other", label: "Other" },
  ];
}

export function omitSegment(
  script: NarrationScriptPayload,
  segmentId: string,
  reason: ("self_explanatory" | "transition_only" | "on_screen_text" | "other") | null,
): NarrationScriptPayload {
  return {
    ...script,
    segments: script.segments.map((segment) =>
      segment.id === segmentId && segment.disposition !== "omitted"
        ? {
            ...segment,
            disposition: "omitted",
            omission_reason: reason,
            status: "ready",
            review_reasons: [],
            review_state: "omitted",
            review_issues: [],
          }
        : segment,
    ),
  };
}

export function restoreSegment(
  script: NarrationScriptPayload,
  segmentId: string,
): NarrationScriptPayload {
  return {
    ...script,
    segments: script.segments.map((segment) =>
      segment.id === segmentId && segment.disposition === "omitted"
        ? {
            ...segment,
            disposition: "required",
            omission_reason: null,
            status: "needs_review",
            review_reasons: ["narration_required"],
            review_state: "needs_review",
            review_issues: ["narration_required"],
          }
        : segment,
    ),
  };
}

export function validNarrationContent(segment: NarrationSegment): boolean {
  if (segment.disposition === "omitted") return true;
  return Boolean(
    segment.text.trim() !== "" || Boolean(segment.uploaded_audio)
  );
}

export function emptyReadyTextWarning(segment: NarrationSegment): string | null {
  if (segment.disposition === "omitted") return null;
  if (segment.status === "ready" && segment.text.trim() === "" && !segment.uploaded_audio) {
    return "Empty narration will block approval until text is added.";
  }
  return null;
}

export function revertSegment(
  draft: NarrationScriptPayload,
  baseline: NarrationScriptPayload,
  segmentId: string,
): NarrationScriptPayload {
  const original = baseline.segments.find((segment) => segment.id === segmentId);
  if (!original) return draft;
  return {
    ...draft,
    segments: draft.segments.map((segment) =>
      segment.id === segmentId ? { ...original } : segment,
    ),
  };
}

export function revertDraft(
  baseline: NarrationScriptPayload,
): NarrationScriptPayload {
  return JSON.parse(JSON.stringify(baseline)) as NarrationScriptPayload;
}
