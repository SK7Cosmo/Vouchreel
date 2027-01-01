# Vouchreel Cross-GUI Lifecycle Audit

**Audit date:** 2027-01-01  
**Audit type:** Independent, investigation-only audit (no implementation changes)  
**Branch / HEAD:** `render_export_studio` / `05c1ac5`  
**Scope:** GUI-01 Application Shell through GUI-05 Render & Export Studio  
**Deliverable status:** Final audit report

> **Working-tree note.** This audit was performed on a working tree that already contained uncommitted AN-REMEDIATION-01 changes (`docs/architecture.md`, `frontend/scripts/exportPresentation.checks.ts`, `frontend/src/screens/ExportWorkspace.tsx`, `frontend/src/screens/exportPresentation.ts`, `frontend/src/styles.css`, rebuilt `vouchreel/app/static/` assets) plus untracked `docs/AN_AUDIT_RECONNAISSANCE.md`. Those changes were preserved and no source file was modified. The only file added by this audit is this report. `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` was **not** modified.

---

## 1. Executive Summary

This audit examined the implemented lifecycle surfaces of GUI-01 through GUI-05 across five dimensions:

- **A** — Filesystem lifecycle
- **B** — Editing lifecycle
- **C** — Render / run lifecycle
- **D** — Application lifecycle
- **E** — State / feedback / usability consistency

The implementation is generally coherent and honest: editors load from and save to saved project files with SHA-256 stale checks, per-file writes are atomic through `persistence`, render and verification read models handle saved-file hashing and stale detection, render manifests and artifacts are typed and contained, and accepted limitations such as font orphan copies, non-cancellable jobs and text-only verification evidence match the code. **No P0 or P1 defect was found.**

The audit identified **three confirmed defects**, all involving cross-feature or cross-project reconciliation rather than happy-path corruption:

| ID | Severity | Dimension(s) | Phase / surface | Confirmed defect |
|---|---|---|---|---|
| CD-01 | P2 | B, A | GUI-03 Presentation Editor | Sidecar branding and project-document save are two sequential requests. If the first succeeds and the second fails, the sidecar is persisted while the UI reports Save failed and keeps its old baseline; retrying fails with `stale_document`. |
| CD-02 | P2 | C, D, E | GUI-04 Verification Editor + project switch | Verification active-job discovery is global (`/api/jobs`), not project-scoped. After switching to another project, the Verification screen shows the previous project's active job as running for the current project and blocks starting a run until it finishes. |
| CD-03 | P3 | E | GUI-05 Export Workspace + project switch | A render active for another project is intentionally hidden from the new project's read model, but attempting to render there returns `render_already_running` and the UI says it is "for this project", which is misleading copy. |

No implementation change was made. Recommended remediation and QA additions are in Sections 10–11.

### Classification counts

| Classification | Count | IDs |
|---|---:|---|
| Confirmed defect | 3 | CD-01, CD-02, CD-03 |
| Missing test coverage | 10 | M-01 … M-10 |
| Intended limitation | 14 | L-01 … L-14 (includes checklist L-01 … L-12 plus two render/job-shutdown limitations) |
| Runtime-unverified | 14 | R-01 … R-14 |
| Existing behavior needing no action | 10 | N-01 … N-10 |

### Overall conclusion

- **Core lifecycle invariants hold:** failed project opens preserve the previous session; missing active project files invalidate the session explicitly; saved-file validation and stale hashes prevent blind overwrite; workflow saves are single-file atomic; verification/render runs allocate fresh run directories and read saved project files; render artifacts are constrained and authenticated.
- **Fix before release:** CD-01 and CD-02 should be remediated or explicitly accepted by product; CD-03 is a minor copy/visibility fix.
- **Residual risk is dominated by unexecuted UI/packaged runtime checks** (L-01, L-09, R-01 … R-14), not by untested backend invariants. The existing automated checks cover pure TypeScript logic and app/backend services, but not React DOM or a real browser/WebView2.
- **Checklist staleness:** `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` still marks GUI-05 as not implemented/provisional (L-10) although the Export Workspace and render service are implemented with tests. That is a documentation/QA reconciliation item, not a product defect; the checklist was intentionally left unchanged. Captured as a recommendation in Sections 9–11.

### Runtime status in this audit

- **Executed in this audit:** three targeted, read-only Python reproductions using temporary directories (no repository file changes): cross-project verification active-job behavior, Presentation sidecar+document partial save failure, and cross-project render read-model/conflict behavior. Exact outputs are recorded in Section 2 and Section 5.
- **Reused, not rerun:** documented prior results from AN-AUDIT, AN-REMEDIATION-01 and milestone reports (backend/frontend checks listed in Section 2). No full Python suite was rerun solely for completeness, per instruction.
- **Not executed:** browser/WebView2/desktop UI interactions and packaged Windows picker/playback checks; these are labelled Runtime-unverified and not marked as passed.

---

## 2. Audit Scope and Evidence Reviewed

### 2.1 In-scope phases and surfaces

| Phase | Surface / implementation |
|---|---|
| GUI-01 Application Shell | Bootstrap/auth shell, Dashboard, Create Project, workspace navigation/Overview, recent projects, native dialogs, project create/open/close, dirty-guard shell wiring, desktop shell lifecycle |
| GUI-02 Workflow Editor | Workflow document load, draft edits/validation, single-file atomic save, stale conflict/reload, revert/discard, dirty guard and `beforeunload` |
| GUI-03 Presentation Editor | Presentation read model, scene/settings/callout/branding edits, inline and sidecar branding persistence, font upload, validation, stale recovery, dirty guard and `beforeunload` |
| GUI-04 Verification Editor | Read-only verification report display, stale report gating, start/poll/reattach verification job, navigation/background behavior |
| GUI-05 Render & Export Studio | Preflight, start/poll/reattach render job, progress/stage facts, result/artifacts/audio/warnings/notes visibility, folder opening, stale run handling |

### 2.2 Dimension definitions used for this audit

- **A — Filesystem lifecycle:** project files/folders, recent-store persistence, sidecar/font references, run directories, manifests/reports/artifacts on disk, missing/deleted files, path containment and atomic writes.
- **B — Editing lifecycle:** load baseline → draft edits → validation → save/no-op → stale/conflict recovery → reload/revert → dirty tracking → persistence across reopen; saved-file-only promise for runs.
- **C — Render / run lifecycle:** verification and render job creation, job registry, polling/reattachment, progress/stage/read-model truthfulness, fresh run directories, terminal manifests, artifact availability, cancellation policy, job state across navigation/project switch/restart.
- **D — Application lifecycle:** startup/token/bootstrap, view/section transitions, project create/open/switch/close, focus/visibility rechecks, app-level dirty guards, `beforeunload`, desktop window close/shutdown, in-memory job lifetime.
- **E — State / feedback / usability consistency:** truthful labels/empty/error states, dirty/baseline consistency, cross-screen metadata refresh, job attribution to projects, warning/notice visibility, error copy, disabled/upcoming placeholders, dialog request feedback.

### 2.3 Files inspected

**Frontend (source, checks and build config):**

- `frontend/src/App.tsx`
- `frontend/src/api.ts`
- `frontend/src/types.ts`
- `frontend/src/dialogRequest.ts`
- `frontend/src/styles.css`
- `frontend/src/screens/Workspace.tsx`
- `frontend/src/screens/Dashboard.tsx`
- `frontend/src/screens/CreateProject.tsx`
- `frontend/src/screens/ConfirmDialog.tsx`
- `frontend/src/screens/WorkflowEditor.tsx`
- `frontend/src/screens/PresentationEditor.tsx`
- `frontend/src/screens/VerificationEditor.tsx`
- `frontend/src/screens/ExportWorkspace.tsx`
- `frontend/src/screens/EditorActionBar.tsx`
- `frontend/src/screens/editorChrome.ts`
- `frontend/src/screens/workflowDraft.ts`
- `frontend/src/screens/presentationDraft.ts`
- `frontend/src/screens/verificationPresentation.ts`
- `frontend/src/screens/exportPresentation.ts`
- `frontend/src/screens/dashboardFilter.ts`
- `frontend/src/screens/collectionScroll.ts`
- `frontend/src/screens/inspectorScroll.ts`
- `frontend/src/screens/useInspectorScroll.ts`
- `frontend/scripts/workflowDraft.checks.ts`
- `frontend/scripts/presentationDraft.checks.ts`
- `frontend/scripts/verificationPresentation.checks.ts`
- `frontend/scripts/exportPresentation.checks.ts`
- `frontend/scripts/layoutUtilities.checks.ts`
- `frontend/scripts/dialogRequests.checks.ts`
- `frontend/package.json`

**Backend (application/services/API/desktop):**

- `vouchreel/app/projects.py`
- `vouchreel/app/persistence.py`
- `vouchreel/app/verification.py`
- `vouchreel/app/jobs.py`
- `vouchreel/app/rendering.py`
- `vouchreel/app/api.py`
- `vouchreel/app/runtime.py`
- `vouchreel/app/desktop.py`
- `vouchreel/app/__main__.py`
- `vouchreel/app/workflow.py`
- `vouchreel/app/file_policy.py`
- `vouchreel/app/dialogs.py`

**Tests reviewed (function inventory for all app suites; relevant bodies and assertions read in detail):**

- `tests/test_app_api.py`
- `tests/test_app_projects.py`
- `tests/test_app_persistence.py`
- `tests/test_app_jobs.py`
- `tests/test_app_workflow.py`
- `tests/test_app_presentation.py`
- `tests/test_app_verification.py`
- `tests/test_app_render.py`
- `tests/test_app_dialogs.py`
- `tests/test_app_file_policy.py`

**Documentation and prior audit evidence reviewed:**

- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` (sections 1–3, 4–7, 10–14; limitations L-01 … L-12; severity guidance)
- `docs/milestones/GUI-03_Presentation_Editor_IMPLEMENTATION_REPORT.md`
- `docs/milestones/GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md`
- `docs/milestones/AN-06_GUI-01_PASS1_ACCEPTANCE_AUDIT.md`
- `docs/milestones/GUI05_RENDER_EXPORT_RECONNAISSANCE.md`
- `docs/AN_AUDIT_RECONNAISSANCE.md` (prior audio reconnaissance; untracked, preserved)
- `docs/architecture.md` (current audio planning documentation post-AN-REMEDIATION-01)

### 2.4 Evidence sources and test execution record

**Documented/reused results (not rerun in this audit):**

- AN-REMEDIATION-01 (documented prior verification): `npm run check:export-presentation` passed; all frontend check scripts passed; `npm run build` passed; `pytest tests/test_app_render.py tests/test_app_api.py -q` → **79 passed in 22.78s**; `git diff --check` passed.
- GUI-03 implementation report documented: `check:workflow-draft`, `check:presentation-draft`, `npm run build`, focused app/doctor tests **76 passed**, and full backend suite at that time **869 passed, 2 skipped**.
- AN-AUDIT documented **351 passing tests** across audio/render/narration/capture/CLI/app render suites and found no confirmed audio/mux defect; AN-REMEDIATION-01 addressed Export `OutputFacts` visibility and architecture wording.
- Frontend check scripts are pure TypeScript module checks; they do not mount React components or drive a browser (checklist L-01).

**Targeted runtime checks executed during this audit (read-only; temporary directories; no repo file edits):**

1. **Cross-project verification active-job reproduction** using `Application` with a blocking injected verification runner, temporary projects A and B:
   ```text
   current after switch: Project B
   active verification jobs visible via /api/jobs for Project B: 1 41714569-7159-4641-8a70-350172bf0088
   active job id equals A job: True
   GET verification for B available: False
   POST verification run on B: 409 verification_already_running
   A job terminal state: succeeded
   ```
2. **Presentation sidecar + document partial-save reproduction** using `ProjectService`, a temporary sidecar-branded project, and an in-process monkeypatch making only the project-document write raise:
   ```text
   after first branding write: sidecar accent = #112233
   project document sha unchanged: True
   branding sha changed: True
   second (document) write failed: RuntimeError simulated project document write failure
   sidecar still has saved branding: Renamed Studio
   workflow.yaml opening title still: Hello
   UI retry with original baseline sidecar hash: stale_document
   note: current session baseline sidecar sha differs from UI's retained doc: True
   ```
   The monkeypatch existed only in that Python process and wrote only to a temporary directory.
3. **Cross-project render read-model/conflict reproduction** using `Application` with a blocking injected render runner, temporary projects A and B:
   ```text
   B render activeJob while A render active: None
   B render available: False
   POST render run on B: 409 render_already_running
   [vouchreel] render run failed: RuntimeError
   A render job terminal state: failed
   ```
   The injected runner deliberately raised after the gate was released so the test job would terminate; the `RuntimeError` line is the test runner's intentional failure, not a product render defect. The read-model/conflict lines are the evidence for CD-03.

**Not executed:** no pytest suite rerun, no `npm` checks/build rerun, no browser/WebView2/desktop UI interaction, no screenshots/video requested. Runtime UI status is recorded as unverified where applicable.

### 2.5 Audit constraints honored

- No implementation changes, dependency additions, schema/API changes or refactoring.
- No source file modified; only this report added.
- No change to `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`.
- Prior AN-REMEDIATION-01 changes and untracked `docs/AN_AUDIT_RECONNAISSANCE.md` preserved.
- No commit or push.
- Accepted component-level milestone decisions were not reopened without concrete evidence; findings below are cross-GUI lifecycle issues with code and/or targeted-runtime evidence.

---

## 3. GUI-01–GUI-05 Coverage Matrix

### 3.1 Conventions

- **Existing coverage** names the automated tests/checks that exercise the dimension for that phase, or `None` where no direct automated coverage exists.
- **Evidence source** identifies the implementation modules/functions inspected and the test/document source.
- **Runtime verification status** distinguishes:
  - `Automated (documented prior pass; not rerun)` — existing backend/pure-TS evidence reused;
  - `Targeted script (this audit)` — one-off read-only reproduction;
  - `Runtime-unverified` — React/browser/packaged desktop behavior not executed;
  - `Manual pending` — explicitly pending in checklist/report.
- Existing coverage does not imply runtime UI verification. Per checklist L-01, frontend checks are pure TS and do not render React.

### 3.2 GUI-01 — Application Shell

| Dimension | Existing coverage | Evidence source | Coverage gap | Runtime verification status |
|---|---|---|---|---|
| **A** Filesystem lifecycle | `tests/test_app_projects.py`: create/open/preview/error, recent persistence/corruption/removal/write failure, stat-error session preservation, malformed YAML, selected parent, denied write rollback; `tests/test_app_api.py`: project endpoint lifecycle, current after external deletion, remove recent preserves files/session, font upload auth/open, static traversal; `tests/test_app_persistence.py` atomic create/update; `frontend/scripts/layoutUtilities.checks.ts` recent filters; `tests/test_app_dialogs.py` dialog outcomes | `App.tsx` bootstrap/openPath/showMissingProject/refreshCurrentProject; `Dashboard.tsx`; `CreateProject.tsx`; `projects.py` `_open_file`, `current`, `require_current`, `_remember`; `persistence.py`; `runtime.py`; `desktop.py`; checklist GUI01-QA-02/03/04/07 | No browser/React test for recent list render, Create Project preview UI, native picker in packaged app (L-09); no UI test of `showMissingProject` clearing dirty editor state; no packaged launch walkthrough | Backend/helper: automated documented prior pass; browser/desktop UI: runtime-unverified |
| **B** Editing lifecycle | Shell itself has no project-file editing except recent removal and project creation; creation validation/persistence and recent removal/write-failure covered (`test_app_projects.py`, `test_app_api.py`); App guard wiring is code-only covered by editor checks (not shell-specific) | `App.tsx` `guardNavigation`, `confirmLeave`, `cancelLeave`, dirty flags; `CreateProject.tsx`; `Dashboard.tsx` removeRecent; `projects.py` name validation/check_project_name | No React UI test for leave confirmation/cancel/confirm, recent removal feedback, or create-form transitions; guard coverage relies on editor dirty flags (L-04) | Backend/helper documented prior pass; UI runtime-unverified |
| **C** Render lifecycle | Not a run surface in GUI-01; app/server lifecycle covered by `test_app_api.py::test_lifecycle_start_and_shutdown`, token uniqueness, static bootstrap, `test_app_jobs.py` job model; desktop `run_desktop`/`on_closed` not directly tested | `runtime.py` `Application.start`/`shutdown`; `api.py` dispatch/auth/routes; `desktop.py` `on_closed`; `jobs.py` in-memory registry; `projects.py` single session | No desktop/WebView2 launch test; no test for shutdown during active background job; daemon workers are not joined/cancelled on shutdown (accepted limitation L-13/L-14); no browser boot-error/retry UI test | Server lifecycle tests documented prior pass; desktop/UI runtime-unverified |
| **D** Application lifecycle | `test_app_api.py` bootstrap/token/origin/host/auth/error shapes/static bootstrap, `test_current_after_external_deletion`; `test_app_projects.py` stat error does not clear session/malformed YAML not deletion; App focus/visibility recheck and closeProject reset code | `App.tsx` bootstrap, `openWorkspace`, `showMissingProject`, `openPath`, `closeProject`, focus/visibility effect; `projects.py` `current`/`_open_file`; `desktop.py`; checklist GUI01-QA-01/08, XGUI-QA-04 | Actual browser `beforeunload`/native window-close prompts not automated (L-01); focus/visibility missing-file UI path not browser-tested; `closeProject` failure behavior not UI-tested | Backend documented prior pass; desktop/UI runtime-unverified |
| **E** State / feedback / usability consistency | `layoutUtilities.checks.ts` recent search/availability filters; `dialogRequests.checks.ts` dialog outcome/gate; backend read-model tests for project/open errors; checklist L-08 notes stale disabled-section wording; Overview facts derive from project read model | `App.tsx` actionError/sidebar/project state; `Dashboard.tsx`; `CreateProject.tsx`; `Workspace.tsx` Overview/Upcoming copy; `api.ts` error normalization; checklist GUI01-QA-05/06 | No React render/interaction test for error banners, Overview refresh, disabled-section placeholders, boot retry; `openPath` failure from workspace sets dashboard view while retaining `project` state (manual review; see M-06/R-08); stale "Not available in GUI-1" copy accepted L-08 | Helpers/backend documented prior pass; UI runtime-unverified |

### 3.3 GUI-02 — Workflow Editor

| Dimension | Existing coverage | Evidence source | Coverage gap | Runtime verification status |
|---|---|---|---|---|
| **A** Filesystem lifecycle | `tests/test_app_workflow.py`: document read model/effective workflow, update preserves untouched fields, stale token rejection, no open project, invalid edits with field details, missing file, empty/null preservation; `tests/test_app_persistence.py`: atomic write, path/unknown-field preservation, invalid/update write failure; `tests/test_app_api.py::test_project_document_endpoints`; pure TS draft checks in `workflowDraft.checks.ts` | `WorkflowEditor.tsx` load/applyDocument/save; `projects.py` `current_document`/`update_document`; `persistence.py` `atomic_write_text`/`update_project_document`; `workflow.py`; `file_policy.py`; GUI-02.5 integration report | No browser UI test for save/reopen/persistence; UI load/error states not DOM-tested; no test for `reloadLatest` calling `api.open` on stale reload beyond backend paths | Backend/helper documented prior pass; UI runtime-unverified |
| **B** Editing lifecycle | `workflowDraft.checks.ts` (patch/no-op/revert/dirty/status/disabled reasons/inspector visibility); `test_app_workflow.py` stale/invalid/preserve tests; `test_app_persistence.py`; `test_app_presentation.py` shared update path; GUI-02.5 integration acceptance documented | `WorkflowEditor.tsx` `load`, `save`, `reloadLatest`, dirty effect, `beforeunload`; `workflowDraft.ts`; `EditorActionBar.tsx`; `editorChrome.ts`; `App.tsx` guard wiring | `beforeunload` and leave-confirm prompt not browser-automated; backend validation error mapping to UI fields not DOM-tested; manual UI walkthrough pending (L-01) | Pure checks/backend documented prior pass; UI runtime-unverified |
| **C** Render lifecycle | Workflow save is input to verification/render saved-file hashing; covered indirectly by `tests/test_app_verification.py::test_report_becomes_stale_after_project_edit`, `tests/test_app_render.py` saved-hash/staleness tests and `test_app_render.py::test_saved_file_hash_used_for_render_and_latest_staleness` | `WorkflowEditor.tsx` save calls `api.updateDocument`; `projects.py` `update_document`; verification/render services reload saved project; checklist GUI02-QA-06 / XGUI-QA-05 | No browser test confirming an unsaved Workflow draft is never picked up by verification/render; saved-file behavior is backend-tested, UI draft isolation is code-inspected only | Backend documented prior pass; UI integration runtime-unverified |
| **D** Application lifecycle | Dirty flag propagation `onDirtyChange` and `beforeunload` listener code; App guard handling workflowDirty; no dedicated UI automation | `WorkflowEditor.tsx` dirty effect + `beforeunload` (`267-268`); `App.tsx` `guardNavigation`/`confirmLeave`/`closeProject`; checklist GUI01-QA-08/XGUI-QA-04, L-04 | No React/browser test for navigation guard, project switch/close, tab reload or native window close while dirty; no test that cancel preserves edits | Runtime-unverified (manual checklist pending) |
| **E** State / feedback / usability consistency | `editorChrome.ts` status/disabled-reason helper covered by draft checks; `workflowDraft.checks.ts` validation/dirty/revert; GUI-02.5 integration report verified representative 11-step journey through API/compiled logic | `WorkflowEditor.tsx` saveFailure/backendIssues/summary/action bar; `editorChrome.ts`; `WorkflowEditor.tsx` sticky `EditorActionBar`; `styles.css`; checklist GUI02-QA-03/05/06 | Rendered validation links, save-failure banner, sticky action bar, scroll behavior and error copy not browser-tested; actual UX inspection manual pending | Helpers documented prior pass; UI runtime-unverified |

### 3.4 GUI-03 — Presentation Editor

| Dimension | Existing coverage | Evidence source | Coverage gap | Runtime verification status |
|---|---|---|---|---|
| **A** Filesystem lifecycle | `tests/test_app_presentation.py`: read model/scene edits persist, reorder preserves whole steps, project settings/CLI compatibility, sidecar reference preservation, sidecar editable without touching workflow.yaml, callout timing, validation rejection without writing, supported fonts, font upload copy/duplicate-safe naming/rejections, sidecar custom font relative reference; `tests/test_app_file_policy.py` sidecar/font containment/link/traversal; `tests/test_app_api.py` font upload endpoint; `presentationDraft.checks.ts`; GUI-03 report | `PresentationEditor.tsx` `load`/`save`/font chooser/remover; `projects.py` `update_branding`, `store_font_file`, `_branding_sidecar`; `persistence.py`; `file_policy.py`; `fonts.py`; `workflow.py` `brandingSource`; checklist GUI03-QA-06 | No combined sidecar+document partial-failure test (CD-01/M-02); no browser test of sidecar save/reload/font upload; native font picker packaged verification pending (L-09); font orphan behavior accepted L-07 | Backend/helper documented prior pass; partial-save targeted script (this audit); UI runtime-unverified |
| **B** Editing lifecycle | `presentationDraft.checks.ts` patch/no-op/revert/dirty/status/branding patch/font selection/contrast/absolute-path checks; `test_app_presentation.py` validation/stale rejection/no-write assertions; `test_app_api.py` upload→branding save through HTTP; GUI-03 report; GUI-02.5 shared save path | `PresentationEditor.tsx` draft/save/reload/stale-confirm; `presentationDraft.ts`; `EditorActionBar.tsx`; `editorChrome.ts`; `App.tsx` presentationDirty/beforeunload wiring | Combined two-write failure path uncovered (CD-01); browser dirty guard/stale modal/reload not automated; manual UI inspection pending per GUI-03 report; font UI flow no component test (M-09) | Pure checks/backend documented prior pass; CD-01 reproduced at service level; UI runtime-unverified |
| **C** Render lifecycle | Presentation values are persisted into project document and validated for CLI/engine compatibility (`test_app_presentation.py` settings persist/CLI load, callout timing, sidecar custom font relative ref); render/verification consume saved project file (backend tests) | `PresentationEditor.tsx` only writes project document/sidecar; `rendering.py`/`verification.py` read saved project; checklist GUI03-QA-08 / XGUI-QA-05 | No direct render from Presentation (by design); no browser test that unsaved presentation draft is excluded from a run; no rendered preview (L-06, intended) | Backend documented prior pass; UI integration runtime-unverified |
| **D** Application lifecycle | `beforeunload` listener in code (`344-352`); App `presentationDirty` guard wiring; GUI-03 report documents guard behavior; no dedicated UI automation | `PresentationEditor.tsx` dirty effect/`beforeunload`; `App.tsx` `guardNavigation`/ConfirmDialog/`closeProject`; Workspace section mount/unmount; checklist GUI01-QA-08/XGUI-QA-04 | No browser test for leave confirm/cancel/confirm, tab reload, project switch/close, native window close; manual UI acceptance pending | Runtime-unverified (manual pending) |
| **E** State / feedback / usability consistency | `presentationDraft.checks.ts` status/save-disabled/low-contrast warning/unsupported font/absolute path helpers; `test_app_presentation.py` validation errors; GUI-03 report describes preview/colour help/font selection; GUI-02.5 integration checks | `PresentationEditor.tsx` save failure/banner/branding preview/font field; `presentationDraft.ts`; `editorChrome.ts`; `styles.css`; checklist GUI03-QA-03/05/06/07/08 | Rendered live preview/contrast/font UI not browser-tested (manual pending); CD-01 produces misleading Save-failed state after partial sidecar persistence; actual sidecar/validation UI not manually verified in this audit | Helpers/backend documented prior pass; UI runtime-unverified |

### 3.5 GUI-04 — Verification Editor

| Dimension | Existing coverage | Evidence source | Coverage gap | Runtime verification status |
|---|---|---|---|---|
| **A** Filesystem lifecycle | `tests/test_app_verification.py`: requires open project, no report empty state, run produces fresh `output/verification/run-...` and read-back verbatim, stale report after edit, invalid report safe error, output-root link rejected for run/discovery, linked run discovery ignored; `tests/test_app_file_policy.py` containment; `test_app_api.py` safe error shapes; `test_app_jobs.py` job lifecycle | `verification.py` `latest`, `_find_latest`, `_read_report`, `_allocate_run_dir`; `VerificationEditor.tsx` load/empty/invalid states; `file_policy.py`; checklist GUI04-QA-01/04/07 and L-02/L-12 | Discovery intentionally limited to `output/verification/` and direct run subdirs (L-12); text-only evidence with no media viewer (L-02); no UI browser test for invalid/empty rendering or linked-dir handling; no cross-project active-job test (CD-02/M-03) | Backend tests documented prior pass; UI runtime-unverified |
| **B** Editing lifecycle | Read-only by design; `test_app_verification.py::test_run_produces_report_read_back_verbatim`, `test_report_becomes_stale_after_project_edit`, `test_verification_requires_open_project`; `verificationPresentation.checks.ts` `canNavigateToWorkflowStep` true/false/null/out-of-range and status helpers | `VerificationEditor.tsx` read-only report/technical details/stale banner; `verificationPresentation.ts`; `verification.py` only latest/start_run (no mutation route); checklist GUI04-QA-05/06 | No UI regression test asserting absence of override/edit controls; no browser test for stale banner/disabled workflow links; manual visual report review pending (L-11 no dedicated report) | Helper/backend documented prior pass; UI runtime-unverified |
| **C** Render lifecycle | `tests/test_app_verification.py`: job kind `verification`, `cancellable=False`, fresh run dirs, same-project concurrent refusal `verification_already_running`, safe failure without secret leak, run success report; `tests/test_app_jobs.py` lifecycle/progress/failure/cancel model; `verification.py` daemon worker; `VerificationEditor.tsx` 1.5 s polling/reattach | `verification.py` `start_run`/`_active_job`/`_execute`; `jobs.py`; `VerificationEditor.tsx` load/poll/startRun/banner; API `/api/jobs`, `/api/projects/verification*`; checklist GUI04-QA-08, L-03 | **CD-02:** `_active_job()` scans all jobs globally and `/api/jobs` has no project field; UI binds any active verification job to current project. No cross-project active-job test. No real browser verification run executed in this audit; no cancellation capability (L-03) | Backend same-project tests documented prior pass; **cross-project behavior reproduced by targeted script (this audit)**; real browser/UI runtime-unverified |
| **D** Application lifecycle | Reattachment via `load()` on mount + polling code; job remains in `JobManager` after section unmount; non-cancellable UI; no dedicated report (L-11) | `VerificationEditor.tsx` mount load/poll cleanup; `Workspace.tsx` unmounts section on navigation; `App.tsx` project switch; `jobs.py` in-memory registry; `desktop.py` shutdown; checklist GUI04-QA-08, L-03/L-11 | CD-02 cross-project state bleed; no React/browser test for navigating away/back, reload, or project switch while active; app restart/shutdown job loss not automated; L-11 documentation gap | Backend targeted cross-project script (this audit); UI lifecycle runtime-unverified |
| **E** State / feedback / usability consistency | `verificationPresentation.checks.ts`: five status labels/classes, overall/step/assertion message counts, stale/workflow-link gating; `test_app_verification.py` verbatim report/status; `test_app_api.py` safe errors; engine report tests referenced by checklist | `verificationPresentation.ts`; `VerificationEditor.tsx` summary/banners/technical rows; `verification.py` `_read_report`; `docs/architecture.md`; checklist GUI04-QA-02/03/04/07 | **CD-02:** wrong-project "Verification is running" banner and disabled Run; `verification_already_running` copy says "for this project". No rendered visual matrix/manual UI verification; text-only evidence L-02; stopped/unverified display not browser-tested | Helper/backend documented prior pass; CD-02 backend reproduced (this audit); UI runtime-unverified |

### 3.6 GUI-05 — Render & Export Studio

| Dimension | Existing coverage | Evidence source | Coverage gap | Runtime verification status |
|---|---|---|---|---|
| **A** Filesystem lifecycle | `tests/test_app_render.py`: fresh unique run dirs/non-overwrite, manifest/report atomic writes/write failure, failed/incomplete/malformed manifests, artifacts typed/range/HEAD/traversal/auth/symlink/streaming large file, open-folder injected/unknown/traversal/unsupported/failure/symlink, output-root link rejection/discovery ignore link, read-only preflight, saved-file hash/missing/unreadable changes; `tests/test_app_persistence.py` atomic writes; `exportPresentation.checks.ts` output facts/notices | `rendering.py` `latest`/`_find_latest`/manifest/artifact/preflight/run-dir helpers; `api.py` artifact route/range; `ExportWorkspace.tsx` load/artifact/open folder; `exportPresentation.ts`; `file_policy.py`; `docs/architecture.md`; checklist GUI05-QA-01/03/05; GUI05 recon | No real browser/FFmpeg run in this audit (tests use fake runners/monkeypatch); packaged WebView2 video playback unverified; actual Windows open-folder integration unmanual; no browser UI test for artifact views/load errors; real preflight environment UI manual pending | Backend/helper documented prior pass (including AN-REMEDIATION-01 79 app_render/api tests); real engine/packaged UI runtime-unverified |
| **B** Editing lifecycle | Export is read-only; no dirty state by design; saved-file hashing/staleness covered by `test_app_render.py` (`test_saved_document_hash_staleness_after_project_edit`, `test_second_attempt_hashes_updated_saved_document`, `test_saved_file_change_between_hash_and_execution_fails_safely`, `test_saved_file_change_during_render_fails_safely`, preflight uses saved project after external edit) | `ExportWorkspace.tsx` has no editor state/`onDirty`; `rendering.py` `_saved_project_hash`/start_run/latest; `App.tsx` dirty guard only Workflow/Presentation (L-04); checklist XGUI-QA-05 | No browser UI test confirming unsaved editor draft is excluded from a render; no Export dirty state expected (L-04); checklist GUI-05 still provisional (L-10 documentation staleness) | Backend documented prior pass; UI integration runtime-unverified |
| **C** Render lifecycle | `tests/test_app_render.py`: job kind render/cancellable false/no cancel route (`cancel` 404), fresh dirs, success/failed/validation outputs, stage/capture progress with partial/malformed events, active-job same-project conflict and reattach read model, progress cleanup/terminal, saved-file changes, preflight readiness/readonly/safe errors, artifacts, open folder; `tests/test_app_jobs.py`; AN-REMEDIATION-01 export presentation checks | `rendering.py` `latest` (project-scoped activeJob/progress) and `start_run`/`_active_job` (global refusal); `ExportWorkspace.tsx` polling `shouldPollRender` only while current `activeJob`; `exportPresentation.ts`; GUI05 recon §6.2 rules (line 450) and §8; checklist GUI05-QA-02/07 | No cross-project active-render test in suite (M-04); **CD-03** misleading conflict copy after cross-project refusal; no real engine run or packaged playback; no cancel (L-13); app close interrupts render leaving partial run dir (L-13) | Backend same-project tests documented prior pass; **cross-project read model/conflict reproduced by targeted script (this audit)**; real engine/UI runtime-unverified |
| **D** Application lifecycle | Export section mounts/unmounts via `Workspace.tsx`; polling stops on unmount and reattaches only when `latest.activeJob` belongs to current project (`rendering.py` `latest` scopes by `_active_projects` mapping); app guard excludes Export (L-04); GUI05 recon explicitly specifies active job for another project returns `activeJob: null` and global start conflict | `ExportWorkspace.tsx` effects load/cleanup; `rendering.py` `_active_projects`/`latest`; `App.tsx` guard/navigation/project switch; `Workspace.tsx`; `runtime.py` shutdown; `desktop.py` on_closed; GUI05 recon lines 450, 758, 909-915 | No browser test of navigation away/back, refresh within app, project switch UI, or app restart; no desktop shutdown test while render active; daemon job not joined/cancelled (L-13/L-14); CD-03 copy | Backend targeted script (this audit) confirms intended scoping; UI/desktop runtime-unverified |
| **E** State / feedback / usability consistency | `exportPresentation.checks.ts` preflight states/actions/progress/capture/stages/audio/output facts/warnings/notes/stale/artifact kinds/open-folder errors; AN-REMEDIATION-01 `.export-facts` responsive/audio/warnings/notes; `test_app_render.py` output facts optional/missing manifest incomplete/failed artifacts/no success facts; GUI05 recon acceptance criteria | `ExportWorkspace.tsx`; `exportPresentation.ts`; `outputFacts` AN-REMEDIATION-01 changes; `styles.css`; checklist GUI05-QA-01/04/05/06/07/08; GUI05 recon | **CD-03:** conflict copy attributes global render conflict to "this project" while current project's `activeJob` is null. No rendered UI checks/manual real run; packaged playback unverified; checklist GUI-05 status still provisional/not implemented (L-10) | Helper/backend documented prior pass + AN-REMEDIATION-01 checks; CD-03 copy reproduced via backend 409 + code inspection; UI runtime-unverified |

### 3.7 Shared scenarios to test once across screens

These scenarios cross screen boundaries and should be executed once as cross-GUI cases, not duplicated per screen:

| Shared scenario ID | Cross-GUI scenario | Screens / phases touched | Primary dimensions | Related findings |
|---|---|---|---|---|
| S-01 | Project switch while editor dirty and/or background job active: confirm guard behavior, fresh baselines, no draft bleed, no cross-project job attribution | Shell, Workflow, Presentation, Verification, Export | B, C, D, E | CD-02, CD-03, M-03, M-04, M-07, M-10, R-01, R-06 |
| S-02 | Unsaved-change guard across navigation, project create/open/close, tab reload and native window close (single editor dirty, both dirty, clean) | Shell, Workflow, Presentation (future editors) | B, D | M-01, M-06, L-04, R-01 |
| S-03 | Stale/conflict recovery: external edit to project/sidecar, then save in each editor; report/run stale banners after save | Workflow, Presentation, Verification, Export | A, B, E | CD-01, M-02, N-02, N-03, N-04, N-05 |
| S-04 | Post-save metadata refresh across Overview/header/Dashboard/Verification/render and fresh baselines on reopen | Shell, Workflow, Presentation, Verification, Export | B, D, E | M-10, R-12 |
| S-05 | Missing active project file detected on focus/visibility/refresh while an editor is dirty; project closed safely, no writes to deleted path, draft retention policy explicit | Shell, Workflow, Presentation | A, D, E | M-05, R-07, N-07 |
| S-06 | Background job navigate away/back/refresh and terminal updates; no cancel claim; project-scoped active job visibility | Verification, Export, Shell (all sections) | C, D, E | CD-02, CD-03, M-03, M-04, M-07, L-03, L-13, L-14, R-03, R-04, R-05, R-06 |
| S-07 | Native picker cancel/failure/success for folder, project/YAML and font; read-only path input | Dashboard/Create Project, Presentation | A, D, E | L-09, M-08, R-02 |
| S-08 | Backend/network failure and retry across boot/open/save/run/artifact/open-folder/preflight | Shell, Workflow, Presentation, Verification, Export | A, D, E | M-06, R-08 |
| S-09 | Honesty of empty/stale/error/success states and output facts (audio/warnings/notes, no fabricated metrics) | Shell Overview, Workflow, Presentation, Verification, Export | E | CD-01, CD-02, CD-03, N-08, R-11, R-14 |
| S-10 | Real packaged runtime smoke: WebView2 media playback, native window close/beforeunload, desktop shutdown during active job | Shell, Verification, Export, all editors | C, D, E | L-09, L-13, L-14, R-01, R-04, R-05, R-13 |

---

## 4. Findings Grouped by Audit Dimension

The register below groups every finding by its primary lifecycle dimension(s). Full details follow in Sections 5–9. Classification values use the required vocabulary: `Confirmed defect`, `Missing test coverage`, `Intended limitation`, `Runtime-unverified`, `No issue found`.

### 4.1 A — Filesystem lifecycle

- **Confirmed defect:** CD-01 (secondary dimension; two-file sidecar/document persistence partial failure).
- **Missing test coverage:** M-02 (combined save failure), M-05 (missing active project file during dirty editor UI state), M-08 (packaged native pickers/desktop runtime), M-09 (font UI flow), M-03/M-04 cross-project job files only insofar as they write to captured project/run directories.
- **Intended limitation:** L-07 (immediate font copy orphan), L-09 (native picker packaged verification), L-12 (verification report discovery scope), L-13 (partial render dir on app exit).
- **Runtime-unverified:** R-02 (native pickers), R-05 (shutdown/restart partial dirs), R-07 (missing project file UI path), R-11 (text-only verification evidence), R-13 (WebView2 media/artifact playback), R-14 (real preflight environment).
- **No issue found:** N-01 (shell/project filesystem lifecycle), N-02 (workflow atomic persistence), N-03 (presentation/font/sidecar single-file validation/persistence), N-04 (verification report discovery/invalid/link rejection), N-05 (render run/manifest/artifact filesystem lifecycle), N-07 (missing-file invalidation vs transient errors).

### 4.2 B — Editing lifecycle

- **Confirmed defect:** CD-01 (Presentation two-write save).
- **Missing test coverage:** M-01 (browser/React interaction tests for all editing/guard flows), M-02 (CD-01 coverage), M-05 (missing-file recovery with dirty draft), M-06 (shell transition failure recovery), M-07 (saved-file-only UI integration), M-09 (font upload/revert UI), M-10 (cross-screen metadata refresh/fresh baselines).
- **Intended limitation:** L-01 (pure TS checks only, no UI E2E), L-04 (guard scope only Workflow + Presentation), L-05 (workflow edits existing steps only), L-06 (no rendered presentation preview), L-07 (font orphan on revert), L-08 (stale disabled-section wording).
- **Runtime-unverified:** R-01 (dirty guard/beforeunload/native window close), R-08 (failure/retry UX), R-09 (presentation preview/font visuals), R-10 (responsive/sticky/scroll/keyboard behavior), R-12 (dashboard/create/overview UI).
- **No issue found:** N-02 (workflow editing/save/stale/preserve), N-03 (presentation editing/save/stale/preserve/font validation), N-06 (guard wiring + beforeunload listener registration), N-08 (output facts visibility after AN-REMEDIATION-01).

### 4.3 C — Render / run lifecycle

- **Confirmed defect:** CD-02 (cross-project verification job misattribution/blocking), CD-03 (render cross-project conflict copy; backend refusal intended).
- **Missing test coverage:** M-03 (cross-project verification active job), M-04 (cross-project render active job/UI copy), M-07 (UI job tracking vs saved-file source), M-08 (packaged real engine/desktop lifecycle).
- **Intended limitation:** L-02 (text-only verification evidence), L-03 (verification not cancellable/concurrent refusal), L-10 (checklist GUI-05 status stale; GUI-05 implemented in code), L-11 (no dedicated GUI-04 report), L-12 (verification discovery scope), L-13 (render non-cancellable/app exit partial dir), L-14 (in-memory jobs lost on shutdown/restart).
- **Runtime-unverified:** R-03 (real GUI verification), R-04 (real GUI render), R-05 (packaged shutdown/restart), R-06 (active job across project switch UI), R-13 (artifact/video playback), R-14 (real preflight UI).
- **No issue found:** N-04 (verification service/read model same-project lifecycle), N-05 (render service/read model/artifacts/preflight lifecycle), N-10 (job manager lifecycle, non-cancellable flags, no cancel route).

### 4.4 D — Application lifecycle

- **Confirmed defect:** CD-02 (verification job state leaks across project switch), CD-03 (render conflict copy after project switch).
- **Missing test coverage:** M-01 (interactive shell/editor lifecycle), M-04 (cross-project render), M-05 (missing project focus/visibility path), M-06 (open/close failure transitions), M-07 (navigation/reload job reattach), M-08 (packaged desktop/window close), M-10 (project switch baselines/metadata).
- **Intended limitation:** L-04 (dirty guard scope; Export read-only), L-09 (packaged desktop picker verification), L-10 (checklist GUI-05 staleness), L-13 (app exit interrupts render), L-14 (in-memory jobs/daemon workers not joined on shutdown).
- **Runtime-unverified:** R-01 (window/tab unload + native window close), R-05 (desktop start/close/restart during job), R-06 (project-switch UI state), R-07 (focus/visibility missing-file handling), R-08 (failure/retry transitions), R-12 (dashboard/create/overview navigation UI).
- **No issue found:** N-01 (bootstrap/auth/project lifecycle backend), N-06 (app-level guard wiring), N-07 (missing-file invalidation semantics/transactional open), N-09 (API security/error shapes), N-10 (dialog single-flight/outcome, job model).

### 4.5 E — State / feedback / usability consistency

- **Confirmed defect:** CD-01 (Save failed with persisted sidecar / stale baseline), CD-02 (wrong-project running banner/blocked Run/conflict copy), CD-03 (misleading cross-project render conflict copy).
- **Missing test coverage:** M-01 (rendered UI states), M-05 (missing-file UI feedback), M-06 (failure/error feedback), M-07 (run feedback/saved-file honesty UI), M-09 (font upload feedback), M-10 (cross-screen metadata refresh).
- **Intended limitation:** L-02 (verification text-only evidence), L-06 (no rendered preview; CSS branding preview only), L-08 (stale disabled-section copy), L-11 (no GUI-04 report); L-10 documentation staleness noted separately under N/QA updates.
- **Runtime-unverified:** R-06 (job attribution copy/state), R-07 (missing-file feedback), R-08 (failure/retry UX), R-09 (presentation preview/font visuals), R-10 (layout/accessibility/manual visual), R-11 (verification visual matrix/text-only evidence), R-12 (dashboard/create/overview UI), R-14 (preflight UI states).
- **No issue found:** N-08 (Export OutputFacts audio/warnings/notes/responsive CSS checks/tests), N-09 (safe user-facing API errors/no secret leakage), N-10 (honest job/cancel/dialog states).

---

## 5. Confirmed Defects with Severity

Severity rubric used in this audit:

- **P0:** catastrophic — data loss/corruption, security/privacy breach, fabricated acceptance result, app unusable for core journey.
- **P1:** high — core journey broken or materially misleading with realistic trigger; release blocker.
- **P2:** moderate — real defect with a workaround or narrow/edge trigger; should be fixed in next remediation cycle.
- **P3:** minor — copy/feedback/polish defect with a workable path.

### CD-01 — Presentation sidecar + project-document save is not atomic; partial failure persists sidecar while UI reports failure and keeps stale baseline

- **Classification:** Confirmed defect
- **Severity:** **P2**
- **GUI phase / screen:** GUI-03 Presentation Editor (Branding sidecar + presentation fields save)
- **Dimension(s):** B Editing lifecycle (primary), A Filesystem lifecycle, E State/feedback consistency
- **Relevant modules / functions:**
  - `frontend/src/screens/PresentationEditor.tsx` `save` (lines 459–522): builds `patch` and `brandingPatch`; if sidecar and branding changed calls `api.updateBranding(...)` first (482–488), then if document fields changed calls `api.updateDocument(...)` (489–492); only after both succeed does it `setDoc`/`setDraft`/`setBaseline` and call `onSaved` (493–504); `catch` records `saveFailure` and leaves old `doc`/baseline (505–511).
  - `frontend/src/api.ts` `updateBranding` and `updateDocument` (separate HTTP endpoints).
  - `vouchreel/app/projects.py` `update_branding` (407–481; validates, atomically writes sidecar, reloads session, returns refreshed read model with new `brandingSource.sha256`), `update_document` (348–372; validates expected project hash, writes project document, reloads session).
  - `vouchreel/app/api.py` routes `POST /api/projects/branding` and `POST /api/projects/update`.
  - `vouchreel/app/persistence.py` `atomic_write_text`/`update_project_document` (per-file atomicity only).
- **Existing automated tests:**
  - `tests/test_app_presentation.py::test_sidecar_branding_is_editable_without_touching_project_yaml` covers sidecar update success, no-op rewrite avoidance, invalid branding rejection, stale sidecar hash rejection, CLI compatibility.
  - `tests/test_app_presentation.py::test_sidecar_branding_reference_is_preserved`, `::test_sidecar_custom_font_reference_stays_relative_and_preserves_fields` cover sidecar/font preservation.
  - `frontend/scripts/presentationDraft.checks.ts` covers pure patch serialization/no-op/branding patch helpers, not the two-network-call sequence.
  - **Gap:** no test covers a combined sidecar + document save where the first request succeeds and the second fails; no UI test of the resulting state. Recorded as M-02.
- **Manual / runtime evidence:**
  - Code inspection above shows the two sequential awaits and that `doc` is not updated from `brandingResult.document` until after the second write succeeds.
  - Targeted one-off Python reproduction (temporary sidecar-branded project; in-process monkeypatch made only `update_document`'s write raise) produced:
    ```text
    after first branding write: sidecar accent = #112233
    project document sha unchanged: True
    branding sha changed: True
    second (document) write failed: RuntimeError simulated project document write failure
    sidecar still has saved branding: Renamed Studio
    workflow.yaml opening title still: Hello
    UI retry with original baseline sidecar hash: stale_document
    note: current session baseline sidecar sha differs from UI's retained doc: True
    ```
  - This confirms the server-side partial persistence and the stale retry condition that follows from the frontend's remaining old `doc.brandingSource.sha256`. Browser UI itself was not executed.
- **Reproduction steps (confirmed defect):**
  1. Open a project whose `workflow.yaml` references a sidecar branding file (for example `branding: branding.yaml`) in GUI-03 Presentation Editor.
  2. Change a branding field (for example accent/name) and also change a project-document field (for example opening title or a scene field).
  3. Click **Save changes**. While the two save calls are in flight, cause the second write (`POST /api/projects/update`) to fail (realistic examples: a concurrent external project-file change making the project hash stale between calls, a transient disk/permission error, or a backend validation drift rejection).
  4. Observe: UI shows Save failed and retains the old dirty baseline, but `branding.yaml` already contains the new branding values.
  5. Click **Save changes** again without reloading: the frontend still sends the original `doc.brandingSource.sha256` to `updateBranding`, so the server rejects with `stale_document` ("The project document changed on disk since this screen loaded it"). Choosing **Reload latest document** discards the unsaved project-document edits while the branding edits remain persisted.
- **User impact:**
  - User sees a failure message while part of the edits were actually saved; the two files are out of sync with the editor baseline.
  - Retrying does not recover; the only path is a confirmed reload that discards unsaved scene/document edits.
  - Any subsequent verification/render uses the persisted sidecar branding even though the UI reported the save failed, causing surprise/confusion.
  - No project corruption or security issue; failure window is the interval between the two successful requests and requires the second request to fail.
- **Recommended action:**
  - Preferred: provide one server-side coordinated save endpoint/transaction for sidecar branding + project-document patch (or a server-side compensating rollback if the second write fails) so a combined save is all-or-nothing, with a clear returned read model/baseline.
  - Minimal frontend mitigation if the API cannot change now: on partial failure, update local baseline/read model from the successful first response (or refetch document from server) and clearly report that branding was saved but document edits failed, so retry is not rejected as stale and reload is not required to retry only the remaining changes.
  - Add backend/API tests for first-succeeds/second-fails and frontend/integration coverage for retry/reconcile behavior (see M-02).
  - No change made in this audit.

### CD-02 — Cross-project verification active job is not project-scoped; previous project's job is shown as running and blocks the current project

- **Classification:** Confirmed defect
- **Severity:** **P2**
- **GUI phase / screen:** GUI-04 Verification Editor + GUI-01 project switch (also affects GUI-01 workspace navigation)
- **Dimension(s):** C Render/run lifecycle (primary), D Application lifecycle, E State/feedback consistency
- **Relevant modules / functions:**
  - `vouchreel/app/verification.py` `start_run` (190–211): checks `self._active_job()` globally and raises `verification_already_running`; creates a daemon worker for current project.
  - `vouchreel/app/verification.py` `_active_job` (213–217): scans all jobs via `self._jobs.list()` for kind `verification` in non-terminal state; no project path/job→project association.
  - `vouchreel/app/jobs.py` `Job` dataclass / `JobManager`: job records have no project identifier; jobs are application-global in memory.
  - `vouchreel/app/api.py` `GET /api/jobs` (lines 238–240): returns all jobs with no project filter; `GET /api/projects/verification` (`latest`) is project-scoped to the current session.
  - `frontend/src/screens/VerificationEditor.tsx` `load` (99–116): fetches `api.verification()` and `api.jobs()` together and selects the first `kind === "verification"` job in `pending`/`running` without any project check; polling effect (123–157) polls that job and on terminal calls `load()` for the current project; `startRun` (159–171) maps `verification_already_running` to "A verification run is already in progress for this project."; button/banner (190–225) disable Run and show "Verification is running" for the tracked job.
  - Compare intended pattern in `vouchreel/app/rendering.py` `latest` (1092–1146) which scopes `activeJob` with `_active_projects[active.id] == session.path`, and `docs/milestones/GUI05_RENDER_EXPORT_RECONNAISSANCE.md` line 450.
- **Existing automated tests:**
  - `tests/test_app_verification.py::test_concurrent_run_is_refused_and_failure_is_safe` covers same-project second run refusal and safe failure message.
  - `tests/test_app_verification.py::test_run_produces_report_read_back_verbatim`, `::test_no_report_yet_is_available_false`, `::test_report_becomes_stale_after_project_edit`, `::test_invalid_report_file_is_reported_not_served` cover report lifecycle/staleness/invalid reports.
  - `tests/test_app_jobs.py` covers global job registry lifecycle; no project association.
  - **Gap:** no test starts a verification on project A, switches to project B, and checks active-job visibility/conflict behavior or UI state. Recorded as M-03.
- **Manual / runtime evidence:**
  - Targeted one-off Python reproduction with `Application`, blocking verification runner, temporary projects A then B via `/api/projects/create` (which switches the active session):
    ```text
    current after switch: Project B
    active verification jobs visible via /api/jobs for Project B: 1 41714569-7159-4641-8a70-350172bf0088
    active job id equals A job: True
    GET verification for B available: False
    POST verification run on B: 409 verification_already_running
    A job terminal state: succeeded
    ```
  - Frontend code inspection confirms B's Verification mount (`api.verification()` + `api.jobs()` then `.find(...)`) will set `runningJob` to A's job, show the running banner, disable Run, and poll A's job until terminal; on completion it reloads B's verification data.
- **Reproduction steps (confirmed defect):**
  1. Open project A, go to **Verification**, and start a verification run (use a long/browser run or injected slow runner).
  2. Before it finishes, switch to project B via Dashboard/Open project/Create project.
  3. Open project B's **Verification** section while A's job is still active.
  4. Observe: the UI shows "Verification is running" and the running job's message (A's job), disables **Run verification**, and offers no indication it belongs to project A.
  5. Attempt to start verification on B (if raced via UI/API): backend returns 409 `verification_already_running`; UI copy says "A verification run is already in progress for this project."
  6. When A's job succeeds, A's report is written under project A's `output/verification/`; B's report area remains its own (empty or prior report) after the banner clears.
- **User impact:**
  - User on project B is blocked from running verification until a job belonging to another project completes (could be minutes on a long browser run), with no cancel capability (L-03).
  - The running banner and disabled button misattribute A's job to B, violating cross-screen state truthfulness and potentially causing the user to believe B is being verified.
  - Once the job terminates, B's report state resolves correctly; no project file corruption or data loss, and A's job continues safely in the background (project/run path captured).
- **Recommended action:**
  - Mirror the RenderService model: associate each verification job with its captured project path (e.g., a `_active_projects` map or job metadata), expose project-scoped `activeJob` (and progress if applicable) in `GET /api/projects/verification` read model (`latest()`), returning `null` when the active job belongs to another project.
  - Change `VerificationEditor` to bind its running banner/polling/disabled state from the project-scoped read model (or otherwise filter jobs by project), not the global `/api/jobs` list.
  - Decide policy for starting verification on B while A runs. If global single-run refusal is retained (like render), make the UI/copy explicit that another project's verification is running and preserve per-project active-job visibility; alternatively allow parallel per-project runs if product intends isolation. In either case, do not say "for this project" when the job belongs to another project.
  - Add targeted service/API tests (A active, switch to B, B read model does not misattribute; conflict code/copy) and UI/manual coverage (M-03, S-01/S-06).
  - No change made in this audit.

### CD-03 — Cross-project render conflict is reported as "for this project" although the current project has no active job

- **Classification:** Confirmed defect
- **Severity:** **P3**
- **GUI phase / screen:** GUI-05 Export Workspace + GUI-01 project switch
- **Dimension(s):** E State/feedback consistency (primary), D Application lifecycle, C Render/run lifecycle (copy only; backend refusal is intended)
- **Relevant modules / functions:**
  - `vouchreel/app/rendering.py` `latest` (1092–1146): intentionally scopes `activeJob`/`progress` to the current session path (`_active_projects.get(active.id) == session.path`); returns `activeJob: null` when another project's render is active.
  - `vouchreel/app/rendering.py` `start_run` (1266–1322): global `_active_job()` check (1324–1328) refuses any start with `render_already_running`; this global single-active-render policy is explicitly specified in `docs/milestones/GUI05_RENDER_EXPORT_RECONNAISSANCE.md` line 450 and risk table line 758.
  - `frontend/src/screens/ExportWorkspace.tsx` `startRender` (139–171): uses scoped `latest.activeJob`; action enabled when current project has no active job and preflight is ready; maps error through `renderStartErrorMessage`.
  - `frontend/src/screens/exportPresentation.ts` `renderStartErrorMessage` (181–195): maps `render_already_running` to `"A render is already in progress for this project."`; `shouldPollRender` (139–145) only polls current project's `activeJob`.
- **Existing automated tests:**
  - `tests/test_app_render.py::test_concurrent_render_is_refused_and_active_job_is_reported` covers same-project activeJob reporting, refusal, no cancel route, and terminal cleanup.
  - `tests/test_app_render.py` read-model/start tests cover no-project/start conflict behavior but no test for a render active in project A while current session is project B.
  - `frontend/scripts/exportPresentation.checks.ts` covers `shouldPollRender`, `renderStartErrorMessage` mapping for `render_already_running` (expects the current "for this project" string), preflight/action states; it does not model cross-project origin.
  - **Gap:** no cross-project render active-job test or copy assertion. Recorded as M-04.
- **Manual / runtime evidence:**
  - Targeted one-off Python reproduction with `Application`, blocking render runner, create project A, start render A, then create/switch to project B:
    ```text
    B render activeJob while A render active: None
    B render available: False
    POST render run on B: 409 render_already_running
    [vouchreel] render run failed: RuntimeError
    A render job terminal state: failed
    ```
    (The runner intentionally raised after the test gate was released; the read-model `activeJob: None` and `409 render_already_running` are the evidence.)
  - Frontend code inspection shows B's Export Workspace therefore renders with `activeJob === null`, polling off and **Render walkthrough** enabled when preflight is ready; clicking it reaches `startRender` and displays the mapped message claiming a render is in progress for B, even though B has no active job.
  - This matches the audit requirement in GUI05 recon §10.6 step 5 ("Start with an active job present for another project (after switching) and refresh"; expected "active job for another project is not misattributed to the open project") in the read model, but the conflict copy still misattributes ownership.
- **Reproduction steps (confirmed defect):**
  1. Open project A and start a render with a slow/long run (or blocking injected runner).
  2. Switch to project B while A's render is active.
  3. Open B's **Export Workspace** (preflight must be ready, or click Recheck). Observe B shows no active render/progress (intended scoping).
  4. Click **Render walkthrough** on B. Backend returns 409 `render_already_running`; UI alert says "A render is already in progress for this project." even though the active render belongs to project A.
  5. Return to project A's Export Workspace while A's render is still active: A's read model reports activeJob/progress and disables Render (intended reattach).
- **User impact:**
  - Misleading error copy: user may believe project B is already rendering or that a stale/hidden job is attached to B, and cannot tell the conflict is caused by another project's render.
  - Work is blocked until A's render finishes (intended global single-render policy) with no cancel option (L-13) and no indication to wait for another project's job.
  - No data corruption; the button remains enabled so every click repeats the same misleading error until A completes.
- **Recommended action:**
  - Keep the documented global single-active-render policy unless product decides otherwise.
  - Fix the feedback: use neutral/accurate copy such as "Another render is already in progress. Wait for it to finish before starting a new render." (or expose that another project's render is active via explicitly labelled read model if desired without misattributing activeJob/progress to the open project).
  - Update `exportPresentation.checks.ts` expectations and add cross-project render test/UI checklist case (M-04, GUI05-QA-06 step 5 / S-01/S-06).
  - No change made in this audit.

---

## 6. Missing Test Coverage (Not Promoted to Confirmed Defects)

Missing test coverage findings record verification gaps, not proven product defects. Severity below is **risk severity if unaddressed**, not a defect severity.

### M-01 — No browser/React integration or E2E tests for cross-GUI interactive lifecycle

- **Classification:** Missing test coverage
- **Severity (risk):** P2
- **GUI phase / screen:** GUI-01–GUI-05 (App shell, Dashboard/Create, Workflow, Presentation, Verification, Export)
- **Dimension(s):** B, D, E (especially)
- **Relevant modules / functions:** `frontend/src/App.tsx` (`guardNavigation`, `confirmLeave`, `showMissingProject`, `openPath`, `closeProject`, section navigation), `frontend/src/screens/*` React components and effects, `EditorActionBar`, `ConfirmDialog`, `Workspace.tsx`.
- **Existing automated tests:** Pure TS checks only: `workflowDraft.checks.ts`, `presentationDraft.checks.ts`, `verificationPresentation.checks.ts`, `exportPresentation.checks.ts`, `layoutUtilities.checks.ts`, `dialogRequests.checks.ts`. No test mounts React or drives a browser (checklist L-01). Backend API/service tests cover server side.
- **Manual / runtime evidence:** None executed in this audit (per instruction no routine screenshots/video; no browser/desktop run). Package has no Playwright/Vitest/React Testing Library dependency in `frontend/package.json`.
- **Reproduction steps:** Not applicable (coverage gap). Scenario to automate/execute: dirty editor navigation/project-switch/close/unload prompts; API error states; background job UI lifecycle; missing-file focus handler.
- **User impact:** Regressions in interactive guards, error feedback, polling, or view transitions could ship undetected even while pure helpers/backend tests pass.
- **Recommended action:** Execute the manual checklist cases with recorded evidence before release and add a lightweight browser/component test layer (no new dependencies assumed in this audit; decide tooling separately) covering at least S-01/S-02/S-05/S-06/S-08/S-09. Add to QA plan Section 10.

### M-02 — Combined Presentation sidecar branding + project document partial failure is untested

- **Classification:** Missing test coverage
- **Severity (risk):** P2 (linked to confirmed defect CD-01)
- **GUI phase / screen:** GUI-03 Presentation Editor + `POST /api/projects/branding` / `POST /api/projects/update`
- **Dimension(s):** B Editing lifecycle, A Filesystem lifecycle
- **Relevant modules / functions:** `PresentationEditor.tsx` `save`; `projects.py` `update_branding`, `update_document`; `api.ts` `updateBranding`/`updateDocument`; `presentationDraft.ts` serializers.
- **Existing automated tests:** `test_app_presentation.py` covers each endpoint independently (including sidecar invalid/stale/no-op) and `presentationDraft.checks.ts` covers serializers, but no test exercises `update_branding` success followed by `update_document` failure or the resulting UI retry/reconcile state.
- **Manual / runtime evidence:** Targeted one-off service reproduction in this audit confirmed partial persistence and stale retry; no automated test exists to prevent/verify behavior.
- **Reproduction steps:** Not applicable (no defect promotion by itself); test scenario: sidecar project, change branding + document field, force second write failure, assert expected atomicity or reconciliation and retry behavior.
- **User impact:** CD-01's inconsistent persisted state could recur or regress silently unless covered.
- **Recommended action:** Add backend/API test for two-write failure semantics after remediation and a frontend/integration test for baseline reconciliation/error copy; include in S-03.

### M-03 — No cross-project active verification job test or project-scoped active-job read-model test

- **Classification:** Missing test coverage
- **Severity (risk):** P2 (linked to confirmed defect CD-02)
- **GUI phase / screen:** GUI-04 Verification Editor + project switch/ **Verification**
- **Dimension(s):** C Render/run lifecycle, D Application lifecycle
- **Relevant modules / functions:** `verification.py` `start_run`, `_active_job`, `latest`; `jobs.py` `JobManager`/`Job`; `VerificationEditor.tsx` `load`/poll/startRun; `api.py` `/api/jobs` + `/api/projects/verification*`.
- **Existing automated tests:** `test_app_verification.py::test_concurrent_run_is_refused_and_failure_is_safe` covers same-project concurrent refusal; `test_app_jobs.py` covers job model; no test switches projects while a verification job is active, checks active-job attribution, or verifies resulting UI state.
- **Manual / runtime evidence:** Targeted one-off script in this audit verified cross-project `/api/jobs` visibility and 409 refusal; no browser UI execution.
- **Reproduction steps:** Not applicable (coverage gap); scenario: start A verification with slow runner, create/open B, inspect B's read model/jobs and UI/should-not-show-A-banner; after fix assert agreement.
- **User impact:** Cross-project job state misattribution and blocking (CD-02) would not be caught by tests.
- **Recommended action:** Add test(s) for project A active verification while B is open (read model active job handling, start conflict policy, no misattribution after fix), plus UI/manual scenario if frontend test layer added.

### M-04 — No cross-project active render read-model/UI test

- **Classification:** Missing test coverage
- **Severity (risk):** P3 (linked to CD-03; backend scoping intended)
- **GUI phase / screen:** GUI-05 Export Workspace + project switch
- **Dimension(s):** C Render/run lifecycle, D Application lifecycle, E State/feedback
- **Relevant modules / functions:** `rendering.py` `latest`, `start_run`, `_active_job`; `ExportWorkspace.tsx` `loadLatest`/`startRender`; `exportPresentation.ts` `renderStartErrorMessage`, `shouldPollRender`.
- **Existing automated tests:** `test_app_render.py::test_concurrent_render_is_refused_and_active_job_is_reported` covers same-project active job; `exportPresentation.checks.ts` covers same-project polling/error mapping; no test asserts project B returns `activeJob: null` while A renders, no active-render UI state after switch, or accurate cross-project conflict copy.
- **Manual / runtime evidence:** Targeted one-off script in this audit confirmed `activeJob: null` on B and 409 `render_already_running`; no browser UI execution.
- **Reproduction steps:** Not applicable (coverage gap); scenario: A slow render, switch B, assert B read model null/available false, start conflict, expected copy; switch back A reattaches.
- **User impact:** Cross-project conflict copy/visibility (CD-03) can regress and the recon's planned cross-project scenario remains unverified in automation.
- **Recommended action:** Add backend test for cross-project render active-job read model/refusal and verify `renderStartErrorMessage` expected wording in `exportPresentation.checks.ts`; add GUI05-QA-06 step 5 execution to manual checklist.

### M-05 — Missing active project file during a dirty editor is not covered at UI/application level

- **Classification:** Missing test coverage
- **Severity (risk):** P2
- **GUI phase / screen:** GUI-01 shell lifecycle + GUI-02 Workflow Editor / GUI-03 Presentation Editor
- **Dimension(s):** A Filesystem lifecycle, D Application lifecycle, E State/feedback
- **Relevant modules / functions:** `App.tsx` focus/visibility effect (88–111), `showMissingProject` (77–86), `refreshCurrentProject` (113–121); `projects.py` `current` (296–310), `require_current` (312–320), `_open_file` (270–289); backend API `GET /api/projects/current`; editor dirty state/unmount.
- **Existing automated tests:** `tests/test_app_api.py::test_current_after_external_deletion` verifies API returns `missingPath` and closes session after external deletion; `tests/test_app_projects.py::test_stat_error_does_not_clear_session`, `::test_malformed_yaml_is_not_deletion` verify safe handling; no UI test drives focus/visibility with a dirty editor or validates the resulting project/draft state and feedback.
- **Manual / runtime evidence:** Source inspection shows `showMissingProject` clears `project`, `workflowDirty`, `presentationDirty`, navigation confirmation state and switches to dashboard with an explanatory error, without showing the leave-confirm dialog; backend has already invalidated the session on missing file. Browser focus/visibility behavior not executed.
- **Reproduction steps:** Not applicable (coverage gap; behavior code-inspected). Checklist scenario: open project, make unsaved Workflow/Presentation edits, delete/rename its `workflow.yaml` externally, refocus app/window; observe error/close and decide expected draft retention policy.
- **User impact:** If the UX is judged insufficient (immediate closure loses unsaved draft without confirmation), or if race/error handling regresses, users could lose edits without a verified/tested policy.
- **Recommended action:** Execute and record this manual/runtime scenario (R-07); add a test/checklist decision covering focus/visibility/refresh missing-file behavior while dirty, including whether draft preservation/copy opportunity is required before closing. Backend invalidation itself is correct and needs no change (N-07).

### M-06 — Shell transition failure/recovery states have backend tests but no UI/component coverage

- **Classification:** Missing test coverage
- **Severity (risk):** P3
- **GUI phase / screen:** GUI-01 shell (openPath, closeProject, Dashboard/Create/Workspace transitions)
- **Dimension(s):** B Editing lifecycle, D Application lifecycle, E State/feedback
- **Relevant modules / functions:** `App.tsx` `openPath` (185–201), `closeProject` (230–243), `goDashboard`, `navigateSection`, `handleCreated`, `pickProject`; `Dashboard.tsx` actionError; `CreateProject.tsx`; `api.ts` error normalization.
- **Existing automated tests:** Backend `test_app_projects.py::test_open_project_errors_are_structured`, `test_app_api.py` lifecycle/error-shape/dialog tests; pure helper `layoutUtilities.checks.ts` recent filters, `dialogRequests.checks.ts` single-flight/outcome reducer. No test renders/executes App transitions or checks UI state after failed open/close.
- **Manual / runtime evidence:** Source inspection: on `openPath` failure from workspace, App sets `actionError` and switches view to dashboard if currently workspace, but does not clear `project` state (sidebar active project remains visible; backend preserves previous session because `_open_file` validates before assignment). `closeProject` resets local project/view in `finally` even if `api.close()` rejects. These may be acceptable behaviors, but neither is runtime UI-verified or covered.
- **Reproduction steps:** Not applicable (coverage gap); scenario: open project A, attempt to open invalid/missing project path from dashboard, observe error/state; simulate `/api/projects/close` failure and observe UI/backend reconciliation; verify dashboard actionError placement/dismiss/retry.
- **User impact:** Confusing shell state or stale sidebar/error placement could go unnoticed; backend safety is intact.
- **Recommended action:** Add UI-tested or manual checklist coverage for failed open/close transitions (S-08), explicitly decide whether `project` state should remain when open fails; record outcomes.

### M-07 — No frontend integration test that unsaved drafts are excluded from runs and background-job UI tracking survives navigation/refresh

- **Classification:** Missing test coverage
- **Severity (risk):** P2
- **GUI phase / screen:** GUI-02/GUI-03 editors + GUI-04 Verification + GUI-05 Export (shared lifecycle)
- **Dimension(s):** B Editing lifecycle, C Render/run lifecycle, D Application lifecycle
- **Relevant modules / functions:** `WorkflowEditor.tsx`/`PresentationEditor.tsx` dirty/draft state; `VerificationEditor.tsx` mount load/poll cleanup/terminal reload; `ExportWorkspace.tsx` mount load/poll cleanup/re-attach from `latest.activeJob`; `projects.py`/`verification.py`/`rendering.py` saved-file loading/hash; `Workspace.tsx` section mount/unmount.
- **Existing automated tests:** Backend tests confirm verification/render reload saved project files and detect stale hashes after edits (`test_app_verification.py::test_report_becomes_stale_after_project_edit`; `test_app_render.py` saved-file hash/staleness/change tests). Pure TS checks cover job/poll predicate helpers (`shouldPollRender`) and link gating. No browser/component test verifies the React editors' draft state does not affect run endpoints, or that unmounting/navigating/returning actually stops and restarts polling/presents correct banners.
- **Manual / runtime evidence:** Source inspection confirms run endpoints only read saved files and editors never send drafts to run endpoints; section components unmount on navigation and effects clean up timers. Actual navigation/refresh behavior not executed in this audit.
- **Reproduction steps:** Not applicable (coverage gap); scenarios S-01/S-06/S-09 in Section 3.7.
- **User impact:** A regression in UI polling, stale-file messaging, or unsaved-draft isolation could mislead users even though backend invariants hold.
- **Recommended action:** Add UI integration/manual verification for unsaved-draft exclusion and job polling/reattach across navigation; include in checklist cases XGUI-QA-05, GUI04-QA-08, GUI05-QA-07.

### M-08 — No packaged Windows/desktop smoke coverage for native pickers, WebView2 playback, window close and shutdown during jobs

- **Classification:** Missing test coverage
- **Severity (risk):** P2
- **GUI phase / screen:** GUI-01 desktop shell + GUI-03 custom font picker + GUI-05 video preview/open folder
- **Dimension(s):** A Filesystem lifecycle, C Render/run lifecycle, D Application lifecycle
- **Relevant modules / functions:** `desktop.py` `run_desktop`, `WinFormsUiDispatcher`, `on_closed`; `dialogs.py` provider fallback/winforms dispatcher; `projects.py` `store_font_file`; `ExportWorkspace.tsx` video/blob preview; `rendering.py` open-folder; `api.py` artifact streaming; `runtime.py` shutdown.
- **Existing automated tests:** `tests/test_app_dialogs.py` unit-tests outcome reducer/service, tk/winforms dispatcher logic/filter; `test_app_file_policy.py` and API tests cover validation/path policy; `test_app_render.py` covers artifact Range/streaming/open-folder with injected opener; `test_app_api.py` lifecycle start/shutdown. No packaged app automation or WebView2 integration test exists.
- **Manual / runtime evidence:** None executed in this audit; checklist L-09 explicitly requires packaged Windows picker verification; GUI-03 report notes direct Python dev launch picker behavior unverified; GUI05 recon flags WebView2 H.264/AAC/blob playback as a risk needing real playback verification.
- **Reproduction steps:** Not applicable (coverage gap); scenarios S-07/S-10.
- **User impact:** Native picker failures, video playback codec issues, open-folder problems or window-close/shutdown behavior could fail only in the packaged app despite unit tests.
- **Recommended action:** Execute packaged Windows smoke checklist and record results; consider a minimal packaged smoke script later; no code change from this audit.

### M-09 — Font upload immediate-copy/revert UI flow has backend validation tests but no UI/component coverage

- **Classification:** Missing test coverage
- **Severity (risk):** P3
- **GUI phase / screen:** GUI-03 Presentation Editor (Branding custom font)
- **Dimension(s):** A Filesystem lifecycle, B Editing lifecycle, E State/feedback
- **Relevant modules / functions:** `PresentationEditor.tsx` `chooseCustomFont` (2227–2250), `removeCustomFont`, `BrandingSection`; `projects.py` `store_font_file` (483–604); `api.ts` `chooseFont`/`uploadFont`; `dialogRequest.ts`; `presentationDraft.ts` font selection/validation helpers.
- **Existing automated tests:** `test_app_presentation.py` covers font upload copy/duplicate-safe/reuse-inside-fonts/rejections, supported fonts, relative refs/sidecar preservation; `test_app_api.py` covers font dialog endpoint path/upload endpoint auth/open/type errors and upload→branding save; `dialogRequests.checks.ts` covers dialog request gating; `presentationDraft.checks.ts` covers selection/relative/contrast helpers. No component/UI test covers the full picker→immediate copy→draft reference→revert/remove flow or user feedback.
- **Manual / runtime evidence:** Source inspection confirms upload copies immediately before Save, and removing/reverting clears YAML reference without deleting file (accepted L-07). Manual UI pending per GUI-03 report; no packaged picker runtime execution.
- **Reproduction steps:** Not applicable (coverage gap). Scenario: upload valid TTF, revert editor, check project `fonts/` retains copy (expected L-07); cancel/fail picker shows field error; unsupported existing family resets warning/selection.
- **User impact:** UI feedback or orphan behavior regressions may be missed; backend correctness already covered and L-07 accepted.
- **Recommended action:** Include font-upload/revert/cancel/failure flow in manual UI and packaged picker checklist (S-07/S-10); no code change.

### M-10 — No automated cross-screen post-save metadata refresh/fresh-baseline test across project switches

- **Classification:** Missing test coverage
- **Severity (risk):** P2
- **GUI phase / screen:** GUI-01 Overview/Dashboard + GUI-02 Workflow + GUI-03 Presentation + GUI-04/GUI-05 read-side freshness
- **Dimension(s):** B Editing lifecycle, D Application lifecycle, E State/feedback
- **Relevant modules / functions:** `App.tsx` `onWorkflowSaved`/`onPresentationSaved` → `refreshCurrentProject`, `openWorkspace` resets section/dirty; editors mount loads; `Workspace.tsx` Overview derives counts from `project`; `Dashboard.tsx` recent; verification/render read models project-scoped; checklist XGUI-QA-05.
- **Existing automated tests:** Backend/API `test_app_api.py::test_project_document_endpoints`, `test_app_projects.py` open/read model, `test_app_workflow.py` read model, `test_app_presentation.py` persistence, verification/render staleness tests; pure TS helper checks; no UI/component test verifies Overview/header/Dashboard metadata updates after save or that switching projects resets editor baselines (fresh draft) without bleed.
- **Manual / runtime evidence:** Source inspection shows editors call `onSaved`, App calls best-effort `refreshCurrentProject`; switching project calls `openWorkspace` resetting `sectionId` and dirty flags; editor components mount fresh on section navigation. Browser behavior not executed.
- **Reproduction steps:** Not applicable (coverage gap); scenario: save Workflow then inspect Overview/header/Dashboard; switch project and back; ensure no draft bleed and fresh baselines; combine with S-01/S-04.
- **User impact:** Stale Overview/Dashboard counts or draft bleed across projects would mislead users and violate checklist expectations; backend data stays correct.
- **Recommended action:** Add UI/manual checklist execution and, if tooling is added, component test for refresh/reset paths; include in Section 10 (QA-X-07).

---

## 7. Intended Limitations (Accepted, Not Defects)

These are documented/accepted limitations or design realities. They are recorded here for lifecycle completeness; **no code change is recommended in this audit** except where noted as QA/doc reconciliation. Severity is residual impact/risk.

| ID | Classification & severity | Phase / screen & dimension | Relevant modules/functions; existing tests/evidence | Scenario/manual evidence | User impact | Recommended action |
|---|---|---|---|---|---|---|
| L-01 | Intended limitation; P2 residual risk | All GUI phases; A–E | Pure TS frontend checks only, no browser/E2E (checklist L-01; `frontend/package.json` scripts); backend app tests | Manual checklist execution pending; no UI execution in this audit | Interactive lifecycle regressions not automatically caught | Retain limitation; execute manual checklist and add UI test layer when tooling approved (M-01) |
| L-02 | Intended limitation; P3 | GUI-04 Verification; A, C, E | Text-only report/evidence; no artifact/media endpoint or viewer (`VerificationEditor.tsx` shows references/text; checklist L-02; architecture gap B2) | Source inspection; manual UI pending | Cannot open keyframes/events directly from Verification; elements shown honestly as references | Accept or schedule future media viewer; do not claim file-open capability |
| L-03 | Intended limitation; P2 residual risk | GUI-04 Verification; C, D | `verify_project` has no cooperative cancel hook; jobs `cancellable=False`, no cancel UI/route (`verification.py`, `test_app_verification.py`; checklist L-03) | Backend tests confirm non-cancellable; UI no cancel control inspected | Long runs cannot be stopped in-app; concurrent runs refused | Retain honest no-cancel UI; document in QA; no code change |
| L-04 | Intended limitation; P2 residual risk | GUI-01 shell / GUI-05 + future editors; B, D | App dirty guard tracks `workflowDirty`/`presentationDirty` only (`App.tsx`; checklist L-04); Export is read-only no dirty state | Source inspection; UI guard manual pending | Future editable workspaces (Recording/Narration) must add dirty state before acceptance; current Export cannot lose edits | Retain scope; enforce when future editors land (L-10 future phases) |
| L-05 | Intended limitation; P3 | GUI-02 Workflow Editor; B | Workflow Editor edits existing steps only; no add/delete/reorder controls; UI notes later editing step (`WorkflowEditor.tsx`; checklist L-05) | Source inspection; GUI-02 docs | Structural edits unavailable in GUI; existing steps fully editable | Accept unless product expands scope; no code change |
| L-06 | Intended limitation; P3 | GUI-03 Presentation Editor; B, C, E | No rendered video/frame preview; branding preview is CSS swatch using browser fonts; timeline shows authored holds (`PresentationEditor.tsx`; checklist L-06; GUI-03 report) | Source inspection; manual UI pending | User cannot preview rendered frames/font file in editor; copy explains this | Accept; future preview requires engine artifact work; no code change |
| L-07 | Intended limitation; P3 | GUI-03 Presentation Editor; A, B | Custom font upload copies immediately into `<project>/fonts/`; reverting removes YAML reference but preserves copy (`projects.py` `store_font_file`; `PresentationEditor.tsx`; GUI-03 report; checklist L-07) | Source inspection + backend tests of copy/reuse/duplicates; code confirms no delete on revert | Orphan font copies accumulate after revert/cancel; intentional to avoid losing shared copy | Accept per checklist/implementation report; no code change |
| L-08 | Intended limitation; P3 | GUI-01 Workspace disabled sections; E | Disabled/upcoming panels show stale "Not available in GUI-1" wording (`Workspace.tsx` `Upcoming`; checklist L-08) | Source inspection; no runtime needed | Minor terminology staleness; no functional impact | Defer copy wording update to future milestone/QA pass; do not modify in this audit |
| L-09 | Intended limitation; P2 residual risk | GUI-01 Create/Dashboard + GUI-03 font; A, D | Native pickers (`dialogs.py`, `desktop.py` winforms/tk fallback) need packaged Windows verification (`projects.py`; checklist L-09; GUI-03 report §6) | `test_app_dialogs.py` unit/dispatcher tests documented; packaged UI not executed in this audit | Picker failures in packaged app would block create/open/font flows | Execute packaged Windows picker checklist (S-07); no dev workaround |
| L-10 | Intended limitation / stale documentation; P3 | Checklist GUI-05 status; E, documentation | `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` §7/L-10 still says GUI-05 not implemented/provisional, but current tree has `ExportWorkspace.tsx`, `rendering.py`, `tests/test_app_render.py` fully implemented | Source/test inventory inspected; checklist intentionally not modified per instruction | QA may underestimate implemented Export coverage or follow provisional steps | Reconcile checklist status/expected results during QA planning (Section 10); not a product defect |
| L-11 | Intended limitation; P3 | GUI-04 Verification documentation; E | No dedicated GUI-04 implementation/acceptance report under `docs/milestones/`; retrospective acceptance criteria in checklist (L-11) | Repository `docs/milestones` listing inspected | Audit/acceptance trace relies on code/tests/architecture/M2.8 rather than a GUI-04 report | Consider adding GUI-04 report during final QA; no code impact |
| L-12 | Intended limitation; P3 | GUI-04 Verification discovery; A | Only `output/verification/verification-report.json` and direct run subdirs discovered; linked dirs ignored; elsewhere not auto-discovered (`verification.py` `_find_latest`; checklist L-12; `test_app_verification.py`) | Source + tests documented; UI empty-state copy inspected | CLI outputs elsewhere not auto-found; user is told to rerun/output inside project folder | Retain documented scope; no code change |
| L-13 | Intended limitation; P2 residual risk | GUI-05 Render lifecycle; C, D | Render jobs cannot be cancelled (no cooperative engine hook); app exit interrupts daemon worker leaving non-reusable partial run dir; UI offers no Cancel (`rendering.py`, `ExportWorkspace.tsx`; GUI05 recon lines 756, 818, 850+) | Backend tests confirm cancel route absent; source inspection; real exit/partial run not executed | Cannot stop/continue render; partial dirs after exit are ignored/not success; user must rerun fresh | Retain honest no-cancel/background copy; document/verify restart behavior (R-05); no code change |
| L-14 | Intended limitation; P2 residual risk | GUI-01/GUI-04/GUI-05 application shutdown; C, D | Jobs are in-memory (`jobs.py`), worker threads daemon; `Application.shutdown` stops API but does not join/cancel jobs (`runtime.py` 67–68; `desktop.py` 69–72); restart has no active job/resume | Source inspection; `test_app_api.py` lifecycle covers API start/stop only; no test/execution of shutdown during active job | Closing app during verification/render loses job state/tracking and may leave partial run dirs; no project file corruption expected | Retain limitation; verify packaged close/restart behavior (R-05); no code change |

---

## 8. Runtime-Unverified Scenarios

The scenarios below were **not executed** in this audit. They are not marked passed, and no screenshots/video were requested or produced. Where source inspection or prior automated tests provide partial evidence, that is stated. Severity is the potential user/release risk if the scenario fails, not a confirmed defect severity.

| ID | Classification / risk | Phase / screen & dimensions | Relevant modules / functions; existing tests/evidence | Runtime-unverified scenario (steps) | Why unverified / status | User impact if it fails | Recommended action |
|---|---|---|---|---|---|---|---|
| R-01 | Runtime-unverified; P2 | GUI-01 shell + GUI-02/03 editors; B, D, E | `App.tsx` `guardNavigation`/`confirmLeave`/`cancelLeave`/`closeProject`; `WorkflowEditor.tsx` dirty effect + `beforeunload` (`263-269`); `PresentationEditor.tsx` dirty effect + `beforeunload` (`331-351`); checklist GUI01-QA-08/XGUI-QA-04; no browser test (M-01) | Open a project, edit Workflow and Presentation so dirty; exercise: section link, Dashboard, close project, open another project, Create Project, tab/window reload, native desktop window close; cancel and confirm each prompt; verify edits survive cancel and clean editors do not prompt. | No browser/WebView2/desktop interaction executed; `beforeunload` listener registration inspected only; package has no UI automation (L-01). | Users could lose edits silently, see missing/duplicate prompts, or be blocked incorrectly. | Execute manually in dev and packaged Windows app; record prompt/result per transition; add UI automation when approved (S-02). |
| R-02 | Runtime-unverified; P2 | GUI-01 Create/Dashboard + GUI-03 font picker; A, D | `dialogs.py` providers/winforms dispatcher; `desktop.py`; `projects.py` `store_font_file`; `tests/test_app_dialogs.py` unit/dispatcher tests; checklist L-09; GUI-03 report §6 caveat | In packaged Windows app: choose project parent folder, existing project YAML, custom font file; exercise cancel, invalid type, missing permission and successful selections; confirm selected path and focus return; compare direct Python launch behavior. | Unit tests cover outcome/service/dispatcher logic only; packaged app and native picker UI not executed (L-09, M-08). | Create/open/font upload could fail or hang only in packaged runtime. | Run packaged Windows picker smoke checklist (S-07); record OS/dialog provider and results. |
| R-03 | Runtime-unverified; P2 | GUI-04 Verification Editor; C, D, E | `VerificationEditor.tsx` load/start/poll/stale banner; `verification.py` daemon run/fresh run dirs/report read-back; `tests/test_app_verification.py` (fake/browser runner/isolated service); checklist GUI04-QA-01..08 | With a real project and real Playwright/browser verification runner: start run, observe pending/running progress and disabled controls, navigate away/back, let run finish, inspect report/status/evidence, edit project and confirm stale banner; attempt second run. | Real browser/Playwright execution and React UI not run in this audit; backend tests use injected/temporary runners and manual UI pending (L-11). | Real environment failures, timing/UI feedback issues, or report display mismatches may surface only live. | Execute one recorded real verification run in dev and packaged app; include navigation/reattach and saved-file-stale steps. |
| R-04 | Runtime-unverified; P2 | GUI-05 Export Workspace; C, D, E | `ExportWorkspace.tsx` preflight/start/poll/progress/result/artifacts; `rendering.py` real runner; `tests/test_app_render.py` fake runners; AN-REMEDIATION-01 Export checks; GUI05 recon | With a real project: check preflight, start render, observe stage/capture progress, navigate away/back/refresh, wait for success, inspect output facts (audio/warnings/notes), result/artifacts, open folder; deliberately create failure/incomplete output and observe honest state. | Real FFmpeg/browser render and rendered React UI not executed in this audit; prior automated tests use fake/injected runners. | Real render UX/progress/artifact presentation may expose issues not visible in unit tests. | Execute recorded real render smoke on a representative project including silent/audio variants; compare displayed facts to files. |
| R-05 | Runtime-unverified; P2 | GUI-01/GUI-04/GUI-05 desktop lifecycle; A, C, D | `runtime.py` shutdown; `desktop.py` `on_closed`; `jobs.py` in-memory jobs; `verification.py`/`rendering.py` daemon workers; limitations L-13/L-14; no desktop shutdown-during-job test | Start verification and separately render; close desktop window/app during active job; relaunch app; inspect job list/run directories/manifests and project files; confirm no false success, no corruption, understood partial run dirs and lost in-memory jobs. | No desktop or mid-job shutdown execution; source inspection confirms shutdown stops API without joining/cancelling daemon workers. | User may be surprised by lost job tracking or partial output; project files should remain intact but is not runtime-proven. | Execute packaged shutdown/restart test and record observed filesystem/job state (S-10); document outcome in checklist. |
| R-06 | Runtime-unverified; P2 | GUI-01 project switch + GUI-04/GUI-05; C, D, E | `VerificationEditor.tsx` global `api.jobs()`; `rendering.py` scoped `latest.activeJob`; `App.tsx` project switch; targeted scripts this audit (backend/CD-01/CD-02/CD-03 evidence); M-03/M-04 | Start slow verification/render on project A, switch to project B in the React UI, observe Verification/Export banners, buttons, progress and error copy; switch back to A and confirm reattach; finish and verify terminal refresh. | Backend/service cross-project behavior reproduced, but React/browser rendering and navigation were not executed; M-03/M-04 lack UI automation. | CD-02/CD-03 user-facing misattribution could differ in exact UI presentation; intended render scoping could fail in UI after changes. | Execute S-01/S-06 manually in real UI after any fix; assert expected copy/banner/disabled state. |
| R-07 | Runtime-unverified; P2 | GUI-01 shell + GUI-02/03 editors; A, D, E | `App.tsx` focus/visibility handler + `showMissingProject`; `projects.py` `current` missing file/stat/malformed handling; `test_app_api.py::test_current_after_external_deletion`; `test_app_projects.py` stat-error/malformed tests; M-05 | Open project with dirty Workflow/Presentation edits; externally delete or rename `workflow.yaml`; refocus browser/window or return to app; observe error, session close/dashboard transition, draft handling; also test transient stat error and malformed YAML to confirm no false missing closure. | Focus/visibility and browser state not executed; backend missing/transient semantics tested. | Unsaved edits could be discarded without clear consent, or false-missing handling could disrupt work; actual UX policy unverified. | Execute on Windows dev + packaged app; decide/record draft-retention policy and verify transient-error cases don't close project. |
| R-08 | Runtime-unverified; P3 | GUI-01–05 transitions; B, D, E | `App.tsx` openPath/closeProject/refreshCurrentProject; `WorkflowEditor.tsx`/`PresentationEditor.tsx` save failure; `VerificationEditor.tsx` start error; `ExportWorkspace.tsx` preflight/start/open-folder errors; `api.ts` error normalization; M-01/M-06; backend safe-error tests `test_app_api.py` | Simulate or inject failures in browser/UI: failed project open/close, save failure (including CD-01 partial failure), verification start refusal, render preflight/start failure, artifact open-folder failure; verify error placement, no secret leakage, retry/recovery, and state cleanup. | Error mapping/backends tested; UI error/retry behavior not browser-executed. | Users may face stale/confusing error state or poor recovery path. | Execute S-08 manual fail-path matrix after CD-01/CD-02/CD-03 fixes; check error copy and retry results. |
| R-09 | Runtime-unverified; P3 | GUI-03 Presentation Editor; B, E | `PresentationEditor.tsx` CSS branding preview, font selection/contrast helpers; `presentationDraft.ts`; `presentationDraft.checks.ts` pure helpers; checklist GUI03-QA-05; L-06/L-07 | Open sidecar and inline branding projects; exercise colour/accent/name/font changes, custom font selection/revert, low-contrast warnings, validation; inspect rendered preview and help copy; verify save/reload and font file orphan behavior. | Source/pure-helper checks/backend tests only; manual visual inspection pending per GUI-03 report; L-06 no rendered video preview. | Visual preview/help could be inaccurate or awkward even with correct persisted values. | Execute GUI-03 manual visual checklist in dev and packaged app; record results; no code change unless issue found. |
| R-10 | Runtime-unverified; P3 | GUI-01–05 UI; E | `styles.css` (editor action bar, inspector scroll, export responsive rules, `.export-facts`); `collectionScroll.ts`, `inspectorScroll.ts`, `useInspectorScroll.ts`, `layoutUtilities.checks.ts` pure checks; checklist visual/layout cases | At desktop window sizes and narrow widths (≤640 px export facts): verify sticky action bar, long inspector scroll, collection navigation, focus visibility, keyboard/tab order, dialog focus, no horizontal overflow, error/notice readability. | Layout math/helpers checked; no rendered browser/accessibility execution; no screenshots per instruction. | Responsive/accessibility defects could impair editing or hide feedback. | Run manual visual/keyboard checklist on real app; include responsive export facts regression after AN-REMEDIATION-01. |
| R-11 | Runtime-unverified; P3 | GUI-04 Verification Editor; A, C, E | `VerificationEditor.tsx`; `verificationPresentation.ts`; `verificationPresentation.checks.ts`; report read-back/verbatim tests; checklist GUI04-QA-02..04, L-02 | Load passing, failing, stale, invalid, missing and step-containing verification reports in UI; verify status labels/classes, counts, technical details, workflow-step link gating, stale banner, honest text-only evidence display. | Status/count/link helpers tested; actual rendered report variants and browser navigation not executed; manual visual review pending (L-11). | Visual/status presentation could mislead despite correct report data/helpers. | Execute GUI-04 manual report matrix in real UI; no artifact viewer expected (L-02). |
| R-12 | Runtime-unverified; P3 | GUI-01 Dashboard/Create/Workspace Overview; B, D, E | `Dashboard.tsx`, `CreateProject.tsx`, `Workspace.tsx` Overview, `App.tsx`; `layoutUtilities.checks.ts` filters; backend project/recent tests; checklist GUI01-QA-02..06 | Fresh launch: search/filter/recent remove/error feedback; create project preview/write-error/retry; open recent; inspect Overview counts/metadata refreshed after saves; test empty/upcoming panels and copy. | Backend/helper behavior documented; React UI not run. | Misleading empty/error/overview states or recent UI issues could affect first-run experience. | Execute GUI-01 manual walkthrough in dev/packaged app; record results and update stale screenshot-free QA notes as needed. |
| R-13 | Runtime-unverified; P2 | GUI-05 Export Workspace + GUI-03/04 media surfaces; C, E | `ExportWorkspace.tsx` video/blob preview/artifact actions; `api.py` artifact streaming/range/HEAD; `tests/test_app_render.py` artifact route tests; `rendering.py` open folder; GUI05 recon WebView2 risk | In packaged WebView2 Windows app: preview a rendered MP4 and inspect other artifact links/states; seek/play; exercise open-folder action; verify missing/unsupported artifact errors and no unauthorized access. | HTTP artifact tests use test clients/injected opener; packaged WebView2 H.264/AAC/blob playback not executed (M-08). | Codec/WebView2/blob behavior may prevent users from previewing or opening results despite correct files. | Perform packaged playback/open-folder smoke on real successful render; record codec/behavior; no code change from audit. |
| R-14 | Runtime-unverified; P3 | GUI-05 Export Workspace preflight/real environment; C, E | `ExportWorkspace.tsx` preflight loading/read-only states; `rendering.py` preflight checks; `exportPresentation.ts` preflight helpers; `exportPresentation.checks.ts`; backend preflight tests | On a real target machine: verify preflight readiness/read-only/missing dependency states, retry after fixing environment, and starting render only when ready; compare displayed checks to actual environment. | Preflight helper/backend tests documented (unit/injected); actual Windows environment/preflight UI not run. | Users could see inaccurate readiness guidance or be blocked before render. | Include real preflight check/retry in packaged smoke; record prerequisites/status. |

---

## 9. Existing Behavior Needing No Action

These behaviors were inspected and verified by existing tests, prior accepted evidence, or targeted read-only reproduction. Classification is **`No issue found`**; no remediation is recommended. This section does not claim unexecuted UI/runtime scenarios passed.

| ID | Phase / screen & dimensions | Relevant modules / functions and evidence | Why no action is needed |
|---|---|---|---|
| N-01 | GUI-01 Application Shell; A, B, D, E | `projects.py` `_open_file`/create/recent/current/close/session; `persistence.py`; `api.py`; `test_app_projects.py` create/open/preview/recent persistence/corruption/stat error/malformed/rollback tests; `test_app_api.py` endpoint/auth/lifecycle tests; AN-06 acceptance audit | Backend project filesystem/lifecycle behaves safely: validation precedes session mutation, failed opens preserve previous session, recent store handles corruption/removal errors, create failures leave no partial project state. Tests and prior acceptance cover accepted behavior. |
| N-02 | GUI-02 Workflow Editor; A, B, E | `WorkflowEditor.tsx` load/save/reload/dirty/beforeunload; `workflowDraft.ts`; `projects.py` `current_document`/`update_document`; `persistence.py`; `test_app_workflow.py` read/update/stale/invalid/missing/preserve tests; `test_app_persistence.py` atomic write/preserve; `workflowDraft.checks.ts`; GUI-02.5 report | Workflow editing uses saved-file baseline, validates drafts, rejects stale hashes, writes atomically while preserving unknown fields, and exposes revert/discard/conflicts. Backend and pure helper behavior is covered; only UI execution remains unverified (R-01 etc.), not a code defect. |
| N-03 | GUI-03 Presentation Editor; A, B, E | `PresentationEditor.tsx` load/save/reload/font UI; `presentationDraft.ts`; `projects.py` `update_branding`/`store_font_file`/sidecar handling; `persistence.py`; `file_policy.py`; `test_app_presentation.py` presentation/sidecar/font/validation/stale/preserve tests; `test_app_file_policy.py`; `presentationDraft.checks.ts`; GUI-03 report | Single-file presentation edits, sidecar edits individually, validation, stale hashes, containment and font-copy logic work as tested/documented. CD-01 is limited to the combined two-write sequence; font orphan copy is accepted L-07. |
| N-04 | GUI-04 Verification Editor; A, B, C, E | `verification.py` `latest`/`_find_latest`/`_read_report`/run-dir allocation; `verificationPresentation.ts` + checks; `test_app_verification.py` report read-back/verbatim/stale/invalid/empty/link-rejection/fresh-dir/same-project concurrency/safe-failure tests; architecture doc | Same-project verification read model is honest and saved-file-based; fresh run directories, verbatim report pass-through, stale detection, invalid-report handling and link rejection are tested. Text-only evidence L-02 and no-cancel L-03 are accepted. CD-02/CD-01 are caveats. |
| N-05 | GUI-05 Render & Export Studio; A, B, C, E | `rendering.py` run-dir/manifest/artifact/open-folder/preflight/saved-hash logic; `ExportWorkspace.tsx`; `exportPresentation.ts` + checks; `test_app_render.py` fresh dirs/atomic manifest/failures/artifacts Range/HEAD/stream/traversal/auth/open-folder/preflight/saved-hash/concurrency tests; AN-REMEDIATION-01 `79 passed` prior app tests + frontend checks; GUI05 recon | Render filesystem containment, manifest truthfulness, artifact security, preflight and saved-file hashing are strongly covered and match recon. AN-REMEDIATION-01 fixed Export output visibility. CD-03 is copy only; real engine/UI runtime scenarios remain unverified. |
| N-06 | GUI-01 shell + GUI-02/03 guard wiring; B, D, E | `App.tsx` `guardNavigation`/`confirmLeave`/`cancelLeave`/`onWorkflowDirtyChange`/`onPresentationDirtyChange`/`confirmLeave`; `WorkflowEditor.tsx` `263-269`; `PresentationEditor.tsx` `331-351`; `EditorActionBar.tsx`; `editorChrome.ts`; checklist L-04; source inspection | Guard wiring and conditional `beforeunload` listener registration are present and logically cover both editors. Absence of browser automation/native runtime verification is captured in M-01/R-01; no code bug established. |
| N-07 | GUI-01 shell/API session transitions; A, D, E | `projects.py` `_open_file` validation-before-assignment (270–289); `current` missing/stat handling (296–310); `require_current`; `test_app_api.py::test_current_after_external_deletion`; `test_app_projects.py::test_stat_error_does_not_clear_session`, `::test_malformed_yaml_is_not_deletion`; `projects.py` write rollback tests | Backend safely distinguishes missing file (explicit `missingPath` + session invalidation) from transient stat errors/malformed YAML; failed opens preserve prior session; per-file writes are atomic with cleanup. UI policy for dirty drafts on missing file is untested (M-05/R-07), not a backend defect. |
| N-08 | GUI-05 Export Workspace output facts; E | `ExportWorkspace.tsx` `OutputFacts`; `exportPresentation.ts` `outputAudioFactText`/`outputNoticeLists`/`outputFactRows`; `exportPresentation.checks.ts`; `styles.css` `.export-fact-*`/`.export-notices`; AN-REMEDIATION-01 prior results; `test_app_render.py`; `docs/architecture.md` corrected audio planning wording | AN-REMEDIATION-01 was verified (frontend checks/build, 79 targeted Python tests) and is treated as accepted prior remediation. Silent/audio output facts, warnings/notes, dedupe and responsive single-column facts now have helper tests and CSS; no remaining cross-GUI lifecycle defect found. |
| N-09 | GUI-01–05 API/session security and error handling; A, D, E | `api.py` loopback bind/token/Host/Origin checks/fixed routes/safe error payloads; `api.ts` error normalization; `errors.py` codes; `test_app_api.py` token/auth/CORS/origin/method/error-shape/static-traversal tests; cross-GUI scripts show 409 codes without secret/traceback leakage | API security model and safe error payloads are covered by tests and source inspection; user-facing copy issues are handled under CD-02/CD-03, not security defects. |
| N-10 | GUI-01–05 dialogs/jobs/runs; C, D, E | `dialogRequest.ts` single-flight/outcome reducer + `dialogRequests.checks.ts`; `jobs.py` JobManager thread-safe lifecycle/progress/terminal/cancel model + `test_app_jobs.py`; `verification.py`/`rendering.py` `cancellable=False`, no cancel route; `test_app_render.py` cancel 404; `test_app_verification.py` non-cancellable | Dialog request gating/outcome semantics and job manager lifecycle are tested; no-cancel behavior is deliberately implemented and documented (L-03/L-13). In-memory/daemon job limitations are captured L-14/R-05; no unexpected behavior found. |

---

## 10. Recommended QA Checklist Additions

These additions are recommendations only. **`docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` was not modified** by this audit. They can be appended as an audit-addendum section or folded into existing checklist cases when maintenance is next permitted. Each item records the linked shared scenario/finding and the minimum evidence expected.

| ID | Priority / related items | Test procedure | Expected result / evidence to record |
|---|---|---|---|
| QA-X-01 — Cross-project verification isolation | P2; CD-02, M-03, S-01/S-06 | Open project A, start a slow verification run, switch to project B (create/open), open Verification in B while A's job is active, observe banner/buttons, attempt Run via UI/API, then let A finish and revisit B. | B must not attribute A's job as running for B, must not show misleading "for this project" copy, and must either be able to run independently or clearly explain the global refusal policy. Record job ID, message, button state, backend status, and post-terminal report behavior. |
| QA-X-02 — Combined Presentation save failure/recovery | P2; CD-01, M-02, S-03 | In a sidecar-branded project, change branding and a project-document field together. Force the second save request to fail (e.g. make project file stale concurrently or inject write error in a test build). Observe UI/read model, inspect `branding.yaml` and `workflow.yaml`, retry Save, then reload. | Save must be atomic, or UI must reconcile/report partial success accurately and allow retry of only remaining changes without `stale_document`/lost edits. Record both file hashes/values and UI messages before/after retry/reload. |
| QA-X-03 — Cross-project render read model/conflict copy | P3; CD-03, M-04, S-01/S-06 | Start slow render in project A, switch to B, view Export Workspace and preflight, click Render walkthrough, observe 409/error copy; switch back to A while still active and verify progress/disabled state. | B shows no misattributed active job/progress; conflict copy clearly states another render is in progress (not "for this project"); A reattaches progress correctly. Record job ID, A/B read-model output, UI copy, buttons. |
| QA-X-04 — Project switch while editor dirty / job active | P2; CD-02, CD-03, M-01/M-07/M-10, S-01 | Edit Workflow and Presentation in A (dirty), start a slow verification/render, attempt switch/open/create B; test leave-confirm cancel and confirm; after confirm verify B starts clean with fresh baselines, then switch back to A and verify no draft bleed and correct job reattachment. | Cancel keeps A and edits; confirm saves/discards per chosen action; B has clean baselines/no metadata bleed; job attribution is project-correct. Record dirty flags/unsaved markers, prompts, project headers, active-job UI. |
| QA-X-05 — Shared dirty-guard matrix | P2; M-01/M-06, S-02 | For Workflow-only dirty, Presentation-only dirty, both dirty, and clean states, exercise section navigation, Dashboard, close project, open/create another project, browser/tab reload, and native desktop window close. Repeat cancel and confirm/leave choices. | Prompt appears only when unsaved edits could be lost; cancel preserves edits; confirm proceeds and clears dirty state; clean editors navigate/close without prompt. Record prompt text, observed action, and resulting editor/session state. |
| QA-X-06 — Missing active project file while dirty | P2; M-05, S-05 | Open project, make unsaved edits, externally delete/rename `workflow.yaml`, refocus application; separately simulate transient stat error and malformed YAML; verify project/session and draft behavior. | Backend reports missing path only for actual deletion and closes session explicitly; transient/malformed errors do not falsely close; UI explains outcome and follows recorded draft-retention policy. Record backend response, UI message, whether drafts were preserved. |
| QA-X-07 — Unsaved-draft exclusion and metadata refresh | P2; M-07/M-10, S-04/S-09 | Edit a Workflow/Presentation field without saving; run verification and render; verify runs use saved files only. Then save, verify Overview/header/Dashboard metadata refresh; switch projects and back; reopen reports/runs and verify fresh baselines. | Runs never consume unsaved drafts; stale banners appear when saved file changes; post-save metadata updates; project switch yields fresh baselines/no bleed. Record hashes/run evidence and visible metadata before/after. |
| QA-X-08 — Run failure/error/retry matrix | P3; M-06, R-08, S-08 | Trigger: failed project open from workspace, close failure (if injectable), save failure, verification start refusal, render preflight failure, render start refusal, artifact/open-folder failure. Observe banner location, error text/code, state cleanup and retry. | Errors are safe (no secrets/tracebacks), actionable, placed near the affected workflow, and retries recover cleanly; no stale project/error state misleads. Record each trigger, UI text/code and recovery. |
| QA-X-09 — Packaged Windows native runtime smoke | P2; L-09, M-08, R-02/R-05/R-13, S-07/S-10 | In the packaged Windows app on target machines: exercise folder/YAML/font pickers (cancel/invalid/success), preview a rendered MP4 and open result folder, start a long job and close app, relaunch and inspect job/run-dir state. | Pickers work in packaged runtime; video preview/open result behave or show honest supported path; close interrupts safely without corrupting project files or presenting partial runs as success. Record app build, OS/WebView2 details, outcome and file state. |
| QA-X-10 — Real verification and render end-to-end runs | P2; R-03/R-04/R-14, S-09 | With real dependencies on a representative project (including silent and audio output), run preflight, verification and render through the UI; observe progress, navigation/re-attach, terminal report/result, audio/warnings/notes facts, artifacts and stale-after-edit behavior. | Real runs complete or fail honestly; progress/re-attach updates; displayed facts match output; stale/refresh behavior is correct. Record commands/artifacts/status and compare UI to disk. |
| QA-X-11 — Presentation visual/font flow manual pass | P3; L-06/L-07, M-09, R-09/R-10 | Exercise sidecar/inline branding colours/name/fonts, custom font upload/duplicate/revert/remove, contrast warnings, validation, preview and responsive/keyboard layout. Verify orphan font copy on revert matches L-07. | Persisted values reload correctly; warnings/help are accurate; preview is clearly CSS-only; orphan copy is understood and not misreported as deletion. Record results and note L-07 intentionally. |
| QA-X-12 — Documentation/status reconciliation | P3; L-10, L-11; E/documentation | Compare checklist GUI-05 status/provisional wording and GUI-04 report absence against current implementation/tests; update in a separately authorized documentation change. | Checklist accurately reflects implemented GUI-05 and GUI-04 evidence without discarding accepted limitation IDs or historical notes. |

---

## 11. Prioritized Recommendations and Next Steps

### 11.1 Priority order

1. **Fix CD-01 (P2) — atomic Presentation combined save / reconciliation.** Preferred: a coordinated backend save for sidecar branding + project document so partial persistence is impossible; otherwise minimal frontend reconciliation from the successful first write and explicit partial-success messaging so retry is not stale. Add failure-path tests (M-02 / QA-X-02).
2. **Fix CD-02 (P2) — project-scope Verification active-job state.** Mirror `RenderService`'s project mapping/read model or otherwise associate verification jobs with the captured project; bind `VerificationEditor` to project-scoped state rather than global `api.jobs()`. Decide and document the cross-project concurrency policy and make the UI copy match it. Add tests (M-03 / QA-X-01).
3. **Fix CD-03 (P3) — accurate cross-project render conflict copy.** Keep the documented global single-render policy, but change the `render_already_running` message to clearly indicate another render is in progress rather than claiming it is for the current project. Update helper checks/tests (M-04 / QA-X-03).
4. **Execute the runtime-unverified high-risk scenarios before final acceptance.** At minimum: S-01/S-02/S-05/S-06/S-09/S-10 in a real browser/WebView2 environment, with packaged Windows coverage for S-07/S-10 (R-01, R-02, R-05, R-06, R-07, R-13). Do not treat backend scripts, this audit's targeted reproductions, or pure-TS checks as substitutes for those runtime checks.
5. **Add targeted automated coverage where practical.** Prioritize backend/API tests for CD-01/CD-02/CD-03 failure semantics and cross-project isolation; add a UI/browser or component layer only after a separately decided tooling change (no dependency added by this audit). Keep pure-TS checks as fast regression guards.
6. **Reconcile QA/documentation status separately.** Record GUI-05 implemented status/evidence in the acceptance checklist and consider a GUI-04 milestone report (L-10/L-11); preserve all existing limitation IDs and prior historical wording. This audit intentionally did not edit the checklist.
7. **Retain documented limitations and honest UX.** No action required on L-01–L-14 beyond the QA additions above: L-07 font orphan behavior, L-03/L-13 no-cancel behavior, L-02 text-only verification evidence, L-04 dirty-guard scope, L-06 CSS-only preview, L-08 stale disabled wording, L-09 packaged picker verification, L-12 discovery scope, L-14 in-memory job restart loss, and L-10/L-11 documentation gaps are consistent with accepted/expected design or recorded QA follow-ups.

### 11.2 Suggested next-step sequence

1. Triage CD-01/CD-02/CD-03 with product/engineering owners and choose the remediation approach for each (coordinated save API vs frontend salvage; project-scoped verification read model and concurrency policy; conflict wording).
2. Implement fixes in a separate authorized change set with regression tests and update only the relevant coverage/expected strings. Do not fold documentation/copy cleanup into an unreviewed mass refactor.
3. Run focused backend/frontend checks for the changed areas (including new CD-01/CD-02/CD-03 tests), then perform the real-UI/packaged smoke cases from Section 10 and record actual evidence.
4. Update QA checklist/acceptance evidence and GUI-04 documentation in a separate documentation pass if required; preserve this audit report and prior audit artifacts.
5. Re-audit only the changed remediation surfaces plus any previously runtime-unverified scenarios affected, rather than reopening accepted component-level details without evidence.

### 11.3 Audit closure statement

This audit made **no source, dependency, schema, API, or checklist changes** and performed **no commit or push**. The working tree's pre-existing AN-REMEDIATION-01 changes and untracked `docs/AN_AUDIT_RECONNAISSANCE.md` were preserved. Only this report was added to the repository. Confirmed defect counts: **P0 = 0, P1 = 0, P2 = 2 (CD-01, CD-02), P3 = 1 (CD-03)**. Missing test coverage, intended limitations, runtime-unverified scenarios and no-action findings are documented in Sections 6–9 and are not promoted to confirmed defects. No finding in this report should be interpreted as a passed runtime UI test where the status is explicitly Runtime-unverified.
