# Vouchreel GUI Final Acceptance Checklist

**Document status:** Master QA execution plan — not yet executed  
**Version:** 1.2 (GUI-01–05 reconciled against implementation; GUI-06 partially implemented through GUI-06.3.3; GUI-07 planned)  
**Date:** 2027-01-02  
**Scope:** Vouchreel desktop GUI — application shell, Workflow Editor, Presentation Editor, Verification Editor, implemented Render & Export Studio (Export Workspace), Narration Studio (implemented through GUI-06.3.3; audio import, timeline and playback remain planned), the planned Recording Studio workspace, and the shared dialog/file foundation.

**Companion references**

- `docs/milestones/AN-06_GUI-01_PASS1_ACCEPTANCE_AUDIT.md`
- `docs/milestones/GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md`
- `docs/milestones/GUI-03_Presentation_Editor_IMPLEMENTATION_REPORT.md`
- `docs/milestones/GUI-02_WORKSPACE_ARCHITECTURE_RECONNAISSANCE.md` (§15 slice specifications)
- `docs/CROSS_GUI_LIFECYCLE_AUDIT.md` (CD-01–03, L-01–L-14, R-01–R-14, QA-X recommendations)
- `docs/milestones/GUI_FILE_FOLDER_INTERACTION_AUDIT.md` (file/dialog foundation and GFF inventory)
- `docs/milestones/GUI05_RENDER_EXPORT_RECONNAISSANCE.md` (GUI-05 design and acceptance refinements)
- `docs/architecture.md`, `docs/roadmap/IMPLEMENTATION_PLAN.md`
- `docs/milestones/M2.6_RECORDING_DESIGN.md`, `M2.7_ARCHITECTURE_RECONNAISSANCE.md`, `M2.10_ASSISTED_NARRATION_RECONNAISSANCE.md`

---

## 1. Purpose and philosophy

This document is the consolidated, realistic acceptance checklist for the Vouchreel GUI. It is intended to be executed as the **final Master QA plan after GUI-07 lands**, while remaining useful for focused checks in the meantime.

Guiding principles:

1. **Actual implementation first.** GUI-01 through GUI-05 cases describe behavior that exists in the codebase today. They must not invent capabilities that are absent (for example, rendered video previews inside the Presentation Editor, verification media viewers, or Workflow step add/delete/reorder). GUI-07 remains planned; GUI-06 (Narration Studio) is partially implemented through GUI-06.3.3 (audio import, timeline and playback remain planned).
2. **Remaining planned sections are explicitly provisional.** GUI-06 (Narration Studio) is partially implemented (GUI-06.1–GUI-06.3.3; audio import, timeline and playback remain planned); GUI-07 (Recording Studio) is **not implemented**. The remaining planned section is marked `PLANNED — TO BE REFINED AFTER IMPLEMENTATION`; acceptance areas are derived from architecture and design documents only. GUI-05 is implemented and its section is refined against the actual Export Workspace.
3. **No fabricated acceptance.** Every displayed number, status, preview or control must trace to a real engine field, report or artifact. Checks that verify honesty (e.g. "no fake preview") are first-class acceptance checks.
4. **Evidence over assertion.** A case is not `Passed` until its evidence is recorded. This checklist starts with every case at `Planned`; earlier milestone test runs, remediation tests and the Cross-GUI Lifecycle Audit reproductions are references for existing coverage, not retroactive checklist execution.
5. **Reuse existing automation.** Prefer referencing existing backend tests and frontend pure-logic check scripts over duplicating them. Missing automation is identified, not implemented in this document. Pure TypeScript checks and fake-runner backend tests do not execute React UI, WebView2 or native Windows dialogs.
6. **Realistic, meaningful checks.** Target roughly 55–65 end-to-end or risk-focused cases rather than exhaustive edge cases. This version contains **60 cases** (57 retained + 3 dedicated CD-01/02/03 cases).

### 1.1 Current implementation snapshot (2027-01-02)

| Area | Current status | Acceptance basis |
|---|---|---|
| GUI-01 Application shell, Dashboard, project lifecycle | Implemented (including dialog service follow-up) | §3 |
| GUI-02 Workflow Editor | Implemented (existing-step editing only; no structural add/delete/reorder, L-05) | §4 |
| GUI-03 Presentation Editor | Implemented (CSS branding preview only, no rendered frames, L-06) | §5 |
| GUI-04 Verification Editor | Implemented with tests and UI; no dedicated milestone report (L-11); text-only evidence (L-02) | §6 |
| GUI-05 Render & Export Studio | Implemented as **Export Workspace** (slices GUI-05.1–05.4 and later hardening); provisional status removed | §7 (refined) |
| GUI-06 Narration Studio | GUI-06.1 foundation and GUI-06.2 script drafting/editing implemented; GUI-06.3.1 engine configuration implemented; GUI-06.3.2 approval lifecycle & integrity implemented (backend service, API route, SAPI5 speech defaults; approval decoupled from synthesis settings — settings changes keep approval valid and stale generated audio instead); GUI-06.3.3 narration synthesis, audio freshness and Narration Studio consolidation implemented (job-backed synthesis, per-segment audio read model, consolidated three-section studio: Overview &amp; Readiness, Narration Script &amp; Approval, Narration Configuration &amp; Synthesis; functional Proceed to Export navigation; omitted segments excluded from synthesis/preflight). Audio import, timeline and playback remain planned; acceptance cases unexecuted | §8 (provisional) |
| GUI-07 Recording Studio | Planned — not implemented; `recording` section disabled/Upcoming | §9 (provisional) |
| GUI file/dialog foundation (`GUI-File-01` / `GUI-File-02` reference) | Repository/milestone documents contain **no literal `GUI-File-01` or `GUI-File-02` records**. The milestone-recommended "GUI File/Dialog Foundation — Slice 1" (P1: typed dialog outcomes/single-flight/UI-thread dispatch + shared sidecar/font containment) is implemented in `vouchreel/app/dialogs.py` and `vouchreel/app/file_policy.py` (commit `72f2a52`, follow-up `05c1ac5`), with output-root containment hardening in render/verification tests. No separate milestone completion record exists under those IDs; packaged native-picker runtime verification remains outstanding (L-09, R-02). | §2.4 commands, §13, cross-GUI/UX cases |
| CD-01 / CD-02 / CD-03 audit defects | Remediated in code/tests before this checklist revision (`f8e25a9`, `f8e0a23`, `ba6c8d1`); dedicated acceptance cases added. Remediation test/runtime evidence does not mark the new cases `Passed`. | GUI03-QA-10, GUI04-QA-09, GUI05-QA-06 |

**Evidence rule for this snapshot:** "Implemented" means code, backend tests and/or pure TypeScript checks exist in the repository. It does not mean the case has been executed on a target build. React UI interaction, packaged WebView2 playback/open-folder/preflight, native pickers, real verification/render runs and desktop shutdown behavior remain runtime-unverified until recorded in an execution pass (see §12.4 and §13).

---

## 2. Execution conventions

### 2.1 Classification

Multiple classifications are allowed per case.

| Code | Label | Meaning |
|---|---|---|
| `A` | `A. Automated` | Covered by an existing or planned automated check (pytest service/API test, Node check script, future browser test). Can be re-run without human judgement. |
| `B` | `B. Manual` | Requires human inspection/execution (visual layout, copy honesty, native OS dialogs, real browser recording, packaged app behavior). |
| `C` | `C. Integrated` | Requires an integrated walkthrough across real UI + API/engine state (often on the packaged app), verifying that parts work together. |

For planned GUI-06–07 sections, classifications are **provisional** and must be confirmed after implementation. GUI-05 classifications are finalized against the implemented Export Workspace; its automated checks cover backend/API behavior and pure TypeScript helpers, while rendered UI, real engine runs and packaged WebView2 behavior remain manual/integrated acceptance.

### 2.2 Status vocabulary

Only these values may be used in a case's `Status` field:

| Status | Meaning |
|---|---|
| `Planned` | Case defined, not yet executed for the target build. Default state for this unexecuted checklist. |
| `Not Run` | Case available but skipped/not attempted for the current execution pass (record reason). |
| `Passed` | Executed with recorded evidence meeting the expected result. |
| `Failed` | Executed and the expected result was not met; a defect ID must be recorded. |
| `Blocked` | Cannot execute due to an external blocker (record blocker and link to defect/limitation). |

Never mark a case `Passed` without recorded evidence. Reset executed statuses to `Planned` for a new release build unless evidence is explicitly carried forward.

### 2.3 Per-case format

Every case uses the same fields:

- **ID** — unique and stable (`GUI01-QA-01`, `XGUI-QA-01`, `UX-QA-01`, etc.)
- **Scenario** — the realistic user/QA situation
- **Objective** — what risk or behavior the check proves
- **Preconditions** — required project/app state
- **Steps** — concise executable actions
- **Expected result** — observable acceptance criteria
- **Classification** — `A. Automated`, `B. Manual`, `C. Integrated` (multiple allowed)
- **Status** — status vocabulary above
- **Evidence** — existing automated coverage and/or evidence to capture during execution; automation gaps are called out explicitly

During execution, record the actual command/test node IDs, build/commit, date, executor, and evidence location (screenshot/log/output path) against each case or in an attached execution log.

### 2.4 Execution environment and cadence

- **Primary acceptance environment:** packaged Windows desktop application (native file/folder/font pickers and WebView2 behavior are acceptance-relevant). The direct Python development launch is not sufficient for native picker checks (see limitation L-09).
- **Focused execution per milestone:** run the relevant pytest files and frontend check scripts for the affected section; do not run the exhaustive backend suite at every milestone.
- **Full checklist execution:** after GUI-07 implementation and refinement, execute all sections on a single identified build. GUI-05 is already refined; GUI-06 and GUI-07 options must be refined when implemented.
- **No baseline mutation:** acceptance runs should use disposable copies of projects. Do not pollute repository examples with test edits. If any acceptance fixture/sandbox is needed at execution time, create it outside version control and record its location; this checklist does not create fixtures.
- **Keep shared lifecycle scenarios single-covered:** cross-project job isolation, partial-save recovery and conflict-copy checks are defined in GUI03-QA-10, GUI04-QA-09 and GUI05-QA-06; other sections reference them instead of duplicating the same scenario.

Reference focused commands (existing):

```powershell
# Frontend pure-logic/source-guard checks (Node; no browser or React DOM automation)
cd frontend
npm run check:workflow-draft
npm run check:presentation-draft
npm run check:verification-presentation
npm run check:export-presentation
npm run check:layout-utilities
npm run check:dialog-requests
npm run build

# Focused backend app tests
python -m pytest tests/test_app_api.py tests/test_app_projects.py `
  tests/test_app_persistence.py tests/test_app_jobs.py `
  tests/test_app_workflow.py tests/test_app_presentation.py `
  tests/test_app_verification.py tests/test_app_render.py `
  tests/test_app_dialogs.py tests/test_app_file_policy.py `
  tests/test_doctor.py -q
```

> Note: frontend check scripts exercise pure TypeScript modules (draft validation, serialization, status helpers, scrolling math, presentation/verification/export labels, dialog outcome/gate helpers) and, in some `.mjs` wrappers (`check-verification-presentation.mjs`), source-text regression guards. They do **not** mount React, render the UI, drive a browser/WebView2, open native dialogs or run real FFmpeg/Playwright jobs. `tests/test_app_render.py` and `tests/test_app_verification.py` predominantly use injected/fake runners. See §12.4 for automation gaps.

---

## 3. GUI-01 — Application Shell, Dashboard and Project Lifecycle

**Implementation basis:** retrospective — implemented in GUI-01 and later refinements (built frontend served by local app, loopback API with per-launch token, dashboard recent projects, native-picker create/open flow, workspace shell, disabled upcoming sections). Manual visual acceptance from AN-06 was performed on an earlier pass; this checklist re-verifies current behavior.

### GUI01-QA-01 — Fresh launch bootstrap, authenticated local session and boot error recovery

- **Scenario:** Launch the app fresh; confirm the shell bootstraps from the local API; simulate an API/bootstrap failure and recover via retry.
- **Objective:** Verify the application starts cleanly, authenticates its own requests, and handles boot failure without blank/fabricated UI.
- **Preconditions:** Built frontend served by the app; no project open; a way to simulate bootstrap failure (stop API or intercept/block the request).
- **Steps:**
  1. Launch the app and observe the dashboard shell.
  2. Inspect bootstrap requests (`/api/app/info`, current/project, recent) and confirm bearer-token authorization and JSON responses.
  3. Simulate an API/bootstrap failure, reload/launch, and observe the boot error screen.
  4. Restore the API and use Retry.
- **Expected result:** Shell loads without page errors; bootstrap calls are authenticated and no token is exposed in static assets; failure shows an explanatory boot error with Retry rather than blank or fake content; Retry recovers cleanly; token is unique per launch.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_api.py::test_app_info_requires_valid_token`, `::test_token_is_unique_per_application`, `::test_static_frontend_serves_bootstrap_and_blocks_traversal`; manual/integrated launch capture. **Automation gap:** boot error/retry UI is not browser-automated.

### GUI01-QA-02 — Create project with live destination preview and validation

- **Scenario:** Create a new project from the dashboard using the native parent-folder picker and live destination preview.
- **Objective:** Verify safe project creation, validation feedback and immediate workspace entry.
- **Preconditions:** App running; a writable temp parent folder with no conflicting target; native folder picker available (packaged app).
- **Steps:**
  1. Open Create Project. Choose a parent folder via the native picker; confirm the path display is read-only.
  2. Type a valid name and observe the destination preview.
  3. Try invalid names (empty, >64 chars, trailing space/period, forbidden characters, reserved Windows name such as `CON`) and an existing destination.
  4. Create with a valid name.
