import { useCallback, useMemo, useState } from "react";
import type { ProjectDetail } from "../types";
import { Icon, type IconName } from "../icons";
import { WorkflowEditor } from "./WorkflowEditor";
import { PresentationEditor } from "./PresentationEditor";
import { VerificationEditor } from "./VerificationEditor";
import { ExportWorkspace } from "./ExportWorkspace";
import { NarrationStudio } from "./NarrationStudio";

interface Props {
  project: ProjectDetail;
  sectionId: SectionId;
  onNavigate: (section: SectionId, onEnter?: () => void) => void;
  onDashboard: () => void;
  busy: boolean;
  onWorkflowDirtyChange?: (dirty: boolean) => void;
  onWorkflowSaved?: () => void;
  onPresentationDirtyChange?: (dirty: boolean) => void;
  onPresentationSaved?: () => void;
  onNarrationDirtyChange?: (dirty: boolean) => void;
  onNarrationSaved?: () => void;
}

export type SectionId =
  | "overview"
  | "recording"
  | "workflow"
  | "narration"
  | "preview"
  | "verification"
  | "export";

interface Section {
  id: SectionId;
  label: string;
  short: string;
  icon: IconName;
  enabled: boolean;
  eyebrow: string;
  description: string;
}

export const workspaceSections: Section[] = [
  {
    id: "overview",
    label: "Overview",
    short: "Project overview",
    icon: "grid",
    enabled: true,
    eyebrow: "Workspace",
    description: "Project health and workflow at a glance.",
  },
  {
    id: "recording",
    label: "Recording Studio",
    short: "Recording Studio",
    icon: "record",
    enabled: false,
    eyebrow: "Capture",
    description:
      "Start a browser session, interact with your product and turn the recording into a candidate workflow.",
  },
  {
    id: "workflow",
    label: "Workflow Editor",
    short: "Workflow Editor",
    icon: "list",
    enabled: true,
    eyebrow: "Direct",
    description:
      "Inspect and configure the ordered workflow steps without touching YAML.",
  },
  {
    id: "narration",
    label: "Narration Studio",
    short: "Narration Studio",
    icon: "mic",
    enabled: true,
    eyebrow: "Voice",
    description:
      "Draft, review and approve the script, choose a voice and synthesize narration.",
  },
  {
    id: "preview",
    label: "Presentation Editor",
    short: "Presentation Editor",
    icon: "presentation",
    enabled: true,
    eyebrow: "Present",
    description:
      "Direct the storyboard, captions, chapters, camera motion, annotations and title cards without touching YAML.",
  },
  {
    id: "verification",
    label: "Verification",
    short: "Verification",
    icon: "shield",
    enabled: true,
    eyebrow: "Evidence",
    description:
      "Run the workflow for assertion evidence and review the verification report.",
  },
  {
    id: "export",
    label: "Export Workspace",
    short: "Export Workspace",
    icon: "export",
    enabled: true,
    eyebrow: "Ship",
    description:
      "Render the finished video, follow progress and review the validation report.",
  },
];

function actionTone(action: string): string {
  switch (action) {
    case "click":
      return "tone-mint";
    case "navigate":
      return "tone-sky";
    case "type":
    case "select":
      return "tone-amber";
    case "wait":
      return "tone-neutral";
    default:
      return "tone-violet";
  }
}

