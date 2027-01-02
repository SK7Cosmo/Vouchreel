import {
  BlobUrlStore,
  activeRenderMessage,
  artifactViewKind,
  captureStepText,
  evaluatePreflight,
  formatBytes,
  isKeyframeArtifact,
  narrationBlockerExplanation,
  openFolderErrorMessage,
  outputAudioFactText,
  outputFactRows,
  outputNoticeLists,
  preflightCheckTone,
  renderActionState,
  renderArtifactPath,
  renderStartErrorMessage,
  runIsStale,
  shouldPollRender,
  sortKeyframes,
  stageStateList,
} from "../src/screens/exportPresentation";
import type {
  JobSummary,
  RenderArtifact,
  RenderLatest,
  RenderOutput,
  RenderPreflight,
  RenderProgress,
} from "../src/types";

function assert(condition: unknown, message: string): void {
  if (!condition) throw new Error(message);
}

function preflight(overrides: Partial<RenderPreflight> = {}): RenderPreflight {
  return {
    checkedAt: "2027-01-01T00:00:00Z",
    projectSha256: "abc",
    ready: true,
    blockingCount: 0,
    warningCount: 0,
    checks: [
      { name: "FFmpeg", status: "PASS", message: "ffmpeg ready", remediation: null },
    ],
    narration: {
      managed: false,
      state: "not_applicable",
      ready: true,
      reasons: [],
      message: null,
    },
    ...overrides,
  };
}

function artifact(overrides: Partial<RenderArtifact> = {}): RenderArtifact {
  return {
    key: "video",
    label: "Walkthrough video",
    filename: "walkthrough.mp4",
    mediaType: "video/mp4",
    kind: "video",
    path: "output/render/run-1/walkthrough.mp4",
    bytes: 2048,
    ...overrides,
  };
}

function progress(overrides: Partial<RenderProgress> = {}): RenderProgress {
  return {
    jobId: "job-1",
    runId: "run-1",
    state: "active",
    stage: "capture",
    stageLabel: "Capture",
    message: "Capturing step 2 of 5",
    captureStep: 2,
    captureTotal: 5,
    ...overrides,
  };
}

function job(overrides: Partial<JobSummary> = {}): JobSummary {
  return {
    id: "job-1",
    kind: "render",
    title: "Render walkthrough",
    state: "running",
    progress: 0.4,
    message: "Started",
    error: null,
    ...overrides,
  };
}

// Preflight states: loading, ready, not ready, unavailable.
const loading = evaluatePreflight(null, true, null);
assert(loading.state === "loading", "loading preflight state");
assert(loading.canRender === false, "loading preflight disables render");

const ready = evaluatePreflight(preflight(), false, null);
assert(ready.state === "ready" && ready.canRender === true, "ready preflight");

const notReady = evaluatePreflight(
  preflight({ ready: false, blockingCount: 1 }),
  false,
  null,
);
assert(notReady.state === "not_ready", "not-ready preflight state");
assert(notReady.canRender === false, "blocking preflight disables render");

const unavailable = evaluatePreflight(null, false, "network error");
assert(unavailable.state === "unavailable", "unavailable preflight state");
assert(
  unavailable.canRender === true,
  "unavailable preflight must not permanently disable render",
);

const missing = evaluatePreflight(null, false, null);
assert(missing.state === "unavailable", "missing preflight is never ready");
assert(missing.state !== "ready", "missing data must not be interpreted as ready");

// Action state: disabled only for blocking/loading, and never duplicates.
assert(
  renderActionState({ preflight: ready, submitting: false, active: false }).disabled === false,
  "ready state allows render",
);
assert(
  renderActionState({ preflight: notReady, submitting: false, active: false }).disabled === true,
  "blocked preflight disables render",
);
assert(
  renderActionState({ preflight: unavailable, submitting: false, active: false }).disabled === false,
  "unavailable preflight allows render",
);
assert(
  renderActionState({ preflight: ready, submitting: true, active: false }).disabled === true,
  "submitting prevents duplicate submission",
);
assert(
  renderActionState({ preflight: ready, submitting: false, active: true }).disabled === true,
  "active render prevents duplicate submission",
);
assert(
  renderActionState({ preflight: ready, submitting: false, active: true }).label === "Rendering…",
  "active label reflects render state",
);

