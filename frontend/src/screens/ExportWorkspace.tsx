import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, errorMessage } from "../api";
import type {
  RenderArtifact,
  RenderLatest,
  RenderPreflight,
  RenderRun,
} from "../types";
import { Icon } from "../icons";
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
  outputFactRows,
  outputNoticeLists,
  preflightCheckTone,
  renderActionState,
  renderStartErrorMessage,
  runIsStale,
  shouldPollRender,
  sortKeyframes,
  stageStateList,
} from "./exportPresentation";

/**
 * GUI-05.4 Export Workspace.
 *
 * Integrates the existing render job service: preflight readiness, starting a
 * render, truthful stage/capture progress from the read model, latest result
 * review, authenticated video preview and typed artifact access. No
 * percentages, ETAs, cancellation or direct filesystem paths are surfaced.
 */

interface ExportWorkspaceProps {
  projectName: string;
  sectionId: string;
}

const POLL_INTERVAL_MS = 1200;
const TEXT_PREVIEW_LIMIT = 200_000;

export function ExportWorkspace({
  projectName,
  sectionId,
}: ExportWorkspaceProps) {
  const [preflight, setPreflight] = useState<RenderPreflight | null>(null);
  const [preflightLoading, setPreflightLoading] = useState(true);
  const [preflightError, setPreflightError] = useState<string | null>(null);
  const [latest, setLatest] = useState<RenderLatest | null>(null);
  const [latestLoading, setLatestLoading] = useState(true);
  const [latestError, setLatestError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [folderBusy, setFolderBusy] = useState(false);
  const [folderFeedback, setFolderFeedback] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);

  const loadPreflight = useCallback(async () => {
    setPreflightLoading(true);
    setPreflightError(null);
    try {
      const result = await api.renderPreflight();
      setPreflight(result.preflight);
    } catch (error) {
      setPreflightError(errorMessage(error));
    } finally {
      setPreflightLoading(false);
    }
  }, []);

  const loadLatest = useCallback(async () => {
    setLatestLoading(true);
    setLatestError(null);
    try {
      const result = await api.render();
      setLatest(result.render);
    } catch (error) {
      setLatestError(errorMessage(error));
    } finally {
      setLatestLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPreflight();
    void loadLatest();
  }, [loadLatest, loadPreflight]);

  const polling = shouldPollRender(latest);
  useEffect(() => {
    if (!polling) {
      setPollError(null);
      return;
    }
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const result = await api.render();
          setLatest(result.render);
          setPollError(null);
        } catch (error) {
          // Transient polling failure: keep the last known state and retry.
          setPollError(errorMessage(error));
        }
      })();
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [polling]);

  // Refresh readiness when the window regains focus so narration configuration,
  // approval and synthesis changes made in another workspace are picked up
  // when the user returns to the Export Workspace.
  useEffect(() => {
    let disposed = false;
    const check = async () => {
      if (disposed || document.hidden) return;
      void loadPreflight();
    };
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      disposed = true;
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [loadPreflight]);

  // Refresh readiness when the Export Workspace section becomes active (for
  // example when navigating back from Narration Studio). Navigation within the
  // same application window does not reliably fire window focus/visibility
  // events, so this hooks the section lifecycle directly. A ref tracks whether
  // we are currently the active section so repeated renders do not re-request.
  const activeRef = useRef(false);
  const wasActive = activeRef.current;
  activeRef.current = sectionId === "export";
  useEffect(() => {
    if (sectionId !== "export" || wasActive) return;
    void loadPreflight();
  }, [sectionId, wasActive, loadPreflight]);

  const preflightView = evaluatePreflight(
    preflight,
    preflightLoading,
    preflightError,
  );
  const activeJob = latest?.activeJob ?? null;
  const progress =
    latest?.progress && latest.progress.state === "active"
      ? latest.progress
      : latest?.progress?.state === "failed" && activeJob !== null
        ? latest.progress
        : null;
  const isActive = activeJob !== null;
  const action = renderActionState({
    preflight: preflightView,
    submitting,
    active: isActive,
  });

  // Reset per-run feedback when the displayed run changes.
  const runId = latest?.runId ?? null;
  useEffect(() => {
    setFolderFeedback(null);
  }, [runId]);

  const startRender = async () => {
    if (submitting || isActive || !preflightView.canRender) return;
    setSubmitting(true);
    setActionError(null);
    try {
      const result = await api.startRender();
      try {
        const refreshed = await api.render();
        setLatest(refreshed.render);
        setLatestError(null);
      } catch {
        setLatest((previous) => ({
          available: previous?.available ?? false,
          runId: result.runId,
          runPath: result.runPath,
          matchesCurrentProject: previous?.matchesCurrentProject ?? null,
          run: previous?.run ?? null,
          activeJob: result.job,
          progress: null,
        }));
      }
    } catch (error) {
      setActionError(
        renderStartErrorMessage(
          error instanceof ApiError
            ? { code: error.code, message: error.message }
            : { message: errorMessage(error) },
        ),
      );
    } finally {
      setSubmitting(false);
    }
  };

  const openFolder = async (targetRunId: string) => {
    setFolderBusy(true);
    setFolderFeedback(null);
    try {
      await api.openRenderFolder(targetRunId);
      setFolderFeedback({ ok: true, message: "Render folder opened." });
    } catch (error) {
      setFolderFeedback({
        ok: false,
        message: openFolderErrorMessage(
          error instanceof ApiError
            ? { code: error.code, message: error.message }
            : { message: errorMessage(error) },
        ),
      });
    } finally {
      setFolderBusy(false);
    }
  };

  return (
    <div className="export-workspace">
      <div className="overview-head export-head">
        <div className="verif-head-copy">
          <div className="eyebrow">
            <span className="eyebrow-rule" />
            Ship
          </div>
          <h1 className="overview-title">Export Workspace</h1>
          <p className="verif-lede">
            Render <strong>{projectName}</strong> into a finished walkthrough
            video. The render uses the saved project file and reports its real
            stages as it runs.
          </p>
        </div>
        <div className="verif-actions">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void startRender()}
            disabled={action.disabled}
          >
            <Icon name="play" size={15} />
            {action.label}
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => void loadPreflight()}
            disabled={preflightLoading}
          >
            <Icon name="refresh" size={15} /> Recheck
          </button>
        </div>
      </div>

      {actionError && (
        <div className="verif-banner verif-banner-error" role="alert">
          <Icon name="alert" size={16} />
          <span>{actionError}</span>
        </div>
      )}

      <PreflightCard
        view={preflightView}
        preflight={preflight}
        error={preflightError}
        loading={preflightLoading}
        onRefresh={() => void loadPreflight()}
      />

      {preflightView.state === "not_ready" &&
        latest?.run?.status === "succeeded" && !isActive && (
          <div className="verif-banner verif-banner-info" role="status">
            <Icon name="check" size={16} />
            <span className="verif-banner-copy">
              <strong>A previous render is still available for preview below.</strong>{" "}
              Starting a new render is blocked while narration is not ready,
              but the existing completed video and its reports remain available
              and are not affected by the current blocker.
            </span>
          </div>
        )}

      {latestError && (
        <div className="verif-banner verif-banner-error" role="alert">
          <Icon name="alert" size={16} />
          <span>{latestError}</span>
        </div>
      )}

      {latestLoading && !latest && (
        <section className="card">
          <p className="muted">Loading the latest render…</p>
        </section>
      )}

      {!latestLoading && latest && latest.available === false && !isActive && (
        <section className="card verif-empty">
          <div className="upcoming-mark">
            <Icon name="export" size={26} />
          </div>
          <h2>No render yet</h2>
          <p className="muted">
            This project has not been rendered. Check readiness above, then
            start a render to produce the walkthrough video and its reports.
          </p>
        </section>
      )}

      {isActive && (
        <ProgressCard
          progress={progress}
          activeMessage={activeRenderMessage(progress, activeJob)}
          pollError={pollError}
        />
      )}

      {!isActive && latest?.run && (
        <ResultView
          latest={latest}
          run={latest.run}
          folderBusy={folderBusy}
          folderFeedback={folderFeedback}
          onOpenFolder={() => void openFolder(latest.runId ?? latest.run!.runId)}
        />
      )}
    </div>
  );
}