- **Expected result:** Preview shows the exact destination and problems before submit; invalid names and existing destinations are blocked with field-level messages and create nothing; a valid create creates the project folder and `workflow.yaml`, opens the workspace, and adds the recent entry; no manual path typing is required or offered as the primary flow.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_projects.py::test_create_project_creates_folder_and_opens_it`, `::test_create_project_rejects_invalid_names`, `::test_create_project_rejects_existing_destination`, `::test_preview_reports_destination_and_problems`; `tests/test_app_api.py::test_project_endpoints_lifecycle`; manual native picker on packaged app. **Automation gap:** React form interaction is not automated.

### GUI01-QA-03 — Open existing project, recent history search/availability and missing folders

- **Scenario:** Use the dashboard recent-project list with search and availability filters; open a missing project and a valid project via the native picker.
- **Objective:** Verify discovery/opening is reliable, honest about unavailable projects, and does not invite unsafe manual path entry.
- **Preconditions:** Recent list contains at least one valid project and one whose folder was moved/deleted; extra projects for search/filter.
- **Steps:**
  1. Search by project name; toggle All / Available / Missing filters.
  2. Attempt to open the missing entry; attempt to use any manual path-entry affordance.
  3. Open a valid project through the native project/YAML picker; test a bad/non-project selection.
- **Expected result:** Filters and counts are accurate; missing entries are visibly unavailable and cannot silently open; opening a missing/bad path reports an actionable error without crashing; valid open loads the project; dashboard offers native picker only (no manual path text box).
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `frontend/scripts/layoutUtilities.checks.ts` via `npm run check:layout-utilities` (`filterRecentProjects`); `tests/test_app_projects.py::test_open_project_from_directory_and_file`, `::test_open_project_errors_are_structured`, `::test_recent_projects_persist_across_service_instances`, `::test_recent_store_tolerates_corrupt_history`; `tests/test_app_api.py::test_project_endpoints_lifecycle`; manual UI/picker pass. **Automation gap:** dashboard interaction/render is manual.

### GUI01-QA-04 — Recent-project cap and corrupt-history resilience

- **Scenario:** Build history beyond the cap and corrupt the recent-store file, then relaunch.
- **Objective:** Verify bounded recent history and safe recovery from malformed user-config data.
- **Preconditions:** Isolated config directory (`VOUCHREEL_CONFIG_DIR`) so the user profile is not touched.
- **Steps:**
  1. Create/open more than 12 distinct projects and inspect the recent list.
  2. Corrupt the recent-store JSON in the config directory.
  3. Relaunch the service/app.
- **Expected result:** Recent history keeps at most the 12 newest unique entries; corrupt history is tolerated without crashing and degrades to a safe empty/recovered list; history lives in user config, not inside project folders.
- **Classification:** A. Automated
- **Status:** Planned
- **Evidence:** `tests/test_app_projects.py::test_recent_projects_persist_across_service_instances`, `::test_recent_store_tolerates_corrupt_history`; recent-store implementation in `vouchreel/app/projects.py`.

### GUI01-QA-05 — Workspace navigation and disabled-section honesty

- **Scenario:** Open a project and traverse the workspace sections, including attempts to enter the remaining disabled/upcoming ones.
- **Objective:** Verify navigation reflects only implemented workspaces and upcoming placeholders are honest.
- **Preconditions:** An open project.
- **Steps:**
  1. Visit Overview, Workflow, Presentation, Verification and Export Workspace; confirm each renders its real implemented surface.
  2. Attempt to activate Recording Studio and Narration Studio (the remaining disabled sections).
  3. Inspect placeholder copy and controls, and stale milestone wording on Overview/Upcoming panels.
- **Expected result:** Enabled sections (including Export Workspace) render real implemented content; disabled sections (Recording Studio, Narration Studio) cannot be entered and show an honest Upcoming explanation; no placeholder controls, charts or simulated data appear; section labels correspond to actual implemented surfaces. Stale copy such as "Not available in GUI-1", "only project management is enabled in this milestone", and Overview "next milestones"/"studio is being assembled" text is recorded as a terminology issue (limitation L-08) for a future copy pass — do not change code in this QA pass.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Manual inspection of workspace shell (`Workspace.tsx` `workspaceSections` / `Upcoming` / Overview); historical basis in `docs/milestones/AN-06_GUI-01_PASS1_ACCEPTANCE_AUDIT.md` (deferred sections); GUI-05 Export Workspace implementation basis §7. **Automation gap:** workspace navigation is not automated.

### GUI01-QA-06 — Project overview reflects real document facts and refreshes after save

- **Scenario:** Inspect overview facts for a representative project, edit and save a step in Workflow Editor, then return to Overview and reopen the project.
- **Objective:** Verify overview metrics come from the actual project document and update after saves.
- **Preconditions:** Project with mixed action types, assertions and at least one narrated step.
- **Steps:**
  1. Note overview step/assertion/narration/validation facts.
  2. Edit and save a workflow field; revisit Overview.
  3. Reopen the project from Dashboard/Recent and compare.
- **Expected result:** Overview shows factual counts/state derived from the saved document with no invented metrics; values update after save and survive reopen; empty/missing data renders a safe state.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Manual integrated walkthrough; backing read model covered by `tests/test_app_workflow.py` read-model tests and `tests/test_app_api.py::test_project_endpoints_lifecycle`. **Automation gap:** overview UI rendering/refresh is not automated.

### GUI01-QA-07 — Local API security and integrity baseline

- **Scenario:** Probe the loopback API with missing/incorrect tokens, hostile origins/hosts, traversal paths and malformed requests.
- **Objective:** Verify the local API cannot be driven by untrusted web content and does not leak internals.
- **Preconditions:** Running app with known token; ability to send HTTP requests to its loopback port.
- **Steps:**
  1. Call API endpoints without token and with wrong token.
  2. Send disallowed `Origin` and `Host` headers and a preflight request.
  3. Request static paths containing traversal sequences.
  4. Request an unknown endpoint and inspect error bodies/headers.
- **Expected result:** Missing/invalid token is rejected; only allowed loopback origins are accepted with no wildcard CORS; invalid Host rejected; static traversal blocked; responses use safe error shapes without secrets/stack traces; JSON responses are no-store.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_api.py::test_app_info_requires_valid_token`, `::test_origin_validation_and_preflight_never_wildcard`, `::test_host_header_is_validated`, `::test_api_error_shapes_are_safe`, `::test_static_frontend_serves_bootstrap_and_blocks_traversal`.

### GUI01-QA-08 — Unsaved-change guard when leaving workspace/project

- **Scenario:** Protect unsaved edits in Workflow and Presentation Editors during navigation, project switching, project closing and window/tab unload.
- **Objective:** Verify users cannot accidentally lose unsaved edits, while clean navigation is never obstructed.
- **Preconditions:** Open project with editable workflow steps and presentation fields.
- **Steps:**
  1. Make a Workflow edit without saving; try navigating to Dashboard, opening another project, closing the project, and reloading/closing the tab.
  2. Cancel a prompt (edits remain), then confirm a prompt (leaves/discards as labelled).
  3. Repeat with only Presentation dirty, then with both clean.
- **Expected result:** Leaving with unsaved edits shows a clear confirmation; cancel keeps edits and stays; confirm leaves/discards as labelled; `beforeunload` warns while dirty; clean workspace leaves without prompt.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual UI walkthrough; implementation references in `App.tsx`, `WorkflowEditor.tsx`, `PresentationEditor.tsx` and `docs/milestones/GUI-03_Presentation_Editor_IMPLEMENTATION_REPORT.md` §3. **Automation gap:** no frontend runtime/browser test for dirty guards.

---

## 4. GUI-02 — Workflow Editor

**Implementation basis:** retrospective — implemented across GUI-02 slices and integration acceptance. Supports inspecting and editing existing steps with client + backend validation, sha-checked atomic saves, stale-document recovery, preservation of untouched/unknown fields and shared editor chrome. Structural step add/delete/reorder is **not** implemented (honest UI copy notes steps can be added in a later editing step).

### GUI02-QA-01 — Load complete workflow read model and inspection

- **Scenario:** Open a representative multi-step project and inspect every step/action type in the pipeline and inspector.
- **Objective:** Verify the editor exposes the full effective workflow without silent omission or mutation of raw data.
- **Preconditions:** Project with varied actions, assertions, observe selectors, narration, keyframes and annotations (e.g. a disposable copy of a representative project).
- **Steps:**
  1. Open Workflow section.
  2. Verify order and step badges/labels for all steps.
  3. Select each step; inspect editable fields and read-only context.
  4. Confirm raw unknown fields remain in the document source.
- **Expected result:** All steps appear in order with accurate action/caption facts; inspector shows effective values; read-only factual context (assertions, observe, narration, keyframe, annotations) is visible and never dropped; unowned/unknown fields are preserved in source rather than exposed as fake editable fields.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_workflow.py::test_document_read_model_exposes_effective_workflow_and_raw_source`; `frontend/scripts/workflowDraft.checks.ts` via `npm run check:workflow-draft`; historical basis `docs/milestones/GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md`.

### GUI02-QA-02 — Edit workflow step fields, save and reload

- **Scenario:** Edit representative action and presentation-adjacent fields on existing steps, save, and reload the project/app.
- **Objective:** Verify edits persist safely through the single write path while preserving untouched data and relative paths.
- **Preconditions:** Project with at least two steps and relative asset paths.
- **Steps:**
  1. Change caption, selector/URL/text, scrollY or action-appropriate fields on selected steps.
  2. Save; confirm dirty clears and Saved state appears.
  3. Reopen the project (and optionally run CLI `load_project` on a copy).
- **Expected result:** Save sends one validated patch via `POST /api/projects/update`; edits persist after reload; untouched fields/steps and relative asset paths are preserved; CLI loading still succeeds; no paths are absolutized into YAML.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_workflow.py::test_update_document_persists_edits_and_preserves_untouched_fields`, `::test_update_document_preserves_empty_string_versus_null_text`; `tests/test_app_persistence.py::test_update_preserves_relative_paths_and_unrelated_fields`; `frontend/scripts/check-workflow-draft.mjs`; manual UI confirmation.

### GUI02-QA-03 — Client/backend validation: errors block, warnings do not

- **Scenario:** Enter invalid values per action type and warning-only cases; attempt Save; trigger a backend validation rejection.
- **Objective:** Verify validation guidance is accurate, consistent and blocks invalid writes while permitting legitimate warnings.
- **Preconditions:** Open project with steps of multiple action types.
- **Steps:**
  1. Create field errors (e.g. `click` without selector, malformed numbers/durations).
  2. Observe field/scene indicators and validation summary; check Save is disabled.
  3. Create a warning-only state and confirm Save remains allowed.
  4. Fix errors; confirm indicators clear. Submit an invalid project directly to the API if needed for mapping.
- **Expected result:** Errors are mapped to the affected field/scene and block Save; warnings are visually distinct and do not block Save; info notes are not counted as errors; backend `invalid_project` errors map back to field locations and write nothing.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `frontend/scripts/workflowDraft.checks.ts` / `npm run check:workflow-draft`; `tests/test_app_workflow.py::test_update_document_rejects_invalid_edits_with_field_details`; `tests/test_app_persistence.py::test_invalid_update_leaves_file_untouched`; manual indicator walkthrough.

### GUI02-QA-04 — Stale-document conflict and explicit reload

- **Scenario:** Edit the YAML externally while the editor has unsaved changes, then attempt Save in the UI.
- **Objective:** Verify concurrent external edits never get silently overwritten and recovery is explicit.
- **Preconditions:** Open project; ability to modify the project YAML outside the app on a disposable copy.
- **Steps:**
  1. Make an unsaved UI edit.
  2. Modify `workflow.yaml` externally.
  3. Click Save; observe conflict state. Cancel reload; then repeat and confirm reload.
- **Expected result:** Save is paused on `409 stale_document`; draft is preserved; stale state is explained and Save stays disabled until explicit confirmed reload from disk; cancel preserves the draft; confirm loads latest disk state and clears stale/dirty appropriately; no silent overwrite.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_workflow.py::test_update_document_rejects_a_stale_document_token`; `tests/test_app_persistence.py::test_write_failure_leaves_file_untouched`; manual conflict walkthrough.

### GUI02-QA-05 — Per-step revert, revert-all and clean state

- **Scenario:** Edit multiple steps, use per-step revert and revert-all, cancel a discard confirmation, then confirm.
- **Objective:** Verify revert affordances restore exactly the saved baseline and status reflects dirty/clean accurately.
- **Preconditions:** Saved project with at least three edited/editable steps.
- **Steps:**
  1. Edit multiple steps; use one step's revert. Cancel then confirm.
  2. Use Revert all; cancel, then confirm.
  3. On a clean editor inspect action bar status and Save state.
- **Expected result:** Per-step revert restores that step's saved values without changing other unsaved edits; revert-all restores the saved baseline; confirmations are required before discarding; clean editor shows Saved and disables Save; dirty state clears accurately afterward.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Draft dirty/status logic covered by `frontend/scripts/workflowDraft.checks.ts`; UI confirmation/revert interaction is manual. **Automation gap:** revert UI flow not automated.

### GUI02-QA-06 — Honest scope for structural workflow edits

- **Scenario:** Inspect Workflow Editor for add/delete/reorder step controls and test every visible structural affordance.
- **Objective:** Confirm the editor does not promise unimplemented structural editing and that any limitation is documented rather than concealed.
- **Preconditions:** Open project with multiple steps.
- **Steps:**
  1. Inspect pipeline/inspector for add, delete, reorder controls.
  2. Attempt any offered affordance.
- **Expected result:** No dead controls or fake reorder; editor truthfully communicates that step structural changes are not available in the current editing step (existing copy: "Steps can be added in a later editing step"); only actual capabilities are exposed. Record limitation L-05 and confirm product decision on whether structural edits are required before final acceptance.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual UI + source review of `WorkflowEditor.tsx`; historical scope notes in `docs/milestones/GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md`. **Gap:** architecture recon originally proposed add/reorder/delete; implementation scope differs.

### GUI02-QA-07 — Save failure safety and error handling

- **Scenario:** Attempt saves against a read-only/invalid target or simulated write failure; inspect file and editor state.
- **Objective:** Verify failed saves never corrupt or partially write the project and leave recoverable UI state.
- **Preconditions:** Disposable project copy; ability to make the project file/folder temporarily read-only or inject failure.
- **Steps:**
  1. Make an edit and trigger a save failure.
  2. Inspect the status/error and file on disk; fix the condition and retry Save.
- **Expected result:** File remains untouched and no temp residue remains on validation/write failure; editor remains dirty and shows a retryable error; no false Saved state; after fixing the condition, save succeeds; error copy is safe/actionable.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_persistence.py::test_invalid_update_leaves_file_untouched`, `::test_write_failure_leaves_file_untouched`, `::test_atomic_write_replaces_existing_file`; `tests/test_app_api.py::test_api_error_shapes_are_safe`; optional integrated read-only check.

### GUI02-QA-08 — Shared editor chrome: sticky action bar and inspector auto-scroll

- **Scenario:** Use Workflow Editor in a short/narrow window with a long step pipeline; select offscreen steps and scroll/edit fields.
- **Objective:** Verify shared status/action chrome and inspector scrolling behave predictably.
- **Preconditions:** Project with many steps; window small enough to require inspector scrolling.
- **Steps:**
  1. Observe action bar while scrolling the editor.
  2. Trigger dirty/saving/failed/clean states as feasible; inspect status labels and disabled reasons.
  3. Select steps far above/below viewport and via validation links; edit fields.
- **Expected result:** Sticky Save/Revert bar is visible and reflects Saved / Unsaved changes / Saving… / Save failed accurately; Save disabled when clean, invalid or stale; Revert remains accessible while dirty; selecting an offscreen step reveals its inspector with sticky-header/action-bar margins; already-visible selection does not move the page; editing fields does not auto-scroll.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** Shared visibility/status/save-disabled checks in `frontend/scripts/workflowDraft.checks.ts` (`npm run check:workflow-draft`); manual visual/stickiness verification. **Automation gap:** actual CSS stickiness/viewport behavior is not browser-automated.

---

## 5. GUI-03 — Presentation Editor

**Implementation basis:** retrospective — implemented in GUI-03 plus GUI-03.1 UX refinement and GUI-03.2 branding refinement. Includes storyboard reorder, scene presentation editing, cues/callouts, project presentation/audio settings, inline/sidecar branding with validated custom font upload, live CSS branding preview and contrast guidance, validation/save/stale/revert flows, and CD-01 partial-save reconciliation when a sidecar branding write succeeds but the project-document write fails. No rendered video/frame preview exists; timeline shows authored holds only. Shared dialog/file-policy hardening is implemented in `dialogs.py`/`file_policy.py` with packaged native-picker runtime still unverified (L-09).

