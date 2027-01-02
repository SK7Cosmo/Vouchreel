import {
  approvalActionEnabled,
  approvalActionHint,
  approvalBannerIcon,
  approvalBannerKind,
  approvalBannerText,
  approvalButtonLabel,
  approvalChip,
  approvalClearNote,
  approvalRelationship,
  approvalTone,
  buildApprovalCardView,
  freshnessChipClass,
  freshnessLabel,
  synthesisActionEnabled,
  synthesisActionHint,
  synthesisActionLabel,
  synthesisJobPresentation,
  synthesisOverall,
  ttsEngineLabel,
  computeOverviewReadiness,
  type OverviewActions,
} from "../src/screens/narrationApprovalPresentation";
import type {
  NarrationAudioSegment,
  NarrationAudioState,
  NarrationReview,
  NarrationScriptPayload,
  RenderPreflight,
} from "../src/types";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

function review(state: string, blockers: string[] = []): NarrationReview {
  return {
    project: "workflow.yaml",
    script: "narration/script.yaml",
    schema_version: 1,
    generator: { mode: "evidence", name: "deterministic-evidence-v1" },
    approval: { state: state as never, reasons: [] },
    mapping_valid: true,
    validation_errors: [],
    blockers,
    summary: { segments: 2, ready: 2, needs_review: 0, omitted: 0 },
    segments: [],
  };
}

// ---------------------------------------------------------------------------
// Valid approval presentation (green success styling, no stale leftovers)
// ---------------------------------------------------------------------------
{
  const r = review("approved");
  const view = buildApprovalCardView(r, false, false);
  assert(view.state === "approved", "approved state");
  assert(view.chip === "Approved", "approved chip");
  assert(view.tone === "chip-accent", "approved tone");
  assert(view.banner.heading === "Narration approved", "approved banner heading");
  assert(
    view.banner.body === "The current saved narration script is approved for this workflow.",
    "approved banner body",
  );
  assert(view.bannerKind === "alert-success", "approved banner green success styling");
  assert(view.bannerIcon === "check", "approved banner icon");
  assert(view.buttonLabel === "Already approved", "approved button label");
  assert(view.actionEnabled === false, "approved action disabled (nothing to do)");
  assert(view.current === true, "approved and current relationship");
  assert(view.eligible === false, "approved is not eligible-for-approval");
  assert(view.reapproval === false, "approved is not re-approval");
}

// ---------------------------------------------------------------------------
// Stale approval presentation (amber warning, re-approval action visible/enabled)
// ---------------------------------------------------------------------------
{
  const r = review("stale");
  const view = buildApprovalCardView(r, false, false);
  assert(view.chip === "Stale", "stale chip");
  assert(view.tone === "chip-warn", "stale tone");
  assert(view.banner.heading === "Previous approval is stale", "stale banner heading");
  assert(
    view.banner.body ===
      "The saved narration or relevant workflow content has changed since approval. Review the current script and approve it again.",
    "stale banner body",
  );
  assert(view.bannerKind === "alert-warn", "stale banner amber warning styling");
  assert(view.bannerIcon === "refresh", "stale banner icon");
  assert(view.buttonLabel === "Re-approve narration", "stale button label");
  assert(view.actionEnabled === true, "stale action is enabled — a stale approval must never prevent a new approval");
  assert(view.reapproval === true, "stale is re-approval");
  assert(view.eligible === true, "stale no-blockers is eligible for re-approval");
  assert(approvalClearNote(r).includes("eligible for re-approval"), "stale clear note");
}

// ---------------------------------------------------------------------------
// Invalid approval presentation (red error styling, action enabled)
// ---------------------------------------------------------------------------
{
  const r = review("invalid");
  const view = buildApprovalCardView(r, false, false);
  assert(view.chip === "Invalid", "invalid chip");
  assert(view.tone === "chip-error", "invalid tone");
  assert(view.banner.heading === "Previous approval is invalid", "invalid banner heading");
  assert(view.bannerKind === "alert-error", "invalid banner red error styling");
  assert(view.bannerIcon === "alert", "invalid banner icon");
  assert(view.actionEnabled === true, "invalid action enabled");
  assert(view.reapproval === true, "invalid is re-approval");
}

