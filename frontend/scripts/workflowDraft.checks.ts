/**
 * Focused checks for the Workflow Editor draft logic (GUI-02.3 / GUI-02.4 /
 * GUI-02.4.1). Compiled and executed by scripts/check-workflow-draft.mjs —
 * exercises the real shipped module, not a copy.
 */
import {
  toDraftSteps,
  updateDraftStep,
  isDraftDirty,
  isStepDirty,
  revertDraftStep,
  revertDraftSteps,
  validateDraftStep,
  serializeDraft,
  mapBackendValidationErrors,
} from "../src/screens/workflowDraft";
import { inspectorNeedsScroll } from "../src/screens/inspectorScroll";
import { editorSaveDisabledReason, editorStatus } from "../src/screens/editorChrome";

function assert(condition: unknown, label: string): void {
  if (!condition) throw new Error(`FAILED: ${label}`);
}

interface RawStep {
  [key: string]: unknown;
}

function verboseWorkflow(): unknown[] {
  return [
    {
      index: 1,
      action: "type",
      selector: "#field",
      text: "hello",
      url: null,
      scrollY: 500,
      caption: "Type",
      chapter: "",
      cues: [],
      annotations: [],
      pause: 3,
      zoom: 1,
      transition: null,
      highlight: true,
      keyframe: false,
      observe: [],
      assertions: [],
      narrationOffset: 0,
      hasNarration: false,
    },
    {
      index: 2,
      action: "select",
      selector: "#choice",
      text: "first",
      url: null,
      scrollY: 500,
      caption: "Select",
      chapter: "",
      cues: [],
      annotations: [],
      pause: 3,
      zoom: 1,
      transition: 0.7,
      highlight: false,
      keyframe: false,
      observe: [],
      assertions: [],
      narrationOffset: 0,
      hasNarration: false,
    },
    {
      index: 3,
      action: "wait",
      selector: null,
      text: null,
      url: null,
      scrollY: 500,
      caption: "Wait",
      chapter: "",
      cues: [],
      annotations: [],
      pause: 2,
      zoom: 1.2,
      transition: null,
      highlight: true,
      keyframe: false,
      observe: [],
      assertions: [],
      narrationOffset: 0,
      hasNarration: false,
    },
  ];
}

function rawSource(): Record<string, unknown> {
  return {
    url: "https://example.com",
    future_key: { keep: true },
    workflow: [
      {
        action: "type",
        selector: "#field",
        text: "hello",
        caption: "Type",
        assertions: [{ kind: "visible", selector: "#a" }],
        observe: ["#obs"],
      },
      {
        action: "select",
        selector: "#choice",
        text: "first",
        caption: "Select",
        transition: 0.7,
        cues: [{ text: "cue", start: 0, end: 1 }],
      },
      {
        action: "wait",
        caption: "Wait",
        scroll_y: 500,
        zoom: 1.2,
        annotations: [{ text: "note", placement: "above", start: 0, end: 1, offset: 0 }],
      },
    ],
  };
}