function PreflightCard({
  view,
  preflight,
  error,
  loading,
  onRefresh,
}: {
  view: ReturnType<typeof evaluatePreflight>;
  preflight: RenderPreflight | null;
  error: string | null;
  loading: boolean;
  onRefresh: () => void;
}) {
  const tone =
    view.state === "ready"
      ? "verif-pass"
      : view.state === "not_ready"
        ? "verif-fail"
        : view.state === "unavailable"
          ? "verif-unverified"
          : "verif-observed";
  return (
    <section className="card export-card" aria-label="Render readiness">
      <div className="card-head">
        <div>
          <span className="card-kicker">Render readiness</span>
          <h2>{view.label}</h2>
        </div>
        <span className={`verif-chip ${tone}`}>
          {view.state === "loading"
            ? "Checking"
            : view.state === "ready"
              ? "Ready"
              : view.state === "not_ready"
                ? "Blocked"
                : "Unavailable"}
        </span>
      </div>
      <p className="muted export-preflight-detail">{view.detail}</p>

      {loading && !preflight && (
        <p className="muted">Checking FFmpeg, browser and narration readiness…</p>
      )}

      {!loading && error && (
        <div className="verif-banner verif-banner-warn" role="status">
          <Icon name="alert" size={16} />
          <span>
            Readiness could not be checked ({error}). You can still start a
            render; the render will report any problems it encounters.
          </span>
        </div>
      )}

      {preflight && (
        <>
          <ul className="export-check-list">
            {preflight.checks.map((check) => (
              <li key={check.name} className="export-check-row">
                <span className="export-check-main">
                  <span className="export-check-name">{check.name}</span>
                  <span className="export-check-message muted">
                    {check.message}
                  </span>
                  {check.remediation && (
                    <span className="export-check-remediation">
                      <Icon name="arrow-right" size={12} /> {check.remediation}
                    </span>
                  )}
                </span>
                <span className={`verif-chip ${preflightCheckTone(check.status)}`}>
                  {check.status}
                </span>
              </li>
            ))}
          </ul>

          {preflight.narration.managed && (
            <div
              className={`verif-banner ${
                preflight.narration.ready
                  ? "verif-banner-info"
                  : "verif-banner-warn"
              }`}
              role="status"
            >
              <Icon name="mic" size={16} />
              <span className="verif-banner-copy">
                <strong>Managed narration:</strong>{" "}
                {preflight.narration.ready
                  ? "ready for rendering."
                  : (() => {
                      const explanation = narrationBlockerExplanation(
                        preflight.narration,
                      );
                      return (
                        <>
                          <strong>{explanation.heading}</strong>{" "}
                          {explanation.body}
                          <br />
                          <span className="muted">
                            {explanation.action}
                          </span>
                        </>
                      );
                    })()}
                {preflight.narration.reasons.length > 0 && (
                  <span className="export-narration-reasons">
                    {preflight.narration.reasons.join(" · ")}
                  </span>
                )}
              </span>
            </div>
          )}

          <div className="card-foot">
            <span className="muted">
              Checked {new Date(preflight.checkedAt).toLocaleString()}
              {preflight.blockingCount > 0
                ? ` · ${preflight.blockingCount} blocking`
                : ""}
              {preflight.warningCount > 0
                ? ` · ${preflight.warningCount} warning${preflight.warningCount === 1 ? "" : "s"}`
                : ""}
            </span>
            <button
              type="button"
              className="link-btn"
              onClick={onRefresh}
              disabled={loading}
            >
              <Icon name="refresh" size={13} /> Recheck readiness
            </button>
          </div>
        </>
      )}
    </section>
  );
}