// Stage transitions and null stage handling.
const nullStages = stageStateList(null);
assert(
  nullStages.length === 5 && nullStages.every((stage) => stage.state === "upcoming"),
  "null stage is neutral, not an error",
);
assert(
  nullStages.map((stage) => stage.label).join(",") ===
    "Preflight,Capture,Compose,Encode,Validate",
  "five-stage sequence",
);
const captureStages = stageStateList("capture");
assert(captureStages[0].state === "done", "capture marks preflight done");
assert(captureStages[1].state === "current", "capture is current");
assert(captureStages[2].state === "upcoming", "compose is upcoming");
const validateStages = stageStateList("validate");
assert(
  validateStages.slice(0, 4).every((stage) => stage.state === "done") &&
    validateStages[4].state === "current",
  "validate is last stage",
);

// Capture N/M display.
assert(
  captureStepText(progress()) === "Step 2 of 5",
  "capture step N of M comes from progress",
);
assert(
  captureStepText(progress({ captureTotal: null })) === "Step 2",
  "capture step without total",
);
assert(
  captureStepText(progress({ stage: "compose", captureStep: null, captureTotal: null })) === null,
  "capture step only shown during capture",
);
assert(
  captureStepText(progress({ captureStep: null, captureTotal: 5 })) === null,
  "missing step is not fabricated",
);

// Active message fallbacks.
assert(
  activeRenderMessage(progress(), job()) === "Capturing step 2 of 5",
  "progress message takes precedence",
);
assert(
  activeRenderMessage(null, job({ message: "Started" })) === "Started",
  "active job message fallback",
);
assert(
  activeRenderMessage(null, job({ message: "" })) === "Preparing render…",
  "null progress shows neutral preparing message",
);
assert(activeRenderMessage(null, null) === "", "no active render has no message");

// Polling only while a render job is active.
const baseLatest: RenderLatest = {
  available: false,
  runId: null,
  runPath: null,
  matchesCurrentProject: null,
  run: null,
  activeJob: null,
  progress: null,
};
assert(shouldPollRender(null) === false, "no polling without read model");
assert(shouldPollRender(baseLatest) === false, "idle workspace does not poll");
assert(
  shouldPollRender({ ...baseLatest, activeJob: job() }) === true,
  "active render is polled",
);
assert(
  shouldPollRender({ ...baseLatest, activeJob: job({ state: "succeeded" }) }) === false,
  "terminal job state stops polling",
);
assert(
  shouldPollRender({ ...baseLatest, activeJob: null }) === false,
  "polling stops when active job disappears",
);

// Stale latest-run mismatch warning.
assert(runIsStale(null) === false, "no latest run is not stale");
assert(
  runIsStale({ ...baseLatest, matchesCurrentProject: false }) === true,
  "mismatch warning flag",
);
assert(
  runIsStale({ ...baseLatest, matchesCurrentProject: true }) === false,
  "matching project is not stale",
);

// Artifact typing.
assert(artifactViewKind(artifact()) === "video", "video artifact kind");
assert(
  artifactViewKind(
    artifact({
      key: "keyframe-01",
      kind: "image",
      mediaType: "image/png",
      filename: "step-01.png",
    }),
  ) === "image",
  "keyframe image artifact kind",
);
assert(
  artifactViewKind(
    artifact({
      key: "report",
      kind: "report",
      mediaType: "application/json; charset=utf-8",
      filename: "report.json",
    }),
  ) === "text",
  "JSON report is readable text",
);
assert(
  artifactViewKind(
    artifact({
      key: "events",
      kind: "events",
      mediaType: "application/jsonl; charset=utf-8",
      filename: "events.jsonl",
    }),
  ) === "text",
  "events jsonl is readable text",
);
assert(
  artifactViewKind(
    artifact({
      key: "ffmpeg-log",
      kind: "log",
      mediaType: "text/plain; charset=utf-8",
      filename: "ffmpeg.log",
    }),
  ) === "text",
  "log is readable text",
);

// Artifact endpoint path uses the typed route and encodes components.
assert(
  renderArtifactPath("run-1", "video") ===
    "/api/projects/render/runs/run-1/artifacts/video",
  "artifact path shape",
);
assert(
  renderArtifactPath("run/a b", "keyframe-01") ===
    "/api/projects/render/runs/run%2Fa%20b/artifacts/keyframe-01",
  "artifact path encodes run id",
);

