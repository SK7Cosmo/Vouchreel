import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, errorMessage } from "../api";
import type {
  JobSummary,
  VerificationAssertionResult,
  VerificationEventRef,
  VerificationLatest,
  VerificationReport,
  VerificationStepResult,
} from "../types";
import { Icon } from "../icons";
import { useInspectorScroll } from "./useInspectorScroll";
import {
  assertionOutcomeMessage,
  canNavigateToWorkflowStep,
  countAssertions,
  overallOutcomeMessage,
  statusChipClass,
  statusLabel,
  stepOutcomeMessage,
  verificationPollIsCurrent,
  type VerificationRequestIdentity,
} from "./verificationPresentation";

/**
 * GUI-04 Verification workspace (read-only results).
 *
 * Every value shown comes from a real verification-report.json produced by
 * the engine (a GUI-started run or a report already present in the project's
 * output/verification folder). Statuses and counts are described, never
 * recomputed; machine codes and raw payloads live in Technical details.
 * There is deliberately no control that edits or accepts a result.
 */

interface VerificationEditorProps {
  projectName: string;
  projectPath: string;
  projectStepCount: number;
  onOpenWorkflowStep?: (step: number) => void;
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value === "" ? "(empty)" : value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

function expectedText(kind: string, expected: string | null): string {
  if (kind === "visible") return "visible";
  if (kind === "hidden") return "hidden";
  return expected ?? "—";
}

function TechnicalRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="verif-tech-row">
      <span className="verif-tech-label">{label}</span>
      <div className="verif-tech-value">{children}</div>
    </div>
  );
}

function JsonBlock({ value }: { value: unknown }) {
  return <pre className="verif-raw mono">{JSON.stringify(value, null, 2)}</pre>;
}

function EventRefList({ refs }: { refs: VerificationEventRef[] }) {
  if (refs.length === 0) return <span className="muted">None recorded</span>;
  return (
    <ul className="verif-event-refs mono">
      {refs.map((ref, index) => (
        <li key={index}>
          #{ref.event_index} {ref.kind ?? "unknown"} · {ref.role}
          {ref.time !== null ? ` · ${ref.time}s` : ""}
          {ref.step !== null ? ` · step ${ref.step}` : ""}
        </li>
      ))}
    </ul>
  );
}