function ProgressCard({
  progress,
  activeMessage,
  pollError,
}: {
  progress: RenderLatest["progress"];
  activeMessage: string;
  pollError: string | null;
}) {
  const stages = stageStateList(progress?.stage ?? null);
  const stepText = captureStepText(progress);
  return (
    <section className="card export-card export-progress" aria-label="Render progress">
      <div className="card-head">
        <div>
          <span className="card-kicker">Render in progress</span>
          <h2>Rendering walkthrough</h2>
        </div>
        <span
          className={`verif-chip ${
            progress?.state === "failed" ? "verif-fail" : "verif-observed"
          }`}
        >
          {progress?.state === "failed" ? "Failed" : "Active"}
        </span>
      </div>

      <ol className="export-stage-rail" aria-label="Render stages">
        {stages.map((stage, index) => (
          <li
            key={stage.id}
            className={`export-stage is-${stage.state}`}
            aria-current={stage.state === "current" ? "step" : undefined}
          >
            <span className="export-stage-marker mono">
              {stage.state === "done" ? (
                <Icon name="check" size={12} />
              ) : (
                index + 1
              )}
            </span>
            <span className="export-stage-label">{stage.label}</span>
          </li>
        ))}
      </ol>

      <div className="export-progress-line" role="status">
        <span className="export-progress-message">
          {activeMessage || "Preparing render…"}
        </span>
        {stepText && <span className="chip">{stepText}</span>}
      </div>
      {progress === null && (
        <p className="muted export-progress-note">
          The render has started and its first stage will appear here shortly.
        </p>
      )}

      {pollError && (
        <div className="verif-banner verif-banner-warn" role="status">
          <Icon name="alert" size={16} />
          <span>
            Live updates were interrupted ({pollError}). The render continues;
            retrying automatically.
          </span>
        </div>
      )}

      <p className="muted export-progress-note">
        Renders run in the background until finished and cannot be cancelled.
      </p>
    </section>
  );
}