// Blob URL lifecycle: create, replace revokes previous, release revokes last.
const created: string[] = [];
const revoked: string[] = [];
let counter = 0;
const store = new BlobUrlStore(
  () => {
    const url = `blob:test-${++counter}`;
    created.push(url);
    return url;
  },
  (url) => {
    revoked.push(url);
  },
);
assert(store.replace({} as Blob) === "blob:test-1", "first blob url");
assert(store.replace({} as Blob) === "blob:test-2", "replacement blob url");
assert(
  revoked.join(",") === "blob:test-1",
  "replacing a blob url revokes the obsolete one",
);
store.release();
assert(
  revoked.join(",") === "blob:test-1,blob:test-2",
  "release revokes the current blob url on cleanup",
);
store.release();
assert(revoked.length === 2, "release is idempotent");
assert(store.current === null, "released store has no current url");

// Error messaging stays user-friendly and code-based.
assert(
  renderStartErrorMessage({ code: "render_already_running" }) ===
    "Another render is already in progress. Wait for it to finish before starting a new render.",
  "cross-project render conflict message is neutral, not attributed to current project",
);
assert(
  renderStartErrorMessage({ code: "render_already_running", message: "detail" }) ===
    "Another render is already in progress. Wait for it to finish before starting a new render.",
  "render_already_running ignores stray message field",
);
assert(
  renderStartErrorMessage({ message: "The render could not be started." }) ===
    "The render could not be started.",
  "fallback start error message",
);
assert(
  openFolderErrorMessage({ code: "open_folder_unsupported" }).includes("not supported"),
  "open-folder unsupported message",
);
assert(
  openFolderErrorMessage({ code: "open_folder_failed" }) ===
    "The render folder could not be opened.",
  "open-folder failure message",
);

assert(preflightCheckTone("PASS") === "verif-pass", "PASS tone");
assert(preflightCheckTone("FAIL") === "verif-fail", "FAIL tone");
assert(preflightCheckTone("WARNING") === "verif-unverified", "WARNING tone");
assert(preflightCheckTone("INFO") === "verif-observed", "INFO tone");

// Keyframe detection and chronological ordering for the bounded collection.
const keyframeTwo = artifact({
  key: "keyframe-02",
  label: "Keyframe 02",
  filename: "step-02.png",
  mediaType: "image/png",
  kind: "image",
  path: "output/render/run-1/keyframes/step-02.png",
});
const keyframeOne = artifact({
  key: "keyframe-01",
  label: "Keyframe 01",
  filename: "step-01.png",
  mediaType: "image/png",
  kind: "image",
  path: "output/render/run-1/keyframes/step-01.png",
});
const keyframeTen = artifact({
  key: "keyframe-10",
  label: "Keyframe 10",
  filename: "step-10.png",
  mediaType: "image/png",
  kind: "image",
  path: "output/render/run-1/keyframes/step-10.png",
});
assert(isKeyframeArtifact(keyframeOne), "keyframe artifact detected");
assert(
  !isKeyframeArtifact(
    artifact({
      key: "failure",
      label: "Failure screenshot",
      filename: "failure.png",
      mediaType: "image/png",
      kind: "image",
      path: "output/render/run-1/failure.png",
    }),
  ),
  "failure evidence is not grouped as a keyframe",
);
assert(
  sortKeyframes([keyframeTen, keyframeTwo, keyframeOne])
    .map((item) => item.key)
    .join(",") === "keyframe-01,keyframe-02,keyframe-10",
  "keyframes preserve chronological numeric order",
);
assert(
  sortKeyframes([keyframeOne]).length === 1,
  "small keyframe collections remain usable",
);

assert(formatBytes(512) === "512 B", "bytes formatting");
assert(formatBytes(2048) === "2.0 KB", "kilobyte formatting");
assert(formatBytes(2 * 1024 * 1024) === "2.0 MB", "megabyte formatting");

function output(overrides: Partial<RenderOutput> = {}): RenderOutput {
  return {
    filename: "walkthrough.mp4",
    durationSeconds: 77.83,
    resolution: [1920, 1080],
    fps: 30,
    decode: "passed",
    bytes: 2 * 1024 * 1024,
    audio: null,
    stepsPassed: 11,
    assertionsPassed: 4,
    visual: {
      summary: { scenes: 11 },
      warnings: [],
      notes: [],
      report: "visual-report.json",
    },
    ...overrides,
  };
}