export function Workspace({
  project,
  sectionId,
  onNavigate,
  onDashboard,
  busy: _busy,
  onWorkflowDirtyChange,
  onWorkflowSaved,
  onPresentationDirtyChange,
  onPresentationSaved,
  onNarrationDirtyChange,
  onNarrationSaved,
}: Props) {
  void _busy;
  const [copied, setCopied] = useState(false);
  const [workflowFocusStep, setWorkflowFocusStep] = useState<number | null>(null);
  const section = workspaceSections.find((item) => item.id === sectionId) ?? workspaceSections[0];

  // Contextual navigation from the Verification report into the Workflow
  // Editor: the focus target is only handed over once the guarded navigation
  // actually commits, so cancelling a discard prompt never leaves it pending.
  const openWorkflowStep = useCallback(
    (step: number) => {
      onNavigate("workflow", () => setWorkflowFocusStep(step));
    },
    [onNavigate],
  );
  const clearWorkflowFocus = useCallback(() => setWorkflowFocusStep(null), []);

  const stats = useMemo(() => {
    const assertions = project.workflow.reduce((total, step) => total + step.assertions, 0);
    const narrated = project.workflow.filter((step) => step.hasNarration).length;
    return { assertions, narrated };
  }, [project]);

  const copyPath = async () => {
    try {
      await navigator.clipboard.writeText(project.path);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      /* clipboard may be unavailable; ignore */
    }
  };

  return (
    <div className="page">
      <header className="workspace-top glass">
        <nav className="breadcrumbs" aria-label="Breadcrumb">
          <ol className="breadcrumb-list">
            <li className="breadcrumb-item">
              <button type="button" className="crumb crumb-link" onClick={onDashboard}>
                Dashboard
              </button>
            </li>
            <li className="breadcrumb-sep" aria-hidden="true">
              <Icon name="chevron" size={13} />
            </li>
            <li className="breadcrumb-item">
              {section.id === "overview" ? (
                <span className="crumb crumb-current" aria-current="page">
                  {project.name}
                </span>
              ) : (
                <button
                  type="button"
                  className="crumb crumb-link"
                  onClick={() => onNavigate("overview")}
                  title={`${project.name} overview`}
                >
                  {project.name}
                </button>
              )}
            </li>
            {section.id !== "overview" && (
              <>
                <li className="breadcrumb-sep" aria-hidden="true">
                  <Icon name="chevron" size={13} />
                </li>
                <li className="breadcrumb-item">
                  <span className="crumb crumb-current" aria-current="page">
                    {section.short}
                  </span>
                </li>
              </>
            )}
          </ol>
        </nav>
        <div className="workspace-top-meta">
          <span className="chip chip-accent">
            <span className="status-dot" aria-hidden="true" />
            <Icon name="check" size={12} /> Valid project
          </span>
          <span className="mono muted">{project.yamlName}</span>
        </div>
      </header>

      <main className="workspace-content">
        {section.id === "overview" ? (
          <Overview
            project={project}
            stats={stats}
            copied={copied}
            onCopyPath={copyPath}
            onNavigate={onNavigate}
          />
        ) : section.id === "workflow" ? (
          <WorkflowEditor
            projectName={project.name}
            focusStep={workflowFocusStep}
            onFocusApplied={clearWorkflowFocus}
            onDirtyChange={onWorkflowDirtyChange}
            onSaved={onWorkflowSaved}
          />
        ) : section.id === "narration" ? (
          <NarrationStudio
            key={project.path}
            projectName={project.name}
            stepCount={project.stepCount}
            narratedStepCount={stats.narrated}
            workflow={project.workflow}
            onDirtyChange={onNarrationDirtyChange}
            onSaved={onNarrationSaved}
          />
        ) : section.id === "preview" ? (
          <PresentationEditor
            projectName={project.name}
            onDirtyChange={onPresentationDirtyChange}
            onSaved={onPresentationSaved}
          />
        ) : section.id === "verification" ? (
          <VerificationEditor
            key={project.path}
            projectName={project.name}
            projectPath={project.path}
            projectStepCount={project.stepCount}
            onOpenWorkflowStep={openWorkflowStep}
          />
        ) : section.id === "export" ? (
          <ExportWorkspace sectionId={sectionId} projectName={project.name} />
        ) : (
          <Upcoming section={section} />
        )}
      </main>
    </div>
  );
}