### GUI03-QA-01 — Storyboard order and reorder with whole-step preservation

- **Scenario:** Reorder scenes using the drag handle and up/down buttons; save, reload and inspect the YAML/CLI result.
- **Objective:** Verify reordering is safe and preserves complete raw workflow entries.
- **Preconditions:** Project with at least three scenes containing assertions/observe/narration/keyframe or unknown keys.
- **Steps:**
  1. Inspect storyboard scene order and factual flags.
  2. Reorder a middle scene via handle and via up/down; test boundary no-op moves.
  3. Save; reload; inspect saved YAML and load via CLI on a copy.
- **Expected result:** Storyboard shows all scenes in order; reorder moves the whole raw step verbatim (assertions, observe, narration, keyframe, selector, unknown keys); boundary moves no-op; Save persists new order and marks dirty accurately; reload/CLI match; untouched fields survive.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_presentation_scene_reorder_preserves_whole_steps`; `frontend/scripts/presentationDraft.checks.ts` via `npm run check:presentation-draft` (`moveScene`, keys); manual drag/button check.

### GUI03-QA-02 — Edit scene presentation fields and preserve untouched data

- **Scenario:** Edit caption, chapter, pause, zoom, transition (including clearing to project default) and highlight on representative scenes; save and reload.
- **Objective:** Verify scene-level presentation edits persist correctly without disturbing unowned fields.
- **Preconditions:** Multi-scene project with raw fields the editor does not own.
- **Steps:**
  1. Change scene fields; set a transition override then clear it.
  2. Save and reload.
  3. Inspect YAML and reopen in Presentation/Workflow.
- **Expected result:** Values validate and persist; clearing transition writes `null` (project default); untouched raw fields, other steps and unrelated project sections are preserved; reopened values match; dirty/saved status accurate.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_presentation_read_model_and_scene_edits_persist`; `frontend/scripts/presentationDraft.checks.ts` serialization/null behavior; manual UI smoke.

### GUI03-QA-03 — Timed cues and callouts (annotations)

- **Scenario:** Add/edit/remove caption cues and callouts (text, placement, start, optional end, gap offset), test invalid timing and empty states; save/reload; confirm engine consumption.
- **Objective:** Verify cue/callout editing is honest, validated and persists into the fields consumed by rendering.
- **Preconditions:** Multi-scene project; some scenes without cues/callouts.
- **Steps:**
  1. Add/edit cues and callouts; try ending before start and invalid numeric input.
  2. Remove a callout/cue and add another; check ids/states and empty panels.
  3. Save/reload; verify callouts are consumed by annotation timing (automated test).
- **Expected result:** Cues/callouts validate (blocking invalid timings) and persist; IDs remain stable and not reused after removal; callouts are distinctly labelled from highlights; annotation timing engine consumes saved callouts; empty states explain absence without fake items.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_callout_persistence_is_consumed_by_annotation_timing`, `::test_presentation_validation_errors_reject_without_writing`; `frontend/scripts/presentationDraft.checks.ts`; manual cue/callout UI check.

### GUI03-QA-04 — Project presentation settings, audio levels and CLI compatibility

- **Scenario:** Edit visual toggles, cursor/transition/easing/camera settings, caption line limit, opening/closing cards and audio volumes; save and reload; load via CLI.
- **Objective:** Verify project-level presentation settings persist and remain compatible with the CLI loader.
- **Preconditions:** Project with background audio path configured and opening/closing card fields.
- **Steps:**
  1. Edit project presentation settings and volumes.
  2. Save; reload; inspect YAML/CLI load on a copy.
- **Expected result:** Settings persist and reload; `audio.background` raw path is preserved (not absolutized); CLI `load_project` succeeds; opening/closing fields display authored values accurately without claiming rendered output.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_presentation_project_settings_persist_and_remain_cli_compatible`; presentation draft serialization checks; CLI compatibility via loader test.

### GUI03-QA-05 — Branding editing: inline and sidecar safety

- **Scenario:** Edit branding in an inline-branded project; then edit branding in a project using `branding: branding.yaml` sidecar; verify stale protection and preservation.
- **Objective:** Verify inline vs sidecar branding writes follow the correct path without duplication or data loss.
- **Preconditions:** Two disposable projects: one inline branding, one sidecar branding with unrelated extra sidecar keys.
- **Steps:**
  1. Edit inline name/colours/font; save/reload.
  2. Edit sidecar project's branding; save/reload; inspect project YAML and sidecar file.
  3. Simulate stale project/sidecar hash; submit invalid branding.
- **Expected result:** Inline edits write the project document; sidecar edits write only the sidecar via the dedicated endpoint, leaving the project YAML sidecar reference untouched/not duplicated; unrelated sidecar keys preserved; no-op save does not rewrite; stale hashes rejected without overwrite; invalid branding rejected without writing; CLI reads updated sidecar.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_presentation_sidecar_branding_reference_is_preserved`, `::test_sidecar_branding_is_editable_without_touching_project_yaml`, `::test_presentation_validation_errors_reject_without_writing`; stale sidecar/document assertions in `tests/test_app_presentation.py`; historical basis GUI-03 report §2. Combined sidecar-branding + document partial failure is covered by GUI03-QA-10 (CD-01).

### GUI03-QA-06 — Supported fonts, validated custom font upload and native picker

- **Scenario:** Choose System Default/supported font; upload a valid custom TTF/OTF through the native font picker; test duplicate names, replace/remove, invalid files and a legacy unsupported family.
- **Objective:** Verify font selection and upload are validated, project-scoped and safe.
- **Preconditions:** Disposable project; valid TTF/OTF and invalid files (wrong extension, empty/corrupt, >20 MB); packaged Windows app for native picker.
- **Steps:**
  1. Inspect font dropdown; select System Default and a supported family.
  2. Choose Custom Font via native picker with a valid font; upload; check project `fonts/` and saved reference; upload the same filename again.
  3. Try invalid/ext unsupported/corrupt fonts; test replace/remove; inspect a project with an unsupported legacy family.
- **Expected result:** Dropdown lists only supported renderer families, System Default (Arial) and Custom Font; upload stores a validated copy in project `fonts/` with duplicate-safe naming and never overwrites; saved reference is project-relative with forward slashes (no absolute path); errors surface inline; unsupported legacy family is shown loudly and not silently rewritten or accepted; packaged native picker works (development-launch caveat L-09).
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_supported_fonts_are_real_renderer_families`, `::test_font_upload_copies_valid_font_and_avoids_duplicate_names`, `::test_font_upload_rejects_invalid_files_and_missing_project`, `::test_sidecar_custom_font_reference_stays_relative_and_preserves_fields`; `tests/test_app_api.py::test_font_upload_endpoint_requires_open_project`, `::test_font_upload_endpoint_copies_and_saves_relative_reference`, `::test_dialog_endpoints_use_injected_callbacks`; manual native picker on packaged app.

### GUI03-QA-07 — Live branding preview, contrast warning and usage guidance

- **Scenario:** Edit branding colours and font, including invalid hex and low-contrast pairs; inspect preview, contrast warning and colour usage help; save.
- **Objective:** Verify the branding preview is accurate, helpful and does not block legitimate warning-level choices.
- **Preconditions:** Project open in Presentation Editor.
- **Steps:**
  1. Change accent/background/foreground colours; observe live preview and contrast ratio.
  2. Enter invalid hex; choose low-contrast pairing (<4.5:1); change font family.
  3. Save and confirm warning does not block.
- **Expected result:** Preview updates live from unsaved draft values showing background/foreground/accent roles, brand text, opening card and selected font family; WCAG contrast ratio is computed and low contrast warns without blocking save; invalid hex falls back with explicit note; colour usage descriptions match real renderer consumption; preview is labelled as a CSS swatch, not a rendered frame.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `frontend/scripts/presentationDraft.checks.ts` colour contrast/luminance/warnings checks (`npm run check:presentation-draft`); manual visual comparison; GUI-03 report §2 branding refinement details.

### GUI03-QA-08 — No fabricated preview or timing claims

- **Scenario:** Inspect storyboard, timeline strip, scene inspector and read-only context for any implied rendered preview, measured timing or media.
- **Objective:** Verify the Presentation Editor stays honest about what exists before rendering.
- **Preconditions:** Project with opening/closing cards, pauses, zoom, keyframes and narration flags.
- **Steps:**
  1. Inflate/observe storyboard cards and timeline strip.
  2. Inspect zoom/framing and branding areas; look for video/frame previews or thumbnails.
  3. Check read-only keyframe/narration/assertion indicators.
- **Expected result:** No video/frame preview or thumbnail promise exists; timeline strip shows authored holds only (cards + pause) explicitly labelled, not measured capture/narration timing; zoom/framing explained as applied at render; keyframe/narration/assertion context is read-only and factual; no fake waveforms, durations or media.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual UI/source review; documented limitations in `docs/milestones/GUI-03_Presentation_Editor_IMPLEMENTATION_REPORT.md` §2. **Automation gap:** honesty copy has no automated guard.

### GUI03-QA-09 — Presentation validation, save lifecycle, stale/revert/dirty flows

- **Scenario:** Exercise invalid edits, valid save, empty patch, stale conflict, single-scene revert, revert-all and leave guard in Presentation Editor.
- **Objective:** Verify the full presentation editing safety lifecycle matches Workflow Editor.
- **Preconditions:** Disposable multi-scene project; ability to modify YAML externally.
- **Steps:**
  1. Create local validation errors (cue timing, zoom, colour, etc.); confirm Save disabled and links locate fields.
  2. Fix and Save; verify patch/sha and persistence.
  3. Repeat an unchanged Save (empty patch no write).
  4. Simulate stale conflict; cancel/confirm reload.
  5. Edit multiple scenes; revert one scene (order kept); revert all; try leaving dirty.
- **Expected result:** Local errors block and link to scene/field; backend `invalid_project` maps to same locations; Save sends only changed fields with sha and clears dirty on success; empty patch resets baseline without writing; stale conflict preserves draft and requires confirmed reload; single-scene revert restores values while keeping current order; revert-all restores baseline; leaving with dirty edits prompts and `beforeunload` warns.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `frontend/scripts/presentationDraft.checks.ts` patch/no-op/revert/dirty/status checks; `tests/test_app_presentation.py::test_presentation_validation_errors_reject_without_writing` and stale rejection assertions; `tests/test_app_workflow.py::test_update_document_rejects_a_stale_document_token` (shared save path); manual UI lifecycle.

### GUI03-QA-10 — Sidecar branding partial-save recovery (CD-01)

- **Scenario:** In a sidecar-branded project, edit branding and a project-document field together and save. The branding sidecar write succeeds but the document persistence fails (e.g. the document is made stale concurrently or the write errors). Inspect files, message, retry and reload.
- **Objective:** Verify a successful sidecar write is reconciled and reported as partial success so pending document edits can be retried without stale-token dead-ends or lost edits.
- **Preconditions:** Disposable project using `branding: branding.yaml` with unrelated sidecar keys; ability to force the document save to fail after the sidecar request succeeds (injected failure or external change to `workflow.yaml`).
- **Steps:**
  1. Edit a sidecar branding field (for example accent/name) and a document-owned presentation field (for example opening title or scene caption) in one unsaved draft.
  2. Trigger Save with the document update forced to fail after the sidecar update succeeds (test build injected failure, or concurrent external edit producing stale project hash).
  3. Inspect `branding.yaml`, `workflow.yaml`, the action-bar status, dirty state and failure banner/message.
  4. Retry Save without reloading; then reload/reopen the project and inspect both files and the read model.
- **Expected result:** The sidecar branding change persists and unrelated sidecar keys are preserved; the failed document write leaves `workflow.yaml` unchanged; the editor reconciles its document baseline from the successful branding response while keeping pending document edits; the UI reports partial success explicitly ("Branding was saved, but the presentation document could not be written. Your document edits are still pending; save again to complete.") rather than generic Save failed/`stale_document`; retry with the current sidecar sha succeeds, persists the remaining document edits, and clears dirty/partial state; reload shows both changes; no branding or document edits are silently lost and no stale-token dead-end remains.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_presentation.py::test_sidecar_branding_persists_when_document_update_fails` (service-level sidecar persistence, retry with current sidecar sha and subsequent document update); `PresentationEditor.tsx` partial-success reconciliation and `partial_success` failure kind; `tests/test_app_presentation.py::test_sidecar_branding_is_editable_without_touching_project_yaml`, `::test_presentation_sidecar_branding_reference_is_preserved`; manual/integrated forced partial-failure scenario. **Automation gap:** the frontend partial-success reconciliation and message are not covered by a React test or pure TypeScript check; execute the UI scenario and record file hashes/values and messages (audit QA-X-02, R-08).

---

## 6. GUI-04 — Verification Editor

**Implementation basis:** retrospective — GUI-04.1 verification service/read model and Verification Editor exist with tests and UI, but no dedicated milestone implementation/acceptance report was found under `docs/milestones/` (limitation L-11). The editor reads `verification-report.json` verbatim, shows the five closed outcomes, guards stale reports, and only links to workflow steps when the report matches the current project. Verification runs as a non-cancellable tracked job. Active-job read model is project-scoped by unique project path and the editor's load/poll identity guards generation/path changes (CD-02 remediation). Evidence is text-only; there is no media/artifact viewer yet. Shared dialog/file-policy hardening is present; packaged native-picker runtime remains unverified (L-09).

### GUI04-QA-01 — Run verification as a tracked job and read report verbatim

- **Scenario:** Run verification from the Verification section for a saved project with assertions; observe job lifecycle and output files; attempt a second concurrent run.
- **Objective:** Verify GUI-driven verification produces a real report matching the CLI/engine, using a fresh run directory.
- **Preconditions:** Open project with saved assertions and working start URL/browser; no verification job running.
- **Steps:**
  1. Open Verification; inspect no-report/empty state if applicable.
  2. Start Run verification; observe job state polling and UI state.
  3. After completion inspect `output/verification/run-.../verification-report.json` and `events.jsonl` and compare displayed overall/counts.
  4. Start a second run while one is active (or inject slow runner).
- **Expected result:** Run creates a tracked non-cancellable job on a worker thread with polling until terminal; each run allocates a fresh empty `output/verification/run-...` directory; report statuses/reasons/evidence displayed verbatim without recomputation; overall/assertion/step counts come from the report; a concurrent run is refused; success/failure job messages are honest; unsaved drafts are never run.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_run_produces_report_read_back_verbatim`, `::test_concurrent_run_is_refused_and_failure_is_safe`; `tests/test_app_jobs.py` lifecycle tests; `vouchreel/app/verification.py`; manual integrated run.

### GUI04-QA-02 — Five outcome states are distinct and explained honestly

- **Scenario:** Inspect reports/steps covering `PASS`, `FAIL`, `UNVERIFIED`, `OBSERVED` and `NOT_ASSERTED` at overall/step/assertion level.
- **Objective:** Verify outcome vocabulary and helper copy are truthful and visually distinguishable.
- **Preconditions:** Fixture/real reports covering each status (including a step with no assertions and a project with no assertions).
- **Steps:**
  1. Render/inspect each status in summary, matrix and step detail.
  2. Check labels, colour/class grammar and helper sentences against report counts.
  3. Confirm non-PASS outcomes are not styled or worded as passes.