// ---------------------------------------------------------------------------
// Not approved presentation (neutral styling, approve action visible)
// ---------------------------------------------------------------------------
{
  const r = review("not_approved");
  const view = buildApprovalCardView(r, false, false);
  assert(view.chip === "Not approved", "not approved chip");
  assert(view.banner.heading === "Narration not yet approved", "not approved banner heading");
  assert(view.banner.body === "Review the current script and approve it when ready.", "not approved banner body");
  assert(view.bannerKind === "alert-neutral", "not approved neutral styling");
  assert(view.bannerIcon === "info", "not approved icon");
  assert(view.buttonLabel === "Approve narration", "not approved button label");
  assert(view.actionEnabled === true, "not approved action enabled when no blockers");
  assert(view.eligible === true, "not approved no-blockers eligible");
  assert(view.reapproval === false, "not approved is not re-approval");
  assert(approvalClearNote(r).includes("eligible for approval"), "not approved clear note");
}

// ---------------------------------------------------------------------------
// Blocked approval: action unavailable, red findings block, hint
// ---------------------------------------------------------------------------
{
  const r = review("not_approved", [
    "seg-001 (step 1): needs_review (narration_text_empty)",
  ]);
  const view = buildApprovalCardView(r, false, false);
  assert(view.actionEnabled === false, "blockers disable the action");
  assert(
    approvalActionHint(r, false).includes("blocked until the review findings"),
    "blocked hint",
  );
  assert(view.blocked === true, "blocked relationship");
  assert(view.eligible === false, "blocked not eligible");
  assert(view.reapproval === false, "blocked not re-approval");
  assert(approvalClearNote(r) === "", "blocked shows no clear note");

  // Stale with blockers stays unavailable — blockers are never bypassed.
  const staleBlocked = review("stale", ["seg-001 (step 1): narration text is empty"]);
  assert(approvalActionEnabled(staleBlocked, false, false) === false, "stale with blockers disabled");
}

// ---------------------------------------------------------------------------
// Unsaved changes never approve; in-flight approval disables the action
// ---------------------------------------------------------------------------
{
  const r = review("not_approved");
  assert(approvalActionEnabled(r, true, false) === false, "unsaved script disables action");
  assert(approvalActionEnabled(r, false, true) === false, "approving disables action");
  assert(
    approvalActionHint(r, true).includes("Save your script changes"),
    "unsaved hint",
  );
}

// ---------------------------------------------------------------------------
// Exact mandated messaging (task §3) — no success wording on stale
// ---------------------------------------------------------------------------
{
  const stale = review("stale");
  const text = approvalBannerText(stale);
  assert(!text.heading.toLowerCase().includes("approved"), "stale heading never says approved");
  assert(!text.body.toLowerCase().includes("state: approved"), "stale body never claims approved state");
  const approved = review("approved");
  assert(approvalBannerText(approved).heading === "Narration approved", "valid approval heading exact");
  const notApproved = review("not_approved");
  assert(approvalBannerText(notApproved).heading === "Narration not yet approved", "not approved heading exact");
}

// ---------------------------------------------------------------------------
// Card view wiring: chip/tone/banner/action consistent per state
// ---------------------------------------------------------------------------
{
  for (const state of ["approved", "stale", "invalid", "not_approved"]) {
    const r = review(state);
    const view = buildApprovalCardView(r, false, false);
    assert(view.state === state, `view state ${state}`);
    assert(view.chip === approvalChip(r), `chip consistent ${state}`);
    assert(view.tone === approvalTone(r), `tone consistent ${state}`);
    assert(view.banner.heading === approvalBannerText(r).heading, `banner heading consistent ${state}`);
    assert(view.bannerKind === approvalBannerKind(r), `banner kind consistent ${state}`);
    assert(view.bannerIcon === approvalBannerIcon(r), `banner icon consistent ${state}`);
    assert(view.buttonLabel === approvalButtonLabel(r), `button label consistent ${state}`);
    assert(view.actionHint === approvalActionHint(r, false), `action hint consistent ${state}`);
  }
}

// ---------------------------------------------------------------------------
// Relationship matrix (§5)
// ---------------------------------------------------------------------------
{
  const rel = approvalRelationship(review("approved"));
  assert(rel.current === true && rel.blocked === false, "approved current");
  const relStale = approvalRelationship(review("stale"));
  assert(relStale.reapproval === true && relStale.blocked === false, "stale re-approval eligible");
  const relBlocked = approvalRelationship(review("approved", ["blocker"]));
  assert(relBlocked.blocked === true && relBlocked.current === false, "blocked not current");
  assert(relBlocked.reapproval === false, "blocked not re-approval");
}

