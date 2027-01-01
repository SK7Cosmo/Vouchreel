import {
  assertionOutcomeMessage,
  canNavigateToWorkflowStep,
  countAssertions,
  overallOutcomeMessage,
  statusChipClass,
  statusLabel,
  stepOutcomeMessage,
  verificationPollIsCurrent,
} from "../src/screens/verificationPresentation";
import type {
  VerificationAssertionResult,
  VerificationReport,
  VerificationStepResult,
} from "../src/types";

function assert(condition: unknown, message: string): void {
  if (!condition) throw new Error(message);
}

function assertion(
  overrides: Partial<VerificationAssertionResult> = {},
): VerificationAssertionResult {
  return {
    id: "step-1-assert-1",
    index: 1,
    kind: "visible",
    selector: "#submit",
    expected: null,
    status: "PASS",
    reason: "expectation_met",
    raw_status: "passed",
    raw_reason: null,
    duration_ms: 4,
    actual: { field: "visible", value: true },
    evidence: {
      actual_available: true,
      unavailable_reason: null,
      observation_source: "assertion_target",
      target_present: true,
      outcome_id: "step-1",
      keyframe: null,
      event_refs: [],
    },
    ...overrides,
  };
}

function step(
  status: VerificationStepResult["status"],
  assertions: VerificationAssertionResult[],
  overrides: Partial<VerificationStepResult> = {},
): VerificationStepResult {
  return {
    step: 1,
    action: "click",
    status,
    reason: "all_assertions_passed",
    raw_status: "verified",
    raw_reason: null,
    assertions,
    evidence: {
      outcome_id: "step-1",
      contradictions: [],
      unverified_changes: [],
      warnings: [],
      stability: null,
      url: null,
      keyframe: null,
      event_refs: [],
    },
    ...overrides,
  };
}

function report(
  status: VerificationReport["summary"]["status"],
  overrides: Partial<VerificationReport["summary"]> = {},
): VerificationReport {
  return {
    schema: 1,
    project: { source: null, url: "https://example.com", sha256: "abc" },
    events: { count: 4, capture_complete: true, capture_meta: null },
    execution: { stopped: false, step: null, error: null },
    summary: {
      status,
      reason: "reason_code",
      has_assertions: true,
      steps: { total: 2, passed: 1, failed: 1, unverified: 0, observed: 0 },
      assertions: { total: 3, passed: 2, failed: 1, unverified: 0 },
      ...overrides,
    },
    steps: [],
    warnings: [],
  };
}

// All five engine states have distinct labels and visual classes.
const statuses = ["PASS", "FAIL", "UNVERIFIED", "OBSERVED", "NOT_ASSERTED"] as const;
const labels = new Set(statuses.map((status) => statusLabel(status)));
const classes = new Set(statuses.map((status) => statusChipClass(status)));
assert(labels.size === 5, "all five status labels must be distinct");
assert(classes.size === 5, "all five status classes must be distinct");
assert(
  statusChipClass("OBSERVED") !== statusChipClass("PASS") &&
    statusChipClass("NOT_ASSERTED") !== statusChipClass("PASS"),
  "OBSERVED and NOT_ASSERTED must not look like PASS",
);

// Suggested wording adapted to actual counts.
assert(
  overallOutcomeMessage(report("PASS", { assertions: { total: 3, passed: 3, failed: 0, unverified: 0 } })) ===
    "All 3 assertions passed.",
  "overall PASS wording",
);
assert(
  overallOutcomeMessage(report("FAIL")) === "2 assertions passed, 1 failed.",
  "overall FAIL wording uses recorded counts",
);
assert(
  overallOutcomeMessage(report("OBSERVED", { assertions: { total: 0, passed: 0, failed: 0, unverified: 0 } })) ===
    "The workflow ran without verification assertions.",
  "overall OBSERVED wording",
);
assert(
  overallOutcomeMessage(report("NOT_ASSERTED", { has_assertions: false, assertions: { total: 0, passed: 0, failed: 0, unverified: 0 } })) ===
    "No verification assertion was specified.",
  "overall NOT_ASSERTED wording",
);
assert(
  overallOutcomeMessage(report("UNVERIFIED")) === "Verification could not establish the workflow's outcome.",
  "overall UNVERIFIED wording",
);