function ResultView({
  latest,
  run,
  folderBusy,
  folderFeedback,
  onOpenFolder,
}: {
  latest: RenderLatest;
  run: RenderRun;
  folderBusy: boolean;
  folderFeedback: { ok: boolean; message: string } | null;
  onOpenFolder: () => void;
}) {
  const stale = runIsStale(latest);
  const runId = latest.runId ?? run.runId;
  const videoArtifact = run.artifacts.find(
    (artifact) => artifact.key === "video" && run.status === "succeeded",
  );
  const otherArtifacts = run.artifacts.filter(
    (artifact) => artifact !== videoArtifact,
  );

  return (
    <>
      {stale && (
        <div className="verif-banner verif-banner-warn" role="status">
          <Icon name="alert" size={16} />
          <span className="verif-banner-copy">
            This render was produced before the saved project changed. Start a
            new render to update the video; this result does not represent the
            current saved project.
          </span>
        </div>
      )}

      {run.status === "succeeded" && (
        <section className="card export-card" aria-label="Latest render result">
          <div className="card-head">
            <div>
              <span className="card-kicker">Latest render</span>
              <h2>Render complete</h2>
            </div>
            <span className="verif-chip verif-pass">Validated</span>
          </div>
          <p className="muted export-preflight-detail">
            The walkthrough video was encoded and passed output validation.
          </p>
          {run.output && <OutputFacts run={run} />}
        </section>
      )}

      {run.status === "failed" && (
        <section className="card export-card" aria-label="Latest render result">
          <div className="card-head">
            <div>
              <span className="card-kicker">Latest render</span>
              <h2>Render failed</h2>
            </div>
            <span className="verif-chip verif-fail">Failed</span>
          </div>
          <div className="verif-banner verif-banner-error" role="alert">
            <Icon name="alert" size={16} />
            <span>
              {run.error?.message ||
                "The render could not be completed and no validated output was produced."}
            </span>
          </div>
          <p className="muted export-preflight-detail">
            No validated video was produced for this run. Any available failure
            evidence is listed below.
          </p>
        </section>
      )}

      {run.status === "incomplete" && (
        <section className="card export-card" aria-label="Latest render result">
          <div className="card-head">
            <div>
              <span className="card-kicker">Latest render</span>
              <h2>Render did not finish</h2>
            </div>
            <span className="verif-chip verif-unverified">Incomplete</span>
          </div>
          <p className="muted export-preflight-detail">
            This run has no terminal result — it may have been interrupted. Its
            output is not treated as a successful render.
          </p>
        </section>
      )}

      <div className="export-run-actions">
        <button
          type="button"
          className="btn btn-quiet"
          onClick={onOpenFolder}
          disabled={folderBusy}
        >
          <Icon name="folder" size={15} />
          {folderBusy ? "Opening folder…" : "Open output folder"}
        </button>
        {folderFeedback && (
          <span
            className={`export-folder-feedback ${
              folderFeedback.ok ? "is-ok" : "is-error"
            }`}
            role={folderFeedback.ok ? "status" : "alert"}
          >
            {folderFeedback.message}
          </span>
        )}
      </div>

      {run.status === "succeeded" && videoArtifact && (
        <VideoPreview runId={runId} artifact={videoArtifact} />
      )}

      {run.artifacts.length > 0 ? (
        <ArtifactSection
          runId={runId}
          artifacts={otherArtifacts}
          videoArtifact={run.status === "succeeded" ? videoArtifact : undefined}
        />
      ) : (
        <section className="card export-card">
          <div className="card-head">
            <div>
              <span className="card-kicker">Output artifacts</span>
              <h2>No artifacts listed</h2>
            </div>
          </div>
          <p className="muted">
            This run does not have any recorded output artifacts.
          </p>
        </section>
      )}
    </>
  );
}