// ---------------------------------------------------------------------------
// Synthesis freshness presentation (GUI-06.3.3)
// ---------------------------------------------------------------------------
function audioSegment(
  id: string,
  freshness: NarrationAudioSegment["freshness"],
): NarrationAudioSegment {
  return {
    id,
    step: 1,
    disposition: freshness === "omitted" ? "omitted" : "required",
    omissionReason: null,
    uploadedAudio: null,
    available: freshness === "current" || freshness === "stale",
    freshness,
    source: freshness === "omitted" ? "omitted" : "generated",
    audio: null,
    durationSeconds: null,
    codec: null,
    sampleRate: null,
    channels: null,
    engine: null,
    voice: null,
    settingsSha256: null,
    error: null,
  };
}

function audioState(
  segments: NarrationAudioSegment[],
  canSynthesize = true,
): NarrationAudioState {
  return {
    scriptAvailable: true,
    approval: { state: "approved", reasons: [] },
    blockers: [],
    tts: {
      engine: "sapi",
      provider_spec: null,
      voice: "Microsoft David",
      model_dir: null,
      speaker_id: null,
      lexicon: null,
      options: {},
      settings_sha256: "a".repeat(64),
    },
    settingsSha256: "a".repeat(64),
    engineAvailable: true,
    engineDiagnostic: null,
    canSynthesize,
    readyReasons: [],
    manifestError: null,
    segments,
  };
}

{
  assert(freshnessChipClass("current") === "chip chip-accent", "current chip accent");
  assert(freshnessChipClass("stale") === "chip chip-warn", "stale chip warn");
  assert(freshnessChipClass("missing") === "chip chip-warn", "missing chip warn");
  assert(freshnessChipClass("omitted") === "chip", "omitted chip neutral");
  assert(freshnessLabel("current") === "Current", "current label");
  assert(freshnessLabel("stale") === "Stale", "stale label");
  assert(freshnessLabel("missing") === "Missing", "missing label");
  assert(freshnessLabel("omitted") === "Omitted", "omitted label");

  const allCurrent = synthesisOverall(
    audioState([audioSegment("a", "current"), audioSegment("b", "omitted")]),
  );
  assert(allCurrent.allCurrent === true, "all required current");
  assert(allCurrent.anyStaleOrMissing === false, "no stale/missing when current");
  assert(allCurrent.omitted === 1, "omitted counted separately");

  const mixed = synthesisOverall(
    audioState([
      audioSegment("a", "current"),
      audioSegment("b", "stale"),
      audioSegment("c", "missing"),
    ]),
  );
  assert(mixed.allCurrent === false, "mixed not all current");
  assert(mixed.anyStaleOrMissing === true, "mixed has stale/missing");
  assert(mixed.current === 1 && mixed.stale === 1 && mixed.missing === 1, "mixed counts");

  const empty = synthesisOverall(audioState([audioSegment("a", "omitted")]));
  assert(empty.allCurrent === false, "omitted-only is not 'all current' audio");
  assert(empty.anyStaleOrMissing === false, "omitted-only has nothing to regenerate");
  assert(empty.noneRequired === true, "omitted-only is none-required");
  assert(empty.satisfied === true, "omitted-only narration audio is satisfied");

  assert(synthesisOverall(null).allCurrent === false, "null audio not current");
  assert(synthesisOverall(null).satisfied === false, "null audio not satisfied");

  assert(synthesisActionEnabled(audioState([]), false, false) === true, "synthesis enabled when ready");
  assert(synthesisActionEnabled(audioState([], false), false, false) === false, "synthesis disabled when not ready");
  assert(synthesisActionEnabled(audioState([]), true, false) === false, "unsaved script disables synthesis");
  assert(synthesisActionEnabled(audioState([]), false, true) === false, "in-flight disables synthesis");
  assert(
    synthesisActionEnabled(audioState([]), false, false, true) === false,
    "unsaved configuration disables synthesis",
  );
  assert(synthesisActionEnabled(null, false, false) === false, "no audio state disables synthesis");

  assert(synthesisActionLabel(audioState([])) === "Synthesize audio", "initial label");
  assert(
    synthesisActionLabel(audioState([audioSegment("a", "current")])) ===
      "Regenerate audio",
    "current audio label",
  );
  assert(
    synthesisActionLabel(audioState([audioSegment("a", "stale")])) ===
      "Regenerate audio",
    "stale audio label",
  );
  assert(
    synthesisActionHint(audioState([]), false, true, false).includes(
      "Save your configuration changes before synthesizing",
    ),
    "unsaved configuration hint explains save first",
  );
  assert(
    synthesisActionHint(audioState([]), true, false, false).includes(
      "Save your script changes",
    ),
    "unsaved script hint",
  );

  // Engine label helper: real TTS configuration only.
  assert(ttsEngineLabel(null) === "Not configured", "null engine label");
  assert(
    ttsEngineLabel(audioState([]).tts) === "SAPI5 · Microsoft David",
    "SAPI engine label",
  );

  // Job lifecycle presentation (actual job states only).
  const jobBase = {
    id: "job-1",
    kind: "narration_synthesis",
    title: "Narration synthesis",
    progress: 0,
    message: "",
    error: null,
  };
  assert(synthesisJobPresentation(null) === null, "no job => no banner");
  assert(
    synthesisJobPresentation({ ...jobBase, state: "pending" })?.heading ===
      "Synthesis queued.",
    "pending job heading",
  );
  assert(
    synthesisJobPresentation({ ...jobBase, state: "running" })?.heading ===
      "Synthesis running…",
    "running job heading",
  );
  const succeededJob = synthesisJobPresentation({
    ...jobBase,
    state: "succeeded",
  });
  assert(succeededJob?.heading === "Synthesis complete.", "succeeded job heading");
  assert(succeededJob?.toneClass === "alert-success", "succeeded job tone");
  const failedJob = synthesisJobPresentation({
    ...jobBase,
    state: "failed",
    error: { code: "narration_synthesis_failed", message: "engine outage" },
  });
  assert(failedJob?.heading === "Synthesis failed.", "failed job heading");
  assert(failedJob?.toneClass === "alert-error", "failed job tone");
}

