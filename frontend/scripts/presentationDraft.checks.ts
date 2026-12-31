/**
 * Focused checks for the Presentation Editor draft logic (GUI-03). Compiled
 * and executed by scripts/check-presentation-draft.mjs — exercises the real
 * shipped module, not a copy.
 */
import type { WorkflowDocument } from "../src/types";
import {
  FONT_SELECTION_CUSTOM,
  FONT_SELECTION_LEGACY,
  FONT_SELECTION_SYSTEM,
  MIN_READABLE_CONTRAST,
  SUPPORTED_FONT_FAMILIES,
  SYSTEM_DEFAULT_FONT,
  addAnnotation,
  addCue,
  brandingFontSelection,
  brandingIsSidecar,
  contrastRatio,
  countIssues,
  fontFileDisplayName,
  isAbsoluteFontPath,
  isPresentationDirty,
  isSceneDirty,
  isSupportedFont,
  isSupportedFontFileReference,
  mapBackendValidationErrors,
  moveScene,
  moveSceneBy,
  relativeLuminance,
  removeAnnotation,
  removeCue,
  revertDraftPresentation,
  revertDraftScene,
  serializeBrandingDraft,
  serializeDraft,
  toDraftPresentation,
  updateAnnotation,
  updateAudio,
  updateBranding,
  updateCard,
  updateCue,
  updateScene,
  updateVisuals,
  validateDraft,
  validateProject,
  validateScene,
  type DraftPresentation,
  type DraftScene,
  type DraftVisuals,
  type ProjectField,
} from "../src/screens/presentationDraft";
import { inspectorNeedsScroll } from "../src/screens/inspectorScroll";
import {
  editorSaveDisabledReason,
  editorStatus,
  editorStatusLabel,
} from "../src/screens/editorChrome";

function assert(condition: unknown, label: string): void {
  if (!condition) throw new Error(`FAILED: ${label}`);
}

type Raw = Record<string, unknown>;