- **Expected result:** All five statuses have distinct labels/classes and consistent visual grammar; helper copy uses actual report counts (e.g. "All N assertions passed", "x passed, y failed", "workflow ran without verification assertions", "No verification assertion was specified"); `UNVERIFIED`/`NOT_ASSERTED`/`OBSERVED` are clearly not `PASS`; empty assertion state is explained.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `frontend/scripts/verificationPresentation.checks.ts` via `npm run check:verification-presentation` (five labels/classes distinct, overall/step/assertion messages and counts); manual visual matrix inspection. **Automation gap:** rendered colour/contrast is not automatically verified.

### GUI04-QA-03 — Report detail: assertions, evidence fields and stop metadata

- **Scenario:** Open report details for a mixed-result report and for a stopped execution; inspect assertions, evidence fields, warnings and technical details.
- **Objective:** Verify all reported facts (including execution stop) are surfaced without invention or omission.
- **Preconditions:** Report with passing/failing/unverified assertions, URL before/after, stability warnings and contradictions if available; a stopped-execution report (or injected runner output/log) as feasible.
- **Steps:**
  1. Expand step/assertion details; compare with `verification-report.json`.
  2. Inspect `execution.stopped` presentation and unexecuted steps.
  3. Open technical details/JSON.
- **Expected result:** Assertions show status/reason/expected/observed/evidence refs from the report; URL before/after, unverified changes, contradictions, stability and warnings display truthfully; a stopped execution surfaces a clear banner and unexecuted steps remain `UNVERIFIED` (`step_not_run`) rather than being hidden or turned into failures; technical details are readable; counts match report.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `frontend/scripts/verificationPresentation.checks.ts` assertion/step messages and counts; engine foundations `tests/test_verification.py`, `tests/test_verification_execution.py` (report/stop metadata); manual detail inspection. **Automation gap:** React report-detail rendering is not automated.

### GUI04-QA-04 — Evidence accessibility and text-only limitation

- **Scenario:** Inspect evidence references and keyframe references in a report; attempt to open associated media/files from the UI.
- **Objective:** Confirm evidence that exists is accessible/readable and that missing media capability is not faked.
- **Preconditions:** Report containing assertion evidence, event references and a keyframe reference.
- **Steps:**
  1. Inspect event/evidence list and keyframe reference.
  2. Attempt to open an image/file link or navigate to raw evidence artifacts.
- **Expected result:** Evidence references and event entries are readable (scrollable, not truncated beyond usability); keyframe reference is shown honestly as text/reference only; no broken image/player or claimed file access; the absence of direct media access is recorded as a known limitation/gap (L-02) for a future artifact/media viewer. Do not mark any nonexistent file-opening capability as passed.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual UI/source inspection (`VerificationEditor.tsx` / verification presentation helpers); architecture gap: project-scoped artifact endpoint (B2 in `docs/milestones/GUI-02_WORKSPACE_ARCHITECTURE_RECONNAISSANCE.md` §13.1) not implemented. **Automation gap:** evidence viewer/artifact access does not exist.

### GUI04-QA-05 — Stale report detection and navigation gating

- **Scenario:** View a report, edit/save the project so the document hash changes, return to Verification; inspect stale banner and step links; then run verification again.
- **Objective:** Verify outdated reports are clearly marked and cannot masquerade as current evidence.
- **Preconditions:** Existing report matching current project; editable project.
- **Steps:**
  1. Edit and save a workflow field in Workflow Editor.
  2. Return/refresh Verification and inspect banner, steps and workflow-step links.
  3. Rerun verification and inspect afterward.
- **Expected result:** Report is still readable but shown as stale when `matchesCurrentProject === false` (hash mismatch); workflow-step navigation is disabled/hidden for stale or unknown freshness and out-of-range steps; only fresh in-range steps link; after a new matching run, stale banner clears and navigation re-enables.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_report_becomes_stale_after_project_edit`; `frontend/scripts/verificationPresentation.checks.ts` (`canNavigateToWorkflowStep` true/false/null/out-of-range); manual UI check.

### GUI04-QA-06 — Verification outcomes are non-overridable

- **Scenario:** Inspect all verification UI controls and API/service behavior for any way to accept, approve, edit or override an outcome.
- **Objective:** Prove results are read-only engine facts and can only change via a real rerun.
- **Preconditions:** Completed verification report with at least one failing/unverified step.
- **Steps:**
  1. Inspect report UI for override/edit/accept controls; try any interactive status elements.
  2. Review API surface/service for mutation endpoints to change report status.
  3. Confirm a rerun writes a new report rather than editing the old one.
- **Expected result:** No UI control or service/API endpoint accepts, edits or overrides any of the five outcomes; reports are displayed verbatim and read-only; changing results requires editing/re-running verification, producing a new report; stale report is never relabelled as passing.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_run_produces_report_read_back_verbatim` (no recomputation); review of `vouchreel/app/verification.py` (only latest/start_run, no report mutation) and Verification UI; manual/source audit. **Automation gap:** no UI-level regression test asserting absence of override controls.

### GUI04-QA-07 — Empty, invalid and error states

- **Scenario:** Exercise Verification with no report, a corrupt/unrecognised report file, no open project and a failed runner.
- **Objective:** Verify failures are reported safely without fabricated reports or crashes.
- **Preconditions:** Disposable project; ability to write/remove `output/verification` contents and call API without an open project.
- **Steps:**
  1. Open Verification with no report.
  2. Place a malformed/unrecognised `verification-report.json` in a discovered location and refresh.
  3. Call verification endpoints with no open project.
  4. Trigger a run failure (or rely on injected failure test) and observe UI/job.
- **Expected result:** No report shows an explanatory empty state (`available: false`); corrupt/unrecognised report produces a safe validation/read error rather than serving garbage; no-project calls return structured conflict errors; run failure fails the job with a friendly safe message and creates no fabricated report; app stays usable.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_verification_requires_open_project`, `::test_no_report_yet_is_available_false`, `::test_invalid_report_file_is_reported_not_served`, `::test_concurrent_run_is_refused_and_failure_is_safe`; `tests/test_app_api.py::test_api_error_shapes_are_safe`; manual state check.

### GUI04-QA-08 — Run lifecycle, reattachment and no-cancel honesty

- **Scenario:** Start a verification run, navigate away and back/reload while it is active, and inspect cancel/progress affordances.
- **Objective:** Verify job state is tracked across UI navigation and the UI does not promise cancellation it cannot perform.
- **Preconditions:** Slow/injected verification runner or a sufficiently long real run.
- **Steps:**
  1. Start verification; navigate to another section and back; reload the workspace/app if feasible.
  2. Look for cancel and fabricated percentage/progress controls.
  3. Observe terminal success/failure updates.
- **Expected result:** Active verification job for the current project is reattached/loaded on mount and polled until terminal; navigation does not lose job tracking; no cancel button is offered because verification has no cooperative cancel hook (cancellable=false); no simulated progress percentages; terminal state updates UI and refreshes report availability; cross-project attribution/switch behavior is covered by GUI04-QA-09. Closing/relaunching the app during a run loses in-memory job tracking (no resume) and may leave an incomplete run directory; verify packaged shutdown/restart separately (L-14, R-05) without claiming success.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_concurrent_run_is_refused_and_failure_is_safe`; `tests/test_app_jobs.py` lifecycle/cancellation model; `vouchreel/app/verification.py` (cancellable=False, active-job check); manual integrated navigation; packaged shutdown/restart runtime smoke (R-05). **Known limitations:** L-03, L-14.

### GUI04-QA-09 — Cross-project verification isolation and stale-response protection (CD-02)

- **Scenario:** Start a slow verification run in project A, then switch to project B (including a project with the same display name but a different path) while A's job is active or while loads/polls are in flight. Attempt Run in B, inspect banners/buttons/read-model attribution, switch back and forth (A→B→A), and let A finish.
- **Objective:** Verify verification active-job state and UI are scoped by unique project path, no job/report is misattributed across projects, stale responses cannot overwrite current state, and the global single-run refusal is explained neutrally.
- **Preconditions:** Two projects (including a same-name/different-path pair); slow/injected verification runner or long real run; running app token/port; disposable state.
- **Steps:**
  1. Open project A and start verification; record job ID and confirm A's read model reports its own `activeJob`.
  2. Switch to project B (create/open another project, and repeat with same display name in a different parent path) while A's job is active; inspect Verification banner, Run button and `activeJob`.
  3. Attempt Run in B; record status/code/message. Switch back to A while A is still active and confirm A discovers/reattaches its own job.
  4. Switch A→B→A while an in-flight load/poll from the previous identity is pending; then let A reach terminal and inspect B/A state and reports.
- **Expected result:** Active-job read model is project-path scoped: B returns `activeJob: null` and shows no "Verification is running" banner or Run disabled for A's job, even when display names match; A still discovers its own job and reattaches. A Run attempt in B under the global single-run policy returns `verification_already_running` with neutral conflict copy ("A verification run is already in progress. Wait for it to finish before starting another.") and B remains usable; no "for this project" misattribution. In-flight loads/polls from a previous project path or generation are discarded (including after A→B→A), so stale responses cannot overwrite state or refresh the wrong project. Terminal completion clears active state; B can start its own run after A finishes; reports remain project-scoped; no cancel is promised (L-03).
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_cross_project_verification_isolation`, `::test_cross_project_verification_switch_back_and_forth`, `::test_cross_project_verification_same_name_different_path`; `frontend/scripts/verificationPresentation.checks.ts` (`verificationPollIsCurrent` same-name/different-path, in-flight project switch, A→B→A generation; `npm run check:verification-presentation`); source regression guards in `frontend/scripts/check-verification-presentation.mjs`; `VerificationEditor.tsx` active identity/generation guards and `Workspace.tsx` keyed remount; `vouchreel/app/verification.py` `_active_projects` + project-scoped `latest.activeJob`; manual/integrated project-switch walkthrough. **Automation gap:** React/browser project-switch UI and in-flight polling are not executed automatically; packaged desktop behavior remains runtime-unverified (R-06).

---

## 7. GUI-05 — Render & Export Studio (Export Workspace)

**Implementation basis:** implemented — GUI-05 slices 1–4 plus later file/dialog and export-presentation hardening. The `export` section is enabled as **Export Workspace** and integrates the existing render engine: read-only preflight (doctor checks plus managed-narration approval/preflight state), Render walkthrough as a tracked non-cancellable job, the five-stage ladder (Preflight → Capture → Compose → Encode → Validate), truthful capture `Step N of M` when events supply it, fresh per-run output directories with manifests/reports, saved-document hashing and staleness, latest result review with authenticated video preview and typed artifacts, output facts (resolution/frame rate/duration/audio/warnings/notes), explicit Open folder, and honest empty/failed/incomplete/stale/error states. No cancel control, percentage or ETA is offered (L-13). Packaged WebView2 playback/open-folder and real Windows preflight remain runtime-unverified (R-13, R-14): backend tests use injected/fake runners and frontend checks are pure TypeScript. Shared file-policy containment and dialog hardening are present; packaged native picker runtime is unverified (L-09, R-02).

### GUI05-QA-01 — Preflight checklist reflects real readiness

- **Scenario:** Open Export Workspace for a project with real doctor and managed-narration readiness conditions; inspect preflight before rendering and after changing the environment.
- **Objective:** Verify preflight summarizes actual blockers/warnings and unavailable states instead of fabricated readiness, and never starts a render or writes project files.
- **Preconditions:** Renderable project with known doctor state (e.g. missing dependency) and narration approval/preflight state; disposable copy; packaged Windows target for real environment checks.
- **Steps:**
  1. Open Export Workspace and observe preflight loading → ready / not ready / unavailable states and the Refresh control.
  2. Compare displayed checks, blocking/warning counts and narration message/reasons with doctor results and approval state; confirm preflight is read-only and uses the saved project (edit externally and refresh).
  3. Resolve a blocker and refresh; separately inject unavailable/malformed preflight results and confirm safe state and retry.
- **Expected result:** Preflight lists real doctor checks and managed-narration readiness/reasons from the saved project, distinguishes blocking failures from advisory warnings, explains why rendering is disabled, and updates on Refresh; unavailable/malformed preflight is never treated as ready and a later successful refresh can restore readiness; render action is enabled only when ready and no active job exists; no hard-coded readiness, no project writes and no automatic render start.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_render.py::test_preflight_ready_environment`, `::test_preflight_uses_saved_project_after_external_edit`, `::test_preflight_missing_required_dependency_is_completed_not_ready`, `::test_preflight_managed_narration_not_ready`, `::test_default_preflight_runner_reuses_doctor_and_is_read_only`, `::test_default_preflight_managed_narration_is_read_only`, `::test_preflight_unavailable_and_malformed_results_are_safe`; `frontend/scripts/exportPresentation.checks.ts` preflight states/action gating and `narrationBlockerExplanation` CLI-accurate blocker guidance (`npm run check:export-presentation`); navigation-based preflight refresh on section activation (`ExportWorkspace.tsx` section-lifecycle effect); manual/integrated real Windows preflight and retry to be recorded. **Automation gap:** React preflight rendering and real Windows environment/preflight UI are manual (R-14).

### GUI05-QA-02 — Render as tracked job with truthful stages, fresh run directory and reattachment

- **Scenario:** Start a render and observe job state, stage indicators and capture progress; verify directory allocation, concurrent-start behavior, navigation/reattachment and cancel/percentage honesty.
- **Objective:** Verify rendering uses the shared job/run-directory infrastructure, reports only real progress, reattaches to the owning project's active job and never promises cancellation or fabricated percentages.
- **Preconditions:** Renderable project; ability to inject a slow/failing runner or use a real render; disposable copy; running app token/port.
- **Steps:**
  1. Start Render; observe active job/progress and the five-stage ladder.
  2. Compare stage and capture `Step N of M` text with actual engine events/logs; test missing, partial and malformed event lines.
  3. Verify each attempt writes to a fresh empty run directory and writes manifest/report atomically; never reuses a non-empty directory.
  4. Attempt a second start in the same project while active; then navigate away and back/reload during an active run and observe reattachment/terminal refresh.
  5. Inspect for cancel, percentage or ETA controls; confirm poll failures preserve the last known state and retry.