// ---------------------------------------------------------------------------
// Overview & Readiness presentation (GUI-06.3.3 Part A)
// ---------------------------------------------------------------------------

function requiredSegment(
  disposition: "required" | "omitted" = "required",
  uploadedAudio: string | null = null,
): NarrationScriptPayload["segments"][number] {
  return {
    id: "seg-001",
    step: 1,
    text: disposition === "omitted" ? "" : "Hello.",
    status: "ready",
    review_reasons: [],
    overflow: "block",
    provenance: { kind: "user", generator: null, evidence: [] },
    uploaded_audio: uploadedAudio,
    disposition,
    omission_reason: disposition === "omitted" ? "self_explanatory" : null,
    review_state: disposition === "omitted" ? "omitted" : "ready",
    review_issues: [],
  };
}

function scriptOf(
  segments: NarrationScriptPayload["segments"],
): NarrationScriptPayload {
  return {
    schema_version: 1,
    generator: { mode: "evidence", name: "deterministic-evidence-v1" },
    segments,
  };
}

function reviewFor(
  state: string,
  blockers: string[] = [],
  summary: Partial<NarrationReview["summary"]> = {},
  mappingValid = true,
): NarrationReview {
  const base = review(state, blockers);
  return {
    ...base,
    mapping_valid: mappingValid,
    summary: { ...base.summary, ...summary },
  };
}

function makeActions(calls: string[]): OverviewActions {
  return {
    editScript: () => calls.push("edit"),
    configureEngine: () => calls.push("configure"),
    approve: () => calls.push("approve"),
    synthesize: () => calls.push("synthesize"),
    openExport: () => calls.push("export"),
  };
}

function preflight(overrides: Partial<RenderPreflight> = {}): RenderPreflight {
  return {
    checkedAt: "2027-01-02T00:00:00Z",
    projectSha256: "abc",
    ready: true,
    blockingCount: 0,
    warningCount: 0,
    checks: [
      { name: "FFmpeg", status: "PASS", message: "ffmpeg ready", remediation: null },
    ],
    narration: {
      managed: true,
      state: "approved",
      ready: true,
      reasons: [],
      message: null,
    },
    ...overrides,
  };
}