export function VerificationEditor({
  projectName,
  projectPath,
  projectStepCount,
  onOpenWorkflowStep,
}: VerificationEditorProps) {
  const [latest, setLatest] = useState<VerificationLatest | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [runningJob, setRunningJob] = useState<JobSummary | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  // Reset previous-project state during render so the prior report/job can
  // never be displayed for even one frame while the new project loads.
  const [stateProjectPath, setStateProjectPath] = useState(projectPath);
  if (stateProjectPath !== projectPath) {
    setStateProjectPath(projectPath);
    setLatest(null);
    setLoadError(null);
    setRunningJob(null);
    setRunError(null);
    setLoading(true);
  }
  const pollTimer = useRef<number | null>(null);
  const loadRequestId = useRef(0);
  // Active project identity: the unique path plus a generation that advances
  // on every projectPath change. Incremented during render so any in-flight
  // response is invalidated as soon as the prop changes, even for an A -> B -> A
  // round trip where the path returns to its earlier value.
  const activeIdentity = useRef<VerificationRequestIdentity>({
    projectPath,
    generation: 0,
  });
  if (activeIdentity.current.projectPath !== projectPath) {
    activeIdentity.current = {
      projectPath,
      generation: activeIdentity.current.generation + 1,
    };
  }
  // The project path that owns the currently tracked running job. A job from
  // an earlier project must never be polled or applied after a switch.
  const runningJobProjectPath = useRef<string | null>(null);

  const stopPolling = useCallback(() => {
    if (pollTimer.current !== null) {
      window.clearInterval(pollTimer.current);
      pollTimer.current = null;
    }
  }, []);

  const applyRunningJob = useCallback(
    (job: JobSummary | null, path: string) => {
      runningJobProjectPath.current = job ? path : null;
      setRunningJob(job);
    },
    [],
  );

  const load = useCallback(async () => {
    const loadIdentity = activeIdentity.current;
    const requestId = ++loadRequestId.current;
    setLoading(true);
    setLoadError(null);
    try {
      const result = await api.verification();
      if (requestId !== loadRequestId.current) return;
      if (!verificationPollIsCurrent(loadIdentity, activeIdentity.current)) return;
      setLatest(result.verification);
      const active = result.verification.activeJob;
      if (active) applyRunningJob(active, loadIdentity.projectPath);
      else applyRunningJob(null, loadIdentity.projectPath);
    } catch (error) {
      if (requestId !== loadRequestId.current) return;
      if (!verificationPollIsCurrent(loadIdentity, activeIdentity.current)) return;
      setLoadError(errorMessage(error));
    } finally {
      if (requestId === loadRequestId.current) setLoading(false);
    }
  }, [applyRunningJob]);

  // Re-fetch verification state whenever the project changes so the active
  // job is never attributed to a different project after a project switch.
  // projectPath (not projectName) is used as the identity because two
  // distinct projects may share the same display name. Previous-project
  // report and job state is cleared immediately before the new load starts.
  useEffect(() => {
    stopPolling();
    runningJobProjectPath.current = null;
    setLatest(null);
    setLoadError(null);
    setRunningJob(null);
    setRunError(null);
    setLoading(true);
    void load();
    return stopPolling;
  }, [load, stopPolling, projectPath]);

  // Poll the tracked job until the engine run reaches a terminal state.
  useEffect(() => {
    if (!runningJob) return;
    if (runningJob.state !== "pending" && runningJob.state !== "running") return;
    const pollProjectPath = projectPath;
    if (runningJobProjectPath.current !== pollProjectPath) return;
    const pollIdentity = activeIdentity.current;
    stopPolling();
    const jobId = runningJob.id;
    pollTimer.current = window.setInterval(() => {
      void (async () => {
        try {
          const { job } = await api.job(jobId);
          // Discard responses that arrived after the project identity
          // changed: an old poll must not update job/error state or trigger
          // a refresh that could overwrite the new project's state.
          if (!verificationPollIsCurrent(pollIdentity, activeIdentity.current)) return;
          if (runningJobProjectPath.current !== pollProjectPath) return;
          if (job.state === "succeeded") {
            stopPolling();
            applyRunningJob(null, pollProjectPath);
            setRunError(null);
            await load();
          } else if (job.state === "failed" || job.state === "cancelled") {
            stopPolling();
            applyRunningJob(null, pollProjectPath);
            setRunError(
              job.error?.message ||
                job.message ||
                "The verification run did not complete.",
            );
            await load();
          } else {
            applyRunningJob(job, pollProjectPath);
          }
        } catch {
          /* transient poll failure: keep the last known job state */
        }
      })();
    }, 1500);
    return stopPolling;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runningJob?.id, projectPath]);

  const startRun = async () => {
    const startIdentity = activeIdentity.current;
    setRunError(null);
    try {
      const { job } = await api.runVerification();
      if (!verificationPollIsCurrent(startIdentity, activeIdentity.current)) return;
      applyRunningJob(job, startIdentity.projectPath);
    } catch (error) {
      if (!verificationPollIsCurrent(startIdentity, activeIdentity.current)) return;
      setRunError(
        error instanceof ApiError && error.code === "verification_already_running"
          ? "A verification run is already in progress. Wait for it to finish before starting another."
          : errorMessage(error),
      );
    }
  };

  const report = latest?.report ?? null;

  return (
    <div className="verification-editor">
      <div className="overview-head verif-head">
        <div className="verif-head-copy">
          <div className="eyebrow">
            <span className="eyebrow-rule" />
            Evidence
          </div>
          <h1 className="overview-title">Verification</h1>
          <p className="verif-lede">
            Run <strong>{projectName}</strong> in a browser and inspect what was
            actually observed. Runs verify the saved project file, record no
            video, and render nothing.
          </p>
        </div>
        <div className="verif-actions">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void startRun()}
            disabled={loading || runningJob !== null}
          >
            <Icon name="play" size={15} />
            {runningJob
              ? "Verification running…"
              : report
                ? "Run verification again"
                : "Run verification"}
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => void load()}
            disabled={loading}
          >
            <Icon name="refresh" size={15} /> Refresh
          </button>
        </div>
      </div>

      {runningJob && (
        <div className="verif-banner verif-banner-info" role="status">
          <Icon name="shield" size={16} />
          <span>
            <strong>Verification is running.</strong>{" "}
            {runningJob.message || "The workflow is executing in a browser."}{" "}
            This continues in the background if you leave this section; press
            Refresh when you return. Runs cannot be cancelled mid-flight.
          </span>
        </div>
      )}

      {runError && (
        <div className="verif-banner verif-banner-error" role="alert">
          <Icon name="alert" size={16} />
          <span>{runError}</span>
        </div>
      )}

      {loading && !latest && (
        <section className="card">
          <p className="muted">Loading the latest verification report…</p>
        </section>
      )}

      {loadError && (
        <section className="card">
          <div className="card-head">
            <div>
              <span className="card-kicker">Could not load</span>
              <h2>Verification report unavailable</h2>
            </div>
          </div>
          <p className="muted">{loadError}</p>
          <button
            type="button"
            className="btn btn-quiet"
            onClick={() => void load()}
          >
            <Icon name="refresh" size={14} /> Try again
          </button>
        </section>
      )}

      {!loading && latest && !latest.available && (
        <section className="card verif-empty">
          <div className="upcoming-mark">
            <Icon name="shield" size={26} />
          </div>
          <h2>No verification report yet</h2>
          <p className="muted">
            No report was found in this project&apos;s{" "}
            <span className="mono">output/verification/</span> folder. Starting a
            run above executes the saved workflow and writes a fresh report
            there. Reports produced by the CLI into some other output folder are
            not discovered automatically — run the CLI with its output inside
            this project&apos;s{" "}
            <span className="mono">output/verification/</span> folder, or start
            the run here.
          </p>
        </section>
      )}

      {latest && report && (
        <VerificationReportBody
          key={latest.runId ?? report.project.sha256}
          report={report}
          latest={latest}
          projectStepCount={projectStepCount}
          onOpenWorkflowStep={onOpenWorkflowStep}
          onRerun={() => void startRun()}
          rerunDisabled={loading || runningJob !== null}
        />
      )}
    </div>
  );
}