- **Expected result:** Render runs as a tracked job (`cancellable: false`, no cancel route/UI) into a fresh unique empty run directory; non-empty directories are never reused; stage ladder reflects real stages (Preflight → Capture → Compose → Encode → Validate) and capture `Step N of M` appears only when event data supplies it; missing/malformed/partial progress stays neutral and never invent steps; no fabricated percentage, ETA or success (L-13); same-project concurrent start is refused with `render_already_running` and active-job read model; active job for the current project is reattached/polled on mount and after navigation, poll errors keep last known state with visible retry notice, and terminal completion clears active state/refreshes result. Cross-project conflict copy/visibility is covered by GUI05-QA-06. Closing the app mid-render interrupts the daemon job and leaves a partial run directory; verify packaged shutdown/restart separately without claiming success (L-13, L-14, R-05).
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_render.py::test_render_success_report_manifest_and_read_model`, `::test_runs_use_fresh_unique_directories_and_never_overwrite`, `::test_default_runner_delegates_to_cli_pipeline_and_writes_report`, `::test_render_progress_exposes_stages_and_capture_steps`, `::test_render_progress_handles_missing_and_empty_events_file`, `::test_capture_failure_progress_is_truthful_and_terminal`, `::test_two_argument_runners_remain_compatible_and_progress_never_leaks`, `::test_concurrent_render_is_refused_and_active_job_is_reported`, `::test_manifest_and_report_use_atomic_writes`; `tests/test_app_jobs.py` lifecycle; `frontend/scripts/exportPresentation.checks.ts` stage/capture/poll/action checks (`npm run check:export-presentation`); `ExportWorkspace.tsx` polling/remeasurement. **Automation gap:** rendered React progress/navigation/reattachment and real engine progress are manual/integrated (R-04); packaged shutdown/restart during an active render is runtime-unverified (R-05, L-13/L-14).

### GUI05-QA-03 — Successful render: video preview, typed artifacts and output facts

- **Scenario:** Complete a real render, inspect video preview/artifact access and output facts, then make the saved project stale and inspect a second attempt.
- **Objective:** Verify the finished deliverable is previewable/accessible in the app and reported truthfully from real output/validation data.
- **Preconditions:** Renderable project with working FFmpeg/browser; packaged Windows app for WebView2 codec/playback check; disposable copy.
- **Steps:**
  1. Render to completion and observe the clear completed state.
  2. Play/seek `walkthrough.mp4` in the preview via the authenticated project-scoped artifact URL; inspect typed supporting artifacts (keyframes sorted, images/text/binary/report) and download/preview actions; test a missing/moved artifact error.
  3. Compare output facts (resolution, frame rate, duration, audio, validation/decode result, warnings/notes) and listed artifacts with `validate_output`/report/manifest and files on disk, including optional-evidence omissions.
  4. Edit/save the project after render; re-open Export and inspect the stale banner; start a second attempt and confirm updated saved-document hash/fresh run.
- **Expected result:** Completion is clearly presented only when the run actually validated; `walkthrough.mp4` plays/seeks in packaged WebView2 with working H.264/AAC support (or a truthful supported-path error rather than a broken promise — R-13); output facts match the real report/manifest/`validate_output` (resolution, frame rate, duration, audio, validation) and omit unavailable optional evidence without fabrication; warnings/notes are surfaced truthfully; typed side artifacts are listed/accessible only when present and never expose filesystem paths; a saved-project hash change produces a visible stale banner; a second render uses a fresh directory and the updated saved hash; no success facts are shown for incomplete/failed output.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_render.py::test_render_success_report_manifest_and_read_model`, `::test_output_facts_can_omit_optional_evidence`, `::test_render_read_model_lists_existing_typed_artifacts`, `::test_saved_document_hash_staleness_after_project_edit`, `::test_second_attempt_hashes_updated_saved_document`, `::test_artifact_full_get_head_and_range_requests`, `::test_artifact_oversized_range_values_saturate_or_reject`, `::test_artifact_large_file_streams_without_read_bytes`, `::test_default_runner_delegates_to_cli_pipeline_and_writes_report`; `frontend/scripts/exportPresentation.checks.ts` output facts/notices/artifact-kind/keyframe ordering/blob store/stale checks; `ExportWorkspace.tsx` preview/actions. **Automation gap:** real FFmpeg/Playwright render and packaged WebView2 H.264/AAC playback/download are runtime-unverified (R-04, R-13); tests use injected/fake runners.

### GUI05-QA-04 — Render failure, incomplete and invalid output presentation

- **Scenario:** Force a render failure (e.g. bad selector, missing dependency, FFmpeg error), and exercise failed/incomplete/unvalidated/malformed output and manifest-write failure states; then recover with a new attempt.
- **Objective:** Verify failures are honest, actionable, diagnosable and never presented as success or valid partial video.
- **Preconditions:** Project/setup that fails deterministically; ability to inject runner/validation/manifest failures or edit disposable output manifests; disposable copy.
- **Steps:**
  1. Start a render to failure; inspect job/run state, failure message/code and listed failure artifacts.
  2. Exercise incomplete states (run directory/manifest missing), malformed manifest/report, unvalidated output and manifest-write failure.
  3. Confirm no completion/success presentation and no partial video is listed as valid; inspect allowlisted safe error payload.
  4. Fix the condition and start a new attempt; confirm a distinct fresh run directory and recovery.
- **Expected result:** Job enters failed state with an actionable, allowlisted user-facing message and no leaked internals/secrets/tracebacks; failure artifact/log is surfaced when produced; failed runs list failure artifacts but never partial video; missing manifest is reported as incomplete (not success); malformed manifest/report is a safe error; unvalidated output and manifest-write failure are reported as failure without success facts; previous output remains diagnosable and a subsequent attempt allocates a distinct fresh directory and can succeed.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_render.py::test_failed_render_manifest_and_safe_error_without_success`, `::test_unvalidated_output_is_failure_and_next_attempt_is_distinct`, `::test_narration_failure_maps_to_safe_code`, `::test_missing_manifest_is_reported_incomplete_not_success`, `::test_malformed_manifest_is_safe_error`, `::test_manifest_write_failure_never_reports_success`, `::test_failed_run_lists_failure_artifacts_but_never_partial_video`, `::test_failed_manifest_error_payload_is_allowlisted`, `::test_capture_failure_progress_is_truthful_and_terminal`; `frontend/scripts/exportPresentation.checks.ts` output facts/notices/start-error checks; manual integrated forced failure and recovery (R-04, R-08). **Automation gap:** rendered React failure UI is manual; real failure modes are runtime-unverified.

### GUI05-QA-05 — Output access, artifact security and open-folder safety

- **Scenario:** Use the post-render open-folder action and probe artifact/open-folder endpoint access controls, range/streaming behavior and output-root link handling.
- **Objective:** Verify local file/media access is explicit, authenticated, allow-listed, containment-enforced and project-scoped.
- **Preconditions:** Completed render (and a failed run for failure artifacts); running app token/port; disposable project; packaged Windows app for Explorer check.
- **Steps:**
  1. Trigger "Open folder" and confirm it requires explicit user action and never opens automatically; test unsupported/failure and unknown/traversal/symlink runs.
  2. Request artifact endpoints without token, with wrong/unknown run IDs/artifact keys, traversal/outside-project paths, symlink escapes, cross-project access and non-allow-listed files.
  3. Exercise full GET, HEAD, Range (including oversized ranges) and large-file streaming; confirm path/secret never leaks.
  4. Confirm same-origin media loads under CSP without broadening to arbitrary file access; verify linked `output/render` roots/runs are rejected for new runs and ignored in discovery.
- **Expected result:** Opening Explorer happens only via explicit action and reports unsupported/failure safely; artifact endpoint requires auth, serves only allow-listed typed artifacts inside the owning project's run directory and rejects unknown runs/keys, traversal, outside paths and symlink escapes without leaking paths; GET/HEAD/Range/oversize/large streaming are correct; CSP allows same-origin media only; no arbitrary filesystem read; linked output roots/run directories are rejected/ignored; render routes require an open project.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_render.py::test_render_routes_require_open_project`, `::test_artifact_unknown_run_key_and_traversal_are_rejected`, `::test_artifact_auth_is_required_and_paths_never_leak`, `::test_artifact_full_get_head_and_range_requests`, `::test_artifact_oversized_range_values_saturate_or_reject`, `::test_artifact_large_file_streams_without_read_bytes`, `::test_artifact_symlink_escape_is_rejected`, `::test_open_folder_uses_injected_opener_and_is_not_automatic`, `::test_open_folder_rejects_unknown_and_traversal_runs`, `::test_open_folder_failure_and_unsupported_platform_are_safe`, `::test_open_folder_rejects_symlink_escape`, `::test_render_output_root_link_is_rejected_for_run_and_discovery`, `::test_render_discovery_ignores_linked_run_directory`; `tests/test_app_file_policy.py` containment; `frontend/scripts/exportPresentation.checks.ts` open-folder errors; manual packaged WebView2 playback/open-folder/Explorer check (R-13). **Automation gap:** real Windows Explorer/open-folder and packaged WebView2 artifact behavior are runtime-unverified; tests use injected openers/clients.

### GUI05-QA-06 — Cross-project render conflict uses neutral messaging (CD-03)

- **Scenario:** Start a slow render in project A, switch to project B, inspect B's Export Workspace/preflight, attempt Render walkthrough, observe conflict copy, then switch back to A while A's render is still active.
- **Objective:** Verify the global single-render policy never attributes another project's render to the current project, returns no misattributed active job/progress, and explains the conflict neutrally.
- **Preconditions:** Two renderable projects A and B; slow render runner or real render in A; running app token/port; disposable state.
- **Steps:**
  1. Open project A and start a render; record job/run ID.
  2. Switch/create/open project B and open Export Workspace; inspect active-job/progress/preflight state and refresh.
  3. Attempt Render walkthrough in B; capture the 409 `render_already_running` error and displayed message.
  4. Switch back to A while A's render is active; verify progress/disabled start reattach; let A finish; verify A terminal result and that B shows no A result/active job.
- **Expected result:** B's render read model returns `activeJob: null` and displays no progress/result attributed to A; B's render attempt is refused by the global single-render policy (`render_already_running`) with the neutral message "Another render is already in progress. Wait for it to finish before starting a new render." (not "for this project"); B remains usable and shows no misleading active state; A still discovers/reattaches its active render and shows terminal completion/artifacts; after completion B can start a fresh render; no cross-project files or artifacts are written or presented.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `frontend/scripts/exportPresentation.checks.ts` neutral `render_already_running` copy assertion (`npm run check:export-presentation`); `tests/test_app_render.py::test_concurrent_render_is_refused_and_active_job_is_reported` (same-project refusal/activeJob read model); `vouchreel/app/rendering.py` project-scoped `_active_projects`/`latest` with global start refusal; manual/integrated cross-project walkthrough to be recorded. **Automation gap:** no cross-project render API/UI test exists in the suite (audit M-04); rendered UI cross-project state and real render reattachment are runtime-unverified (R-04, R-06).

---

## 8. GUI-06 — Narration Studio

> **PLANNED — TO BE REFINED AFTER IMPLEMENTATION**
>
> GUI-06.1 implements the Narration Studio workspace foundation (enabled navigation, foundational layout and honest empty states; see `docs/milestones/GUI-06.1_NARRATION_STUDIO_FOUNDATION_REPORT.md`). GUI-06.2 implements auditable script drafting, inspection, text editing, segment review-state resolution, explicit save with optimistic concurrency and read-only engine review findings (see `docs/milestones/GUI-06.2_NARRATION_SCRIPT_DRAFTING_EDITING_REPORT.md`). GUI-06.2.1 adds auditable review semantics (ready is derived from current content, never trusted from stored status), intentional omission (`disposition`/`omission_reason`) kept safely backward compatible, and honest ready/needs-review/omitted summary counts (see `docs/milestones/GUI-06.2.1_NARRATION_REVIEW_SEMANTICS_OMISSION_REPORT.md`). GUI-06.2.2 simplifies the save lifecycle: saving valid narration is explicit acceptance (no separate `Mark ready` action); saving intentional omission persists it as complete (see §11 of `GUI-06.2.1_NARRATION_REVIEW_SEMANTICS_OMISSION_REPORT.md`). GUI-06.2.3 refines the dashboard and workspace navigation: the Dashboard becomes a project command centre with clickable stage cards for Workflow, Narration, Verification, Presentation and Export (see `docs/milestones/GUI-06.2.3_DASHBOARD_NAVIGATION_REFINEMENT_REPORT.md`); Narration Studio opens in overview-first mode (no auto-selected segment); scroll resets to top on major workspace entry. GUI-06.2.4 is a visual-only dashboard polish pass (32px section rhythm, compact hero, recent-row focus/hover affordances, script-vs-attached-audio terminology, de-emphasized production-workflow reference; see `docs/milestones/GUI-06.2.4_DASHBOARD_VISUAL_POLISH_REPORT.md`). GUI-06.2.5 adds Export Workspace readiness integration with CLI-accurate blocker guidance and navigation-based preflight refresh (see `docs/milestones/GUI-06.2.5_EXPORT_READINESS_INTEGRATION_REPORT.md`). GUI-06.3.1 adds narration engine configuration (SAPI5/sherpa/provider selection, voice/model/speaker/lexicon settings, validation, persistence) with backend service, API routes and frontend Configuration section (see `docs/milestones/GUI-06.3.1_ENGINE_CONFIGURATION_REPORT.md`). GUI-06.3.2 adds the approval lifecycle (backend service, API route, Approval section, SAPI5 defaults, approval decoupled from synthesis settings; see `docs/milestones/GUI-06.3.2_APPROVAL_LIFECYCLE_REPORT.md` and `GUI-06.3.2_APPROVAL_PRESENTATION_FIX_REPORT.md`). GUI-06.3.3 adds narration synthesis and Narration Studio consolidation (non-cancellable tracked job, grounded per-segment audio read model with current/stale/missing/omitted freshness, three consolidated primary sections: Overview &amp; Readiness, Narration Script &amp; Approval, Narration Configuration &amp; Synthesis; approval integrated into the Script section without changing its backend lifecycle; functional Proceed to Export navigation through the existing workspace navigation; see `docs/milestones/GUI-06.3.3_SYNTHESIS_REPORT.md`). Audio import from the GUI, timeline data and playback remain not implemented, so the acceptance cases below remain provisional and unexecuted. Provisional acceptance areas come from GUI-02 recon §15 (GUI-06), `docs/milestones/M2.7_ARCHITECTURE_RECONNAISSANCE.md`, `M2.10_ASSISTED_NARRATION_RECONNAISSANCE.md`, `docs/architecture.md` and narration engine modules/tests.

### GUI06-QA-01 — Script/segment editor with real status and provenance

- **Scenario:** Open Narration Studio for a project with narration script/config; inspect per-segment status/reasons/provenance; edit/import script and save/reload.
- **Objective:** Verify script editing round-trips safely and displays only real analysis states.
- **Preconditions:** Project with narration-relevant script/config; narration engine available; GUI-06.1/06.2/06.2.1/06.2.2 implemented.
- **Steps:**
  1. Inspect segment list and statuses (`ready`, `needs_review`, `omitted`) plus per-segment provenance, review reasons and overflow policy. No segment is auto-selected on entry — overview is shown first.
  2. Select a segment to open its editor; edit script text; save; reload and re-check engine statuses/reasons and hash-bound approval state.
  3. Check statuses/reasons match narration analysis for the current project.