const currentAudio = audioState([audioSegment("seg-001", "current")]);
const missingAudio = audioState([audioSegment("seg-001", "missing")], false);
const staleAudio = audioState([audioSegment("seg-001", "stale")]);
const readyScript = scriptOf([requiredSegment()]);
const approvedReview = reviewFor("approved", [], {
  segments: 1,
  ready: 1,
  needs_review: 0,
  omitted: 0,
});

function overview(
  overrides: {
    stepCount?: number;
    script?: NarrationScriptPayload | null;
    review?: NarrationReview | null;
    blockers?: string[];
    synthesisState?: { job: null; result: null; audio: NarrationAudioState } | null;
    synthesizing?: boolean;
    hasUnsavedScript?: boolean;
    hasUnsavedConfiguration?: boolean;
    actions?: OverviewActions;
    exportPreflight?: RenderPreflight | null;
    exportPreflightError?: string | null;
  } = {},
) {
  const calls: string[] = [];
  const result = computeOverviewReadiness({
    stepCount: overrides.stepCount ?? 1,
    script: overrides.script === undefined ? readyScript : overrides.script,
    review: overrides.review === undefined ? approvedReview : overrides.review,
    blockers: overrides.blockers ?? [],
    synthesisState:
      overrides.synthesisState === undefined
        ? { job: null, result: null, audio: currentAudio }
        : overrides.synthesisState,
    synthesizing: overrides.synthesizing ?? false,
    hasUnsavedScript: overrides.hasUnsavedScript ?? false,
    hasUnsavedConfiguration: overrides.hasUnsavedConfiguration ?? false,
    actions: overrides.actions ?? makeActions(calls),
    exportPreflight: overrides.exportPreflight,
    exportPreflightError: overrides.exportPreflightError,
  });
  return { result, calls };
}

{
  // Missing script still renders the overview and recommends editing narration.
  const { result, calls } = overview({
    script: null,
    review: null,
    synthesisState: null,
    stepCount: 3,
  });
  assert(result.workflowStepCount === 3, "workflow step count comes from the workflow");
  assert(result.segmentCount === 0, "missing script has zero segments");
  assert(result.readyCount === 0, "missing script has zero ready segments");
  assert(result.omittedCount === 0, "missing script has zero omitted segments");
  assert(result.nextAction?.kind === "edit", "missing script recommends edit");
  assert(result.nextAction?.label === "Edit narration", "edit label");
  assert(result.configuration.status === "Checking…", "config loading state");
  assert(result.approval.status === "Not approved", "missing script approval status");
  assert(result.audio.status === "Checking…", "audio loading state");
  result.nextAction!.onClick();
  assert(calls.length === 1 && calls[0] === "edit", "edit action routes to script section");
}

{
  // Project counts and three distinct readiness groups.
  const summaryReview = reviewFor("approved", [], {
    segments: 11,
    ready: 9,
    needs_review: 0,
    omitted: 2,
  });
  const { result } = overview({
    stepCount: 11,
    review: summaryReview,
    script: scriptOf([requiredSegment(), requiredSegment("omitted")]),
    synthesisState: { job: null, result: null, audio: currentAudio },
  });
  assert(result.workflowStepCount === 11, "11 workflow steps");
  assert(result.segmentCount === 11, "11 script segments");
  assert(result.readyCount === 9, "9 ready to approve");
  assert(result.omittedCount === 2, "2 omitted");
  assert(result.configuration.status === "Ready", "configuration group ready");
  assert(result.configuration.detail.includes("SAPI5"), "configuration detail names engine");
  assert(result.approval.status === "Approved", "approval group status");
  assert(result.audio.status === "Current", "audio group current");
  assert(
    result.audio.detail.includes("1 audio file available") &&
      result.audio.detail.includes("all current"),
    "audio availability and freshness detail",
  );
}