function main(): void {
  const workflow = verboseWorkflow();
  const baseline = toDraftSteps(workflow as never);
  const source = rawSource();

  /* A. Empty-text serialization ------------------------------------ */

  // 1. type action cleared to "" must serialize as "" (not null).
  const typeCleared = updateDraftStep(baseline, 1, { text: "" });
  let result = serializeDraft(source, typeCleared, baseline);
  let next = (result.patch.workflow as RawStep[])[0];
  assert(next.text === "", "type empty text stays empty string");
  assert(next.text !== null, "type empty text is not null");

  // 2. select action cleared to "" must serialize as "".
  const selectCleared = updateDraftStep(baseline, 2, { text: "" });
  result = serializeDraft(source, selectCleared, baseline);
  next = (result.patch.workflow as RawStep[])[1];
  assert(next.text === "", "select empty text stays empty string");

  // 3. absent/null is preserved when untouched.
  const unchanged = serializeDraft(source, baseline, baseline);
  assert(Object.keys(unchanged.patch).length === 0, "unchanged draft produces no patch");
  assert(!("text" in (source.workflow as RawStep[])[2]), "absent raw text stays absent");

  // Editing only the action on a step whose raw text is null keeps null.
  const actionOnly = updateDraftStep(baseline, 3, { action: "click", selector: "#go" });
  result = serializeDraft(source, actionOnly, baseline);
  next = (result.patch.workflow as RawStep[])[2];
  assert(next.action === "click" && next.selector === "#go", "action and selector written");
  assert(!("text" in next), "absent text is not introduced by unrelated edit");

  // 4. non-empty text preserved.
  const textEdited = updateDraftStep(baseline, 1, { text: "world" });
  result = serializeDraft(source, textEdited, baseline);
  assert((result.patch.workflow as RawStep[])[0].text === "world", "non-empty text kept");

  // Unchanged fields / preservation.
  const onlyCaption = updateDraftStep(baseline, 1, { caption: "New caption" });
  result = serializeDraft(source, onlyCaption, baseline);
  const wf = result.patch.workflow as RawStep[];
  assert(wf[0].caption === "New caption", "caption changed");
  assert((wf[0].assertions as unknown[]).length === 1, "assertions preserved");
  assert((wf[0].observe as string[])[0] === "#obs", "observe preserved");
  assert((wf[1].cues as unknown[]).length === 1, "cues preserved");
  assert((wf[2].annotations as unknown[]).length === 1, "annotations preserved");
  assert(!("future_key" in result.patch), "unrelated top-level keys untouched");
  assert(
    (source.workflow as RawStep[])[0].caption === "Type",
    "source document never mutated",
  );

  /* B. Hidden scroll_y validation ---------------------------------- */

  // Retained invalid scroll_y is detected even when action is not scroll.
  const hiddenInvalid = updateDraftStep(baseline, 2, { scrollY: "abc" });
  assert(
    validateDraftStep(hiddenInvalid[1]).some(
      (issue) => issue.field === "scrollY" && issue.severity === "error",
    ),
    "invalid hidden scroll_y is an error",
  );
  // Retained blank scroll_y is invalid for every action.
  const hiddenBlank = updateDraftStep(baseline, 2, { scrollY: "" });
  assert(
    validateDraftStep(hiddenBlank[1]).some(
      (issue) => issue.field === "scrollY" && issue.severity === "error",
    ),
    "blank hidden scroll_y is an error",
  );
  // Valid retained value is not flagged.
  assert(
    !validateDraftStep(baseline[2]).some((issue) => issue.field === "scrollY"),
    "valid scroll_y for wait action is accepted",
  );

  /* C. Step-level revert -------------------------------------------- */

  // Baseline after a save: step 1 edited and saved.
  let savedBaseline = toDraftSteps(workflow as never);
  savedBaseline = updateDraftStep(savedBaseline, 1, { caption: "Saved caption" });
  // Later edits to step 1 and step 3.
  let draft = updateDraftStep(savedBaseline, 1, { caption: "Later edit" });
  draft = updateDraftStep(draft, 3, { caption: "Step 3 edit" });
  assert(isDraftDirty(draft, savedBaseline), "dirty before step revert");
  assert(isStepDirty(draft[0], savedBaseline[0]), "step 1 dirty");
  assert(isStepDirty(draft[2], savedBaseline[2]), "step 3 dirty");
  assert(!isStepDirty(draft[1], savedBaseline[1]), "step 2 clean");

  const revertedStep = revertDraftStep(draft, savedBaseline, 1);
  assert(revertedStep[0].caption === "Saved caption", "step 1 restored to saved");
  assert(revertedStep[2].caption === "Step 3 edit", "step 3 edit preserved");
  assert(isDraftDirty(revertedStep, savedBaseline), "workflow remains dirty");
  assert(revertedStep[1] === draft[1], "other step identities untouched");
  assert(!isStepDirty(revertedStep[0], savedBaseline[0]), "step 1 now clean");
  // Reverting a clean step is a no-op.
  const noop = revertDraftStep(revertedStep, savedBaseline, 2);
  assert(noop === revertedStep, "reverting clean step returns unchanged array");

  /* D. Full-workflow revert ----------------------------------------- */

  const allReverted = revertDraftSteps(savedBaseline);
  assert(!isDraftDirty(allReverted, savedBaseline), "all reverted clears dirty");
  assert(allReverted[0].caption === "Saved caption", "restores last saved state");
  assert(allReverted[2].caption === "Wait", "restores original step values");
  // Confirming cancel leaves draft unchanged (represented by not calling revert).
  assert(draft[2].caption === "Step 3 edit", "cancel preserves draft");

  /* E. Baseline advances after another save ------------------------- */
  const nextSaveBaseline = updateDraftStep(savedBaseline, 2, { caption: "Second save" });
  assert(
    revertDraftSteps(nextSaveBaseline)[1].caption === "Second save",
    "revert uses most recently saved baseline",
  );

  /* Backend error mapping still intact. */
  const mapped = mapBackendValidationErrors({
    errors: [{ loc: ["workflow", 1, "pause"], message: "too big" }],
  });
  assert(mapped[0].stepIndex === 2 && mapped[0].field === "pause", "backend mapping");

  /* F. Shared inspector scrolling and sticky action bar state ------ */

  assert(
    inspectorNeedsScroll({ top: 120, bottom: 800 }, 900) === false,
    "visible step inspector does not scroll",
  );
  assert(
    inspectorNeedsScroll({ top: -10, bottom: 600 }, 900) === true,
    "step inspector above viewport scrolls",
  );
  assert(
    inspectorNeedsScroll({ top: 780, bottom: 1400 }, 900) === true,
    "step inspector near bottom action bar scrolls",
  );
  assert(
    editorStatus({ saving: false, failed: false, dirty: false }) === "saved" &&
      editorStatus({ saving: false, failed: false, dirty: true }) === "dirty" &&
      editorStatus({ saving: true, failed: false, dirty: true }) === "saving" &&
      editorStatus({ saving: false, failed: true, dirty: true }) === "failed",
    "workflow editor status covers saved, dirty, saving and failed",
  );
  assert(
    editorSaveDisabledReason({ saving: false, stale: false, errorCount: 0, dirty: false }) !==
      null &&
      editorSaveDisabledReason({ saving: false, stale: false, errorCount: 0, dirty: true }) ===
        null &&
      editorSaveDisabledReason({ saving: false, stale: false, errorCount: 1, dirty: true }) !==
        null &&
      editorSaveDisabledReason({ saving: false, stale: true, errorCount: 0, dirty: true }) !==
        null,
    "workflow action bar disables save when clean, invalid or stale",
  );

  console.log("ALL WORKFLOW DRAFT CHECKS PASSED");
}

main();