- **Expected result:** Script round-trips through the single validated write path; each segment shows real status/reasons/provenance using the closed engine vocabulary; `needs_review` segments are actionable; a segment is never presented as Ready when its current content lacks narration text or readable uploaded audio (editing text invalidates acceptance until saved); saving valid narration text is explicit acceptance and returns the segment to Ready; saving empty narration keeps it Needs review; intentional omission is explicit, reversible, keeps identity/mapping, is excluded from synthesis, counts separately in summaries and is clearly distinct from `needs_review`; no fake text, timings or statuses; empty/unsupported states are honest. No separate Mark-ready action exists — Save accepts valid narration. Entering Narration Studio shows the segment list and summary first; selecting a segment opens its inspector.
- **Classification:** A. Automated, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** Automated implementation evidence (unexecuted acceptance): `tests/test_app_narration.py` application/route tests (including save acceptance, omission/restore, stale-write for disposition), `frontend/scripts/check-narration-draft.mjs` (`npm run check:narration-draft`), engine tests `tests/test_narration.py`, `tests/test_narration_script.py`, `tests/test_narration_alignment.py`; GUI-06.2.1/06.2.2 review-state and omission tests added to `tests/test_narration_script.py` and `tests/test_app_narration.py`. SAPI5 speech rate/volume defaults pre-filled in the Narration Studio Configuration section (frontend, `frontend/src/screens/NarrationStudio.tsx`). Import remains CLI-only; rendered UI is not browser-automated. Refine after implementation.

### GUI06-QA-02 — Approval panel and hash-bound invalidation

- **Scenario:** Approve narration, then edit script text (and separately workflow identity) and attempt synthesis.
- **Objective:** Verify approval is real, hash-bound and cannot be silently reused after changes.
- **Preconditions:** Synthesizable narration configuration with a valid approval state; GUI-06.2 script editing implemented; approval UI remains provisional.
- **Steps:**
  1. Inspect approval panel and `check_approval` output.
  2. Edit script text; observe approval badge and synthesis availability.
  3. Change workflow-affecting content; re-observe. Re-approve and retry.
- **Expected result:** `check_approval` result (validity/reasons) is shown verbatim; approval presentation is integrated inside the **Narration Script & Approval** section (no separate large Approval card), with Overview showing only a concise status; editing script or workflow identity invalidates approval, shows a stale state and blocks synthesis until explicit re-approval — and a stale approval never hides the re-approval action (GUI-06.3.2 presentation fix: banner green/amber/red/neutral by authoritative state, "Re-approve narration" enabled when stale with no blockers); changing synthesis settings (WPM/volume/voice/model) does **not** invalidate approval of unchanged content — it makes previously generated audio stale instead; unsaved script changes cannot be approved; blockers prevent approval; no auto-approval; engine/voice/TTS config and provider availability (SAPI/sherpa) are displayed honestly.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** Partial automated evidence: `tests/test_app_narration.py::test_editing_script_invalidates_hash_bound_approval`, `::test_external_workflow_change_is_visible_in_review`, `::test_saving_text_edit_invalidates_previous_review`, `::test_tts_save_and_retrieve_sapi_config`, `::test_tts_save_and_retrieve_sherpa_config`, `::test_tts_save_rejects_invalid_sapi_config`, `::test_tts_save_rejects_invalid_sherpa_config`, `::test_tts_save_rejects_invalid_options`, `::test_tts_digest_changes_when_settings_change`, `::test_tts_save_conflict_on_stale_document`; new GUI-06.3.2 approval tests `::test_approve_narration_requires_saved_script`, `::test_approve_narration_creates_hash_bound_approval`, `::test_approve_narration_with_saved_tts_config`, `::test_approve_narration_rejects_when_blockers_exist`, `::test_approve_narration_stale_after_script_edit`, `::test_approval_remains_valid_after_synthesis_setting_changes` (WPM/volume/voice keep approval; synthesis digest changes), `::test_approve_narration_omitted_segment_not_a_blocker`, `::test_approve_narration_api_contract`; decoupling tests `tests/test_narration_synthesis.py::test_synthesis_key_changes_with_voice_rate_volume_and_model_settings`, `::test_project_tts_change_keeps_approval_and_regenerates_stale_audio`, `::test_legacy_approvals_remain_valid_under_content_binding_only`; engine approval and review-state tests. Approval presentation lives inside the Narration Script & Approval section in `frontend/src/screens/NarrationStudio.tsx` (presentation derives from authoritative backend state; stale re-approval action always visible when eligible; technical hashes removed from user-facing view); focused checks `frontend/scripts/narrationApprovalPresentation.checks.ts` plus source-structure guards in `frontend/scripts/check-narration-approval-presentation.mjs` via `npm run check:narration-approval-presentation`; export blocker guidance updated in `frontend/src/screens/exportPresentation.ts`; rendered UI and WebView2 approval interaction are not browser-automated. Refine after implementation.

### GUI06-QA-03 — Synthesis, audio import and playback

- **Scenario:** Synthesize narration as a tracked job; import custom audio via native picker; inspect statuses and play audio through the app.
- **Objective:** Verify narration generation/import respects job, cache and provider realities and plays project-scoped audio.
- **Preconditions:** Approved narration; available TTS provider or import audio; GUI-06 implemented.
- **Steps:**
  1. Approve and synthesize; observe job/segment statuses.
  2. Import audio through native file picker.
  3. Play generated/uploaded audio and preview; test provider-missing/failure states.
- **Expected result:** Narration Studio renders exactly three primary sections in order — Overview &amp; Readiness, Narration Script &amp; Approval, Narration Configuration &amp; Synthesis; Overview shows real workflow-step, script-segment, ready-to-approve, omitted, configuration, approval and audio availability/freshness data in clearly separated status groups plus one state-derived next action (Edit narration, Configure narration engine, Approve narration, Review and re-approve, Synthesize audio, Proceed to Export); configuration and synthesis are logically distinct with separate **Save configuration** and **Synthesize audio** actions; synthesis is disabled while configuration has unsaved changes and explains the save-first requirement; synthesis runs through the tracked job runner; cached/generated/uploaded statuses and per-segment current/stale/missing/omitted freshness are displayed honestly; failures surface safely without losing existing audio; Proceed to Export navigates to the existing Export Workspace through the state-driven workspace navigation (never auto-renders) and explains blocked export readiness via authoritative preflight guidance; omitted/all-omitted narration is not treated as missing-audio failure; unavailable providers and missing engine dependencies are explained rather than dead controls; no playback/waveform/timeline controls are simulated.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** TTS engine configuration implemented in GUI-06.3.1: `tests/test_app_narration.py` TTS config tests; engine tests `tests/test_narration_synthesis.py`, `tests/test_tts_sapi_smoke.py`, `tests/test_tts_sherpa_*.py`, `tests/test_audio.py`; `docs/guides/KOKORO_SETUP.md`. GUI-06.3.3 implements GUI synthesis (non-cancellable tracked job, per-segment audio read model with current/stale/missing/omitted freshness, consolidated Configuration &amp; Synthesis section, separate Save configuration / Synthesize audio actions, unsaved-configuration gating, functional Proceed to Export navigation, omitted-segment synthesis/preflight handling): `tests/test_app_narration.py` synthesis tests (`test_synthesis_requires_approval`, `::test_synthesis_rejected_when_approval_stale`, `::test_synthesis_invalid_approval_rejected`, `::test_synthesis_missing_engine_config_rejected`, `::test_synthesis_unavailable_engine_rejected`, `::test_synthesis_job_success_and_audio_current`, `::test_synthesis_job_lifecycle_and_repeat_guard`, `::test_synthesis_settings_change_stales_audio_and_regenerates`, `::test_synthesis_script_edit_stales_audio`, `::test_synthesis_engine_failure_preserves_state`, `::test_synthesis_failure_preserves_existing_audio`, `::test_synthesis_omitted_segment_excluded`, `::test_synthesis_api_contract`); engine `test_synthesize_excludes_omitted_segments`, `::test_synthesize_all_omitted_without_tts` (including all-omitted export preflight without audio manifest); frontend synthesis/overview/navigation presentation and source-structure checks via `npm run check:narration-approval-presentation` (`frontend/scripts/narrationApprovalPresentation.checks.ts`, `frontend/scripts/check-narration-approval-presentation.mjs`), including Proceed to Export callback wiring. Audio import via native picker, playback, waveform and timeline remain unimplemented (GUI-06.4); rendered UI and WebView2 navigation/walkthrough are not browser-automated. Refine after implementation.

### GUI06-QA-04 — Timeline from real plan data; no fake waveform

- **Scenario:** Generate/obtain a timing plan from a real capture and inspect the narration timeline with preview audio; also inspect the no-timing state.
- **Objective:** Verify timeline geometry, statuses and playhead come from real plan/audio data.
- **Preconditions:** Capture/timing plan available (`plan.json`) and preview audio if produced; GUI-06 implemented.
- **Steps:**
  1. Open Narration Studio with no timing plan first; inspect state.
  2. With a timing plan, inspect scene windows, segment bars, slack/overflow statuses and preview playback synchronization.
  3. Look for waveform/peak data and confirm it appears only if real data exists.
- **Expected result:** Without timing, an honest "no timing yet" state is shown; with timing, timeline matches `build_managed_plan`/`plan.json` (absolute seconds, scene windows, closed status vocabulary); playhead stays synchronized with preview audio playback; waveform appears only if genuine peak data exists; no fabricated bars or media.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-06, decision D4/waveform; engine tests `tests/test_narration_alignment.py`. Refine after implementation.

---

## 9. GUI-07 — Recording Studio

> **PLANNED — TO BE REFINED AFTER IMPLEMENTATION**
>
> GUI-07 is not implemented. The `recording` section is currently disabled/Upcoming. Provisional acceptance areas come from GUI-02 recon §15 (GUI-07), `docs/milestones/M2.6_RECORDING_DESIGN.md`, engine recording/candidate tests, and the architecture. A real-browser manual test is the acceptance gate for recording.

### GUI07-QA-01 — Start/stop recording session on a dedicated worker

- **Scenario:** Configure URL/browser, start recording, interact in the launched browser, then stop and inspect finalized artifacts.
- **Objective:** Verify recording lifecycle respects thread affinity, real browser launch and honest session state.
- **Preconditions:** Recording-capable project/launch config; Playwright browser available; GUI-07 implemented; dedicated worker design.
- **Steps:**
  1. Set launch configuration and click Start recording.
  2. Confirm browser launches; interact with the page.
  3. Click Stop; inspect session state and `events.jsonl` finalization; navigate away/back during a session.
- **Expected result:** Recording session runs as a tracked job on a dedicated worker thread (no Playwright cross-thread calls); browser visibly launches; Stop closes/finalizes the session and event log; states (starting/recording/stopping/stopped/failed) are honest; session ownership survives UI navigation; no camera/audio meter is shown (out of scope).
- **Classification:** A. Automated, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Engine foundations `tests/test_recording.py`; design GUI-02 recon §15 GUI-07 and M2.6 recording design; real-browser manual gate. Refine after implementation.

### GUI07-QA-02 — Live session console shows only real events and timing

- **Scenario:** Observe console indicator, elapsed timer and live event feed while recording and interacting in the browser.
- **Objective:** Verify live feedback is real-time, event-driven and free of simulated data.
- **Preconditions:** Active recording session; GUI-07 implemented.
- **Steps:**
  1. Start recording and watch the console as real interactions are emitted.
  2. Compare displayed events with the session log; observe timer/pulse.
  3. Reload/renavigate during session if supported and inspect state.
- **Expected result:** Feed shows only real emitted/read events with auto-scroll; elapsed timer reflects real elapsed session time; recording indicator pulses only while active; no fabricated events or meters; console reflects current job/session state accurately after reload/navigation.
- **Classification:** B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-07 live console; refine after implementation.

### GUI07-QA-03 — Candidate review, edit persistence and validation

- **Scenario:** Stop recording; inspect candidate list; edit a candidate; reload; attempt to generate with a non-executable candidate.
- **Objective:** Verify candidates match real aggregation, edits persist safely, and invalid candidates are rejected.
- **Preconditions:** Recording session with captured events; disposable project destination; GUI-07 implemented.
- **Steps:**
  1. Review candidate list against aggregated log.
  2. Edit action/selector/value in review UI; save/reload (persistence sidecar as designed).
  3. Mark/produce a non-executable candidate and attempt to proceed/generate.
- **Expected result:** Candidate list matches real aggregation; review edits survive reload via persisted review data; candidate validity/readiness is shown truthfully; non-executable candidates are rejected with reasons; no fabricated steps appear.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-07, decision D6; engine foundations `tests/test_candidates.py`, `tests/test_workflow_generation.py`. Refine after implementation.

### GUI07-QA-04 — Generate project with explicit metadata and open in Workflow Editor

- **Scenario:** Complete a reviewed session, provide metadata explicitly, generate a project and open it in Workflow Editor.
- **Objective:** Verify generation never fabricates metadata/selectors, writes safely and flows into the next workspace.
- **Preconditions:** Reviewed candidates with at least one executable step; GUI-07 implemented.
- **Steps:**
  1. Attempt Generate without required metadata; then fill metadata explicitly.
  2. Generate into a fresh destination or update an existing project via the safe write path.
  3. Open the resulting project in Workflow Editor and inspect steps/selectors/assertions.
- **Expected result:** Generation requires explicit user metadata (never fabricated) and explicit destination/overwrite confirmation; reviewed edits/selectors are reflected; project writes use the validated creation/update path; resulting project opens (or offers guarded open) in Workflow Editor with accurate steps; no silent overwrite or placeholder values.
- **Classification:** B. Manual, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-07 and M2.6 design; engine tests `tests/test_workflow_generation.py`; real-browser manual gate. Refine after implementation.

---

## 10. Cross-GUI Integration

Shared lifecycle scenarios are covered once in their primary screen sections: sidecar partial-save recovery in GUI03-QA-10 (CD-01), cross-project verification isolation/stale-response protection in GUI04-QA-09 (CD-02), and cross-project render conflict messaging in GUI05-QA-06 (CD-03). The cases below reference those scenarios rather than duplicating them.

### XGUI-QA-01 — End-to-end authoring and export journey across implemented workspaces

- **Scenario:** Create/open a project, edit workflow, shape presentation, save, reload app, run verification, inspect results and overview, then run preflight and render and inspect the result.
- **Objective:** Prove GUI-01–05 cooperate through one project document and real engine outputs.
- **Preconditions:** Disposable project (or created via GUI-01 flow) with reachable start URL/browser and working render environment for the render leg; packaged Windows build for final runtime evidence.
- **Steps:**
  1. Create or open a project; edit a step and caption in Workflow Editor; save.
  2. Reorder/edit scenes and branding in Presentation Editor; save.
  3. Reload/reopen the project; confirm Overview/Dashboard facts.
  4. Run Verification; inspect outcome matrix and stale/nav links.
  5. Open Export Workspace; refresh preflight; start Render walkthrough; observe progress to terminal completion; inspect output facts, video preview/typed artifacts and open-folder action.
- **Expected result:** Entire journey succeeds with zero page errors and no data/path loss; saved document remains single source of truth; Overview/recent reflect saved state; verification report corresponds to saved workflow hash; render preflight/result corresponds to the saved project and a fresh run directory; displayed facts (verification and render output/artifacts) trace to real data; no editor silently overwrites another's saved changes; unsaved drafts never enter verification or render.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Backing service tests across `tests/test_app_projects.py`, `test_app_workflow.py`, `test_app_presentation.py`, `test_app_verification.py`, `test_app_render.py`; prior integration reports `GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md` and GUI-03 report; GUI05 recon/`docs/CROSS_GUI_LIFECYCLE_AUDIT.md`; manual integrated run to be recorded. **Automation gap:** no browser-level end-to-end test; real render/verification legs are runtime-unverified (R-03, R-04).

