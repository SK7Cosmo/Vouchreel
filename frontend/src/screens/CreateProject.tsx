import { useEffect, useRef, useState } from "react";
import { api, errorMessage } from "../api";
import { DialogRequestGate, resolveDialogOutcome } from "../dialogRequest";
import type { ProjectDetail, ProjectPreview } from "../types";
import { Icon } from "../icons";

interface Props {
  home: string;
  onBack: () => void;
  onCreated: (project: ProjectDetail) => void;
}

export function CreateProject({ home, onBack, onCreated }: Props) {
  const [name, setName] = useState("My walkthrough");
  const [parent, setParent] = useState(home);
  const [preview, setPreview] = useState<ProjectPreview | null>(null);
  const [checking, setChecking] = useState(true);
  const [creating, setCreating] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [folderError, setFolderError] = useState<string | null>(null);
  const [choosingFolder, setChoosingFolder] = useState(false);
  const [touched, setTouched] = useState(false);
  const requestId = useRef(0);
  const folderGate = useRef(new DialogRequestGate()).current;

  useEffect(() => {
    const current = ++requestId.current;
    setChecking(true);
    setSubmitError(null);
    const timer = window.setTimeout(async () => {
      try {
        const result = await api.preview(name, parent);
        if (current === requestId.current) setPreview(result);
      } catch (error) {
        if (current === requestId.current) {
          setPreview({
            ok: false,
            name,
            parent,
            destination: null,
            problems: [errorMessage(error)],
          });
        }
      } finally {
        if (current === requestId.current) setChecking(false);
      }
    }, 140);
    return () => window.clearTimeout(timer);
  }, [name, parent]);

  const chooseFolder = async () => {
    if (!folderGate.begin()) return;
    setChoosingFolder(true);
    setFolderError(null);
    try {
      const picked = resolveDialogOutcome(await api.chooseFolder());
      if (picked.kind === "selected") {
        setParent(picked.path);
      } else if (picked.kind === "failed") {
        setFolderError(picked.message);
      }
    } catch (error) {
      setFolderError(errorMessage(error));
    } finally {
      folderGate.end();
      setChoosingFolder(false);
    }
  };

  const submit = async () => {
    setTouched(true);
    if (!preview?.ok || checking || creating || choosingFolder) return;
    setCreating(true);
    setSubmitError(null);
    try {
      const result = await api.create(name.trim(), parent);
      onCreated(result.project);
    } catch (error) {
      setSubmitError(errorMessage(error));
      setCreating(false);
    }
  };

  const problems = preview?.problems ?? [];

  return (
    <div className="page create-page">
      <main className="create-main">
        <div className="create-page-head">
          <button className="back-btn" onClick={onBack}>
            <Icon name="chevron" size={16} style={{ transform: "rotate(180deg)" }} />
            Dashboard
          </button>
          <ol className="create-steps" aria-label="Project setup steps">
            <li className="is-active"><span className="create-step-num mono">01</span> Name &amp; location</li>
            <li><span className="create-step-num mono">02</span> Review destination</li>
            <li><span className="create-step-num mono">03</span> Open workspace</li>
          </ol>
        </div>
        <section className="create-panel card">
          <div className="eyebrow">
            <span className="eyebrow-rule" />
            Project setup
          </div>
          <h1>Start a new production project</h1>
          <p className="lede">
            A Vouchreel project is a portable folder containing a validated workflow file.
            You choose where it lives; nothing is uploaded anywhere.
          </p>

          <form
            className="form"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <div className="field">
              <label htmlFor="project-name"><span className="field-num mono">01</span> Project name</label>
              <input
                id="project-name"
                className="input input-lg"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="Product launch walkthrough"
                maxLength={80}
                autoFocus
                aria-invalid={touched && problems.length > 0}
                aria-describedby="project-name-help"
              />
              <span id="project-name-help" className="field-help">
                Used for the folder name and the opening branding title.
              </span>
            </div>

            <div className="field">
              <label htmlFor="project-parent"><span className="field-num mono">02</span> Parent folder</label>
              <span className="field-help">The project folder is created inside this location. Pick it with the native folder picker.</span>
              <div className="input-group">
                <input
                  id="project-parent"
                  className="input input-lg mono"
                  value={parent}
                  readOnly
                  aria-readonly="true"
                  placeholder="No folder selected"
                  spellCheck={false}
                />
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => void chooseFolder()}
                  disabled={choosingFolder || creating}
                >
                  <Icon name="folder" size={16} />
                  {choosingFolder ? "Choosing..." : "Choose"}
                </button>
              </div>
              {folderError && (
                <span className="workflow-field-error" role="alert">
                  {folderError}
                </span>
              )}
            </div>

            <div className={`destination-preview ${preview?.ok ? "is-valid" : problems.length ? "is-invalid" : ""}`}>
              <div className="destination-head">
                <span className="card-kicker">Destination preview</span>
                {checking ? (
                  <span className="chip">Checking…</span>
                ) : preview?.ok ? (
                  <span className="chip chip-accent">
                    <Icon name="check" size={12} /> Path valid
                  </span>
                ) : (
                  <span className="chip chip-warn">
                    <Icon name="alert" size={12} /> Needs attention
                  </span>
                )}
              </div>
              <code className="destination-path">
                {checking
                  ? "Checking destination..."
                  : preview?.destination ?? "Choose a name and parent folder to see the destination."}
              </code>
              {!checking && problems.length > 0 && (
                <ul className="problem-list">
                  {problems.map((problem) => (
                    <li key={problem}>
                      <Icon name="alert" size={14} />
                      {problem}
                    </li>
                  ))}
                </ul>
              )}
              {!checking && preview?.ok && (
                <p className="destination-note">
                  Creates this folder with a starter <span className="mono">workflow.yaml</span>.
                  Write access is checked when you create the project.
                </p>
              )}
            </div>

            {submitError && (
              <div className="alert alert-error" role="alert">
                <Icon name="alert" size={18} />
                <div className="alert-body">
                  <strong>Project was not created</strong>
                  <span>{submitError}</span>
                </div>
              </div>
            )}

            <div className="form-actions">
              <button type="button" className="btn btn-ghost" onClick={onBack} disabled={creating}>
                Cancel
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={!preview?.ok || checking || creating || choosingFolder}
              >
                {creating ? "Creating…" : "Create and open project"}
                {!creating && <Icon name="arrow-right" size={16} />}
              </button>
            </div>
          </form>
        </section>

        <aside className="create-aside">
          <div className="aside-card">
            <span className="card-kicker">What you get</span>
            <ul className="check-list">
              <li>
                <span className="check-dot"><Icon name="check" size={13} /></span>
                <span className="check-text">
                  A project folder in a location you choose
                </span>
              </li>
              <li>
                <span className="check-dot"><Icon name="check" size={13} /></span>
                <span className="check-text">
                  A validated <span className="mono">workflow.yaml</span> with opening
                  and closing cards
                </span>
              </li>
              <li>
                <span className="check-dot"><Icon name="check" size={13} /></span>
                <span className="check-text">
                  A saved recent-projects entry for one-click return
                </span>
              </li>
              <li>
                <span className="check-dot"><Icon name="check" size={13} /></span>
                <span className="check-text">
                  Compatibility with the existing Vouchreel CLI
                </span>
              </li>
            </ul>
          </div>
          <div className="aside-card aside-note">
            <span className="card-kicker">Later in the studio</span>
            <p>
              Recording, workflow editing, narration and export will build on this project
              without changing its folder layout or required YAML.
            </p>
          </div>
        </aside>
      </main>
    </div>
  );
}
