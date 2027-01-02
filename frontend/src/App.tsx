import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, errorMessage } from "./api";
import { DialogRequestGate, resolveDialogOutcome } from "./dialogRequest";
import type { AppInfo, ProjectDetail, RecentProject } from "./types";
import { Dashboard } from "./screens/Dashboard";
import { CreateProject } from "./screens/CreateProject";
import { Workspace, workspaceSections, type SectionId } from "./screens/Workspace";
import { ConfirmDialog } from "./screens/ConfirmDialog";
import { BrandMark, Icon } from "./icons";

type View = "loading" | "dashboard" | "create" | "workspace";

export default function App() {
  const [view, setView] = useState<View>("loading");
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [recent, setRecent] = useState<RecentProject[]>([]);
  const [busy, setBusy] = useState(false);
  const [pickingProject, setPickingProject] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const pickProjectGate = useRef(new DialogRequestGate()).current;
  const [bootError, setBootError] = useState<string | null>(null);
  const [sectionId, setSectionId] = useState<SectionId>("overview");
  const [workflowDirty, setWorkflowDirty] = useState(false);
  const [presentationDirty, setPresentationDirty] = useState(false);
  const [narrationDirty, setNarrationDirty] = useState(false);
  const [leaveConfirmOpen, setLeaveConfirmOpen] = useState(false);
  const pendingNavigation = useRef<(() => void) | null>(null);

  /**
   * Run a navigation action, first asking the user to confirm if an editor
   * holds unsaved changes. Only application-level navigation is guarded here;
   * each editor owns its own save/discard confirmations.
   */
  const guardNavigation = useCallback(
    (action: () => void) => {
      if (!workflowDirty && !presentationDirty && !narrationDirty) {
        action();
        return;
      }
      pendingNavigation.current = action;
      setLeaveConfirmOpen(true);
    },
    [workflowDirty, presentationDirty, narrationDirty],
  );

  const confirmLeave = useCallback(() => {
    const action = pendingNavigation.current;
    pendingNavigation.current = null;
    setLeaveConfirmOpen(false);
    setWorkflowDirty(false);
    setPresentationDirty(false);
    setNarrationDirty(false);
    action?.();
  }, []);

  const cancelLeave = useCallback(() => {
    pendingNavigation.current = null;
    setLeaveConfirmOpen(false);
  }, []);

  const loadRecent = useCallback(async () => {
    try {
      const data = await api.recent();
      setRecent(data.projects);
    } catch {
      /* non-fatal: keep the existing list */
    }
  }, []);

  const openWorkspace = useCallback((next: ProjectDetail) => {
    setProject(next);
    setSectionId("overview");
    setWorkflowDirty(false);
    setPresentationDirty(false);
    setNarrationDirty(false);
    setView("workspace");
  }, []);

  const showMissingProject = useCallback((path: string) => {
    pendingNavigation.current = null;
    setLeaveConfirmOpen(false);
    setProject(null);
    setWorkflowDirty(false);
    setPresentationDirty(false);
    setNarrationDirty(false);
    setView("dashboard");
    setActionError(`The active project file is missing. Vouchreel closed the project. ${path}`);
    void loadRecent();
  }, [loadRecent]);

  // Recheck on return and navigation, without polling or resetting editor drafts.
  useEffect(() => {
    if (!project) return;
    let disposed = false;
    const check = async () => {
      if (document.hidden) return;
      try {
        const result = await api.current();
        if (!disposed && result.missingPath === project.path) {
          showMissingProject(result.missingPath);
        }
      } catch {
        // A service interruption does not establish that the file is gone.
      }
    };
    void check();
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      disposed = true;
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [project, view, sectionId, showMissingProject]);

  // Reset scroll to the top when entering a new major workspace section or
  // view.  Ordinary edits and state updates within a section do not trigger
  // this, so the user's position is preserved during editing.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [view, sectionId]);

  const refreshCurrentProject = useCallback(async () => {
    try {
      const result = await api.current();
      if (result.project) setProject(result.project);
      else if (result.missingPath) showMissingProject(result.missingPath);
    } catch {
      /* best effort: the saved workflow document remains authoritative */
    }
  }, [showMissingProject]);

  const removeRecent = async (path: string) => {
    setBusy(true);
    setActionError(null);
    try {
      const data = await api.removeRecent(path);
      setRecent(data.projects);
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  };

  const navigateSection = useCallback(
    (next: SectionId, onEnter?: () => void) => {
      if (view === "workspace" && sectionId === next) {
        onEnter?.();
        return;
      }
      guardNavigation(() => {
        setSectionId(next);
        setView("workspace");
        onEnter?.();
      });
    },
    [guardNavigation, sectionId, view],
  );

  const goDashboard = useCallback(() => {
    guardNavigation(() => {
      setActionError(null);
      setView("dashboard");
    });
  }, [guardNavigation]);

  const bootstrap = useCallback(async () => {
    setBootError(null);
    setView("loading");
    try {
      const [appInfo, current, recentData] = await Promise.all([
        api.info(),
        api.current(),
        api.recent(),
      ]);
      setInfo(appInfo);
      setRecent(recentData.projects);
      if (current.project) {
        openWorkspace(current.project);
      } else if (current.missingPath) {
        showMissingProject(current.missingPath);
      } else {
        setView("dashboard");
      }
    } catch (error) {
      setBootError(errorMessage(error));
    }
  }, [openWorkspace, showMissingProject]);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  const openPath = useCallback(
    async (path: string) => {
      setBusy(true);
      setActionError(null);
      try {
        const result = await api.open(path);
        openWorkspace(result.project);
        await loadRecent();
      } catch (error) {
        setActionError(errorMessage(error));
        setView((current) => (current === "workspace" ? "dashboard" : current));
      } finally {
        setBusy(false);
      }
    },
    [loadRecent, openWorkspace],
  );

  const pickProject = useCallback(async () => {
    if (!pickProjectGate.begin()) return;
    setActionError(null);
    setPickingProject(true);
    try {
      const picked = resolveDialogOutcome(await api.chooseProject());
      if (picked.kind === "selected") {
        await openPath(picked.path);
      } else if (picked.kind === "failed") {
        setActionError(picked.message);
      }
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      pickProjectGate.end();
      setPickingProject(false);
    }
  }, [openPath, pickProjectGate]);

  const handleCreated = useCallback(
    (created: ProjectDetail) => {
      openWorkspace(created);
      void loadRecent();
    },
    [loadRecent, openWorkspace],
  );

  const closeProject = useCallback(async () => {
    setBusy(true);
    try {
      await api.close();
    } finally {
      setProject(null);
      setSectionId("overview");
      setWorkflowDirty(false);
      setPresentationDirty(false);
      setNarrationDirty(false);
      setView("dashboard");
      setBusy(false);
      void loadRecent();
    }
  }, [loadRecent]);

  if (bootError) {
    return (
      <div className="boot-screen">
        <div className="boot-card">
          <BrandMark size={46} />
          <span className="eyebrow eyebrow-center">Connection problem</span>
          <h1>Vouchreel could not reach its local service.</h1>
          <p>{bootError}</p>
          <button className="btn btn-primary" onClick={() => void bootstrap()}>
            <Icon name="refresh" size={16} /> Try again
          </button>
        </div>
      </div>
    );
  }

  if (view === "loading") {
    return (
      <div className="boot-screen">
        <div className="boot-card boot-card-quiet">
          <BrandMark size={46} />
          <span className="boot-label mono">Opening the studio</span>
          <div className="boot-bar" aria-hidden="true" />
        </div>
      </div>
    );
  }

  const shell = (children: ReactNode) => (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <BrandMark size={40} />
          <div className="brand-text sidebar-brand-text">
            <span className="brand-name">Vouchreel</span>
            <span className="brand-sub">Workflows Worth Watching.</span>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Primary">
          <span className="nav-group-label">Studio</span>
          <button
            className={`nav-item ${view === "dashboard" ? "is-active" : ""}`}
            onClick={goDashboard}
            aria-current={view === "dashboard" ? "page" : undefined}
            title="Dashboard"
          >
            <span className="nav-item-icon"><Icon name="home" size={17} /></span>
            <span className="nav-item-label">Dashboard</span>
          </button>
          <button
            className={`nav-item ${view === "create" ? "is-active" : ""}`}
            onClick={() => guardNavigation(() => { setActionError(null); setView("create"); })}
            aria-current={view === "create" ? "page" : undefined}
            title="Create project"
          >
            <span className="nav-item-icon"><Icon name="plus" size={17} /></span>
            <span className="nav-item-label">Create project</span>
          </button>

          {project && (
            <>
              <div className="sidebar-project">
                <span className="nav-group-label">Active project</span>
                <strong className="sidebar-project-name" title={project.name}>{project.name}</strong>
                <span className="sidebar-project-path mono" title={project.directory}>{project.directory}</span>
              </div>
              <span className="nav-group-label">Project workspace</span>
              {workspaceSections.map((item) => {
                const active = view === "workspace" && item.id === sectionId;
                return (
                  <button
                    key={item.id}
                    className={`nav-item ${active ? "is-active" : ""} ${item.enabled ? "" : "is-future"}`}
                    onClick={() => navigateSection(item.id)}
                    aria-current={active ? "page" : undefined}
                    title={item.label}
                  >
                    <span className="nav-item-icon"><Icon name={item.icon} size={17} /></span>
                    <span className="nav-item-label">{item.label}</span>
                    {!item.enabled && (
                      <span className="rail-lock" title="Coming in a later GUI milestone">
                        <Icon name="lock" size={12} />
                      </span>
                    )}
                  </button>
                );
              })}
            </>
          )}
        </nav>

        <div className="sidebar-footer">
          {!project && (
            <button
              className="btn btn-ghost btn-block"
              onClick={() => void pickProject()}
              disabled={busy || pickingProject}
              title="Open project"
            >
              <Icon name="folder" size={16} />
              <span className="nav-item-label">
                {pickingProject ? "Opening..." : "Open project"}
              </span>
            </button>
          )}
          {project && (
            <button
              className="btn btn-ghost btn-block"
              onClick={() => guardNavigation(() => void closeProject())}
              disabled={busy}
              title="Close project"
            >
              <Icon name="chevron" size={16} style={{ transform: "rotate(180deg)" }} />
              <span className="nav-item-label">Close project</span>
            </button>
          )}
          <div className="sidebar-meta">
            <span className="pill">Community Edition</span>
            {info && <span className="mono muted">v{info.version}</span>}
          </div>
          <span className="rail-note">Local-first. No account, no cloud, no API keys.</span>
        </div>
      </aside>
      <div className="shell-main">{children}</div>
      {leaveConfirmOpen && (
        <ConfirmDialog
          title={[workflowDirty, presentationDirty, narrationDirty].filter(Boolean).length > 1
            ? "Discard unsaved changes?"
            : narrationDirty
              ? "Discard unsaved narration changes?"
              : presentationDirty
                ? "Discard unsaved presentation changes?"
                : "Discard unsaved workflow changes?"}
          body={(() => {
            const areas = [
              workflowDirty ? "Workflow Editor" : null,
              presentationDirty ? "Presentation Editor" : null,
              narrationDirty ? "Narration Studio" : null,
            ].filter((area): area is string => Boolean(area));
            const list = areas.length > 1
              ? `${areas.slice(0, -1).join(", ")} and ${areas[areas.length - 1]}`
              : areas[0] ?? "the editors";
            return `You have edits in ${list} that have not been saved. If you leave now, those changes will be lost.`;
          })()}
          confirmLabel="Discard changes and leave"
          cancelLabel="Stay and continue editing"
          danger
          onConfirm={confirmLeave}
          onCancel={cancelLeave}
        />
      )}
    </div>
  );

  if (view === "create") {
    return shell(
      <CreateProject
        home={info?.homeDirectory || ""}
        onBack={() => setView("dashboard")}
        onCreated={handleCreated}
      />,
    );
  }

  if (view === "workspace" && project) {
    return shell(
      <Workspace
        project={project}
        sectionId={sectionId}
        onNavigate={navigateSection}
        onDashboard={goDashboard}
        busy={busy}
        onWorkflowDirtyChange={setWorkflowDirty}
        onWorkflowSaved={() => void refreshCurrentProject()}
        onPresentationDirtyChange={setPresentationDirty}
        onPresentationSaved={() => void refreshCurrentProject()}
        onNarrationDirtyChange={setNarrationDirty}
        onNarrationSaved={() => void refreshCurrentProject()}
      />,
    );
  }

  return shell(
    <Dashboard
      info={info}
      recent={recent}
      project={project}
      onNavigate={navigateSection}
      onCreate={() => {
        setActionError(null);
        setView("create");
      }}
      onRemoveRecent={removeRecent}
      onOpenPath={openPath}
      onPickProject={pickProject}
      onRefreshRecent={() => { void loadRecent(); void refreshCurrentProject(); }}
      busy={busy || pickingProject}
      pickingProject={pickingProject}
      actionError={actionError}
      onDismissError={() => setActionError(null)}
    />,
  );
}