### XGUI-QA-02 — Verification to Workflow step navigation with freshness and dirty guards

- **Scenario:** From a fresh report with a failing step, use "Open step N in Workflow Editor"; repeat with stale report, out-of-range step, and unsaved editor changes.
- **Objective:** Verify cross-workspace navigation lands on the correct step and respects freshness/dirty safeguards.
- **Preconditions:** Fresh report matching project; project with multiple steps; editable workflow/presentation.
- **Steps:**
  1. Click the step link from Verification.
  2. Confirm Workflow Editor opens with the step selected/focused.
  3. Make workflow/presentation dirty and repeat; test stale report/out-of-range step links.
- **Expected result:** Fresh in-range link opens Workflow Editor and focuses/selects the step; stale/unknown freshness or out-of-range steps do not navigate; leaving Verification with dirty editors triggers dirty guard; navigation preserves unsaved drafts when cancelled.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `frontend/scripts/verificationPresentation.checks.ts` (`canNavigateToWorkflowStep`); navigation/focus wiring in `VerificationEditor.tsx` / `App.tsx` / `Workspace.tsx`; manual integrated navigation. **Automation gap:** focus/selection behavior not browser-automated.

### XGUI-QA-03 — Cross-editor document coherence and stale protection

- **Scenario:** Work across Workflow and Presentation Editors on the same project, with external file modification in between; attempt saves from both.
- **Objective:** Verify both editors share the same document contract, stale protection and preservation rules.
- **Preconditions:** Disposable project with fields owned by both editors and unknown/untouched fields.
- **Steps:**
  1. Save a Workflow edit, switch to Presentation Editor, make an edit and save.
  2. Modify `workflow.yaml` externally while another editor is open/dirty; attempt save.
  3. Inspect saved YAML for unknown fields, assertions, observe, narration and relative paths; reopen.
- **Expected result:** Editors read the same document model; stale baseline is detected via document hash and requires explicit reload rather than blind overwrite; no-op saves don't write; combined edits preserve each other's fields and relative paths; only the single validated update path writes YAML; reopen reflects combined result.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_workflow.py` document/stale tests; `tests/test_app_presentation.py` stale/preservation assertions; `tests/test_app_persistence.py::test_update_preserves_relative_paths_and_unrelated_fields`; manual cross-editor walkthrough.

### XGUI-QA-04 — Multi-editor dirty guard on navigation and project close

- **Scenario:** Have unsaved edits in both Workflow and Presentation Editors; attempt navigation, project close, project switch and app/tab reload; save one and retry.
- **Objective:** Verify any dirty editor protects the user during app-level transitions.
- **Preconditions:** Open project; unsaved changes possible in both editors.
- **Steps:**
  1. Dirty both editors; trigger each leave/close/unload action; cancel then confirm.
  2. Save one editor so only the other is dirty; repeat.
- **Expected result:** Guard triggers whenever a tracked editor is dirty; cancel keeps drafts intact and stays; confirm leaves/discards as labelled; clean state exits without prompt; `beforeunload` warns while dirty. Confirm current scope: guard covers Workflow, Presentation and Narration editors (GUI-06.2); Export Workspace is read-only, while GUI-07 editor state must add its dirty state when implemented. Packaged window-close/`beforeunload` behavior is runtime-unverified (R-01).
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual UI walkthrough; `App.tsx` dirty guard wiring for Workflow/Presentation/Narration; GUI-03 report §3; packaged Windows window-close/beforeunload smoke (R-01). **Automation gap:** dirty-guard behavior is not browser-automated.

### XGUI-QA-05 — Shell/project metadata refresh across workspaces

- **Scenario:** Save changes in Workflow/Presentation and verify header, Overview, Dashboard recent state, verification runs and render results/staleness reflect the saved project; switch between projects.
- **Objective:** Verify app-wide state stays consistent, unsaved drafts never leak into verification or rendering, and project switching resets baselines without cross-project job bleed.
- **Preconditions:** Two openable projects; disposable edits and saved-file changes.
- **Steps:**
  1. Save edits; observe workspace header/overview/dashboard facts.
  2. Switch to another project and back; confirm editor baselines reset and no cross-project job state appears (cross-project verification/render isolation scenarios are covered by GUI04-QA-09 and GUI05-QA-06).
  3. Run verification and render right after an unsaved edit is present; confirm saved files are used and saved-file hash/stale banner updates after a later save.
- **Expected result:** Saved metadata refreshes in workspace/overview/dashboard without stale cache; switching projects loads fresh baselines and does not bleed drafts or job attribution; verification and render execute the saved project file (never unsaved drafts) and report the correct saved-file hash; saving after a run makes the old verification report/render result stale; best-effort refresh errors do not corrupt editor state.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `vouchreel/app/verification.py` worker reloads saved file; `vouchreel/app/rendering.py` saved-file hash/staleness; `App.tsx` post-save project refresh; navigation-based preflight refresh on Export Workspace section activation (`ExportWorkspace.tsx` section-lifecycle effect); `tests/test_app_api.py` lifecycle/document tests; `tests/test_app_render.py::test_saved_document_hash_staleness_after_project_edit`, `::test_second_attempt_hashes_updated_saved_document`; manual integrated check. **Automation gap:** frontend metadata refresh is not browser-automated; real UI saved-draft exclusion/runtime freshness is unverified (R-04, R-12).

---

## 11. App-wide UX and Scalability

### UX-QA-01 — Breadcrumbs and back navigation

- **Scenario:** Navigate Dashboard → project → each enabled workspace section and use breadcrumbs, including with unsaved edits.
- **Objective:** Verify orientation and navigation are consistent across the app.
- **Preconditions:** Open project with all implemented sections.
- **Steps:**
  1. Visit each enabled section; inspect breadcrumb trail/labels and click each level.
  2. Repeat from a dirty editor; confirm dirty guard behavior.
- **Expected result:** Breadcrumbs consistently show Dashboard > project > section (or matching implemented trail) with accurate names; links navigate to the correct level; dirty editors are guarded; disabled sections are not reachable via breadcrumbs; no dead links.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual inspection across Dashboard/Workspace; shell precedent in AN-06 audit. **Automation gap:** breadcrumb/navigation UI not automated.

### UX-QA-02 — Long collections, independent scrolling and selection reveal

- **Scenario:** Use a large project (many steps/scenes/cues/events/report entries/artifacts/keyframes) in a constrained window; scroll lists/panels and select offscreen items/validation links.
- **Objective:** Verify long collections remain usable and selection scrolling doesn't trap the page.
- **Preconditions:** Large disposable project or generated long collection; window near 960×760.
- **Steps:**
  1. Scroll pipeline/storyboard/inspector/report/artifact/keyframe collections independently.
  2. Select offscreen items and validation links; observe reveal behavior and page position.
  3. Edit inspector fields and confirm no auto-scroll.
- **Expected result:** Collections scroll independently without trapping the page; selecting/revealing items brings them into view with sticky-header/action-bar margins; already-visible selections don't jump; editing fields doesn't scroll; UI remains responsive with large collections.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `frontend/scripts/workflowDraft.checks.ts` inspector visibility math and `frontend/scripts/layoutUtilities.checks.ts` collection reveal checks (`npm run check:layout-utilities`); manual stress pass. **Automation gap:** no large-project browser/performance test.

### UX-QA-03 — Sticky headers and action bars at narrow/short sizes

- **Scenario:** Scroll long editors in a narrow/short window and inspect top workspace header, bottom Save/Revert action bar and Export Workspace preflight/result cards.
- **Objective:** Verify sticky chrome and long action surfaces stay usable without obscuring content or controls.
- **Preconditions:** Long workflow/presentation content; rendered Export result/preflight content; narrow/short window.
- **Steps:**
  1. Scroll inspector to bottom/top; inspect header and action bar visibility.
  2. Inspect Export Workspace preflight facts/artifact actions at narrow widths for wrapping/overlap.
  3. Check status labels, button wrapping/stacking and accessibility of last fields/actions.
- **Expected result:** Sticky top header remains usable; sticky bottom action bar stays visible without covering the last fields (flow padding); Export preflight/output facts/action rows wrap without overlap; status/disabled states legible; controls wrap/stack without overlap; keyboard focus can reach all actions.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual visual check; shared `EditorActionBar` and CSS per GUI-03 report; Export output-facts responsive rules (`styles.css`, AN-REMEDIATION-01). **Automation gap:** no visual/sticky behavior automation.

### UX-QA-04 — Responsive layout and no horizontal overflow

- **Scenario:** Resize from ~1480px down to ~760px (including 960×760) across dashboard, create flow, workspace sections, all implemented editors and Export Workspace.
- **Objective:** Verify the app remains usable at the established narrow-window acceptance sizes with no overflow or page errors.
- **Preconditions:** Built frontend served by app; sample data in dashboard/recent, create flow, a project with multiple steps/scenes and a completed render/preflight state.
- **Steps:**
  1. Resize/viewport sweep across screens and open editors, including Export Workspace preflight, progress, artifacts and output facts.
  2. Check for horizontal overflow, clipped primary controls and overlapping elements; exercise dirty states.
- **Expected result:** No horizontal overflow or page errors from 1480px down to 760px; dashboard, create flow, workspace header, pipeline/storyboard, inspector, action bar, Export preflight/stage rail/artifact rows/output facts remain usable; dialogs/modals fit; action bar wraps/stacks.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual responsive sweep following AN-06 audit precedent (1480→760 / 960×760); Export output-facts responsive rules and checks (AN-REMEDIATION-01). **Automation gap:** no automated visual/responsive regression test.

### UX-QA-05 — Loading, empty, error and retry states

- **Scenario:** Exercise slow/failing API, missing project, no report, invalid report, no render yet, incomplete/malformed run manifest, unavailable preflight, failed save/stale and failed job across sections.
- **Objective:** Verify every data area handles non-happy states safely and recoverably.
- **Preconditions:** Running app; ability to simulate failure/corruption on disposable data.
- **Steps:**
  1. Observe loading states with delayed API (if feasible) and all empty states (no recent, no report, no render yet, no selection).
  2. Trigger error states (including save, verification, preflight, render, artifact/open-folder) and inspect messages/retry routes.
- **Expected result:** Each data area shows an honest loading indicator, explanatory empty state, safe actionable error and retry/reload path; no blank panes, fake placeholders or fabricated render/verification facts; error copy does not leak secrets/internals; boot error has Retry; failed saves/jobs preserve user work and allow recovery.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_api.py::test_api_error_shapes_are_safe`; app service error tests (`tests/test_app_projects.py`, `test_app_verification.py`, `test_app_render.py`, `test_app_presentation.py`); `frontend/scripts/exportPresentation.checks.ts` preflight/start/open-folder/output error checks; manual state matrix. **Automation gap:** React loading/error rendering not automated.

### UX-QA-06 — Terminology and honesty consistency sweep

- **Scenario:** Sweep all implemented screens and dialogs for labels/terminology and leftover placeholder or misleading copy.
- **Objective:** Verify the product reads consistently and honestly after multiple GUI slices.
- **Preconditions:** Open project with representative content; all implemented sections reachable.
- **Steps:**
  1. Review labels: workflow "step" vs presentation "scene"/"storyboard", "Callouts" vs annotations/highlights, "authored holds", verification statuses, Export Workspace stage/preflight/output facts, upcoming sections.
  2. Check for stale copy such as "Not available in GUI-1"/"only project management is enabled in this milestone" on the remaining upcoming sections, Overview "next milestones"/"studio is being assembled" text, and any placeholder/implementation jargon leaking to users.
- **Expected result:** Terminology is consistent within each surface and truthful (e.g. callouts explained as saved annotations, authored holds labeled, verification statuses past-tense, render output facts trace to real results, no fabricated previews); stale copy on Recording/Narration/Overview is identified and scheduled for update as milestones land (L-08); labels match documentation/scope.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual copy review; `Workspace.tsx` Upcoming/Overview copy; `ExportWorkspace.tsx`/`exportPresentation.ts` copy; GUI-03 report terminology notes; Audit findings L-08. **Automation gap:** no copy snapshot test.

---

## 12. Master QA execution summary

### 12.1 Case counts and classifications

Total cases: **60** (57 retained from v1.0 + 3 dedicated cases: GUI03-QA-10, GUI04-QA-09, GUI05-QA-06). Classifications allow multiple labels, so A/B/C totals exceed 60. GUI-05 classifications are final against the implemented Export Workspace; only GUI-06–07 classifications remain provisional.

| Section | Cases | A. Automated | B. Manual | C. Integrated |
|---|---:|---:|---:|---:|
| GUI-01 Application Shell | 8 | 5 | 5 | 6 |
| GUI-02 Workflow Editor | 8 | 6 | 6 | 4 |
| GUI-03 Presentation Editor | 10 | 9 | 7 | 6 |
| GUI-04 Verification Editor | 9 | 8 | 7 | 4 |
| GUI-05 Render & Export Studio (implemented) | 6 | 6 | 5 | 5 |
| GUI-06 Narration Studio *(partially implemented; cases unexecuted)* | 4 | 4 | 3 | 1 |
| GUI-07 Recording Studio *(planned)* | 4 | 2 | 3 | 2 |
| Cross-GUI Integration | 5 | 2 | 4 | 4 |
| App-wide UX / Scalability | 6 | 2 | 6 | 0 |
| **Total** | **60** | **44** | **46** | **32** |

### 12.2 Current status snapshot

| Status | Count |
|---|---:|
| Planned | 60 |
| Not Run | 0 |
| Passed | 0 |
| Failed | 0 |
| Blocked | 0 |

All cases start as `Planned`. No execution pass for this checklist has been performed. Earlier milestone reports (AN-06, GUI-02.5, GUI-03), GUI-05 implementation tests/checks, CD-01/02/03 remediation tests and the Cross-GUI Lifecycle Audit targeted reproductions are evidence references only; they do not mark these consolidated cases passed. GUI-06 and GUI-07 cases remain provisional until those workspaces are implemented.

### 12.3 Existing automated coverage reused by this checklist