function Overview({
  project,
  stats,
  copied,
  onCopyPath,
  onNavigate,
}: {
  project: ProjectDetail;
  stats: { assertions: number; narrated: number };
  copied: boolean;
  onCopyPath: () => Promise<void>;
  onNavigate: (section: SectionId) => void;
}) {
  return (
    <>
      <div className="overview-head">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-rule" />
            Project overview
          </div>
          <h1 className="overview-title">{project.name}</h1>
          <div className="overview-path">
            <Icon name="folder" size={15} />
            <span className="mono">{project.path}</span>
            <button className="link-btn" onClick={() => void onCopyPath()}>
              {copied ? (
                <><Icon name="check" size={13} /> Copied</>
              ) : (
                <><Icon name="copy" size={13} /> Copy path</>
              )}
            </button>
          </div>
        </div>
      </div>

      <section className="stat-row">
        <article className="stat-card">
          <span className="card-kicker">Workflow steps</span>
          <strong className="stat-value">{project.stepCount}</strong>
          <span className="stat-note">Recorded actions ready to run</span>
        </article>
        <article className="stat-card">
          <span className="card-kicker">Assertions</span>
          <strong className="stat-value">{stats.assertions}</strong>
          <span className="stat-note">Checks attached to steps</span>
        </article>
        <article className="stat-card">
          <span className="card-kicker">Narration</span>
          <strong className="stat-value">{stats.narrated}</strong>
          <span className="stat-note">Steps with attached audio</span>
        </article>
        <article className="stat-card">
          <span className="card-kicker">Configuration</span>
          <strong className="stat-value stat-value-text">Valid</strong>
          <span className="stat-note">
            <span className="mono">{project.yamlName}</span> passes model validation
          </span>
        </article>
      </section>

      <section className="overview-grid">
        <article className="card workflow-card">
          <div className="card-head">
            <div>
              <span className="card-kicker">Workflow</span>
              <h2>Workflow steps</h2>
            </div>
            <span className="chip">
              {project.stepCount} step{project.stepCount === 1 ? "" : "s"}
            </span>
          </div>
          <ol className="workflow-list scroll-collection">
            {project.workflow.map((step) => (
              <li key={step.index} className="workflow-row">
                <span className="workflow-index mono">{String(step.index).padStart(2, "0")}</span>
                <span className={`action-badge ${actionTone(step.action)}`}>{step.action}</span>
                <span className="workflow-copy">
                  <span className="workflow-selector mono">
                    {step.selector || step.chapter || "no selector"}
                  </span>
                  <span className="workflow-caption">
                    {step.caption || "No caption yet"}
                  </span>
                </span>
                <span className="workflow-flags">
                  {step.assertions > 0 && (
                    <span className="mini-tag">{step.assertions} check{step.assertions === 1 ? "" : "s"}</span>
                  )}
                  {step.hasNarration && <span className="mini-tag mini-tag-accent">narrated</span>}
                </span>
              </li>
            ))}
          </ol>
          <div className="card-foot">
            <span className="muted">Inspect each step in the Workflow Editor.</span>
            <button className="link-btn" onClick={() => onNavigate("workflow")}>
              Open Workflow Editor <Icon name="arrow-right" size={14} />
            </button>
          </div>
        </article>

        <div className="overview-side">
          <article className="card detail-card">
            <div className="card-head">
              <div>
                <span className="card-kicker">Basic information</span>
                <h2>Project details</h2>
              </div>
            </div>
            <dl className="detail-list">
              <div>
                <dt>Starting URL</dt>
                <dd className="mono break-all">{project.url}</dd>
              </div>
              <div>
                <dt>Brand</dt>
                <dd className="brand-swatch-row">
                  <span
                    className="swatch"
                    style={{ background: project.branding.accent }}
                    aria-hidden="true"
                  />
                  {project.branding.name}
                </dd>
              </div>
              <div>
                <dt>Opening card</dt>
                <dd>{project.opening.title}</dd>
              </div>
              <div>
                <dt>Closing card</dt>
                <dd>{project.closing.title}</dd>
              </div>
            </dl>
            <div className="detail-foot">
              <Icon name="shield" size={15} />
              Stored entirely in this folder. No cloud connection is used.
            </div>
          </article>

          <article className="card next-card">
            <span className="card-kicker">Next</span>
            <h2>The studio is being assembled</h2>
            <p>
              GUI-1 establishes the project workspace. Recording, editing, narration and
              export are the next milestones — the project you created is already
              compatible with them and with the existing CLI.
            </p>
            <button className="btn btn-quiet" onClick={() => onNavigate("recording")}>
              See the studio map <Icon name="arrow-right" size={15} />
            </button>
          </article>
        </div>
      </section>
    </>
  );
}

function Upcoming({ section }: { section: Section }) {
  return (
    <section className="upcoming-panel">
      <div className="upcoming-mark">
        <Icon name={section.icon} size={30} />
      </div>
      <span className="chip chip-warn">
        <Icon name="lock" size={12} /> Not available in GUI-1
      </span>
      <div className="eyebrow eyebrow-center">
        <span className="eyebrow-rule" />
        {section.eyebrow}
        <span className="eyebrow-rule" />
      </div>
      <h1>{section.label}</h1>
      <p>{section.description}</p>
      <div className="upcoming-note">
        <Icon name="spark" size={16} />
        <span>
          This workspace is planned and clearly marked as upcoming. Nothing is simulated
          here — only project management is enabled in this milestone.
        </span>
      </div>
    </section>
  );
}