// Silent output explicitly reports no audio track from backend evidence.
assert(
  outputAudioFactText(null) === "No audio track",
  "null audio shows no audio track",
);
const silentFacts = outputFactRows(output());
assert(
  silentFacts.some(
    (fact) => fact.label === "Audio" && fact.value === "No audio track",
  ),
  "silent output facts include explicit no-audio status",
);

// Audio-enabled output shows the actual codec and decode status.
assert(
  outputAudioFactText({ codec: "aac", decode: "passed" }) ===
    "aac · decode passed",
  "audio status includes codec and decode",
);
const audioFacts = outputFactRows(
  output({ audio: { codec: "aac", decode: "passed" } }),
);
assert(
  audioFacts.some(
    (fact) =>
      fact.label === "Audio" &&
      fact.value === "aac · decode passed" &&
      fact.muted !== true,
  ),
  "audio output facts include codec and decode",
);

// Existing OutputFacts remain intact and optional counts stay conditional.
const fullFacts = outputFactRows(output());
assert(
  fullFacts
    .map((fact) => `${fact.label}=${fact.value}`)
    .join("|") ===
    "Duration=1:17|Resolution=1920×1080|Frame rate=30 fps|File size=2.0 MB|Audio=No audio track|Steps passed=11|Assertions passed=4",
  "existing output facts are preserved",
);
const minimalFacts = outputFactRows(
  output({ stepsPassed: null, assertionsPassed: null }),
);
assert(
  minimalFacts.every(
    (fact) =>
      fact.label !== "Steps passed" && fact.label !== "Assertions passed",
  ),
  "null step and assertion counts are omitted",
);

// Warnings and notes are separated, deduplicated and never invented.
const notices = outputNoticeLists(
  output({
    visual: {
      summary: null,
      warnings: ["Narration audio not found", "Narration audio not found"],
      notes: ["Background music looped", "Narration audio not found"],
      report: "visual-report.json",
    },
  }).visual,
);
assert(
  notices.warnings.join("|") === "Narration audio not found",
  "warnings are displayed once",
);
assert(
  notices.notes.join("|") === "Background music looped",
  "notes are displayed and duplicate warnings are not repeated",
);
const onlyNotes = outputNoticeLists(
  output({
    visual: {
      summary: null,
      warnings: [],
      notes: ["One informational note"],
      report: "visual-report.json",
    },
  }).visual,
);
assert(
  onlyNotes.warnings.length === 0 &&
    onlyNotes.notes.join("|") === "One informational note",
  "notes can be displayed without warnings",
);
const onlyWarnings = outputNoticeLists(
  output({
    visual: {
      summary: null,
      warnings: ["One warning"],
      notes: [],
      report: "visual-report.json",
    },
  }).visual,
);
assert(
  onlyWarnings.warnings.join("|") === "One warning" &&
    onlyWarnings.notes.length === 0,
  "warnings can be displayed without notes",
);
for (const emptyVisual of [
  null,
  {
    summary: null,
    warnings: [],
    notes: [],
    report: "visual-report.json",
  },
]) {
  const empty = outputNoticeLists(emptyVisual);
  assert(
    empty.warnings.length === 0 && empty.notes.length === 0,
    "empty or absent visual warnings and notes create no items",
  );
}

// ---------------------------------------------------------------------------
// narrationBlockerExplanation: CLI-accurate, actionable guidance
// ---------------------------------------------------------------------------

// Approval states (not_approved, stale, invalid) can now be resolved through
// Narration Studio (GUI-06.3.2); guidance points at the GUI first while
// retaining the CLI as an alternative. Synthesis, audio import and mapping
// remain CLI-only and must not reference Narration Studio.
function assertCliOnly(explanation: { heading: string; body: string; action: string }): void {
  const combined = `${explanation.heading} ${explanation.body} ${explanation.action}`;
  assert(!combined.includes("Narration Studio"), "guidance must not reference Narration Studio for CLI-only actions");
}

function assertGuiApproval(explanation: { heading: string; body: string; action: string }): void {
  const combined = `${explanation.heading} ${explanation.body} ${explanation.action}`;
  assert(combined.includes("Narration Studio"), "guidance must reference Narration Studio for GUI-resolvable approval states");
  assert(combined.includes("vouchreel narration approve"), "guidance must retain the CLI fallback");
}

const baseNarration = {
  state: "not_approved",
  ready: false,
  reasons: [],
  message: null,
};

