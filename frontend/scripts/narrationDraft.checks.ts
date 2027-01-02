import {
  isNarrationDraftDirty,
  isSegmentDirty,
  mapNarrationBackendIssues,
  canOmitSegment,
  canRestoreSegment,
  omitSegment,
  restoreSegment,
  SAPI5_DEFAULT_RATE_WPM,
  SAPI5_DEFAULT_VOLUME,
  validNarrationContent,
  revertSegment,
  scriptSignature,
  updateSegmentText,
  type BackendIssue,
} from "../src/screens/narrationDraft";
import type { NarrationScriptPayload } from "../src/types";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

function sampleScript(): NarrationScriptPayload {
  return {
    schema_version: 1,
    generator: { mode: "evidence", name: "deterministic-evidence-v1" },
    segments: [
      {
        id: "seg-001",
        step: 1,
        text: "",
        status: "needs_review",
        review_reasons: ["missing_evidence"],
        overflow: "block",
        provenance: {
          kind: "evidence",
          generator: "deterministic-evidence-v1",
          evidence: [
            {
              kind: "workflow_click",
              source: "workflow.yaml",
              event_index: null,
              time: null,
            },
          ],
        },
        uploaded_audio: null,
        disposition: "required",
        omission_reason: null,
        review_state: "needs_review",
        review_issues: ["missing_evidence"],
      },
    ],
  };
}

const original = sampleScript();
const baseline = sampleScript();
assert(scriptSignature(original) === scriptSignature(baseline), "same shape has same signature");
assert(!isNarrationDraftDirty(original, baseline), "equal drafts are not dirty");
assert(isNarrationDraftDirty(original, null), "a drafted candidate is unsaved without a baseline");
assert(
  isNarrationDraftDirty(updateSegmentText(original, "seg-001", "Hello."), baseline),
  "text edit is dirty",
);

const withText = updateSegmentText(original, "seg-001", "Hello.");
assert(withText.segments[0].text === "Hello.", "text edit updates only the target text");
assert(withText.segments[0].id === "seg-001", "text edit preserves segment id");
assert(withText.segments[0].step === 1, "text edit preserves step position");
assert(withText.segments[0].status === "needs_review", "text edit marks segment as needing review");
assert(isSegmentDirty(withText.segments[0], original.segments[0]), "text edit marks the segment dirty");
assert(
  revertSegment(withText, original, "seg-001").segments[0].text ===
    original.segments[0].text,
  "segment revert restores text",
);

const mapped = mapNarrationBackendIssues({
  errors: [
    { segmentIndex: 1, segmentId: "seg-001", field: "text", message: "bad text" },
    { segmentIndex: 2, segmentId: null, field: "status", message: "bad status" },
    null,
  ],
}) as BackendIssue[];
assert(mapped.length === 2, "invalid backend entries are dropped safely");
assert(mapped[0].segmentIndex === 1 && mapped[0].segmentId === "seg-001", "backend segment identity maps to 1-based position");
assert(mapped[1].field === "status", "backend field survives strict mapping");
assert(
  mapNarrationBackendIssues({ errors: "not-an-array" }).length === 0,
  "malformed details do not produce issues",
);

const readySample = updateSegmentText(original, "seg-001", "Hello.");
assert(canOmitSegment(readySample.segments[0]), "required segment can be omitted");
const omitted = omitSegment(readySample, "seg-001", "self_explanatory");
assert(omitted.segments[0].disposition === "omitted", "omission sets disposition");
assert(omitted.segments[0].omission_reason === "self_explanatory", "omission reason recorded");
assert(omitted.segments[0].status === "ready", "omitted segment keeps ready status");
assert(omitted.segments[0].review_reasons.length === 0, "omitted segment clears review reasons");
assert(!canOmitSegment(omitted.segments[0]), "already omitted segment cannot be omitted again");
assert(canRestoreSegment(omitted.segments[0]), "omitted segment can be restored");
const restored = restoreSegment(omitted, "seg-001");
assert(restored.segments[0].disposition === "required", "restore returns to required");
assert(restored.segments[0].status === "needs_review", "restore marks needs review");
assert(restored.segments[0].review_reasons.includes("narration_required"), "restore records reason");
assert(!canRestoreSegment(restored.segments[0]), "required segment cannot be restored");
assert(validNarrationContent(readySample.segments[0]), "non-empty text is valid content");
assert(!validNarrationContent(original.segments[0]), "empty text is invalid content");
assert(validNarrationContent(omitted.segments[0]), "omitted segment has valid content by disposition");

// SAPI5 provider defaults (pyttsx3): rate 200 WPM, volume 1.0 gain.  The GUI
// pre-fills these when no explicit option is set; valid backend ranges are
// rate 0-500 WPM and volume 0-1.
assert(SAPI5_DEFAULT_RATE_WPM === 200, "SAPI5 default rate is 200 WPM");
assert(SAPI5_DEFAULT_VOLUME === 1.0, "SAPI5 default volume is 1.0");
assert(SAPI5_DEFAULT_RATE_WPM >= 0 && SAPI5_DEFAULT_RATE_WPM <= 500, "default rate within backend range");
assert(SAPI5_DEFAULT_VOLUME >= 0 && SAPI5_DEFAULT_VOLUME <= 1, "default volume within backend range");

console.log("narrationDraft checks passed");