{
  // Incomplete script (needs review / mapping / blockers) recommends editing.
  const needsReview = reviewFor(
    "not_approved",
    [],
    { segments: 1, ready: 0, needs_review: 1, omitted: 0 },
  );
  const { result, calls } = overview({
    review: needsReview,
    script: scriptOf([{ ...requiredSegment(), review_state: "needs_review" }]),
  });
  assert(result.nextAction?.kind === "edit", "needs-review script recommends edit");
  assert(result.nextAction?.hint.includes("complete"), "needs-review edit hint");
  result.nextAction!.onClick();
  assert(calls[0] === "edit", "edit narration routes to script section");

  const blocked = overview({
    review: reviewFor("not_approved", ["seg-001 (step 1): needs_review"]),
    blockers: ["seg-001 (step 1): needs_review"],
  }).result;
  assert(blocked.approval.status === "Blocked", "blockers shown as blocked in overview");
  assert(blocked.approval.tone === "chip-error", "blocked tone");
  assert(blocked.nextAction?.kind === "edit", "blocked script recommends edit");

  const mapping = overview({
    review: reviewFor("not_approved", [], {}, false),
  }).result;
  assert(mapping.nextAction?.label === "Edit narration", "mapping invalid recommends edit");
  assert(mapping.nextAction?.hint.includes("mapping"), "mapping edit hint");
}

{
  // Configuration invalid/unavailable -> Configure narration engine.
  const unconfigured = overview({
    review: reviewFor("not_approved"),
    synthesisState: {
      job: null,
      result: null,
      audio: { ...missingAudio, tts: null, settingsSha256: null },
    },
  });
  assert(unconfigured.result.configuration.status === "Not configured", "unconfigured status");
  assert(
    unconfigured.result.nextAction?.kind === "configure" &&
      unconfigured.result.nextAction.label === "Configure narration engine",
    "unconfigured recommends configuring engine",
  );
  unconfigured.result.nextAction!.onClick();
  assert(unconfigured.calls[0] === "configure", "configure action routes to configuration section");

  const unavailable = overview({
    review: reviewFor("not_approved"),
    synthesisState: {
      job: null,
      result: null,
      audio: {
        ...missingAudio,
        engineAvailable: false,
        engineDiagnostic: "pyttsx3 is not installed.",
      },
    },
  });
  assert(unavailable.result.configuration.status === "Engine unavailable", "unavailable status");
  assert(unavailable.result.configuration.tone === "chip-error", "unavailable tone");
  assert(unavailable.result.configuration.detail.includes("pyttsx3"), "unavailable detail");
  assert(unavailable.result.nextAction?.kind === "configure", "unavailable recommends configure");
}

{
  // Valid script, not approved -> Approve narration.
  const notApproved = overview({
    review: reviewFor("not_approved"),
    synthesisState: { job: null, result: null, audio: missingAudio },
  });
  assert(notApproved.result.configuration.status === "Ready", "config ready before approval");
  assert(notApproved.result.nextAction?.kind === "approve", "approve action kind");
  assert(notApproved.result.nextAction?.label === "Approve narration", "approve label");
  notApproved.result.nextAction!.onClick();
  assert(notApproved.calls[0] === "approve", "approve routes to approval handler");
  assert(notApproved.result.approval.status === "Not approved", "not approved approval status");
}

{
  // Stale and invalid approvals -> Review and re-approve.
  for (const state of ["stale", "invalid"]) {
    const stale = overview({
      review: reviewFor(state),
      synthesisState: { job: null, result: null, audio: staleAudio },
    });
    assert(stale.result.nextAction?.kind === "reapprove", `${state} re-approve kind`);
    assert(
      stale.result.nextAction?.label === "Review and re-approve",
      `${state} re-approve label`,
    );
    stale.result.nextAction!.onClick();
    assert(stale.calls[0] === "approve", `${state} re-approve routes to approval handler`);
  }
}