// not_approved: approval can now be created in Narration Studio.
{
  const explanation = narrationBlockerExplanation(baseNarration);
  assert(explanation.heading === "Narration script is not approved.", "not_approved heading");
  assert(explanation.body.includes("Narration Studio"), "not_approved body references GUI approval");
  assert(explanation.body.includes("vouchreel narration approve"), "not_approved body retains CLI fallback");
  assert(explanation.action.includes("Narration Studio"), "not_approved action references GUI approval");
  assertGuiApproval(explanation);
}

// stale: script/workflow changed after approval.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "stale",
  });
  assert(explanation.heading === "Narration approval is stale.", "stale heading");
  assert(explanation.body.includes("Narration Studio"), "stale body references GUI approval");
  assert(explanation.body.includes("vouchreel narration approve"), "stale body retains CLI fallback");
  assert(explanation.action.includes("Narration Studio"), "stale action references GUI approval");
  assertGuiApproval(explanation);
}

// invalid: approval digest mismatch.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "invalid",
  });
  assert(explanation.heading === "Narration approval is invalid.", "invalid heading");
  assert(explanation.body.includes("Narration Studio"), "invalid body references GUI approval");
  assert(explanation.body.includes("vouchreel narration approve"), "invalid body retains CLI fallback");
  assert(explanation.action.includes("Narration Studio"), "invalid action references GUI approval");
  assertGuiApproval(explanation);
}

// Missing audio manifest: synthesis is available in Narration Studio
// (GUI-06.3.3) with the CLI retained as fallback. Use a state that reaches
// the message-handling branch (not one of the early-return approval states).
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    message: "narration audio manifest not found",
  });
  assert(explanation.heading === "Narration audio has not been synthesized.", "manifest heading");
  assert(explanation.body.includes("Narration Studio"), "manifest body references GUI synthesis");
  assert(explanation.body.includes("vouchreel narration synthesize"), "manifest body retains CLI fallback");
  assert(explanation.action.includes("Narration Studio"), "manifest action references GUI synthesis");
}

// Missing audio file: regeneration is available in Narration Studio.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    message: "audio file is missing: narration/step-01/abc.wav",
  });
  assert(explanation.heading === "Narration audio files are missing.", "missing audio heading");
  assert(explanation.action.includes("Narration Studio"), "missing audio action references GUI synthesis");
}

// Hash mismatch: re-synthesis is available in Narration Studio.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    message: "audio file hash does not match narration/audio.json",
  });
  assert(explanation.heading === "Narration audio has changed.", "hash heading");
  assert(explanation.action.includes("Narration Studio"), "hash action references GUI synthesis");
}

// Timing/overflow: CLI review + correction.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    message: "duration exceeds the available scene window",
  });
  assert(explanation.heading === "Narration timing is blocked.", "timing heading");
  assert(explanation.body.includes("vouchreel narration review"), "timing body references CLI review");
  assertCliOnly(explanation);
}

// Mapping incomplete: CLI draft + review.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    message: "missing narration segment for workflow step(s)",
  });
  assert(explanation.heading === "Narration script mapping is incomplete.", "mapping heading");
  assert(explanation.body.includes("vouchreel narration draft"), "mapping body references CLI draft");
  assertCliOnly(explanation);
}

// Generic fallback: no GUI-specific action. Use a state that reaches message fallback.
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    message: "unexpected backend blocker",
  });
  assert(explanation.heading === "Managed narration is not ready for rendering.", "fallback heading");
  assertCliOnly(explanation);
}

// Ready narration: no blocker explanation needed (caller guards on !ready).
{
  const explanation = narrationBlockerExplanation({
    ...baseNarration,
    state: "approved",
    ready: true,
  });
  assert(explanation.heading === "Managed narration is not ready for rendering.", "fallback for non-blocked states");
}

// evaluatePreflight label distinguishes new-render readiness from existing render availability.
{
  const blocked = evaluatePreflight(
    {
      ...baseNarration,
      checkedAt: "2027-01-01T00:00:00Z",
      projectSha256: "abc",
      ready: false,
      blockingCount: 0,
      warningCount: 0,
      checks: [],
      narration: { ...baseNarration, managed: true, ready: false },
    },
    false,
    null,
  );
  assert(blocked.label === "New render blocked", "blocked preflight is labelled 'New render blocked'");
  assert(blocked.canRender === false, "blocked preflight disables new render");
}

console.log("export presentation checks passed");
