import { useMemo, useState } from "react";
import type { AppInfo, RecentProject } from "../types";
import { ConfirmDialog } from "./ConfirmDialog";
import { Icon, type IconName } from "../icons";
import {
  filterRecentProjects,
  type ProjectAvailabilityFilter,
} from "./dashboardFilter";

interface Props {
  info: AppInfo | null;
  recent: RecentProject[];
  onCreate: () => void;
  onRemoveRecent: (path: string) => Promise<void>;
  onOpenPath: (path: string) => Promise<void>;
  onPickProject: () => Promise<void>;
  onRefreshRecent: () => void;
  busy: boolean;
  pickingProject: boolean;
  actionError: string | null;
  onDismissError: () => void;
}

function formatWhen(value: string | null): string {
  if (!value) return "Recently";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Recently";
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (seconds < 90) return "Just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 14) return `${days} d ago`;
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "VR";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

interface Stage {
  label: string;
  note: string;
  icon: IconName;
}

/** Product workflow architecture — not any one project's progress. */
const pipeline: Stage[] = [
  { label: "Project Setup", note: "Name it, place it, validate it", icon: "settings" },
  { label: "Recording", note: "Capture a real session", icon: "record" },
  { label: "Verification", note: "Assert evidence as you go", icon: "shield" },
  { label: "Presentation", note: "Shape steps, captions & voice", icon: "presentation" },
  { label: "Rendered Output", note: "Render the finished video", icon: "export" },
];

export function Dashboard({
  info,
  recent,
  onCreate,
  onRemoveRecent,
  onOpenPath,
  onPickProject,
  onRefreshRecent,
  busy,
  pickingProject,
  actionError,
  onDismissError,
}: Props) {
  const [removing, setRemoving] = useState<RecentProject | null>(null);
  const [query, setQuery] = useState("");
  const [availability, setAvailability] =
    useState<ProjectAvailabilityFilter>("all");
  const filtered = useMemo(
    () => filterRecentProjects(recent, query, availability),
    [recent, query, availability],
  );
  const filtering = query.trim() !== "" || availability !== "all";
  const clearFilters = () => {
    setQuery("");
    setAvailability("all");
  };

  return (
    <div className="page dashboard">
      <main className="dashboard-main">
        {actionError && (
          <div className="alert alert-error" role="alert">
            <Icon name="alert" size={18} />
            <div className="alert-body">
              <strong>Project notice</strong>
              <span>{actionError}</span>
            </div>
            <button className="icon-btn" onClick={onDismissError} aria-label="Dismiss error">
              <Icon name="close" size={16} />
            </button>
          </div>
        )}

        <section className="welcome bento-card" aria-labelledby="welcome-title">
          <div className="welcome-copy">
            <div className="eyebrow">
              <span className="eyebrow-rule" />
              Workflow production studio
            </div>
            <h1 id="welcome-title">
              Turn real work into a <em>walkthrough worth watching</em>.
            </h1>
            <p className="lede">
              Record how your product actually works, verify the evidence, shape the
              presentation and render a polished video — entirely on this machine.
            </p>
            <div className="hero-actions">
              <button className="btn btn-primary" onClick={onCreate} disabled={busy}>
                <Icon name="plus" size={17} />
                Create project
              </button>
              <button className="btn btn-ghost" onClick={() => void onPickProject()} disabled={busy}>
                <Icon name="folder" size={17} />
                {pickingProject ? "Opening..." : "Open project"}
              </button>
            </div>
          </div>
          <div className="welcome-meta" aria-hidden="true">
            <span className="welcome-meta-row">
              <span className="welcome-meta-label">Edition</span>
              <span className="welcome-meta-value">Community</span>
            </span>
            <span className="welcome-meta-row">
              <span className="welcome-meta-label">Runtime</span>
              <span className="welcome-meta-value">Local · offline-ready</span>
            </span>
            <span className="welcome-meta-row">
              <span className="welcome-meta-label">Version</span>
              <span className="welcome-meta-value mono">{info ? `v${info.version}` : "—"}</span>
            </span>
            <span className="welcome-meta-foot">
              <Icon name="shield" size={14} /> Your projects never leave this folder.
            </span>
          </div>
        </section>

        <section className="bento" aria-label="Projects and production workflow">
          <article className="card recent-card span-7">
            <div className="card-head">
              <div>
                <span className="card-kicker">Library</span>
                <h2>Recent projects</h2>
              </div>
              <button className="icon-btn" onClick={onRefreshRecent} disabled={busy} aria-label="Refresh recent projects" title="Refresh">
                <Icon name="refresh" size={16} />
              </button>
            </div>
            {recent.length > 0 && (
              <>
                <div className="recent-toolbar">
                  <div className="recent-filter-field">
                    <input
                      type="search"
                      className="input recent-filter-input"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder="Filter by project name or path"
                      aria-label="Filter recent projects by name or path"
                    />
                    {query !== "" && (
                      <button
                        type="button"
                        className="icon-btn recent-filter-clear"
                        onClick={() => setQuery("")}
                        aria-label="Clear project filter"
                        title="Clear filter"
                      >
                        <Icon name="close" size={13} />
                      </button>
                    )}
                  </div>
                  <select
                    className="input workflow-select recent-filter-select"
                    value={availability}
                    onChange={(event) =>
                      setAvailability(event.target.value as ProjectAvailabilityFilter)
                    }
                    aria-label="Filter recent projects by availability"
                  >
                    <option value="all">All projects</option>
                    <option value="available">Available projects</option>
                    <option value="missing">Unavailable projects</option>
                  </select>
                </div>
                <div className="recent-library-meta">
                  <span className="muted" aria-live="polite">
                    {filtered.length === recent.length
                      ? `${recent.length} project${recent.length === 1 ? "" : "s"}`
                      : `Showing ${filtered.length} of ${recent.length} projects`}
                  </span>
                  {filtering && (
                    <button type="button" className="link-btn" onClick={clearFilters}>
                      Clear filters
                    </button>
                  )}
                </div>
              </>
            )}
            {recent.length === 0 ? (
              <div className="empty-state">
                <div className="empty-orbit" aria-hidden="true">
                  <Icon name="play" size={22} />
                </div>
                <div className="empty-copy">
                  <h3>No projects yet</h3>
                  <p>
                    Your walkthroughs will appear here. Start a project and Vouchreel
                    creates a validated folder you can open again in one click.
                  </p>
                  <button className="btn btn-primary" onClick={onCreate} disabled={busy}>
                    <Icon name="plus" size={16} /> Create your first project
                  </button>
                </div>
              </div>
            ) : filtered.length === 0 ? (
              <div className="recent-no-match">
                <p className="muted">
                  No projects match the current filter.
                </p>
                <button type="button" className="btn btn-quiet btn-small" onClick={clearFilters}>
                  Clear filters
                </button>
              </div>
            ) : (
              <ul className="recent-list scroll-collection">
                {filtered.map((item) => (
                  <li key={item.path} className="recent-entry">
                    <button
                      className="recent-row"
                      onClick={() => void onOpenPath(item.path)}
                      disabled={busy || !item.exists}
                      title={item.path}
                    >
                      <span className="recent-avatar" aria-hidden="true">{initials(item.name)}</span>
                      <span className="recent-text">
                        <span className="recent-name">{item.name}</span>
                        <span className="recent-path mono">{item.path}</span>
                      </span>
                      <span className="recent-meta">
                        {item.exists ? (
                          <span className="chip">
                            <Icon name="clock" size={12} /> {formatWhen(item.lastOpenedAt)}
                          </span>
                        ) : (
                          <span className="chip chip-warn">Project unavailable</span>
                        )}
                        {item.exists && (
                          <span className="recent-open">
                            Open <Icon name="arrow-right" size={14} />
                          </span>
                        )}
                      </span>
                    </button>
                    <button
                      className="icon-btn"
                      disabled={busy}
                      aria-label={`Remove ${item.name} from recent projects`}
                      title="Remove from recent projects"
                      onClick={() => setRemoving(item)}
                    >
                      <Icon name="close" size={16} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </article>

          <div className="side-stack span-5">
            <article className="card action-card action-card-create">
              <span className="card-kicker">New walkthrough</span>
              <h2>Start from a clean project</h2>
              <p>
                Name it and choose where it lives — Vouchreel builds a validated
                starter workflow with opening and closing cards.
              </p>
              <button className="btn btn-quiet" onClick={onCreate} disabled={busy}>
                Create project <Icon name="arrow-right" size={16} />
              </button>
            </article>

            <article className="card action-card action-card-open">
              <span className="card-kicker">Existing project</span>
              <h2>Open a Vouchreel project</h2>
              <p>Choose a project folder or workflow YAML file with the native file picker.</p>
              <div className="action-row">
                <button className="btn btn-quiet" onClick={() => void onPickProject()} disabled={busy}>
                  {pickingProject ? "Opening..." : "Browse files"}{" "}
                  <Icon name="folder" size={16} />
                </button>
              </div>
            </article>
          </div>

          <article className="card pipeline-card span-12">
            <div className="card-head">
              <div>
                <span className="card-kicker">Production workflow</span>
                <h2>One project, five stages</h2>
                <p className="card-sub">
                  How a Vouchreel project moves from setup to a rendered video. This
                  describes the studio — not the progress of any single project.
                </p>
              </div>
              <span className="chip chip-accent">GUI-01 foundation</span>
            </div>
            <ol className="pipeline pipeline-5">
              {pipeline.map((stage, index) => (
                <li key={stage.label} className="pipeline-stage">
                  <span className="pipeline-index mono">{String(index + 1).padStart(2, "0")}</span>
                  <span className="pipeline-icon">
                    <Icon name={stage.icon} size={18} />
                  </span>
                  <span className="pipeline-copy">
                    <strong>{stage.label}</strong>
                    <span>{stage.note}</span>
                  </span>
                </li>
              ))}
            </ol>
          </article>
        </section>

        <footer className="dashboard-foot">
          <span className="mono">Vouchreel {info?.version ?? ""}</span>
          <span>Local-first · No account, no cloud, no API keys</span>
        </footer>
      </main>
      {removing && (
        <ConfirmDialog
          title="Remove from recent projects?"
          body={`Remove ${removing.name} from this list? Your files will stay on disk. ${removing.path}`}
          confirmLabel="Remove from list"
          cancelLabel="Cancel"
          onCancel={() => setRemoving(null)}
          onConfirm={() => {
            setRemoving(null);
            void onRemoveRecent(removing.path);
          }}
        />
      )}
    </div>
  );
}