function OutputFacts({ run }: { run: RenderRun }) {
  const output = run.output!;
  const notices = outputNoticeLists(output.visual);
  const facts = outputFactRows(output);
  return (
    <>
      <dl className="verif-overview-facts export-facts">
        {facts.map((fact) => (
          <div
            key={fact.label}
            className={`verif-fact${fact.audio ? " export-fact-audio" : ""}${
              fact.muted ? " export-fact-muted" : ""
            }`}
          >
            <dt>{fact.label}</dt>
            <dd>{fact.value}</dd>
          </div>
        ))}
      </dl>
      {(notices.warnings.length > 0 || notices.notes.length > 0) && (
        <div className="export-notices">
          {notices.warnings.length > 0 && (
            <section
              className="export-notice-group"
              aria-label="Render warnings"
            >
              <h3 className="export-notice-title">Warnings</h3>
              <ul className="export-notice-list">
                {notices.warnings.map((warning) => (
                  <li
                    key={warning}
                    className="export-notice-item export-notice-warning"
                  >
                    <Icon name="alert" size={14} />
                    <span>{warning}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {notices.notes.length > 0 && (
            <section className="export-notice-group" aria-label="Render notes">
              <h3 className="export-notice-title">Notes</h3>
              <ul className="export-notice-list">
                {notices.notes.map((note) => (
                  <li
                    key={note}
                    className="export-notice-item export-notice-note"
                  >
                    <span>{note}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </>
  );
}

function VideoPreview({
  runId,
  artifact,
}: {
  runId: string;
  artifact: RenderArtifact;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const storeRef = useRef<BlobUrlStore | null>(null);
  if (storeRef.current === null) storeRef.current = new BlobUrlStore();

  useEffect(() => {
    let cancelled = false;
    const store = storeRef.current!;
    setLoading(true);
    setError(null);
    api
      .renderArtifact(runId, artifact.key)
      .then(({ blob }) => {
        if (cancelled) return;
        setUrl(store.replace(blob));
      })
      .catch((fetchError) => {
        if (!cancelled) setError(errorMessage(fetchError));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
      store.release();
    };
  }, [artifact.key, runId]);

  return (
    <section className="card export-card export-video-card" aria-label="Video preview">
      <div className="card-head">
        <div>
          <span className="card-kicker">Walkthrough video</span>
          <h2>Preview</h2>
        </div>
        <span className="mono muted">{artifact.filename}</span>
      </div>
      {loading && <p className="muted">Loading the rendered video…</p>}
      {error && (
        <div className="verif-banner verif-banner-error" role="alert">
          <Icon name="alert" size={16} />
          <span>The rendered video could not be loaded: {error}</span>
        </div>
      )}
      {url && !error && (
        <video className="export-video" controls preload="metadata" src={url}>
          Your browser cannot play this video.
        </video>
      )}
    </section>
  );
}

function ArtifactSection({
  runId,
  artifacts,
  videoArtifact,
}: {
  runId: string;
  artifacts: RenderArtifact[];
  videoArtifact?: RenderArtifact;
}) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const selected = artifacts.find((item) => item.key === selectedKey) ?? null;

  useEffect(() => {
    setSelectedKey(null);
    setActionError(null);
  }, [runId]);

  const download = async (artifact: RenderArtifact) => {
    setDownloadingKey(artifact.key);
    setActionError(null);
    try {
      const { blob } = await api.renderArtifact(runId, artifact.key);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = artifact.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      setDownloadingKey(null);
    }
  };

  const view = (artifact: RenderArtifact) => {
    const kind = artifactViewKind(artifact);
    if (kind === "text" || kind === "image") {
      setSelectedKey(selectedKey === artifact.key ? null : artifact.key);
    } else if (kind === "video") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else {
      void download(artifact);
    }
  };

  const keyframes = sortKeyframes(artifacts.filter(isKeyframeArtifact));
  const supporting = artifacts.filter((artifact) => !isKeyframeArtifact(artifact));
  const artifactActions = (artifact: RenderArtifact, allowView = true) => {
    const kind = artifactViewKind(artifact);
    return (
      <>
        {allowView && (kind === "text" || kind === "image") && (
          <button
            type="button"
            className="btn btn-small btn-quiet"
            onClick={() => view(artifact)}
          >
            {selectedKey === artifact.key ? "Close" : "View"}
          </button>
        )}
        <button
          type="button"
          className="btn btn-small btn-quiet"
          onClick={() => void download(artifact)}
          disabled={downloadingKey === artifact.key}
        >
          <Icon name="file" size={13} />
          {downloadingKey === artifact.key ? "Downloading…" : "Download"}
        </button>
      </>
    );
  };

  return (
    <section className="card export-card" aria-label="Output artifacts">
      <div className="card-head">
        <div>
          <span className="card-kicker">Output artifacts</span>
          <h2>Generated files</h2>
        </div>
        <span className="chip">
          {(videoArtifact ? 1 : 0) + artifacts.length} file
          {(videoArtifact ? 1 : 0) + artifacts.length === 1 ? "" : "s"}
        </span>
      </div>

      {actionError && (
        <div className="verif-banner verif-banner-error" role="alert">
          <Icon name="alert" size={16} />
          <span>{actionError}</span>
        </div>
      )}

      {(videoArtifact || supporting.length > 0) && (
        <ul className="export-artifact-list">
          {videoArtifact && (
            <ArtifactRow
              artifact={videoArtifact}
              actions={artifactActions(videoArtifact, false)}
            />
          )}
          {supporting.map((artifact) => (
            <ArtifactRow
              key={artifact.key}
              artifact={artifact}
              actions={artifactActions(artifact)}
            />
          ))}
        </ul>
      )}

      {keyframes.length > 0 && (
        <details className="export-keyframes">
          <summary className="export-keyframes-summary">
            <span className="export-keyframes-title">
              <Icon name="grid" size={14} /> Keyframes
            </span>
            <span className="chip">{keyframes.length}</span>
            <span className="muted export-keyframes-hint">
              Captured step frames in chronological order
            </span>
          </summary>
          <ul className="export-artifact-list export-keyframe-scroll scroll-collection">
            {keyframes.map((artifact) => (
              <ArtifactRow
                key={artifact.key}
                artifact={artifact}
                actions={artifactActions(artifact)}
              />
            ))}
          </ul>
        </details>
      )}

      {selected && (
        <div className="export-artifact-viewer">
          <div className="export-artifact-viewer-head">
            <span className="card-kicker">{selected.label}</span>
            <span className="mono muted">{selected.filename}</span>
          </div>
          <ArtifactViewerBody runId={runId} artifact={selected} />
        </div>
      )}
    </section>
  );
}

function ArtifactRow({
  artifact,
  actions,
}: {
  artifact: RenderArtifact;
  actions: ReactNode;
}) {
  return (
    <li className="export-artifact-row">
      <span className="export-artifact-main">
        <span className="export-artifact-label">{artifact.label}</span>
        <span className="export-artifact-meta muted mono">
          {artifact.filename} · {formatBytes(artifact.bytes)}
        </span>
      </span>
      <span className="export-artifact-actions">{actions}</span>
    </li>
  );
}

function ArtifactViewerBody({
  runId,
  artifact,
}: {
  runId: string;
  artifact: RenderArtifact;
}) {
  const kind = artifactViewKind(artifact);
  const [url, setUrl] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const storeRef = useRef<BlobUrlStore | null>(null);
  if (storeRef.current === null) storeRef.current = new BlobUrlStore();

  useEffect(() => {
    let cancelled = false;
    const store = storeRef.current!;
    setLoading(true);
    setError(null);
    setUrl(null);
    setText(null);
    setTruncated(false);
    api
      .renderArtifact(runId, artifact.key)
      .then(async ({ blob }) => {
        if (cancelled) return;
        if (kind === "image") {
          setUrl(store.replace(blob));
        } else {
          const content = await blob.text();
          if (cancelled) return;
          if (content.length > TEXT_PREVIEW_LIMIT) {
            setText(content.slice(0, TEXT_PREVIEW_LIMIT));
            setTruncated(true);
          } else {
            setText(content);
          }
        }
      })
      .catch((fetchError) => {
        if (!cancelled) setError(errorMessage(fetchError));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
      store.release();
    };
  }, [artifact.key, kind, runId]);

  if (loading) return <p className="muted">Loading {artifact.label}…</p>;
  if (error) {
    return (
      <div className="verif-banner verif-banner-error" role="alert">
        <Icon name="alert" size={16} />
        <span>{artifact.label} could not be loaded: {error}</span>
      </div>
    );
  }
  if (kind === "image" && url) {
    return <img className="export-artifact-image" src={url} alt={artifact.label} />;
  }
  if (kind === "text" && text !== null) {
    return (
      <>
        <pre className="export-artifact-text mono">{text}</pre>
        {truncated && (
          <p className="muted">Preview truncated. Download the file for the full contents.</p>
        )}
      </>
    );
  }
  return null;
}