// Step wording: PASS with count, FAIL split, OBSERVED, UNVERIFIED, NOT_ASSERTED.
assert(
  stepOutcomeMessage(step("PASS", [assertion(), assertion(), assertion()])) ===
    "All 3 assertions passed.",
  "step PASS uses actual assertion count",
);
assert(
  stepOutcomeMessage(
    step("FAIL", [
      assertion(),
      assertion({ status: "FAIL", reason: "expectation_not_met" }),
    ]),
  ) === "1 assertion passed, 1 failed.",
  "step FAIL wording uses actual counts",
);
assert(
  stepOutcomeMessage(step("FAIL", [assertion({ status: "FAIL" })])) === "The assertion failed.",
  "single failed assertion wording",
);
assert(
  stepOutcomeMessage(step("OBSERVED", [])) === "Observed. No assertions defined for this step.",
  "OBSERVED wording distinct from PASS",
);
assert(
  stepOutcomeMessage(step("UNVERIFIED", [])) ===
    "Verification could not establish this step's outcome.",
  "UNVERIFIED wording",
);
assert(
  stepOutcomeMessage(step("UNVERIFIED", [], { reason: "step_not_run" })).includes(
    "not reached during the run",
  ),
  "UNVERIFIED step_not_run explanation",
);
assert(
  stepOutcomeMessage(step("NOT_ASSERTED", [])) === "No verification assertion was specified.",
  "NOT_ASSERTED wording",
);

// Counts come from report assertions only.
const counts = countAssertions(
  step("FAIL", [
    assertion(),
    assertion({ id: "a2", status: "FAIL" }),
    assertion({ id: "a3", status: "UNVERIFIED" }),
  ]),
);
assert(
  counts.total === 3 && counts.passed === 1 && counts.failed === 1 && counts.unverified === 1,
  "assertion counts must reflect report entries only",
);

// Assertion explanations.
assert(
  assertionOutcomeMessage(assertion()) === null,
  "passing assertion does not repeat the conclusion",
);
assert(
  assertionOutcomeMessage(
    assertion({ status: "FAIL", reason: "expectation_not_met" }),
  ) === "Observed value did not match the expected value.",
  "expectation mismatch explanation",
);
assert(
  assertionOutcomeMessage(
    assertion({
      status: "UNVERIFIED",
      reason: "evidence_missing",
      evidence: {
        ...assertion().evidence,
        actual_available: false,
        unavailable_reason: "evidence_missing",
      },
    }),
  ) === "No observation was recorded.",
  "unverified assertion explanation",
);

// Navigation guard only allows verified relationships.
assert(canNavigateToWorkflowStep(true, 2, 3) === true, "valid step may navigate");
assert(canNavigateToWorkflowStep(false, 2, 3) === false, "stale report must not navigate");
assert(canNavigateToWorkflowStep(null, 2, 3) === false, "unknown freshness must not navigate");
assert(canNavigateToWorkflowStep(true, 4, 3) === false, "out-of-range step must not navigate");

// Project-switch identity: same-name projects with different paths are distinct.
const projectA = { projectPath: "/projects/a/Same Name", generation: 0 };
const projectB = { projectPath: "/projects/b/Same Name", generation: 0 };
assert(
  verificationPollIsCurrent(projectA, { ...projectA }) === true,
  "poll for the still-active project identity applies",
);
assert(
  verificationPollIsCurrent(projectA, projectB) === false,
  "same-name projects with different paths must not share poll identity",
);

// Project switch during an in-flight poll: a poll started on project A must be
// discarded once the active identity becomes project B, even before any new
// poll starts.
const switchedToB = { projectPath: projectB.projectPath, generation: 1 };
assert(
  verificationPollIsCurrent(projectA, switchedToB) === false,
  "in-flight poll from the previous project must be discarded after a switch",
);
assert(
  verificationPollIsCurrent({ ...projectB, generation: 1 }, switchedToB) === true,
  "poll started on the newly active project applies",
);

// A -> B -> A round trip returns to the same path but a new generation, so a
// poll started before the first switch is still stale and cannot overwrite
// state or trigger a refresh for the new project identity.
const backToA = { projectPath: projectA.projectPath, generation: 2 };
assert(
  verificationPollIsCurrent(projectA, backToA) === false,
  "poll started before an A -> B -> A switch must remain stale",
);

console.log("verification presentation checks passed");
