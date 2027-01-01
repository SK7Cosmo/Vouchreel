import type {
  VerificationAssertionResult,
  VerificationReport,
  VerificationStatus,
  VerificationStepResult,
} from "../types";

/**
 * Pure presentation helpers for the Verification Editor.
 *
 * Everything here only *describes* values already present in the engine's
 * verification report: status labels, counts derived from the report's own
 * assertion entries, and concise outcome sentences. No status is recomputed
 * and no count or observation is invented.
 */

export const VERIFICATION_STATUS_LABELS: Record<VerificationStatus, string> = {
  PASS: "PASS",
  FAIL: "FAIL",
  UNVERIFIED: "UNVERIFIED",
  OBSERVED: "OBSERVED",
  NOT_ASSERTED: "NOT_ASSERTED",
};

export function statusLabel(status: VerificationStatus): string {
  return VERIFICATION_STATUS_LABELS[status] ?? status;
}

export function statusChipClass(status: VerificationStatus): string {
  switch (status) {
    case "PASS":
      return "verif-chip verif-pass";
    case "FAIL":
      return "verif-chip verif-fail";
    case "UNVERIFIED":
      return "verif-chip verif-unverified";
    case "OBSERVED":
      return "verif-chip verif-observed";
    default:
      return "verif-chip verif-notasserted";
  }
}

function plural(count: number, singular: string, pluralForm?: string): string {
  return count === 1 ? singular : (pluralForm ?? `${singular}s`);
}

export interface AssertionCounts {
  total: number;
  passed: number;
  failed: number;
  unverified: number;
}

/** Count assertion statuses exactly as recorded in the report. */
export function countAssertions(step: VerificationStepResult): AssertionCounts {
  const counts: AssertionCounts = { total: 0, passed: 0, failed: 0, unverified: 0 };
  for (const assertion of step.assertions) {
    counts.total += 1;
    if (assertion.status === "PASS") counts.passed += 1;
    else if (assertion.status === "FAIL") counts.failed += 1;
    else counts.unverified += 1;
  }
  return counts;
}

/** Sentence for a failed assertion's pass/fail split, or null when none. */
function failedSplit(passed: number, failed: number): string | null {
  if (failed <= 0) return null;
  if (passed > 0) {
    return `${passed} ${plural(passed, "assertion")} passed, ${failed} failed.`;
  }
  return failed === 1
    ? "The assertion failed."
    : `${failed} assertions failed.`;
}

/** Concise overall outcome sentence for the report summary status. */
export function overallOutcomeMessage(report: VerificationReport): string {
  const status = report.summary.status;
  const passed = report.summary.assertions.passed;
  const failed = report.summary.assertions.failed;
  const total = report.summary.assertions.total;
  switch (status) {
    case "PASS":
      if (total === 0) return "Verification passed.";
      return total === 1
        ? "The assertion passed."
        : `All ${total} assertions passed.`;
    case "FAIL": {
      const split = failedSplit(passed, failed);
      if (split) return split;
      return "Verification failed at the step level.";
    }
    case "OBSERVED":
      return "The workflow ran without verification assertions.";
    case "NOT_ASSERTED":
      return "No verification assertion was specified.";
    default:
      return "Verification could not establish the workflow's outcome.";
  }
}

/** Concise status sentence for one workflow step. */
export function stepOutcomeMessage(step: VerificationStepResult): string {
  const counts = countAssertions(step);
  switch (step.status) {
    case "PASS":
      return counts.total === 1
        ? "The assertion passed."
        : `All ${counts.total} assertions passed.`;
    case "FAIL": {
      const split = failedSplit(counts.passed, counts.failed);
      if (split) return split;
      return "The step failed.";
    }
    case "OBSERVED":
      return "Observed. No assertions defined for this step.";
    case "NOT_ASSERTED":
      return "No verification assertion was specified.";
    default: {
      if (step.reason === "step_not_run") {
        return "Verification could not establish this step's outcome because it was not reached during the run.";
      }
      if (step.reason === "step_incomplete") {
        return "Verification could not establish this step's outcome because it started but did not finish recording an outcome.";
      }
      return "Verification could not establish this step's outcome.";
    }
  }
}

const UNAVAILABLE_TEXT: Record<string, string> = {
  evidence_missing: "No observation was recorded.",
  not_evaluated: "Not evaluated during the run.",
  observation_error: "The observation could not be recorded reliably.",
  target_unavailable: "The target element was not present when observed.",
  capture_semantics_disabled:
    "Capture semantics for this assertion kind are disabled in the project settings.",
  observation_unavailable: "The value could not be observed in this run.",
  sensitive_field: "The observation was withheld because the field is sensitive.",
};

/**
 * One user-facing explanation for an assertion's result, or null for a pass
 * (expected/observed rows already show the match) or when the category is
 * unknown (the raw reason then remains in Technical details).
 */
export function assertionOutcomeMessage(
  assertion: VerificationAssertionResult,
): string | null {
  if (assertion.status === "PASS") return null;
  if (assertion.status === "FAIL") {
    if (assertion.reason === "expectation_not_met") {
      return "Observed value did not match the expected value.";
    }
    if (assertion.reason === "contradiction") {
      return "Recorded evidence contradicts this outcome.";
    }
    return "The assertion failed.";
  }
  if (assertion.status === "UNVERIFIED") {
    if (assertion.reason === "evaluation_error") {
      return "The assertion could not be evaluated.";
    }
    if (assertion.reason === "not_evaluated") {
      return "The assertion was not evaluated during the run.";
    }
    const unavailable = assertion.evidence.unavailable_reason;
    if (unavailable && UNAVAILABLE_TEXT[unavailable]) {
      return UNAVAILABLE_TEXT[unavailable];
    }
    return "Verification could not establish this assertion's outcome.";
  }
  return "No verification assertion was specified.";
}

/**
 * Identity of a verification load/poll request. The unique project path makes
 * same-named projects distinct; the generation invalidates in-flight requests
 * whenever the project identity changes, even if a later switch returns to a
 * previously active path (A -> B -> A).
 */
export interface VerificationRequestIdentity {
  projectPath: string;
  generation: number;
}

/**
 * Whether an in-flight verification load or job poll still applies to the
 * currently active project. Both the generation and unique project path must
 * match: a poll started before any project switch is always stale.
 */
export function verificationPollIsCurrent(
  pollIdentity: VerificationRequestIdentity,
  activeIdentity: VerificationRequestIdentity,
): boolean {
  return (
    pollIdentity.generation === activeIdentity.generation &&
    pollIdentity.projectPath === activeIdentity.projectPath
  );
}

/** Whether a report step can be mapped safely onto the current project. */
export function canNavigateToWorkflowStep(
  matchesCurrentProject: boolean | null,
  stepNumber: number,
  projectStepCount: number,
): boolean {
  return (
    matchesCurrentProject === true &&
    Number.isInteger(stepNumber) &&
    stepNumber >= 1 &&
    stepNumber <= projectStepCount
  );
}