function stable(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stable).join(",")}]`;
  if (value && typeof value === "object") {
    const record = value as Raw;
    const keys = Object.keys(record).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${stable(record[key])}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "undefined";
}

function assertEqual(actual: unknown, expected: unknown, label: string): void {
  if (stable(actual) !== stable(expected)) {
    throw new Error(
      `FAILED: ${label}\n  expected: ${stable(expected)}\n  actual:   ${stable(actual)}`,
    );
  }
}

function rawSource(): Raw {
  return {
    url: "sample/index.html",
    browser_channel: "chrome",
    capture: { semantics: "labels", max_text: 80 },
    visuals: { transition: 0.5, transition_style: "fade", easing: "cosine" },
    audio: {
      background: "music/theme.mp3",
      background_volume: 0.25,
      narration_volume: 0.9,
    },
    branding: { name: "Studio", accent: "#22CCAA" },
    opening: { title: "Hello", subtitle: "World", duration: 4 },
    closing: { title: "Bye", subtitle: "Now", duration: 5 },
    future_key: { keep: true },
    workflow: [
      {
        action: "click",
        selector: "#start",
        caption: "Start",
        chapter: "Intro",
        cues: [{ text: "First cue", start: 0, end: 1.5 }],
        annotations: [{ text: "Note", placement: "above", start: 0, offset: 0 }],
        pause: 4,
        zoom: 1.2,
        assertions: [{ kind: "visible", selector: "#welcome" }],
      },
      {
        action: "wait",
        caption: "Wait",
        observe: ["#obs"],
        narration: "voice/wait.wav",
        pause: 3,
        transition: 0.7,
        highlight: false,
      },
      {
        action: "type",
        selector: "#q",
        text: "hello",
        scroll_y: 500,
        caption: "Type",
        pause: 2,
        zoom: 1.1,
        keyframe: true,
      },
    ],
  };
}

function documentFixture(): WorkflowDocument {
  return {
    name: "Studio Demo",
    path: "C:/projects/Studio Demo/workflow.yaml",
    directory: "C:/projects/Studio Demo",
    yamlName: "workflow.yaml",
    sha256: "a".repeat(64),
    project: {
      url: "file:///sample/index.html",
      browserChannel: "chrome",
      headless: true,
      viewportWidth: 1440,
      viewportHeight: 900,
      timeoutMs: 10000,
      contextSelector: "dialog:modal",
      capture: { semantics: "labels", maxText: 80 },
      visuals: {
        cursor: true,
        clickIndicator: true,
        highlight: true,
        cursorDuration: 0.65,
        transition: 0.5,
        transitionStyle: "fade",
        easing: "cosine",
        cameraMargin: 0.08,
        cameraMinRatio: 0.32,
        captionMaxLines: 2,
      },
      audio: {
        hasBackground: true,
        backgroundVolume: 0.25,
        narrationVolume: 0.9,
      },
      branding: {
        name: "Studio",
        accent: "#22CCAA",
        background: "#101C2B",
        foreground: "#FFFFFF",
        font: "Arial",
        fontFile: "",
        hasFontFile: false,
        supportedFonts: [...SUPPORTED_FONT_FAMILIES],
        systemDefaultFont: SYSTEM_DEFAULT_FONT,
      },
      opening: { eyebrow: "", title: "Hello", subtitle: "World", duration: 4 },
      closing: { eyebrow: "", title: "Bye", subtitle: "Now", duration: 5 },
    },
    brandingSource: { kind: "inline", file: null, sha256: null },
    workflow: [
      {
        index: 1,
        action: "click",
        selector: "#start",
        text: null,
        url: null,
        scrollY: 500,
        caption: "Start",
        chapter: "Intro",
        cues: [{ text: "First cue", start: 0, end: 1.5 }],
        annotations: [{ text: "Note", placement: "above", start: 0, end: null, offset: 0 }],
        pause: 4,
        zoom: 1.2,
        transition: null,
        highlight: true,
        keyframe: false,
        observe: [],
        assertions: [{ kind: "visible", selector: "#welcome", expected: null }],
        narrationOffset: 0,
        hasNarration: false,
      },
      {
        index: 2,
        action: "wait",
        selector: null,
        text: null,
        url: null,
        scrollY: 500,
        caption: "Wait",
        chapter: "",
        cues: [],
        annotations: [],
        pause: 3,
        zoom: 1,
        transition: 0.7,
        highlight: false,
        keyframe: false,
        observe: ["#obs"],
        assertions: [],
        narrationOffset: 0,
        hasNarration: true,
      },
      {
        index: 3,
        action: "type",
        selector: "#q",
        text: "hello",
        url: null,
        scrollY: 500,
        caption: "Type",
        chapter: "",
        cues: [],
        annotations: [],
        pause: 2,
        zoom: 1.1,
        transition: null,
        highlight: true,
        keyframe: true,
        observe: [],
        assertions: [],
        narrationOffset: 0,
        hasNarration: false,
      },
    ],
    source: rawSource(),
  };
}

function sceneHasError(scene: DraftScene, field: string): boolean {
  return validateScene(scene).some(
    (issue) => issue.severity === "error" && issue.field === field,
  );
}

function projectHasError(
  draft: DraftPresentation,
  field: ProjectField,
): boolean {
  return validateProject(draft).some(
    (issue) => issue.severity === "error" && issue.field === field,
  );
}

function main(): void {
  const doc = documentFixture();
  const source = doc.source;
  const snapshot = JSON.stringify(source);
  const baseline = toDraftPresentation(doc);
  const originalWorkflow = rawSource().workflow as Raw[];

  /* A. Draft conversion and no-op serialization ---------------------- */

  assertEqual(
    baseline.scenes.map((scene) => scene.key),
    [1, 2, 3],
    "stable scene keys are saved 1-based positions",
  );
  assert(
    baseline.scenes[0].cues[0].text === "First cue" &&
      baseline.scenes[0].cues[0].end === "1.5",
    "cue values become editable text",
  );
  assert(baseline.scenes[0].pause === "4" && baseline.scenes[0].zoom === "1.2" &&
    baseline.scenes[1].transition === "0.7" && baseline.scenes[0].transition === "",
    "numeric scene values convert to raw text and null transition becomes empty",
  );
  assert(
    baseline.scenes[0].annotations[0].end === "",
    "null annotation end is represented as empty text",
  );
  assert(
    baseline.scenes[1].hasNarration && baseline.scenes[2].keyframe,
    "read-only scene metadata is carried",
  );
  assert(baseline.scenes[0].assertionCount === 1, "assertion count is carried");
  assert(
    baseline.visuals.cursorDuration === "0.65" &&
      baseline.audio.backgroundVolume === "0.25" &&
      baseline.opening.title === "Hello",
    "project presentation values are converted",
  );
  assert(!brandingIsSidecar(source) && brandingIsSidecar({ branding: "branding.yaml" }),
    "sidecar branding detection");

  const empty = serializeDraft(source, baseline, baseline);
  assertEqual(empty.patch, {}, "unchanged draft produces no patch");
  assert(
    empty.changedScenes.length === 0 &&
      !empty.orderChanged &&
      !empty.changedProject,
    "unchanged draft reports no change flags",
  );
  assert(!isPresentationDirty(baseline, baseline), "unchanged draft is clean");
  assert(JSON.stringify(source) === snapshot, "serialization never mutates source");

  const baselineCounts = countIssues(validateDraft(baseline));
  assert(baselineCounts.errors === 0 && baselineCounts.warnings === 0, "fixture baseline is valid");
  assert(baselineCounts.info >= 2, "informational hints are reported separately from errors");

  /* B. Scene field edits ------------------------------------------- */

  let draft = updateScene(baseline, 1, {
    caption: "Start now",
    chapter: "Opening",
    pause: "5.5",
    zoom: "1.3",
    transition: "0.4",
    highlight: false,
  });
  let result = serializeDraft(source, draft, baseline);
  let workflow = result.patch.workflow as Raw[];
  assertEqual(result.changedScenes, [1], "only edited scene is reported changed");
  assert(!result.orderChanged && !result.changedProject, "order and project flags stay false for scene edits");
  assertEqual(workflow.length, 3, "full workflow list is supplied");
  assertEqual(
    {
      caption: workflow[0].caption,
      chapter: workflow[0].chapter,
      pause: workflow[0].pause,
      zoom: workflow[0].zoom,
      transition: workflow[0].transition,
      highlight: workflow[0].highlight,
    },
    {
      caption: "Start now",
      chapter: "Opening",
      pause: 5.5,
      zoom: 1.3,
      transition: 0.4,
      highlight: false,
    },
    "edited scene fields serialize to YAML keys",
  );
  assert(
    workflow[0].selector === "#start" &&
      Array.isArray(workflow[0].assertions) &&
      (workflow[0].assertions as unknown[]).length === 1 &&
      (workflow[0].cues as unknown[]).length === 1 &&
      (workflow[0].annotations as unknown[]).length === 1,
    "unedited scene fields and assertions survive",
  );
  assertEqual(workflow[1], originalWorkflow[1], "untouched scene 2 is verbatim");
  assertEqual(workflow[2], originalWorkflow[2], "untouched scene 3 is verbatim");
  assert(JSON.stringify(source) === snapshot, "source unchanged after scene edits");

  draft = updateScene(baseline, 2, { transition: "" });
  result = serializeDraft(source, draft, baseline);
  workflow = result.patch.workflow as Raw[];
  assert(workflow[1].transition === null, "clearing a scene transition writes null (project default)");
  assert(
    Array.isArray(workflow[1].observe) &&
      (workflow[1].observe as string[])[0] === "#obs" &&
      workflow[1].narration === "voice/wait.wav" &&
      workflow[1].highlight === false,
    "observe, narration and highlight survive a transition edit",
  );
  assertEqual(result.changedScenes, [2], "scene 2 is the only changed position");

  /* C. Scene reordering -------------------------------------------- */

  draft = moveSceneBy(baseline, 1, 1);
  assertEqual(draft.scenes.map((scene) => scene.key), [2, 1, 3], "scene key moves down");
  assert(isPresentationDirty(draft, baseline), "reordering marks draft dirty");
  result = serializeDraft(source, draft, baseline);
  workflow = result.patch.workflow as Raw[];
  assert(result.orderChanged && result.changedScenes.length === 0, "pure reorder flags order only");
  assertEqual(workflow, [originalWorkflow[1], originalWorkflow[0], originalWorkflow[2]],
    "raw workflow entries are reordered verbatim");

  assert(moveSceneBy(draft, 2, -1) === draft, "moving first scene up is a no-op");
  assert(moveSceneBy(draft, 3, 1) === draft, "moving last scene down is a no-op");
  const clamped = moveScene(draft, 3, -99);
  assertEqual(clamped.scenes.map((scene) => scene.key), [3, 2, 1], "moveScene clamps target index");

  const movedEdited = updateScene(draft, 1, { caption: "Start later" });
  result = serializeDraft(source, movedEdited, baseline);
  workflow = result.patch.workflow as Raw[];
  assert(result.orderChanged, "reorder with edit keeps order flag");
  assertEqual(result.changedScenes, [2], "edited scene is reported at its draft position");
  assert(
    workflow[0].action === "wait" &&
      workflow[1].caption === "Start later" &&
      workflow[2].action === "type",
    "edited field follows its scene to the new position",
  );
  assert(
    workflow[1].selector === "#start" &&
      workflow[1].chapter === "Intro" &&
      (workflow[1].assertions as unknown[]).length === 1,
    "moved scene keeps its unedited raw fields",
  );
  assert(JSON.stringify(source) === snapshot, "source unchanged after reordering");

  /* D. Revert behavior --------------------------------------------- */

  const edited = updateScene(baseline, 1, { caption: "Edited" });
  assert(isSceneDirty(edited.scenes[0], baseline.scenes[0]), "edited scene is dirty");
  assert(!isSceneDirty(edited.scenes[1], baseline.scenes[1]), "other scene stays clean");
  const sceneRestored = revertDraftScene(edited, baseline, 1);
  assert(
    sceneRestored.scenes[0].caption === "Start" &&
      !isPresentationDirty(sceneRestored, baseline),
    "reverting a scene restores saved values and clears dirty",
  );
  assert(
    sceneRestored !== edited && sceneRestored.scenes[0] !== edited.scenes[0],
    "revert produces fresh draft objects",
  );
  assert(revertDraftScene(edited, baseline, 99) === edited, "unknown scene revert is a no-op");

  const movedAndEdited = moveSceneBy(
    updateScene(baseline, 1, { caption: "X", zoom: "1.4" }),
    1,
    1,
  );
  const positionRestored = revertDraftScene(movedAndEdited, baseline, 1);
  assertEqual(
    positionRestored.scenes.map((scene) => scene.key),
    [2, 1, 3],
    "reverting a scene keeps current order",
  );
  assert(
    positionRestored.scenes[1].caption === "Start" &&
      positionRestored.scenes[1].zoom === "1.2",
    "reverted scene values match saved baseline",
  );
  assert(isPresentationDirty(positionRestored, baseline), "order difference remains dirty");

  const allReverted = revertDraftPresentation(baseline);
  assert(!isPresentationDirty(allReverted, baseline), "revert all clears dirty");
  allReverted.scenes[0].cues[0].text = "MUTATED";
  assert(
    baseline.scenes[0].cues[0].text === "First cue",
    "revert all returns a deep copy of the saved baseline",
  );

  /* E. Caption cues ------------------------------------------------ */

  let withCue = addCue(baseline, baseline, 1);
  assertEqual(
    {
      length: withCue.scenes[0].cues.length,
      text: withCue.scenes[0].cues[1].text,
      start: withCue.scenes[0].cues[1].start,
      end: withCue.scenes[0].cues[1].end,
      id: withCue.scenes[0].cues[1].id,
    },
    { length: 2, text: "", start: "0", end: "2", id: 2 },
    "new cue gets an unused id and seed values",
  );
  assert(sceneHasError(withCue.scenes[0], "cues"), "empty new cue text is an error");
  withCue = updateCue(withCue, 1, 2, {
    text: "Second cue",
    start: "1.5",
    end: "3",
  });
  assert(
    !sceneHasError(withCue.scenes[0], "cues"),
    "completed new cue passes validation",
  );
  result = serializeDraft(source, withCue, baseline);
  let cues = (result.patch.workflow as Raw[])[0].cues as Raw[];
  assertEqual(cues.length, 2, "both cues are serialized");
  assertEqual(cues[0], (originalWorkflow[0].cues as Raw[])[0], "existing cue kept verbatim");
  assertEqual(cues[1], { text: "Second cue", start: 1.5, end: 3 }, "new cue serialized");

  const editedCue = updateCue(baseline, 1, 1, { end: "1.75" });
  result = serializeDraft(source, editedCue, baseline);
  cues = (result.patch.workflow as Raw[])[0].cues as Raw[];
  assertEqual(cues, [{ text: "First cue", start: 0, end: 1.75 }], "edited cue keeps raw start");

  const removedCue = removeCue(withCue, 1, 1);
  result = serializeDraft(source, removedCue, baseline);
  cues = (result.patch.workflow as Raw[])[0].cues as Raw[];
  assertEqual(cues, [{ text: "Second cue", start: 1.5, end: 3 }], "removed cue disappears");

  const reAdded = addCue(removedCue, baseline, 1);
  assertEqual(reAdded.scenes[0].cues.map((cue) => cue.id), [2, 3], "cue ids are not reused");
  const cleanedCue = removeCue(addCue(baseline, baseline, 1), 1, 2);
  assert(!isPresentationDirty(cleanedCue, baseline), "add then remove cue restores clean draft");
  assertEqual(serializeDraft(source, cleanedCue, baseline).patch, {}, "add then remove writes nothing");

  /* F. Annotations ------------------------------------------------- */

  let withAnnotation = addAnnotation(baseline, baseline, 1);
  assertEqual(
    {
      length: withAnnotation.scenes[0].annotations.length,
      placement: withAnnotation.scenes[0].annotations[1].placement,
      start: withAnnotation.scenes[0].annotations[1].start,
      end: withAnnotation.scenes[0].annotations[1].end,
      offset: withAnnotation.scenes[0].annotations[1].offset,
      id: withAnnotation.scenes[0].annotations[1].id,
    },
    { length: 2, placement: "above", start: "0", end: "", offset: "0", id: 2 },
    "new annotation gets seed values",
  );
  assert(sceneHasError(withAnnotation.scenes[0], "annotations"), "empty annotation text is an error");
  withAnnotation = updateAnnotation(withAnnotation, 1, 2, {
    text: "Tip",
    placement: "right",
    start: "0.5",
    end: "",
    offset: "12",
  });
  assert(!sceneHasError(withAnnotation.scenes[0], "annotations"), "new annotation validates");
  result = serializeDraft(source, withAnnotation, baseline);
  let annotations = (result.patch.workflow as Raw[])[0].annotations as Raw[];
  assertEqual(annotations.length, 2, "both annotations serialized");
  assertEqual(
    annotations[0],
    (originalWorkflow[0].annotations as Raw[])[0],
    "existing annotation kept verbatim",
  );
  assertEqual(
    annotations[1],
    { text: "Tip", placement: "right", start: 0.5, end: null, offset: 12 },
    "new annotation serializes empty end as null",
  );

  const endedAnnotation = updateAnnotation(baseline, 1, 1, { end: "4" });
  result = serializeDraft(source, endedAnnotation, baseline);
  annotations = (result.patch.workflow as Raw[])[0].annotations as Raw[];
  assert(
    annotations[0].end === 4 && annotations[0].text === "Note" && annotations[0].placement === "above",
    "existing annotation gains a numeric end",
  );
  // Clearing an end that was never saved returns to the baseline cleanly.
  const restoredAnnotation = updateAnnotation(endedAnnotation, 1, 1, { end: "" });
  assertEqual(
    serializeDraft(source, restoredAnnotation, baseline).patch,
    {},
    "clearing an unsaved annotation end returns to no patch",
  );

  // Clearing a previously saved end writes null so the annotation runs to the
  // end of the scene again.
  const endedDoc = documentFixture();
  const endedSource = rawSource();
  (endedSource.workflow as Raw[])[0].annotations = [
    { text: "Note", placement: "above", start: 0, end: 4, offset: 0 },
  ];
  endedDoc.source = endedSource;
  const endedScene = endedDoc.workflow[0];
  endedScene.annotations = [{ text: "Note", placement: "above", start: 0, end: 4, offset: 0 }];
  const endedBaseline = toDraftPresentation(endedDoc);
  assert(endedBaseline.scenes[0].annotations[0].end === "4", "saved annotation end is editable text");
  const clearedAnnotation = updateAnnotation(endedBaseline, 1, 1, { end: "" });
  result = serializeDraft(endedSource, clearedAnnotation, endedBaseline);
  annotations = (result.patch.workflow as Raw[])[0].annotations as Raw[];
  assert(annotations[0].end === null, "cleared saved annotation end serializes to null");
  assert(
    annotations[0].text === "Note" && annotations[0].placement === "above",
    "clearing annotation end keeps other annotation fields",
  );

  const removedAnnotation = removeAnnotation(withAnnotation, 1, 1);
  result = serializeDraft(source, removedAnnotation, baseline);
  annotations = (result.patch.workflow as Raw[])[0].annotations as Raw[];
  assertEqual(
    annotations,
    [{ text: "Tip", placement: "right", start: 0.5, end: null, offset: 12 }],
    "removed annotation disappears",
  );
  assertEqual(
    addAnnotation(removedAnnotation, baseline, 1).scenes[0].annotations.map(
      (annotation) => annotation.id,
    ),
    [2, 3],
    "annotation ids are not reused",
  );

  /* G. Show settings ----------------------------------------------- */

  let projectDraft = updateVisuals(baseline, {
    cursor: false,
    clickIndicator: false,
    highlight: false,
    cursorDuration: "0.8",
    transition: "0.6",
    transitionStyle: "cut",
    easing: "linear",
    cameraMargin: "0.12",
    cameraMinRatio: "0.4",
    captionMaxLines: "3",
  });
  result = serializeDraft(source, projectDraft, baseline);
  assert(result.changedProject && result.changedScenes.length === 0, "visuals are project-level");
  assertEqual(
    result.patch.visuals,
    {
      transition: 0.6,
      transition_style: "cut",
      easing: "linear",
      cursor: false,
      click_indicator: false,
      highlight: false,
      cursor_duration: 0.8,
      camera_margin: 0.12,
      camera_min_ratio: 0.4,
      caption_max_lines: 3,
    },
    "all visuals keys serialize",
  );

  projectDraft = updateVisuals(baseline, { easing: "linear" });
  result = serializeDraft(source, projectDraft, baseline);
  assertEqual(
    result.patch.visuals,
    { transition: 0.5, transition_style: "fade", easing: "linear" },
    "single visuals edit keeps other raw keys and writes only its value",
  );

  projectDraft = updateAudio(baseline, { backgroundVolume: "0.4" });
  result = serializeDraft(source, projectDraft, baseline);
  assertEqual(
    result.patch.audio,
    { background: "music/theme.mp3", background_volume: 0.4, narration_volume: 0.9 },
    "background volume edit preserves the raw background path",
  );
  projectDraft = updateAudio(baseline, { narrationVolume: "0.8" });
  result = serializeDraft(source, projectDraft, baseline);
  assertEqual(
    result.patch.audio,
    { background: "music/theme.mp3", background_volume: 0.25, narration_volume: 0.8 },
    "narration volume edit preserves background fields",
  );

  projectDraft = updateCard(baseline, "opening", {
    eyebrow: "Launch",
    title: "New title",
    duration: "6",
  });
  result = serializeDraft(source, projectDraft, baseline);
  assertEqual(
    result.patch.opening,
    { title: "New title", subtitle: "World", duration: 6, eyebrow: "Launch" },
    "opening card edit preserves subtitle and adds eyebrow",
  );
  assert(!("closing" in result.patch), "untouched closing card is not patched");

  projectDraft = updateCard(baseline, "closing", { subtitle: "Thanks", duration: "8.5" });
  result = serializeDraft(source, projectDraft, baseline);
  assertEqual(
    result.patch.closing,
    { title: "Bye", subtitle: "Thanks", duration: 8.5 },
    "closing card edit serializes",
  );
  assert(!("opening" in result.patch), "untouched opening card is not patched");

  projectDraft = updateBranding(baseline, {
    name: "New Studio",
    accent: "#112233",
    font: "Georgia",
  });
  result = serializeDraft(source, projectDraft, baseline);
  assertEqual(
    result.patch.branding,
    { name: "New Studio", accent: "#112233", font: "Georgia" },
    "inline branding edit keeps raw palette keys and adds supported font",
  );

  const combined = updateCard(
    updateScene(updateVisuals(baseline, { easing: "linear" }), 3, { caption: "Typing" }),
    "closing",
    { duration: "7" },
  );
  result = serializeDraft(source, combined, baseline);
  assert(
    Boolean(result.patch.workflow) &&
      Boolean(result.patch.visuals) &&
      Boolean(result.patch.closing) &&
      !("opening" in result.patch) &&
      !("audio" in result.patch) &&
      !("branding" in result.patch),
    "combined edits patch only touched areas",
  );
  assert(JSON.stringify(source) === snapshot, "source unchanged after project edits");

  /* H. Sidecar branding preservation ------------------------------- */

  const sidecarSource: Raw = { ...rawSource(), branding: "branding.yaml" };
  const sidecarDoc: WorkflowDocument = { ...doc, source: sidecarSource };
  const sidecarBaseline = toDraftPresentation(sidecarDoc);
  assert(brandingIsSidecar(sidecarSource), "string branding is detected as sidecar");
  assert(sidecarBaseline.branding.accent === "#22CCAA", "sidecar brand values are shown");

  const sidecarEdited = updateBranding(sidecarBaseline, { accent: "#000000" });
  const sidecarOut = serializeDraft(sidecarSource, sidecarEdited, sidecarBaseline);
  assertEqual(sidecarOut.patch, {}, "sidecar branding never produces a patch");
  assert(!sidecarOut.changedProject, "sidecar branding does not mark project changed");
  assert(sidecarSource.branding === "branding.yaml", "sidecar reference stays a string");

  const sidecarCards = updateCard(sidecarBaseline, "opening", { title: "Hi" });
  const sidecarCardOut = serializeDraft(sidecarSource, sidecarCards, sidecarBaseline);
  assertEqual(
    sidecarCardOut.patch.opening,
    { title: "Hi", subtitle: "World", duration: 4 },
    "other project edits work beside sidecar branding",
  );
  assert(!("branding" in sidecarCardOut.patch), "sidecar reference is not included in patch");

  /* I. Validation mirrors config.py -------------------------------- */

  assert(sceneHasError(updateScene(baseline, 1, { pause: "" }).scenes[0], "pause"),
    "blank pause is an error");
  assert(sceneHasError(updateScene(baseline, 1, { pause: "-1" }).scenes[0], "pause"),
    "negative pause is an error");
  assert(sceneHasError(updateScene(baseline, 1, { pause: "91" }).scenes[0], "pause"),
    "pause over 90 is an error");
  assert(!sceneHasError(updateScene(baseline, 1, { pause: "90" }).scenes[0], "pause"),
    "pause 90 is valid");
  assert(sceneHasError(updateScene(baseline, 1, { zoom: "0.99" }).scenes[0], "zoom"),
    "zoom under 1 is an error");
  assert(sceneHasError(updateScene(baseline, 1, { zoom: "1.66" }).scenes[0], "zoom"),
    "zoom over 1.65 is an error");
  assert(!sceneHasError(updateScene(baseline, 1, { zoom: "1.65" }).scenes[0], "zoom"),
    "zoom 1.65 is valid");
  assert(sceneHasError(updateScene(baseline, 1, { transition: "0" }).scenes[0], "transition"),
    "scene transition under 0.1 is an error");
  assert(sceneHasError(updateScene(baseline, 1, { transition: "2.1" }).scenes[0], "transition"),
    "scene transition over 2 is an error");
  assert(sceneHasError(updateScene(baseline, 1, { transition: "abc" }).scenes[0], "transition"),
    "non-numeric scene transition is an error");
  assert(!sceneHasError(updateScene(baseline, 1, { transition: "" }).scenes[0], "transition"),
    "empty scene transition is valid (project default)");
  assert(!sceneHasError(updateScene(baseline, 1, { transition: "2" }).scenes[0], "transition"),
    "scene transition 2 is valid");

  const badCueText = updateCue(baseline, 1, 1, { text: "   " });
  const badCueTextIssues = validateScene(badCueText.scenes[0]).filter(
    (issue) => issue.severity === "error" && issue.field === "cues",
  );
  assert(
    badCueTextIssues.length > 0 && badCueTextIssues[0].cueId === 1,
    "blank cue text is reported against the cue",
  );
  assert(sceneHasError(updateCue(baseline, 1, 1, { start: "-1" }).scenes[0], "cues"),
    "negative cue start is an error");
  assert(sceneHasError(updateCue(baseline, 1, 1, { start: "0", end: "0" }).scenes[0], "cues"),
    "cue end must be greater than start");
  assert(sceneHasError(updateCue(baseline, 1, 1, { start: "abc" }).scenes[0], "cues"),
    "non-numeric cue start is an error");
  assert(sceneHasError(updateCue(baseline, 1, 1, { end: "" }).scenes[0], "cues"),
    "blank cue end is an error");
  assert(!sceneHasError(updateCue(baseline, 1, 1, { start: "0", end: "0.1" }).scenes[0], "cues"),
    "positive cue duration is valid");

  const badAnnotationText = updateAnnotation(baseline, 1, 1, { text: "" });
  const badAnnotationIssues = validateScene(badAnnotationText.scenes[0]).filter(
    (issue) => issue.severity === "error" && issue.field === "annotations",
  );
  assert(
    badAnnotationIssues.length > 0 && badAnnotationIssues[0].annotationId === 1,
    "blank annotation text is reported against the annotation",
  );
  assert(sceneHasError(updateAnnotation(baseline, 1, 1, { placement: "middle" }).scenes[0], "annotations"),
    "unknown annotation placement is an error");
  assert(sceneHasError(updateAnnotation(baseline, 1, 1, { offset: "abc" }).scenes[0], "annotations"),
    "non-numeric annotation offset is an error");
  assert(sceneHasError(updateAnnotation(baseline, 1, 1, { start: "-0.1" }).scenes[0], "annotations"),
    "negative annotation start is an error");
  assert(sceneHasError(updateAnnotation(baseline, 1, 1, { start: "0", end: "0" }).scenes[0], "annotations"),
    "annotation end must be greater than start");
  assert(sceneHasError(updateAnnotation(baseline, 1, 1, { end: "abc" }).scenes[0], "annotations"),
    "non-numeric annotation end is an error");
  assert(!sceneHasError(updateAnnotation(baseline, 1, 1, { end: "" }).scenes[0], "annotations"),
    "empty annotation end is valid");

  const visualsCases: [string, Partial<DraftVisuals>, ProjectField][] = [
    ["low cursor duration", { cursorDuration: "0.05" }, "visuals.cursorDuration"],
    ["high cursor duration", { cursorDuration: "3.1" }, "visuals.cursorDuration"],
    ["low transition", { transition: "0.09" }, "visuals.transition"],
    ["high transition", { transition: "2.01" }, "visuals.transition"],
    ["bad transition style", { transitionStyle: "wipe" }, "visuals.transitionStyle"],
    ["bad easing", { easing: "spring" }, "visuals.easing"],
    ["negative camera margin", { cameraMargin: "-0.01" }, "visuals.cameraMargin"],
    ["high camera margin", { cameraMargin: "0.41" }, "visuals.cameraMargin"],
    ["low camera ratio", { cameraMinRatio: "0.09" }, "visuals.cameraMinRatio"],
    ["high camera ratio", { cameraMinRatio: "1.01" }, "visuals.cameraMinRatio"],
    ["fractional caption lines", { captionMaxLines: "2.5" }, "visuals.captionMaxLines"],
    ["too many caption lines", { captionMaxLines: "5" }, "visuals.captionMaxLines"],
    ["blank caption lines", { captionMaxLines: "" }, "visuals.captionMaxLines"],
  ];
  for (const [label, patch, field] of visualsCases) {
    assert(projectHasError(updateVisuals(baseline, patch), field), label);
  }
  const validVisualBounds = updateVisuals(baseline, {
    cursorDuration: "0.1",
    transition: "0.1",
    transitionStyle: "cut",
    easing: "linear",
    cameraMargin: "0",
    cameraMinRatio: "0.1",
    captionMaxLines: "1",
  });
  assert(
    validateProject(validVisualBounds).every((issue) => issue.severity !== "error"),
    "visual boundary values are valid",
  );

  assert(projectHasError(updateAudio(baseline, { backgroundVolume: "-0.01" }), "audio.backgroundVolume"),
    "negative background volume is an error");
  assert(projectHasError(updateAudio(baseline, { backgroundVolume: "1.01" }), "audio.backgroundVolume"),
    "background volume over 1 is an error");
  assert(projectHasError(updateAudio(baseline, { narrationVolume: "1.1" }), "audio.narrationVolume"),
    "narration volume over 1 is an error");
  assert(
    !projectHasError(updateAudio(baseline, { backgroundVolume: "0", narrationVolume: "1" }), "audio.backgroundVolume") &&
      !projectHasError(updateAudio(baseline, { backgroundVolume: "0", narrationVolume: "1" }), "audio.narrationVolume"),
    "audio boundary values are valid",
  );

  for (const bad of ["#12345", "red", "#GGGGGG"]) {
    assert(projectHasError(updateBranding(baseline, { accent: bad }), "branding.accent"),
      `invalid accent ${bad} is an error`);
  }
  assert(projectHasError(updateBranding(baseline, { background: "#1234567" }), "branding.background"),
    "invalid background color is an error");
  assert(projectHasError(updateBranding(baseline, { foreground: "#12345G" }), "branding.foreground"),
    "invalid foreground color is an error");
  assert(
    validateProject(
      updateBranding(baseline, {
        accent: "#abcdef",
        background: "#000000",
        foreground: "#ABCDEF",
      }),
    ).every((issue) => issue.severity !== "error"),
    "valid hex colors pass",
  );

  assert(projectHasError(updateCard(baseline, "opening", { duration: "1.9" }), "opening.duration"),
    "opening card duration under 2 is an error");
  assert(projectHasError(updateCard(baseline, "opening", { duration: "20.1" }), "opening.duration"),
    "opening card duration over 20 is an error");
  assert(projectHasError(updateCard(baseline, "opening", { duration: "abc" }), "opening.duration"),
    "non-numeric opening duration is an error");
  assert(projectHasError(updateCard(baseline, "closing", { duration: "1" }), "closing.duration"),
    "closing card duration under 2 is an error");
  assert(
    validateProject(
      updateCard(updateCard(baseline, "opening", { duration: "20" }), "closing", { duration: "2" }),
    ).every((issue) => issue.severity !== "error"),
    "card duration boundaries are valid",
  );

  const combinedBad = updateCard(
    updateScene(updateCue(baseline, 1, 1, { text: "" }), 2, { zoom: "2" }),
    "opening",
    { duration: "1" },
  );
  const combinedIssues = validateDraft(combinedBad);
  const combinedCounts = countIssues(combinedIssues);
  assertEqual(
    combinedCounts.errors,
    3,
    "combined invalid draft reports all three errors",
  );
  assert(combinedCounts.warnings === 0, "no warnings are emitted by current rules");
  assert(
    combinedCounts.info ===
      combinedIssues.filter((issue) => issue.severity === "info").length &&
      combinedCounts.info === 4,
    "issue counting groups severities without double counting",
  );

  /* J. Backend validation error mapping ---------------------------- */

  const mapped = mapBackendValidationErrors({
    errors: [
      { loc: ["workflow", 1, "cues", 0], message: "cue bad" },
      { loc: ["workflow", 0, "pause"], message: "pause bad" },
      { loc: ["workflow", 2], message: "step bad" },
      { loc: ["visuals", "camera_margin"], message: "margin" },
      { loc: ["audio", "background_volume"], message: "vol" },
      { loc: ["branding", "accent"], message: "color" },
      { loc: ["opening", "title"], message: "title" },
      { loc: ["closing", "duration"], message: "dur" },
      { loc: ["workflow", "x"], message: "odd" },
    ],
  });
  assertEqual(mapped.length, 9, "all backend errors are mapped");
  assertEqual(
    { scenePosition: mapped[0].scenePosition, field: mapped[0].field, path: mapped[0].path, message: mapped[0].message },
    { scenePosition: 2, field: "cues", path: "workflow.1.cues.0", message: "cue bad" },
    "nested cue error maps to scene position and cues field",
  );
  assert(mapped[1].scenePosition === 1 && mapped[1].field === "pause", "scene field error maps");
  assert(mapped[2].scenePosition === 3 && mapped[2].field === null, "scene-level error maps without field");
  assert(mapped[3].scenePosition === null && mapped[3].field === "visuals.cameraMargin", "visuals error maps");
  assert(mapped[4].field === "audio.backgroundVolume", "audio error maps");
  assert(mapped[5].field === "branding.accent", "branding error maps");
  assert(mapped[6].field === "opening.title", "opening error maps");
  assert(mapped[7].field === "closing.duration", "closing error maps");
  assert(mapped[8].scenePosition === null && mapped[8].field === null, "unknown location stays unmapped");

  const fallback = mapBackendValidationErrors({ errors: [{ message: "" }] });
  assertEqual(
    fallback[0].message,
    "The server rejected this value.",
    "empty backend message gets a safe default",
  );
  assert(
    mapBackendValidationErrors(null).length === 0 &&
      mapBackendValidationErrors({}).length === 0 &&
      mapBackendValidationErrors({ errors: "nope" }).length === 0,
    "malformed backend error payloads produce no issues",
  );

  /* K. Branding serialization for the sidecar endpoint -------------- */

  const brandBase = toDraftPresentation(doc).branding;
  assert(brandBase.fontFile === "", "font file defaults to empty text");
  assertEqual(serializeBrandingDraft(brandBase, brandBase), {}, "clean branding has no patch");
  const brandEdited = {
    ...brandBase,
    accent: "#112233",
    font: "Georgia",
    fontFile: "fonts/MyFont.ttf",
  };
  assertEqual(
    serializeBrandingDraft(brandEdited, brandBase),
    { accent: "#112233", font: "Georgia", font_file: "fonts/MyFont.ttf" },
    "branding patch maps camelCase to YAML keys",
  );
  const brandCleared = { ...brandBase, fontFile: "" };
  const withFont = { ...brandBase, fontFile: "fonts/MyFont.ttf" };
  assertEqual(
    serializeBrandingDraft(brandCleared, withFont),
    { font_file: null },
    "clearing a font file writes null",
  );
  const inlineBrandDoc = documentFixture();
  inlineBrandDoc.source = { ...rawSource(), branding: { name: "Studio", accent: "#22CCAA" } };
  const inlineBaseline = toDraftPresentation(inlineBrandDoc);
  const inlineEdited = updateBranding(inlineBaseline, {
    accent: "#112233",
    fontFile: "fonts/MyFont.ttf",
  });
  const inlineOut = serializeDraft(
    inlineBrandDoc.source,
    inlineEdited,
    inlineBaseline,
  );
  assertEqual(
    inlineOut.patch.branding,
    { name: "Studio", accent: "#112233", font_file: "fonts/MyFont.ttf" },
    "inline branding still merges into the project patch",
  );

  /* L. Branding refinement: fonts, contrast and path warnings -------- */

  assert(
    SUPPORTED_FONT_FAMILIES.includes("Arial") &&
      SUPPORTED_FONT_FAMILIES.includes("Georgia") &&
      SUPPORTED_FONT_FAMILIES.includes("Segoe UI") &&
      isSupportedFont("Georgia") &&
      !isSupportedFont("Inter"),
    "supported font list contains the renderer families only",
  );
  assertEqual(
    brandingFontSelection(brandBase),
    FONT_SELECTION_SYSTEM,
    "default Arial without a font file maps to System Default",
  );
  assertEqual(
    brandingFontSelection({ ...brandBase, font: "Georgia" }),
    "Georgia",
    "supported family maps to its own selection",
  );
  assertEqual(
    brandingFontSelection({ ...brandBase, font: "Georgia", fontFile: "fonts/My.ttf" }),
    FONT_SELECTION_CUSTOM,
    "a project font file maps to Custom Font",
  );
  assertEqual(
    brandingFontSelection({ ...brandBase, font: "Inter" }),
    FONT_SELECTION_LEGACY,
    "an unsupported existing family maps to the flagged legacy option",
  );
  assertEqual(
    fontFileDisplayName("fonts/MyFont.otf"),
    "MyFont.otf",
    "display name uses the relative font file name",
  );
  assertEqual(
    fontFileDisplayName("C:\\Users\\me\\fonts\\MyFont.ttf"),
    "MyFont.ttf",
    "display name handles Windows separators",
  );
  assert(
    isAbsoluteFontPath("C:\\Users\\me\\font.ttf") &&
      isAbsoluteFontPath("/home/me/font.ttf") &&
      !isAbsoluteFontPath("fonts/font.ttf"),
    "absolute machine font paths are detected",
  );
  assert(
    isSupportedFontFileReference("fonts/a.ttf") &&
      isSupportedFontFileReference("fonts/a.OTF") &&
      !isSupportedFontFileReference("fonts/a.woff2"),
    "font file references allow ttf and otf only",
  );
  assert(relativeLuminance("#000000") === 0, "black luminance is zero");
  assert(
    Math.abs((relativeLuminance("#FFFFFF") ?? 0) - 1) < 0.0001,
    "white luminance is one",
  );
  const readable = contrastRatio("#FFFFFF", "#101C2B");
  assert(
    readable !== null && readable >= MIN_READABLE_CONTRAST,
    "default foreground/background contrast is readable",
  );
  const unreadable = contrastRatio("#111111", "#101C2B");
  assert(
    unreadable !== null && unreadable < MIN_READABLE_CONTRAST,
    "near-identical colours produce low contrast",
  );
  assert(
    contrastRatio("red", "#000000") === null,
    "invalid colours produce no contrast ratio",
  );

  const lowContrastDraft = updateBranding(baseline, {
    foreground: "#111111",
    background: "#101C2B",
  });
  const contrastIssues = validateProject(lowContrastDraft).filter(
    (issue) => issue.field === "branding.foreground" && issue.severity === "warning",
  );
  assert(
    contrastIssues.length === 1 && contrastIssues[0].message.includes("Low contrast"),
    "low foreground/background contrast is reported as a warning",
  );
  assert(
    !projectHasError(lowContrastDraft, "branding.foreground"),
    "low contrast warns instead of blocking save",
  );
  const legacyFontDraft = updateBranding(baseline, { font: "Inter" });
  assert(
    validateProject(legacyFontDraft).some(
      (issue) =>
        issue.field === "branding.font" &&
        issue.severity === "warning" &&
        issue.message.includes("not in the supported list"),
    ),
    "an existing unsupported font family is flagged instead of silently accepted",
  );
  const absoluteFontDraft = updateBranding(baseline, {
    fontFile: "C:\\Users\\me\\MyFont.ttf",
  });
  assert(
    validateProject(absoluteFontDraft).some(
      (issue) =>
        issue.field === "branding.fontFile" &&
        issue.severity === "warning" &&
        issue.message.includes("project-relative"),
    ),
    "an absolute font path is flagged",
  );
  const badExtensionDraft = updateBranding(baseline, {
    fontFile: "fonts/MyFont.woff2",
  });
  assert(
    validateProject(badExtensionDraft).some(
      (issue) =>
        issue.field === "branding.fontFile" &&
        issue.severity === "warning" &&
        issue.message.includes(".ttf or .otf"),
    ),
    "a non-font file extension is flagged",
  );

  const customDraft = updateBranding(baseline, {
    font: "Georgia",
    fontFile: "fonts/MyFont.otf",
  });
  assertEqual(
    serializeBrandingDraft(customDraft.branding, baseline.branding),
    { font: "Georgia", font_file: "fonts/MyFont.otf" },
    "custom font selection serializes a relative font_file reference",
  );
  assert(
    !serializeBrandingDraft(baseline.branding, baseline.branding).font_file,
    "untouched font references are not rewritten",
  );

  /* L. Shared inspector scroll math -------------------------------- */

  assert(
    inspectorNeedsScroll({ top: 120, bottom: 700 }, 900) === false,
    "inspector comfortably visible does not scroll",
  );
  assert(
    inspectorNeedsScroll({ top: -20, bottom: 500 }, 900) === true,
    "inspector above viewport scrolls",
  );
  assert(
    inspectorNeedsScroll({ top: 60, bottom: 500 }, 900) === true,
    "inspector under the sticky header scrolls",
  );
  assert(
    inspectorNeedsScroll({ top: 760, bottom: 1300 }, 900) === true,
    "inspector near the sticky action bar scrolls",
  );
  assert(
    inspectorNeedsScroll({ top: 200, bottom: 900 }, 400, {
      topOffset: 80,
      bottomOffset: 100,
    }) === true,
    "tiny viewport with no comfortable region scrolls",
  );
  assert(
    inspectorNeedsScroll({ top: 120, bottom: 700 }, 900, {
      topOffset: 92,
      bottomOffset: 112,
    }) === false,
    "visible inspector in the middle does not scroll",
  );

  /* M. Shared action bar state ------------------------------------- */

  assert(editorStatus({ saving: false, failed: false, dirty: false }) === "saved", "saved state");
  assert(editorStatus({ saving: false, failed: false, dirty: true }) === "dirty", "dirty state");
  assert(editorStatus({ saving: true, failed: true, dirty: true }) === "saving", "saving wins");
  assert(editorStatus({ saving: false, failed: true, dirty: true }) === "failed", "failed state");
  assertEqual(
    [
      editorStatusLabel("saved"),
      editorStatusLabel("dirty"),
      editorStatusLabel("saving"),
      editorStatusLabel("failed"),
    ],
    ["Saved", "Unsaved changes", "Saving…", "Save failed"],
    "status labels are user-facing",
  );
  assert(
    editorSaveDisabledReason({ saving: false, stale: false, errorCount: 0, dirty: false }) ===
      "There are no unsaved changes.",
    "save is disabled when clean",
  );
  assert(
    editorSaveDisabledReason({ saving: false, stale: false, errorCount: 0, dirty: true }) ===
      null,
    "save is enabled when dirty and valid",
  );
  assert(
    editorSaveDisabledReason({ saving: false, stale: false, errorCount: 2, dirty: true }) ===
      "Fix 2 validation errors before saving.",
    "errors block saving",
  );
  assert(
    editorSaveDisabledReason({ saving: false, stale: true, errorCount: 0, dirty: true }) ===
      "Reload the latest document before saving.",
    "stale document blocks saving",
  );
  assert(
    editorSaveDisabledReason({ saving: true, stale: false, errorCount: 0, dirty: true }) ===
      "Saving is already in progress.",
    "saving blocks duplicate save",
  );

  console.log("ALL PRESENTATION DRAFT CHECKS PASSED");
}

main();