function VerificationReportBody({
  report,
  latest,
  projectStepCount,
  onOpenWorkflowStep,
  onRerun,
  rerunDisabled,
}: {
  report: VerificationReport;
  latest: VerificationLatest;
  projectStepCount: number;
  onOpenWorkflowStep?: (step: number) => void;
  onRerun: () => void;
  rerunDisabled: boolean;
}) {
  const [selectedStep, setSelectedStep] = useState<number | null>(
    report.steps[0]?.step ?? null,
  );
  // Shared GUI-02/GUI-03 inspector scroll: initial selection is set on mount
  // so loading a report never scrolls; selecting another step follows the
  // same pattern as the other editors.
  const { ref: inspectorRef, requestScroll: requestInspectorScroll } =
    useInspectorScroll(selectedStep);

  const selectStep = useCallback(
    (step: number) => {
      setSelectedStep(step);
      requestInspectorScroll();
    },
    [requestInspectorScroll],
  );

  const selected =
    report.steps.find((step) => step.step === selectedStep) ?? null;
  const status = report.summary.status;
  const stale = latest.matchesCurrentProject === false;
  const canOpenWorkflow = (step: number) =>
    canNavigateToWorkflowStep(
      latest.matchesCurrentProject,
      step,
      projectStepCount,
    ) && onOpenWorkflowStep !== undefined;

  return (
    <>
      {stale && (
        <div className="verif-banner verif-banner-warn" role="status">
          <Icon name="alert" size={16} />
          <span className="verif-banner-copy">
            This report was produced before the project changed. Run
            verification again to check the current saved project.
          </span>
          <button
            type="button"
            className="btn btn-small verif-banner-action"
            onClick={onRerun}
            disabled={rerunDisabled}
          >
            <Icon name="play" size={13} /> Run verification again
          </button>
        </div>
      )}

      {report.execution.stopped && (
        <div className="verif-banner verif-banner-error" role="alert">
          <Icon name="alert" size={16} />
          <span>
            Execution stopped
            {report.execution.step !== null
              ? ` at step ${report.execution.step}`
              : ""}
            {report.execution.error
              ? ` (${report.execution.error.category ?? "unknown"}/${report.execution.error.reason ?? "unknown"})`
              : ""}
            . Steps after that point were not observed and are reported as
            unverified — not as passes.
          </span>
        </div>
      )}

      <section className="card verif-overview" aria-label="Verification overview">
        <div className="verif-overview-main">
          <span className="card-kicker">Overall verification outcome</span>
          <div className="verif-overview-statusline">
            <span className={`${statusChipClass(status)} verif-overview-chip`}>
              {statusLabel(status)}
            </span>
            <p className="verif-overview-message">
              {overallOutcomeMessage(report)}
            </p>
          </div>
        </div>

        <dl className="verif-overview-facts">
          <div className="verif-fact verif-fact-assertions">
            <dt>Assertions</dt>
            <dd>{report.summary.assertions.total}</dd>
            <div className="verif-fact-detail">
              {report.summary.assertions.total === 0 ? (
                <span>None defined</span>
              ) : (
                <>
                  <span className="verif-dot verif-dot-pass" />
                  {report.summary.assertions.passed} passed
                  <span className="verif-dot verif-dot-fail" />
                  {report.summary.assertions.failed} failed
                  <span className="verif-dot verif-dot-unverified" />
                  {report.summary.assertions.unverified} unverified
                </>
              )}
            </div>
          </div>
          <div className="verif-fact">
            <dt>Steps</dt>
            <dd>{report.summary.steps.total}</dd>
            <div className="verif-fact-detail">
              {report.summary.steps.passed} passed · {report.summary.steps.failed}{" "}
              failed · {report.summary.steps.unverified} unverified ·{" "}
              {report.summary.steps.observed} observed
            </div>
          </div>
          <div className="verif-fact verif-fact-run">
            <dt>Run</dt>
            <dd>
              {report.events.count} event{report.events.count === 1 ? "" : "s"}
            </dd>
            <div className="verif-fact-detail">
              Capture {report.events.capture_complete ? "complete" : "incomplete"}
              {latest.reportPath ? (
                <>
                  {" "}
                  · <span className="mono">{latest.reportPath}</span>
                </>
              ) : null}
            </div>
          </div>
        </dl>

        <details className="verif-tech verif-report-tech">
          <summary>Technical details</summary>
          <div className="verif-tech-body">
            <TechnicalRow label="Report schema">
              <span className="mono">{report.schema}</span>
            </TechnicalRow>
            <TechnicalRow label="Project source">
              <span className="mono break-all">
                {report.project.source ?? "Not recorded"}
              </span>
            </TechnicalRow>
            <TechnicalRow label="Project URL">
              <span className="mono break-all">{report.project.url ?? "—"}</span>
            </TechnicalRow>
            <TechnicalRow label="Project SHA-256">
              <span className="mono break-all">{report.project.sha256}</span>
            </TechnicalRow>
            <TechnicalRow label="Machine summary">
              <JsonBlock value={report.summary} />
            </TechnicalRow>
            <TechnicalRow label="Execution">
              <JsonBlock value={report.execution} />
            </TechnicalRow>
            <TechnicalRow label="Events and capture">
              <JsonBlock value={report.events} />
            </TechnicalRow>
            <TechnicalRow label="Report warnings">
              {report.warnings.length === 0 ? (
                <span className="muted">None recorded</span>
              ) : (
                <JsonBlock value={report.warnings} />
              )}
            </TechnicalRow>
            <TechnicalRow label="Raw report JSON">
              <JsonBlock value={report} />
            </TechnicalRow>
          </div>
        </details>
      </section>

      <div className="verif-grid">
        <section className="card verif-checklist" aria-label="Verification checklist">
          <div className="card-head">
            <div>
              <span className="card-kicker">Checklist</span>
              <h2>Steps</h2>
            </div>
            <span className="chip">
              {report.steps.length} step{report.steps.length === 1 ? "" : "s"}
            </span>
          </div>
          <div className="verif-step-scroll scroll-collection">
            <ol className="verif-step-list">
              {report.steps.map((step) => {
              const counts = countAssertions(step);
              const isSelected = selectedStep === step.step;
              return (
                <li key={step.step} className="verif-step-item">
                  <button
                    type="button"
                    className={`verif-step-row ${isSelected ? "is-selected" : ""}`}
                    onClick={() => selectStep(step.step)}
                    aria-current={isSelected ? "true" : undefined}
                  >
                    <span className="verif-step-index mono">
                      {String(step.step).padStart(2, "0")}
                    </span>
                    <span className="verif-step-copy">
                      <span className="verif-step-heading">
                        Step {step.step}
                        <span className="verif-step-action mono">{step.action}</span>
                      </span>
                      <span className="verif-step-sub">
                        {counts.total === 0
                          ? "No assertions"
                          : `${counts.total} assertion${counts.total === 1 ? "" : "s"}`}
                      </span>
                    </span>
                    <span className={statusChipClass(step.status)}>
                      {statusLabel(step.status)}
                    </span>
                  </button>
                  {step.assertions.length > 0 && (
                    <details className="verif-step-assertions">
                      <summary>
                        <span className="verif-step-assertions-label">
                          Assertions
                        </span>
                        <span className="verif-step-assertions-counts">
                          {counts.passed > 0 && `${counts.passed} passed`}
                          {counts.passed > 0 && counts.failed > 0 && " · "}
                          {counts.failed > 0 && `${counts.failed} failed`}
                          {counts.unverified > 0 &&
                            `${counts.passed + counts.failed > 0 ? " · " : ""}${counts.unverified} unverified`}
                        </span>
                      </summary>
                      <ul className="verif-step-assertion-list">
                        {step.assertions.map((assertion) => (
                          <li key={assertion.id}>
                            <button
                              type="button"
                              className="verif-step-assertion-row"
                              onClick={() => selectStep(step.step)}
                              title="Inspect this step's evidence"
                            >
                              <span className="verif-step-assertion-main">
                                <span className="verif-assertion-kind mono">
                                  {assertion.kind}
                                </span>
                                {assertion.selector && (
                                  <span className="verif-step-assertion-selector mono break-all">
                                    {assertion.selector}
                                  </span>
                                )}
                              </span>
                              <span className={statusChipClass(assertion.status)}>
                                {statusLabel(assertion.status)}
                              </span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              );
            })}
            </ol>
          </div>
          <p className="verif-checklist-note muted">
            Results are generated by the verification engine and are read-only.
            Select a step to inspect its evidence.
          </p>
        </section>

        <div className="editor-inspector-anchor verif-detail-anchor" ref={inspectorRef}>
          {selected ? (
            <StepEvidence
              key={selected.step}
              selected={selected}
              canOpenWorkflow={canOpenWorkflow(selected.step)}
              onOpenWorkflowStep={onOpenWorkflowStep}
            />
          ) : (
            <section className="card verif-detail">
              <p className="muted">Select a step to inspect its evidence.</p>
            </section>
          )}
        </div>
      </div>
    </>
  );
}

function StepEvidence({
  selected,
  canOpenWorkflow,
  onOpenWorkflowStep,
}: {
  selected: VerificationStepResult;
  canOpenWorkflow: boolean;
  onOpenWorkflowStep?: (step: number) => void;
}) {
  const counts = countAssertions(selected);
  const evidence = selected.evidence;

  return (
    <section
      className="card verif-detail scroll-collection"
      aria-label={`Step ${selected.step} evidence`}
    >
      <div className="card-head verif-detail-head">
        <div>
          <span className="card-kicker">
            Step {selected.step} · {selected.action}
          </span>
          <h2>Evidence</h2>
        </div>
        <span className={statusChipClass(selected.status)}>
          {statusLabel(selected.status)}
        </span>
      </div>

      <div className="verif-step-outcome-row">
        <p className="verif-step-outcome">{stepOutcomeMessage(selected)}</p>
        {canOpenWorkflow && onOpenWorkflowStep && (
          <button
            type="button"
            className="link-btn verif-workflow-link"
            onClick={() => onOpenWorkflowStep(selected.step)}
          >
            Open step {selected.step} in Workflow Editor{" "}
            <Icon name="arrow-right" size={13} />
          </button>
        )}
      </div>

      {selected.assertions.length > 0 && (
        <div className="verif-assertions">
          <div className="verif-section-head">
            <h3>Assertions</h3>
            <span className="muted verif-section-meta">
              {counts.passed} passed · {counts.failed} failed ·{" "}
              {counts.unverified} unverified
            </span>
          </div>
          <ul className="verif-assertion-list">
            {selected.assertions.map((assertion) => (
              <AssertionItem
                key={assertion.id}
                assertion={assertion}
                stepNumber={selected.step}
                canOpenWorkflow={canOpenWorkflow}
                onOpenWorkflowStep={onOpenWorkflowStep}
              />
            ))}
          </ul>
        </div>
      )}

      <div className="verif-recorded">
        <h3>Recorded evidence</h3>
        <dl className="verif-recorded-facts">
          {evidence.url && (
            <div>
              <dt>Page URL</dt>
              <dd className="mono break-all">
                {evidence.url.before ?? "—"} → {evidence.url.after ?? "—"}
              </dd>
            </div>
          )}
          <div>
            <dt>Contradictions</dt>
            <dd>
              {evidence.contradictions.length === 0
                ? "None recorded"
                : `${evidence.contradictions.length} recorded`}
            </dd>
          </div>
          <div>
            <dt>Unverified changes</dt>
            <dd>
              {evidence.unverified_changes.length === 0
                ? "None recorded"
                : `${evidence.unverified_changes.length} recorded`}
            </dd>
          </div>
          <div>
            <dt>Recorded events</dt>
            <dd>{evidence.event_refs.length}</dd>
          </div>
        </dl>
      </div>

      <details className="verif-tech verif-step-tech">
        <summary>Technical details</summary>
        <div className="verif-tech-body">
          <TechnicalRow label="Machine outcome">
            <span className="mono">
              {selected.status} · {selected.reason}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Recorded outcome">
            <span className="mono">
              {selected.raw_status ?? "none"}
              {selected.raw_reason ? `/${selected.raw_reason}` : ""}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Outcome id">
            <span className="mono">{evidence.outcome_id}</span>
          </TechnicalRow>
          {evidence.url && (
            <TechnicalRow label="URL before → after">
              <span className="mono break-all">
                {evidence.url.before ?? "—"} → {evidence.url.after ?? "—"}
              </span>
            </TechnicalRow>
          )}
          <TechnicalRow label="Contradictions">
            {evidence.contradictions.length === 0 ? (
              <span className="muted">None recorded</span>
            ) : (
              <JsonBlock value={evidence.contradictions} />
            )}
          </TechnicalRow>
          <TechnicalRow label="Unverified changes">
            {evidence.unverified_changes.length === 0 ? (
              <span className="muted">None recorded</span>
            ) : (
              <JsonBlock value={evidence.unverified_changes} />
            )}
          </TechnicalRow>
          <TechnicalRow label="Step warnings">
            {evidence.warnings.length === 0 ? (
              <span className="muted">None recorded</span>
            ) : (
              <JsonBlock value={evidence.warnings} />
            )}
          </TechnicalRow>
          <TechnicalRow label="Stability">
            {evidence.stability === null ? (
              <span className="muted">Not recorded</span>
            ) : (
              <JsonBlock value={evidence.stability} />
            )}
          </TechnicalRow>
          <TechnicalRow label="Keyframe reference (text only)">
            <span className="mono break-all">
              {evidence.keyframe ?? "None recorded"}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Event references">
            <EventRefList refs={evidence.event_refs} />
          </TechnicalRow>
          <TechnicalRow label="Raw evidence JSON">
            <JsonBlock value={evidence} />
          </TechnicalRow>
        </div>
      </details>
    </section>
  );
}

function AssertionItem({
  assertion,
  stepNumber,
  canOpenWorkflow,
  onOpenWorkflowStep,
}: {
  assertion: VerificationAssertionResult;
  stepNumber: number;
  canOpenWorkflow: boolean;
  onOpenWorkflowStep?: (step: number) => void;
}) {
  const message = assertionOutcomeMessage(assertion);
  const hasActual =
    assertion.evidence.actual_available && assertion.actual !== null;

  return (
    <li className={`verif-assertion is-${assertion.status.toLowerCase()}`}>
      <div className="verif-assertion-head">
        <div className="verif-assertion-title">
          <span className="verif-assertion-kind mono">{assertion.kind}</span>
          {assertion.selector && (
            <span className="verif-assertion-selector mono break-all">
              {assertion.selector}
            </span>
          )}
        </div>
        <span className={statusChipClass(assertion.status)}>
          {statusLabel(assertion.status)}
        </span>
      </div>

      <dl className="verif-assertion-facts">
        <div>
          <dt>Expected</dt>
          <dd className="break-all">
            {expectedText(assertion.kind, assertion.expected)}
          </dd>
        </div>
        <div>
          <dt>Observed</dt>
          <dd className="break-all">
            {hasActual && assertion.actual ? (
              <span className="mono">
                {assertion.actual.field} = {formatValue(assertion.actual.value)}
              </span>
            ) : (
              <span className="muted">Not observed</span>
            )}
          </dd>
        </div>
      </dl>

      {message && <p className="verif-assertion-meaning">{message}</p>}

      {assertion.status === "FAIL" && canOpenWorkflow && onOpenWorkflowStep && (
        <button
          type="button"
          className="link-btn verif-assertion-action"
          onClick={() => onOpenWorkflowStep(stepNumber)}
        >
          Edit step {stepNumber} in Workflow Editor{" "}
          <Icon name="arrow-right" size={13} />
        </button>
      )}

      <details className="verif-tech verif-assertion-tech">
        <summary>Technical details</summary>
        <div className="verif-tech-body">
          <TechnicalRow label="Assertion id">
            <span className="mono">{assertion.id}</span>
          </TechnicalRow>
          <TechnicalRow label="Machine reason">
            <span className="mono">{assertion.reason}</span>
          </TechnicalRow>
          <TechnicalRow label="Recorded outcome">
            <span className="mono">
              {assertion.raw_status ?? "none"}
              {assertion.raw_reason ? `/${assertion.raw_reason}` : ""}
            </span>
          </TechnicalRow>
          {assertion.duration_ms !== null && (
            <TechnicalRow label="Duration">
              <span className="mono">{assertion.duration_ms} ms</span>
            </TechnicalRow>
          )}
          <TechnicalRow label="Observation source">
            <span className="mono">
              {assertion.evidence.observation_source ?? "Not recorded"}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Target present">
            <span className="mono">
              {assertion.evidence.target_present === null
                ? "Not recorded"
                : assertion.evidence.target_present
                  ? "true"
                  : "false"}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Unavailable reason">
            <span className="mono">
              {assertion.evidence.unavailable_reason ?? "None"}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Keyframe reference (text only)">
            <span className="mono break-all">
              {assertion.evidence.keyframe ?? "None recorded"}
            </span>
          </TechnicalRow>
          <TechnicalRow label="Event references">
            <EventRefList refs={assertion.evidence.event_refs} />
          </TechnicalRow>
          <TechnicalRow label="Raw assertion JSON">
            <JsonBlock value={assertion} />
          </TechnicalRow>
        </div>
      </details>
    </li>
  );
}