{
  // Approved but audio missing/stale -> Synthesize audio.
  const missing = overview({
    review: reviewFor("approved"),
    synthesisState: { job: null, result: null, audio: missingAudio },
  });
  assert(missing.result.audio.status === "Missing", "missing audio status");
  assert(missing.result.audio.detail === "0 audio files available", "zero audio files available");
  assert(missing.result.nextAction?.kind === "synthesize", "missing audio recommends synthesis");
  assert(missing.result.nextAction?.label === "Synthesize audio", "synthesize label");
  missing.result.nextAction!.onClick();
  assert(missing.calls[0] === "synthesize", "synthesize routes to synthesis handler");

  const stale = overview({
    review: reviewFor("approved"),
    synthesisState: { job: null, result: null, audio: staleAudio },
  });
  assert(stale.result.audio.status === "Stale", "stale audio status");
  assert(stale.result.audio.detail.includes("stale"), "stale audio detail");
  assert(stale.result.nextAction?.kind === "synthesize", "stale audio recommends synthesis");

  // Unsaved configuration disables synthesis with an explicit save-first hint.
  const unsavedConfig = overview({
    review: reviewFor("approved"),
    synthesisState: { job: null, result: null, audio: staleAudio },
    hasUnsavedConfiguration: true,
  });
  assert(
    unsavedConfig.result.nextAction?.disabled === true,
    "unsaved configuration disables synthesis",
  );
  assert(
    unsavedConfig.result.nextAction?.hint.includes("Save your configuration changes"),
    "unsaved configuration hint",
  );
}

{
  // Required audio current -> Proceed to Export; click invokes navigation.
  const ready = overview({
    review: reviewFor("approved"),
    exportPreflight: preflight(),
  });
  assert(ready.result.audio.status === "Current", "current audio status");
  assert(ready.result.nextAction?.kind === "export", "export action kind");
  assert(ready.result.nextAction?.label === "Proceed to Export", "export action label");
  assert(
    ready.result.nextAction?.hint.includes("Render readiness checks pass"),
    "ready export hint from authoritative preflight",
  );
  ready.result.nextAction!.onClick();
  assert(
    ready.calls.length === 1 && ready.calls[0] === "export",
    "Proceed to Export navigates to Export Workspace",
  );

  // Blocked export still navigates to guidance and explains the blocker.
  const blockedExport = overview({
    review: reviewFor("approved"),
    exportPreflight: preflight({
      ready: false,
      blockingCount: 1,
      checks: [
        {
          name: "Verification",
          status: "FAIL",
          message: "Verification must run before rendering",
          remediation: "Run verification",
        },
      ],
    }),
  });
  assert(
    blockedExport.result.nextAction?.kind === "export",
    "blocked export remains navigable to Export Workspace guidance",
  );
  assert(
    blockedExport.result.nextAction?.hint.includes("Export is blocked") &&
      blockedExport.result.nextAction?.hint.includes("Open Export Workspace for guidance"),
    "blocked export hint directs to Export Workspace guidance",
  );
  blockedExport.result.nextAction!.onClick();
  assert(blockedExport.calls[0] === "export", "blocked export still navigates to Export Workspace");
}

{
  // All-omitted project needs no narration audio or engine configuration.
  const omittedOnly = audioState([audioSegment("seg-001", "omitted")]);
  const omittedState = {
    ...omittedOnly,
    tts: null,
    settingsSha256: null,
  };
  const omitted = overview({
    review: reviewFor("approved", [], {
      segments: 1,
      ready: 0,
      needs_review: 0,
      omitted: 1,
    }),
    script: scriptOf([requiredSegment("omitted")]),
    synthesisState: { job: null, result: null, audio: omittedState },
    exportPreflight: preflight(),
  });
  assert(omitted.result.configuration.status === "Not required", "all-omitted config not required");
  assert(omitted.result.audio.status === "Not required", "all-omitted audio not required");
  assert(
    omitted.result.nextAction?.kind === "export",
    "all-omitted project proceeds to export without audio",
  );
  omitted.result.nextAction!.onClick();
  assert(omitted.calls[0] === "export", "all-omitted export navigates");
}

{
  // Unsaved script blocks approval/export actions; synthesizing disables export.
  const unsaved = overview({
    review: reviewFor("approved"),
    hasUnsavedScript: true,
  });
  assert(unsaved.result.nextAction?.disabled === true, "unsaved script disables export action");
  assert(unsaved.result.nextAction?.hint.includes("Save your script changes"), "unsaved script hint");

  const unsavedApprove = overview({
    review: reviewFor("not_approved"),
    synthesisState: { job: null, result: null, audio: missingAudio },
    hasUnsavedScript: true,
  });
  assert(unsavedApprove.result.nextAction?.disabled === true, "unsaved script disables approve");

  const synthesizing = overview({
    review: reviewFor("approved"),
    synthesizing: true,
  });
  assert(synthesizing.result.nextAction?.disabled === true, "synthesizing disables export action");
}

console.log("narration approval presentation checks passed");