| Area | Existing automated coverage | Notes |
|---|---|---|
| GUI-01 shell/lifecycle | `tests/test_app_api.py` (auth, origin/host, lifecycle, project endpoints, static), `tests/test_app_projects.py` (create/preview/open/recent), `tests/test_app_persistence.py` | Backend/API contract strong; dashboard/form UI only indirectly covered. |
| GUI-01 layout utilities | `frontend/scripts/layoutUtilities.checks.ts` (`npm run check:layout-utilities`) | Pure functions: recent filtering/search and collection scrolling math. |
| GUI-02 Workflow | `tests/test_app_workflow.py`, `tests/test_app_persistence.py`, `frontend/scripts/workflowDraft.checks.ts` (`check:workflow-draft`) | Draft validation/serialization/status/inspector math automated in pure TS; React UI manual. |
| GUI-03 Presentation | `tests/test_app_presentation.py` (incl. CD-01 `test_sidecar_branding_persists_when_document_update_fails`), `tests/test_app_file_policy.py` sidecar/font containment, font/upload/dialog tests in `tests/test_app_api.py`, `frontend/scripts/presentationDraft.checks.ts` (`check:presentation-draft`) | Draft, sidecar branding partial-failure service recovery, containment, font upload and contrast logic covered; React partial-success reconciliation/visual layout/pickers manual. |
| GUI-04 Verification | `tests/test_app_verification.py` (incl. CD-02 cross-project isolation/switch/same-name tests), `tests/test_app_jobs.py`, `frontend/scripts/verificationPresentation.checks.ts` (`check:verification-presentation`, incl. identity/poll guards) and source guards in `check-verification-presentation.mjs` | Service/job/read-back, project-scoped active-job read model and presentation/identity helpers covered; React matrix/detail/project-switch UI manual. |
| GUI-05 Render & Export Studio (implemented) | `tests/test_app_render.py` (preflight, lifecycle/stages/capture, fresh dirs, manifests/atomic writes, failures/incomplete, saved-hash staleness, artifacts/range/streaming/security, open-folder, output-root links), `tests/test_app_file_policy.py`, `tests/test_app_jobs.py`, `frontend/scripts/exportPresentation.checks.ts` (`check:export-presentation`, incl. CD-03 neutral copy) | Backend/API and pure-helper coverage strong; tests use injected/fake runners/clients; React UI, real FFmpeg/Playwright render, packaged WebView2 playback and native Explorer remain manual/runtime-unverified. |
| GUI file/dialog foundation | `tests/test_app_dialogs.py` (typed outcomes, cancel/failure, single-flight, injected dispatcher, WinForms marshalling/filter), `tests/test_app_file_policy.py` (sidecar/font/output containment and link/traversal rejection), `tests/test_app_api.py` dialog/font endpoint tests, `frontend/scripts/dialogRequests.checks.ts` (`check:dialog-requests`) | Implements the audit's "GUI File/Dialog Foundation — Slice 1" P1 work (`72f2a52`, follow-up `05c1ac5`); no literal `GUI-File-01`/`GUI-File-02` IDs exist in repository docs. Packaged native pickers remain unverified (L-09). |
| GUI-06–07 *(planned)* | No GUI-level tests exist. Engine-level suites exist (`test_narration*.py`, `test_recording.py`, `test_candidates.py`, `test_workflow_generation.py`, `test_audio.py`, `test_tts_*.py`) | Not GUI acceptance; add GUI job/API/UI tests per slice when implemented. |
| Cross-GUI / UX | Shared pure helpers (draft/status/scroll/validation/export/dialog labels; verification identity guards); backend stale/preservation/saved-hash tests; CD-01/02 remediation tests | No browser E2E, React DOM, navigation, responsive, visual or native-runtime automation. |

### 12.4 Missing automation (not implemented in this task)

1. **No browser/React/WebView2 runtime tests** — there is no Playwright/Vitest/React Testing Library/WebView2 test harness in `frontend/`; frontend check scripts run pure TypeScript modules under Node, with source-text regression guards in some `.mjs` wrappers. They do not render React, drive a browser, open native dialogs or execute real FFmpeg/Playwright jobs. All visual, navigation, dirty-guard, responsive, project-switch UI and native-runtime checks remain manual unless future automation is added (L-01).
2. **Dirty guards, breadcrumbs, modals/navigation** — untested automatically (cases GUI01-QA-08, GUI02-QA-05, GUI03-QA-08/09 UI, GUI04-QA-04/06 UI, XGUI-QA-02/04, UX-QA-01/03/04/06); native window close/`beforeunload` is runtime-unverified (R-01).
3. **Frontend remediation branches and cross-project UI** — CD-01 partial-success reconciliation/message (`PresentationEditor.tsx`) has backend partial-failure coverage but no React/pure-TS test; CD-02 has backend isolation tests and pure identity/poll guards, but rendered project-switch UI/in-flight polling is manual; CD-03 neutral copy is pure-checked, while cross-project render read-model API coverage is absent (audit M-04) and UI state is manual (R-06).
4. **Verification UI detail/evidence rendering** — service and helper wording tested, but React matrix/detail layout and the absence of override controls are manual; text-only evidence capability remains L-02.
5. **Real engine and environment runs** — `tests/test_app_render.py` and `tests/test_app_verification.py` predominantly use injected/fake runners; real Playwright verification, real FFmpeg/browser render (including silent/audio variants), real output-fact/artifact comparisons and real Windows preflight environment/retry remain runtime-unverified (R-03, R-04, R-14).
6. **Packaged Windows checks** — native folder/YAML/font pickers (L-09, R-02), WebView2 H.264/AAC playback/artifact views/downloads and Explorer open-folder behavior (R-13), packaged app launch/boot recovery, and closing/restarting the desktop app during an active verification/render job (R-05; L-13, L-14) require explicit manual execution.
7. **Planned GUI-06–07 acceptance** — no automation exists yet; add per-slice tests (script/approval routes, synthesis/import/playback, timeline from real plan data, recording worker/session console, candidate persistence, project generation routes) when those workspaces land.

### 12.5 Recommended Master QA execution order (after GUI-07)

1. **Refine remaining planned sections:** when GUI-06/07 land, convert their cases from provisional to implemented expectations, update classifications/evidence, remove the planned banners and update counts in §12.1. (GUI-05 was reconciled in v1.1 and must not be reverted to provisional.)
2. **Automated focused pass:** run each affected pytest file and frontend check script (including `check:export-presentation` and `check:dialog-requests`), recording command/test node IDs against automated cases. Do not re-run the full backend suite for every milestone; a full suite may be reserved for final release if desired.
3. **Integrated/manual pass on a packaged Windows build:** execute C/B cases area by area (shell/lifecycle + native pickers → Workflow → Presentation incl. CD-01 → Verification incl. CD-02 → Export incl. CD-03, real render/facts/artifacts/playback/open-folder → cross-GUI → UX → mid-job shutdown/restart), capturing evidence in an execution log.
4. **Defect triage:** log failures in §14 defect register, fix/retest, record waiver/limitation decisions.
5. **Final review and sign-off:** verify all cases have statuses/evidence, confirm counts, and complete §15 sign-off.

---

## 13. Known limitations and accepted gaps

These are not failures of this unexecuted checklist; they are current implementation realities to account for during acceptance and future planning.

| ID | Limitation / gap | Affected cases / notes |
|---|---|---|
| L-01 | No automated browser/E2E/WebView2 UI test suite; frontend checks cover pure TS logic plus some source-text regression guards only. | Broad manual/integration burden; see §12.4. |
| L-02 | Verification evidence is text-only; no artifact endpoint/media viewer, so keyframes/events cannot be opened directly. Architecture increment B2 not implemented. | GUI04-QA-04. Decide whether text-only evidence is accepted for GUI-04 or requires a follow-up. |
| L-03 | Verification runs cannot be cancelled (no cooperative cancel hook in `verify_project`); concurrent runs refused. | GUI04-QA-08. UI intentionally offers no cancel. |
| L-04 | App-level dirty guard covers Workflow, Presentation and Narration Studio editors; Export Workspace is read-only. | GUI01-QA-08, XGUI-QA-04. GUI-07 editor remains to add its dirty state. |
| L-05 | Workflow Editor edits existing steps only; no add/delete/reorder step controls yet ("Steps can be added in a later editing step"). Architecture recon had proposed structural edits. | GUI02-QA-06. Requires product scope decision. |
| L-06 | No rendered video/frame preview in Presentation Editor; timeline shows authored holds only; branding preview is CSS swatch using browser fonts, not a rendered frame, and does not load uploaded font file. | GUI03-QA-08, GUI03-QA-07. |
| L-07 | Custom font upload copies immediately into project `fonts/`; reverting editor removes YAML reference but does not delete copied file (by design to avoid shared-copy loss). | GUI03-QA-06. |
| L-08 | Remaining upcoming sections (Recording Studio, Narration Studio), Upcoming panels and Overview still display stale wording ("Not available in GUI-1", "only project management is enabled in this milestone", "studio is being assembled", "next milestones"); section copy should be updated as milestones land. Export is enabled in the shell. | GUI01-QA-05, UX-QA-06. No code change in this checklist pass. |
| L-09 | Native file/folder/font pickers must be verified in a packaged Windows app; direct Python dev launch picker behavior is unverified. The file/dialog foundation (typed outcomes, single-flight, injected UI-thread dispatcher) is covered by unit tests only. | GUI01-QA-02, GUI01-QA-03, GUI03-QA-06; R-02. |
| L-10 | **Reconciled v1.2 (kept for traceability):** GUI-05 Render / Export Studio is implemented as the Export Workspace (Section 7 finalized). GUI-06 is partially implemented through GUI-06.2 (script drafting/editing; approval/synthesis/timeline remain unimplemented); GUI-07 remains unimplemented; Sections 8-9 are provisional. | Sections 7-9; audit L-10 documentation note resolved here. |
| L-11 | No dedicated GUI-04 implementation/acceptance report under `docs/milestones/`; verification behavior is documented via code, tests and architecture/M2.8 records. | Section 6 evidence trace; consider adding report during final QA. |
| L-12 | Verification report discovery honors `output/verification/` and its direct run subdirectories only; reports elsewhere (e.g. CLI default relative to another working directory) are not auto-discovered and the UI says so. | GUI04-QA-01/07. |
| L-13 | Render jobs cannot be cancelled (no cooperative engine hook); UI offers no cancel/percentage/ETA. Closing the app mid-render interrupts the daemon worker and leaves a non-reusable partial run directory that is ignored or reported as incomplete/failed, never as success. | GUI05-QA-02/04, GUI05-QA-06, XGUI-QA-01, R-04, R-05. User must start a fresh run after restart. |
| L-14 | Jobs are in-memory and worker threads are daemons; application shutdown does not cancel/join active verification or render jobs and restart has no active-job resume. | GUI04-QA-08, GUI05-QA-02, XGUI-QA-04, R-05. Closing during an active job loses tracking; no project-file corruption expected, partial run dirs may remain. |

---

## 14. Defect register and execution log template

### 14.1 Defect register

No defects recorded yet (execution pending). Add one row per failing case; link the case ID and keep defect IDs stable.

| Defect ID | Case ID | Severity | Summary | Build / Commit | Status | Notes / retest evidence |
|---|---|---|---|---|---|---|
| *DEF-YYYY-NNN* | *e.g. GUI02-QA-04* | *Blocker / Major / Minor* | *…* | *…* | *Open / Fixed / Deferred / Accepted* | *…* |

Severity guidance:

- **Blocker:** data loss/corruption, security/privacy breach, fabricated acceptance result, app unusable for core journey.
- **Major:** core journey broken or misleading (wrong persistence, stale report shown fresh, false success, missing honesty disclosure).
- **Minor:** visual/responsive/copy defect with workable path.

### 14.2 Execution log template

| Field | Value |
|---|---|
| Build / commit | |
| Branch | |
| OS / packaged app version | |
| Executor | |
| Date | |
| Environment notes | |
| Commands run & results | |
| Evidence location | |
| Summary (status counts) | Planned: / Not Run: / Passed: / Failed: / Blocked: |

---

## 15. Final sign-off

Sign-off is **pending** until the full checklist is executed on a release build after GUI-07 implementation. This v1.1 revision reconciles documentation only; it is not an execution pass.

| Item | Result |
|---|---|
| Build / commit accepted | |
| Total cases | 60 (57 retained + 3 dedicated CD-01/02/03 cases) |
| Passed / Failed / Blocked / Not Run / Planned | Pending (currently 60 Planned) |
| Open blocker defects | Pending |
| Open major defects | Pending |
| Accepted limitations/waivers (IDs) | Pending |
| Master QA recommendation | **Pending** (GO / NO-GO) |
| QA executor / date | |
| Product owner / release approver / date | |

**Decision rule:** GO requires zero open blocker/major defects unless explicitly waived and recorded above, all executed cases with recorded evidence, and explicit acceptance of known limitations (at minimum L-01 through L-14 as applicable). Any case still `Planned`, `Not Run` or `Blocked` must be listed as an exception with rationale.

---

## 16. Maintenance rules

1. **Keep implemented sections stable.** GUI-01–05 cases are grounded in current implementation. Modify/retire a case only when implementation or product requirements change, and record the reason in the change log.
2. **Refine remaining planned sections after implementation.** When GUI-06 or GUI-07 lands, replace the `PLANNED — TO BE REFINED AFTER IMPLEMENTATION` banner, refine provisional expectations/classifications against the actual implementation, add real evidence references, and update limitation L-10.
3. **Unique, stable IDs.** IDs (`GUI01-QA-01` … `GUI01-QA-08`, `GUI02-QA-01` … `GUI02-QA-08`, `GUI03-QA-01` … `GUI03-QA-10`, `GUI04-QA-01` … `GUI04-QA-09`, `GUI05-QA-01` … `GUI05-QA-06`, `GUI06-QA-01` … `GUI06-QA-04`, `GUI07-QA-01` … `GUI07-QA-04`, `XGUI-QA-01` … `XGUI-QA-05`, `UX-QA-01` … `UX-QA-06`) are never reused or renumbered. Retire with a note if a case no longer applies.
4. **Avoid duplicate checks.** If new automation fully covers a case, update its evidence/classification rather than adding a duplicate case. Add cases only for distinct user-visible risks or journeys.
5. **Never assert success without evidence.** Only set `Passed` with recorded build/evidence; use `Failed`/`Blocked` with defect/blocker records; do not mark planned/unimplemented capabilities passed.
6. **Update the summary counts.** Whenever cases/classifications/statuses change, update §12 tables and sign-off totals.
7. **Focused execution per milestone.** Reuse the focused test commands in §2.4; avoid running the exhaustive backend suite at every milestone. Reserve full-checklist execution (and optional full-suite release validation) for the final acceptance pass.
8. **Keep this document documentation-only.** Do not add app code, tests, fixtures or sandbox projects as part of checklist maintenance; if acceptance execution creates temporary disposable projects, keep them outside the repository and record only sanitized evidence paths.

### 16.1 Change history

| Date | Task | Version | Scope |
|---|---|---|---|
| 2027-01-01 | GUI-06.2 | 1.2 | Documentation-only reconciliation of GUI-06 provisional cases and limitations against the implemented Narration Studio script drafting/editing slice. Updates GUI-06 snapshot wording and QA-01/QA-02 automated-evidence references, dirty-guard scope and L-04/L-10; changes no acceptance case status from `Planned` and records no execution pass. |
| 2027-01-01 | GUI-QA-02 | 1.1 | Documentation-only reconciliation of the checklist against implemented GUI-01–05, the Export Workspace (GUI-05) and the Cross-GUI Lifecycle Audit remediation. Removes GUI-05 provisional/PLANNED status; finalizes GUI-05 cases and evidence references; adds dedicated CD-01 (`GUI03-QA-10`), CD-02 (`GUI04-QA-09`) and CD-03 (`GUI05-QA-06`) cases; refines XGUI/UX coverage and automation/limitation notes; reconciles file/dialog foundation status and L-10; recalculates counts (57→60 cases, all `Planned`). No app code, tests, build, commit or execution pass. |
| 2026-12-31 | Initial release | 1.0 | Baseline consolidated acceptance checklist for GUI-01–07 with provisional planned sections (57 cases, all `Planned`). |

---

*End of GUI Final Acceptance Checklist.*
