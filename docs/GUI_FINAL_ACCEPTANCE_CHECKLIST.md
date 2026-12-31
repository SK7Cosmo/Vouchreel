# Vouchreel GUI Final Acceptance Checklist

**Document status:** Master QA execution plan — not yet executed  
**Version:** 1.0 (covers GUI-01 through GUI-07, including provisional planned sections)  
**Date:** 2026-12-31  
**Scope:** Vouchreel desktop GUI — application shell, Workflow Editor, Presentation Editor, Verification Editor, and the planned Render / Export, Narration Studio and Recording Studio workspaces.

**Companion references**

- `docs/milestones/AN-06_GUI-01_PASS1_ACCEPTANCE_AUDIT.md`
- `docs/milestones/GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md`
- `docs/milestones/GUI-03_Presentation_Editor_IMPLEMENTATION_REPORT.md`
- `docs/milestones/GUI-02_WORKSPACE_ARCHITECTURE_RECONNAISSANCE.md` (§15 slice specifications)
- `docs/architecture.md`, `docs/roadmap/IMPLEMENTATION_PLAN.md`
- `docs/milestones/M2.6_RECORDING_DESIGN.md`, `M2.7_ARCHITECTURE_RECONNAISSANCE.md`, `M2.10_ASSISTED_NARRATION_RECONNAISSANCE.md`

---

## 1. Purpose and philosophy

This document is the consolidated, realistic acceptance checklist for the Vouchreel GUI. It is intended to be executed as the **final Master QA plan after GUI-07 lands**, while remaining useful for focused checks in the meantime.

Guiding principles:

1. **Actual implementation first.** GUI-01 through GUI-04 cases describe behavior that exists in the codebase today. They must not invent capabilities that are absent (for example, rendered video previews, verification media viewers, or Workflow step add/delete/reorder).
2. **Planned sections are explicitly provisional.** GUI-05, GUI-06 and GUI-07 are **not implemented**. Their sections are marked `PLANNED — TO BE REFINED AFTER IMPLEMENTATION`; acceptance areas are derived from architecture and design documents only.
3. **No fabricated acceptance.** Every displayed number, status, preview or control must trace to a real engine field, report or artifact. Checks that verify honesty (e.g. "no fake preview") are first-class acceptance checks.
4. **Evidence over assertion.** A case is not `Passed` until its evidence is recorded. This checklist starts with every case at `Planned`; earlier milestone test runs are references for existing coverage, not retroactive checklist execution.
5. **Reuse existing automation.** Prefer referencing existing backend tests and frontend pure-logic check scripts over duplicating them. Missing automation is identified, not implemented in this document.
6. **Realistic, meaningful checks.** Target roughly 50–60 end-to-end or risk-focused cases rather than exhaustive edge cases. This version contains **57 cases**.

---

## 2. Execution conventions

### 2.1 Classification

Multiple classifications are allowed per case.

| Code | Label | Meaning |
|---|---|---|
| `A` | `A. Automated` | Covered by an existing or planned automated check (pytest service/API test, Node check script, future browser test). Can be re-run without human judgement. |
| `B` | `B. Manual` | Requires human inspection/execution (visual layout, copy honesty, native OS dialogs, real browser recording, packaged app behavior). |
| `C` | `C. Integrated` | Requires an integrated walkthrough across real UI + API/engine state (often on the packaged app), verifying that parts work together. |

For planned GUI-05–07 sections, classifications are **provisional** and must be confirmed after implementation.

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
- **Full checklist execution:** after GUI-07 implementation and refinement, execute all sections on a single identified build. Options for planned sections must be refined first.
- **No baseline mutation:** acceptance runs should use disposable copies of projects. Do not pollute repository examples with test edits. If any acceptance fixture/sandbox is needed at execution time, create it outside version control and record its location; this checklist does not create fixtures.

Reference focused commands (existing):

```powershell
# Frontend pure-logic checks (Node; no browser automation)
cd frontend
npm run check:workflow-draft
npm run check:presentation-draft
npm run check:verification-presentation
npm run check:layout-utilities
npm run build

# Focused backend app tests
python -m pytest tests/test_app_api.py tests/test_app_projects.py `
  tests/test_app_persistence.py tests/test_app_jobs.py `
  tests/test_app_workflow.py tests/test_app_presentation.py `
  tests/test_app_verification.py tests/test_doctor.py -q
```

> Note: frontend check scripts exercise pure TypeScript modules (draft validation, serialization, status helpers, scrolling math, presentation labels). They do **not** render the React UI or drive a browser. See §10 for automation gaps.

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

- **Scenario:** Open a project and traverse the workspace sections, including attempts to enter disabled/upcoming ones.
- **Objective:** Verify navigation reflects only implemented workspaces and upcoming placeholders are honest.
- **Preconditions:** An open project.
- **Steps:**
  1. Visit Overview, Workflow, Presentation and Verification.
  2. Attempt to activate Recording, Narration and Export.
  3. Inspect placeholder copy and controls.
- **Expected result:** Enabled sections render real implemented content; disabled sections cannot be entered and show an honest Upcoming explanation; no placeholder controls, charts or simulated data appear; section labels correspond to actual implemented surfaces. Note any stale "Not available in GUI-1" wording as a terminology issue to update when sections land (limitation L-08) — do not change code in this QA pass.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Manual inspection of workspace shell; historical basis in `docs/milestones/AN-06_GUI-01_PASS1_ACCEPTANCE_AUDIT.md` (deferred sections). **Automation gap:** workspace navigation is not automated.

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

**Implementation basis:** retrospective — implemented in GUI-03 plus GUI-03.1 UX refinement and GUI-03.2 branding refinement. Includes storyboard reorder, scene presentation editing, cues/callouts, project presentation/audio settings, inline/sidecar branding with validated custom font upload, live CSS branding preview and contrast guidance, validation/save/stale/revert flows. No rendered video/frame preview exists; timeline shows authored holds only.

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
- **Evidence:** `tests/test_app_presentation.py::test_presentation_sidecar_branding_reference_is_preserved`, `::test_sidecar_branding_is_editable_without_touching_project_yaml`, `::test_presentation_validation_errors_reject_without_writing`; stale sidecar/document assertions in `tests/test_app_presentation.py`; historical basis GUI-03 report §2.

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

---

## 6. GUI-04 — Verification Editor

**Implementation basis:** retrospective — GUI-04.1 verification service/read model and Verification Editor exist with tests and UI, but no dedicated milestone implementation/acceptance report was found under `docs/milestones/` (limitation L-11). The editor reads `verification-report.json` verbatim, shows the five closed outcomes, guards stale reports, and only links to workflow steps when the report matches the current project. Verification runs as a non-cancellable tracked job. Evidence is text-only; there is no media/artifact viewer yet.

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
- **Expected result:** Active verification job is reattached/loaded on mount and polled until terminal; navigation does not lose job tracking; no cancel button is offered because verification has no cooperative cancel hook (cancellable=false); no simulated progress percentages; terminal state updates UI and refreshes report availability.
- **Classification:** A. Automated, C. Integrated
- **Status:** Planned
- **Evidence:** `tests/test_app_verification.py::test_concurrent_run_is_refused_and_failure_is_safe`; `tests/test_app_jobs.py` lifecycle/cancellation model; `vouchreel/app/verification.py` (cancellable=False, active-job check); manual integrated navigation. **Known limitation:** L-03.

---

## 7. GUI-05 — Render / Export

> **PLANNED — TO BE REFINED AFTER IMPLEMENTATION**
>
> GUI-05 is not implemented. The `export` section is currently disabled/Upcoming. The cases below are provisional acceptance areas derived from `docs/milestones/GUI-02_WORKSPACE_ARCHITECTURE_RECONNAISSANCE.md` §15 (GUI-05), `docs/architecture.md`, `README.md` and the roadmap. Classifications, steps, evidence and expected details must be refined when GUI-05 is implemented.

### GUI05-QA-01 — Preflight checklist reflects real readiness

- **Scenario:** Open Export for a project with real doctor and narration-approval conditions; inspect preflight before rendering.
- **Objective:** Verify preflight summarizes actual blockers/warnings instead of fabricated readiness.
- **Preconditions:** Project with known doctor state (e.g. missing dependency) and narration approval state; GUI-05 implemented.
- **Steps:**
  1. Open Export and inspect preflight items.
  2. Compare with doctor results and narration approval state.
  3. Resolve a blocker and refresh/reopen.
- **Expected result:** Preflight lists real doctor checks and narration approval state, distinguishes blocking failures from advisory warnings, explains how to resolve blockers, and updates when state changes; no hard-coded ready state.
- **Classification:** B. Manual, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design source: GUI-02 recon §15 GUI-05; existing engine foundation `tests/test_doctor.py` and narration approval tests. To be replaced by GUI-05 tests.

### GUI05-QA-02 — Render as tracked job with truthful stages and fresh run directory

- **Scenario:** Start a render and observe job state, stage indicators and capture progress; verify directory allocation.
- **Objective:** Verify rendering uses the shared job/run-directory infrastructure and reports only real progress.
- **Preconditions:** Renderable project; GUI-05 implemented.
- **Steps:**
  1. Start Render; observe job/stage states.
  2. Compare stage and capture `N/M` info with actual engine events/logs.
  3. Verify each attempt writes to a fresh empty run directory (never reuses non-empty dir); test duplicate/concurrent start behavior.
- **Expected result:** Render runs as a tracked job into a fresh empty run directory; non-empty directories are never reused; stage ladder reflects real stages (Preflight → Capture → Compose → Encode → Validate) and capture step `N/M` only if genuinely wired; no fabricated percentage (decision D3); job lifecycle states are accurate.
- **Classification:** A. Automated, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-05, decisions D3/B4; engine tests `tests/test_cli.py`, `tests/test_orchestration.py`, `tests/test_audio_render.py`. Refine after implementation.

### GUI05-QA-03 — Successful render: video preview and output facts

- **Scenario:** Complete a real render and inspect the output preview, facts and artifacts.
- **Objective:** Verify the finished deliverable is playable in the app and reported truthfully.
- **Preconditions:** Renderable project with working FFmpeg/browser; packaged Windows app (WebView2 codec check).
- **Steps:**
  1. Render to completion.
  2. Play `walkthrough.mp4` in the preview via the project-scoped artifact URL.
  3. Compare output facts (resolution, frame rate, decode validation, artifacts such as SRT/keyframes/events/report) with `validate_output` and files on disk.
- **Expected result:** `walkthrough.mp4` plays in the packaged app with working H.264/AAC support; output facts match `validate_output` (1920×1080, 30 fps, decode passed, etc.); available side artifacts are listed truthfully; completion state is clear.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-05 and WebView2 codec risk; requires render job lifecycle/`validate_output` passthrough/CSP media tests plus packaged-app playback check. Refine after implementation.

### GUI05-QA-04 — Render failure presentation

- **Scenario:** Force a render failure (e.g. bad selector, missing dependency, FFmpeg error) and inspect the UI/artifacts.
- **Objective:** Verify failures are honest, actionable and never presented as success.
- **Preconditions:** Project/setup that fails deterministically; GUI-05 implemented.
- **Steps:**
  1. Start render to failure.
  2. Inspect job state, error message and any failure artifact/log references.
  3. Confirm no success state or partial video is claimed as valid.
- **Expected result:** Job enters failed state with an actionable user-facing message; failure artifact/log is surfaced if produced; no completion/success presentation; run output remains diagnosable as designed; no leaked internals.
- **Classification:** B. Manual, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-05 error presentation; engine failure tests. Refine after implementation.

### GUI05-QA-05 — Output access and open-folder safety

- **Scenario:** Use the post-render open-folder action and probe artifact endpoint access controls.
- **Objective:** Verify local file/media access is explicit, authenticated and project-scoped.
- **Preconditions:** Completed render; running app token/port; GUI-05 implemented.
- **Steps:**
  1. Trigger "Open folder" and confirm it requires explicit user action.
  2. Request artifact endpoints without token, with traversal/outside-project paths and non-allow-listed files.
  3. Confirm same-origin media loads under CSP without broadening to arbitrary file access.
- **Expected result:** Opening Explorer happens only via explicit action; artifact endpoint requires auth, serves only allow-listed project-scoped artifacts and rejects traversal/outside paths; CSP allows same-origin media only; no arbitrary filesystem read.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: shared assertions GUI-02 recon §17.2, decisions D1/B7; new API security tests required. Refine after implementation.

---

## 8. GUI-06 — Narration Studio

> **PLANNED — TO BE REFINED AFTER IMPLEMENTATION**
>
> GUI-06 is not implemented. The `narration` section is currently disabled/Upcoming. Provisional acceptance areas come from GUI-02 recon §15 (GUI-06), `docs/milestones/M2.7_ARCHITECTURE_RECONNAISSANCE.md`, `M2.10_ASSISTED_NARRATION_RECONNAISSANCE.md`, `docs/architecture.md` and narration engine modules/tests.

### GUI06-QA-01 — Script/segment editor with real status and provenance

- **Scenario:** Open Narration Studio for a project with narration script/config; inspect per-segment status/reasons/provenance; edit/import script and save/reload.
- **Objective:** Verify script editing round-trips safely and displays only real analysis states.
- **Preconditions:** Project with narration-relevant script/config; narration engine available; GUI-06 implemented.
- **Steps:**
  1. Inspect segment list and statuses (`fits`, `overflow_blocked`, `needs_review`, etc.).
  2. Edit/import script text; save; reload.
  3. Check statuses/reasons match narration analysis for the current project.
- **Expected result:** Script round-trips through the single validated write path; each segment shows real status/reasons/provenance using the closed engine vocabulary; `needs_review` segments are actionable; no fake text, timings or statuses; empty/unsupported states are honest.
- **Classification:** A. Automated, C. Integrated *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-06; engine tests `tests/test_narration.py`, `tests/test_narration_script.py`, `tests/test_narration_alignment.py`. Refine after implementation.

### GUI06-QA-02 — Approval panel and hash-bound invalidation

- **Scenario:** Approve narration, then edit script text (and separately workflow identity) and attempt synthesis.
- **Objective:** Verify approval is real, hash-bound and cannot be silently reused after changes.
- **Preconditions:** Synthesizable narration configuration with a valid approval state; GUI-06 implemented.
- **Steps:**
  1. Inspect approval panel and `check_approval` output.
  2. Edit script text; observe approval badge and synthesis availability.
  3. Change workflow-affecting content; re-observe. Re-approve and retry.
- **Expected result:** `check_approval` result (validity/reasons) is shown verbatim; editing script or workflow identity invalidates approval, shows a stale state and blocks synthesis until explicit re-approval; no auto-approval; engine/voice/TTS config and provider availability (SAPI/sherpa) are displayed honestly.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-06 and dependency notes (§12.2: workflow edits invalidate approval); engine narration/approval tests. Refine after implementation.

### GUI06-QA-03 — Synthesis, audio import and playback

- **Scenario:** Synthesize narration as a tracked job; import custom audio via native picker; inspect statuses and play audio through the app.
- **Objective:** Verify narration generation/import respects job, cache and provider realities and plays project-scoped audio.
- **Preconditions:** Approved narration; available TTS provider or import audio; GUI-06 implemented.
- **Steps:**
  1. Approve and synthesize; observe job/segment statuses.
  2. Import audio through native file picker.
  3. Play generated/uploaded audio and preview; test provider-missing/failure states.
- **Expected result:** Synthesis/import runs through the job runner; cached/generated/uploaded statuses are respected and displayed; failures surface safely without losing work; audio is served via authenticated project-scoped artifact access; playback works in packaged WebView2; unavailable providers are explained rather than dead controls.
- **Classification:** A. Automated, B. Manual *(provisional)*
- **Status:** Planned
- **Evidence:** No implementation yet. Design: GUI-02 recon §15 GUI-06; engine tests `tests/test_narration_synthesis.py`, `tests/test_tts_sapi_smoke.py`, `tests/test_tts_sherpa_*.py`, `tests/test_audio.py`; `docs/guides/KOKORO_SETUP.md`. Refine after implementation.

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

### XGUI-QA-01 — End-to-end authoring journey across implemented workspaces

- **Scenario:** Create/open a project, edit workflow, shape presentation, save, reload app, run verification and inspect results and overview.
- **Objective:** Prove GUI-01–04 cooperate through one project document and real engine outputs.
- **Preconditions:** Disposable project (or created via GUI-01 flow) with reachable start URL/browser.
- **Steps:**
  1. Create or open a project; edit a step and caption in Workflow Editor; save.
  2. Reorder/edit scenes and branding in Presentation Editor; save.
  3. Reload/reopen the project; confirm Overview/Dashboard facts.
  4. Run Verification; inspect outcome matrix and stale/nav links.
- **Expected result:** Entire journey succeeds with zero page errors and no data/path loss; saved document remains single source of truth; Overview/recent reflect saved state; verification report corresponds to saved workflow hash; displayed facts trace to real data; no editor silently overwrites another's saved changes.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Backing service tests across `tests/test_app_projects.py`, `test_app_workflow.py`, `test_app_presentation.py`, `test_app_verification.py`; prior integration reports `GUI-02.5_INTEGRATION_ACCEPTANCE_REPORT.md` and GUI-03 report; manual integrated run to be recorded. **Automation gap:** no browser-level end-to-end test.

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
- **Expected result:** Guard triggers whenever either tracked editor is dirty; cancel keeps drafts intact and stays; confirm leaves/discards as labelled; clean state exits without prompt; `beforeunload` warns while dirty. Confirm current scope: guard currently covers workflow + presentation dirty only (L-04); future GUI-05–07 editors must add their dirty states.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual UI walkthrough; `App.tsx` dirty guard wiring and GUI-03 report §3. **Automation gap:** dirty-guard behavior is not browser-automated.

### XGUI-QA-05 — Shell/project metadata refresh across workspaces

- **Scenario:** Save changes in Workflow/Presentation and verify header, Overview, Dashboard recent state and verification runs reflect the saved project; switch between projects.
- **Objective:** Verify app-wide state stays consistent and unsaved drafts never leak into verification.
- **Preconditions:** Two openable projects; disposable edits.
- **Steps:**
  1. Save edits; observe workspace header/overview/dashboard facts.
  2. Switch to another project and back; confirm editor baselines reset.
  3. Run verification right after an unsaved edit is present; confirm saved file is used.
- **Expected result:** Saved metadata refreshes in workspace/overview/dashboard without stale cache; switching projects loads fresh baselines and does not bleed drafts; verification executes the saved project file (never unsaved drafts) and reports the correct hash; best-effort refresh errors do not corrupt editor state.
- **Classification:** B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** `vouchreel/app/verification.py` worker reloads saved file; `App.tsx` post-save project refresh; `tests/test_app_api.py` lifecycle/document tests; manual integrated check. **Automation gap:** frontend metadata refresh is not browser-automated.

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

- **Scenario:** Use a large project (many steps/scenes/cues/events/report entries) in a constrained window; scroll lists/panels and select offscreen items/validation links.
- **Objective:** Verify long collections remain usable and selection scrolling doesn't trap the page.
- **Preconditions:** Large disposable project or generated long collection; window near 960×760.
- **Steps:**
  1. Scroll pipeline/storyboard/inspector/report collections independently.
  2. Select offscreen items and validation links; observe reveal behavior and page position.
  3. Edit inspector fields and confirm no auto-scroll.
- **Expected result:** Collections scroll independently without trapping the page; selecting/revealing items brings them into view with sticky-header/action-bar margins; already-visible selections don't jump; editing fields doesn't scroll; UI remains responsive with large collections.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `frontend/scripts/workflowDraft.checks.ts` inspector visibility math and `frontend/scripts/layoutUtilities.checks.ts` collection reveal checks (`npm run check:layout-utilities`); manual stress pass. **Automation gap:** no large-project browser/performance test.

### UX-QA-03 — Sticky headers and action bars at narrow/short sizes

- **Scenario:** Scroll long editors in a narrow/short window and inspect top workspace header and bottom Save/Revert action bar.
- **Objective:** Verify sticky chrome stays usable without obscuring content or controls.
- **Preconditions:** Long workflow/presentation content; narrow/short window.
- **Steps:**
  1. Scroll inspector to bottom/top; inspect header and action bar visibility.
  2. Check status labels, button wrapping/stacking and accessibility of last fields.
- **Expected result:** Sticky top header remains usable; sticky bottom action bar stays visible without covering the last fields (flow padding); status/disabled states legible; controls wrap/stack without overlap; keyboard focus can reach all actions.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual visual check; shared `EditorActionBar` and CSS per GUI-03 report. **Automation gap:** no visual/sticky behavior automation.

### UX-QA-04 — Responsive layout and no horizontal overflow

- **Scenario:** Resize from ~1480px down to ~760px (including 960×760) across dashboard, create flow, workspace sections and both editors.
- **Objective:** Verify the app remains usable at the established narrow-window acceptance sizes with no overflow or page errors.
- **Preconditions:** Built frontend served by app; sample data in dashboard/recent, create flow, and a project with multiple steps/scenes.
- **Steps:**
  1. Resize/viewport sweep across screens and open editors.
  2. Check for horizontal overflow, clipped primary controls and overlapping elements; exercise dirty states.
- **Expected result:** No horizontal overflow or page errors from 1480px down to 760px; dashboard, create flow, workspace header, pipeline/storyboard, inspector and action bar remain usable; dialogs/modals fit; action bar wraps/stacks.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual responsive sweep following AN-06 audit precedent (1480→760 / 960×760). **Automation gap:** no automated visual/responsive regression test.

### UX-QA-05 — Loading, empty, error and retry states

- **Scenario:** Exercise slow/failing API, missing project, no report, invalid report, failed save/stale and failed job across sections.
- **Objective:** Verify every data area handles non-happy states safely and recoverably.
- **Preconditions:** Running app; ability to simulate failure/corruption on disposable data.
- **Steps:**
  1. Observe loading states with delayed API (if feasible) and all empty states (no recent, no report, no selection).
  2. Trigger error states and inspect messages/retry routes.
- **Expected result:** Each data area shows an honest loading indicator, explanatory empty state, safe actionable error and retry/reload path; no blank panes or fake placeholders; error copy does not leak secrets/internals; boot error has Retry; failed saves/jobs preserve user work and allow recovery.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** `tests/test_app_api.py::test_api_error_shapes_are_safe`; app service error tests (`tests/test_app_projects.py`, `test_app_verification.py`); manual state matrix. **Automation gap:** React loading/error rendering not automated.

### UX-QA-06 — Terminology and honesty consistency sweep

- **Scenario:** Sweep all implemented screens and dialogs for labels/terminology and leftover placeholder or misleading copy.
- **Objective:** Verify the product reads consistently and honestly after multiple GUI slices.
- **Preconditions:** Open project with representative content; all implemented sections reachable.
- **Steps:**
  1. Review labels: workflow "step" vs presentation "scene"/"storyboard", "Callouts" vs annotations/highlights, "authored holds", verification statuses, upcoming sections.
  2. Check for stale copy such as "Not available in GUI-1" on upcoming sections and any placeholder/implementation jargon leaking to users.
- **Expected result:** Terminology is consistent within each surface and truthful (e.g. callouts explained as saved annotations, authored holds labeled, verification statuses past-tense, no fabricated previews); stale copy is identified and scheduled for update as milestones land (L-08); labels match documentation/scope.
- **Classification:** B. Manual
- **Status:** Planned
- **Evidence:** Manual copy review; `Workspace.tsx` Upcoming copy; GUI-03 report terminology notes. **Automation gap:** no copy snapshot test.

---

## 12. Master QA execution summary

### 12.1 Case counts and classifications

Total cases: **57**. Classifications allow multiple labels, so A/B/C totals exceed 57. Counts include provisional classifications for GUI-05–07.

| Section | Cases | A. Automated | B. Manual | C. Integrated |
|---|---:|---:|---:|---:|
| GUI-01 Application Shell | 8 | 5 | 5 | 6 |
| GUI-02 Workflow Editor | 8 | 6 | 6 | 4 |
| GUI-03 Presentation Editor | 9 | 8 | 6 | 5 |
| GUI-04 Verification Editor | 8 | 7 | 6 | 3 |
| GUI-05 Render / Export *(planned)* | 5 | 3 | 4 | 3 |
| GUI-06 Narration Studio *(planned)* | 4 | 4 | 3 | 1 |
| GUI-07 Recording Studio *(planned)* | 4 | 2 | 3 | 2 |
| Cross-GUI Integration | 5 | 2 | 4 | 4 |
| App-wide UX / Scalability | 6 | 2 | 6 | 0 |
| **Total** | **57** | **39** | **43** | **28** |

### 12.2 Current status snapshot

| Status | Count |
|---|---:|
| Planned | 57 |
| Not Run | 0 |
| Passed | 0 |
| Failed | 0 |
| Blocked | 0 |

All cases start as `Planned`. No execution pass for this checklist has been performed. Earlier milestone reports (AN-06, GUI-02.5, GUI-03) document historical test/manual results, but they do not mark these consolidated cases passed; they are evidence references only.

### 12.3 Existing automated coverage reused by this checklist

| Area | Existing automated coverage | Notes |
|---|---|---|
| GUI-01 shell/lifecycle | `tests/test_app_api.py` (auth, origin/host, lifecycle, project endpoints, static), `tests/test_app_projects.py` (create/preview/open/recent), `tests/test_app_persistence.py` | Backend/API contract strong; dashboard/form UI only indirectly covered. |
| GUI-01 layout utilities | `frontend/scripts/layoutUtilities.checks.ts` (`npm run check:layout-utilities`) | Pure functions: recent filtering/search and collection scrolling math. |
| GUI-02 Workflow | `tests/test_app_workflow.py`, `tests/test_app_persistence.py`, `frontend/scripts/workflowDraft.checks.ts` (`check:workflow-draft`) | Draft validation/serialization/status/inspector math automated in pure TS; React UI manual. |
| GUI-03 Presentation | `tests/test_app_presentation.py`, font/upload/dialog tests in `tests/test_app_api.py`, `frontend/scripts/presentationDraft.checks.ts` (`check:presentation-draft`) | Draft, sidecar branding, font upload, contrast logic covered; visual layout/pickers manual. |
| GUI-04 Verification | `tests/test_app_verification.py`, `tests/test_app_jobs.py`, `frontend/scripts/verificationPresentation.checks.ts` (`check:verification-presentation`) | Service/job/read-back and presentation logic covered; React matrix/detail UI manual. |
| GUI-05–07 *(planned)* | No GUI-level tests exist. Engine-level suites exist (`test_cli.py`, `test_orchestration.py`, `test_audio_render.py`, `test_narration*.py`, `test_recording.py`, `test_candidates.py`, `test_workflow_generation.py`, `test_verification*.py`, `test_doctor*.py`) | Not GUI acceptance; must add GUI job/API/UI tests per slice. |
| Cross-GUI / UX | Shared pure helpers (draft/status/scroll/validation labels); backend stale/preservation tests | No browser E2E, navigation, responsive or visual regression automation. |

### 12.4 Missing automation (not implemented in this task)

1. **No browser/UI runtime tests** — there is no Playwright/WebView2 test harness in `frontend/`; frontend check scripts run pure TypeScript modules under Node. All visual, navigation, dirty-guard, responsive and native-picker checks remain manual unless future automation is added.
2. **Dirty guards, breadcrumbs, modals/navigation** — untested automatically (cases GUI01-QA-08, GUI02-QA-05, GUI03-QA-08/09 UI, GUI04-QA-04/06 UI, XGUI-QA-02/04, UX-QA-01/03/04/06).
3. **Verification UI detail/evidence rendering** — service and helper wording tested, but React matrix/detail layout and the absence of override controls are manual.
4. **Planned GUI-05–07 acceptance** — no automation exists yet; add per-slice tests as described in GUI-02 recon §15 and §17.1 (job lifecycles, artifact containment/CSP, stage callbacks, script/approval routes, candidate persistence, generation routes).
5. **Packaged Windows checks** — native file/folder/font dialogs, WebView2 H.264/AAC playback (future GUI-05) and packaged app launch require explicit manual execution.

### 12.5 Recommended Master QA execution order (after GUI-07)

1. **Refine planned sections:** convert GUI-05–07 cases from provisional to implemented expectations, update classifications/evidence, remove the planned banners, and update counts in §12.1.
2. **Automated focused pass:** run each affected pytest file and frontend check script, recording command/test node IDs against automated cases. Do not re-run the full backend suite for every milestone; a full suite may be reserved for final release if desired.
3. **Integrated/manual pass on a packaged Windows build:** execute C/B cases area by area (shell/lifecycle → Workflow → Presentation → Verification → GUI-05–07 → cross-GUI → UX), capturing evidence in an execution log.
4. **Defect triage:** log failures in §14 defect register, fix/retest, record waiver/limitation decisions.
5. **Final review and sign-off:** verify all cases have statuses/evidence, confirm counts, and complete §15 sign-off.

---

## 13. Known limitations and accepted gaps

These are not failures of this unexecuted checklist; they are current implementation realities to account for during acceptance and future planning.

| ID | Limitation / gap | Affected cases / notes |
|---|---|---|
| L-01 | No automated browser/E2E UI test suite; frontend checks cover pure TS logic only. | Broad manual/integration burden; see §12.4. |
| L-02 | Verification evidence is text-only; no artifact endpoint/media viewer, so keyframes/events cannot be opened directly. Architecture increment B2 not implemented. | GUI04-QA-04. Decide whether text-only evidence is accepted for GUI-04 or requires a follow-up. |
| L-03 | Verification runs cannot be cancelled (no cooperative cancel hook in `verify_project`); concurrent runs refused. | GUI04-QA-08. UI intentionally offers no cancel. |
| L-04 | App-level dirty guard currently covers Workflow and Presentation Editors only. | GUI01-QA-08, XGUI-QA-04. Future GUI-05–07 editors must add their dirty state. |
| L-05 | Workflow Editor edits existing steps only; no add/delete/reorder step controls yet ("Steps can be added in a later editing step"). Architecture recon had proposed structural edits. | GUI02-QA-06. Requires product scope decision. |
| L-06 | No rendered video/frame preview in Presentation Editor; timeline shows authored holds only; branding preview is CSS swatch using browser fonts, not a rendered frame, and does not load uploaded font file. | GUI03-QA-08, GUI03-QA-07. |
| L-07 | Custom font upload copies immediately into project `fonts/`; reverting editor removes YAML reference but does not delete copied file (by design to avoid shared-copy loss). | GUI03-QA-06. |
| L-08 | Disabled/upcoming sections display stale "Not available in GUI-1" wording; section copy should be updated as milestones land. | GUI01-QA-05, UX-QA-06. |
| L-09 | Native file/folder/font pickers must be verified in packaged Windows app; direct Python dev launch picker behavior not verified (per GUI-03 report). | GUI01-QA-02, GUI01-QA-03, GUI03-QA-06. |
| L-10 | GUI-05 Render / Export, GUI-06 Narration Studio and GUI-07 Recording Studio are not implemented; sections disabled and all their checklist cases provisional. | Sections 7–9. |
| L-11 | No dedicated GUI-04 implementation/acceptance report under `docs/milestones/`; verification behavior is documented via code, tests and architecture/M2.8 records. | Section 6 evidence trace; consider adding report during final QA. |
| L-12 | Verification report discovery honors `output/verification/` and its direct run subdirectories only; reports elsewhere (e.g. CLI default relative to another working directory) are not auto-discovered and the UI says so. | GUI04-QA-01/07. |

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

Sign-off is **pending** until the full checklist is executed on a release build after GUI-07 implementation.

| Item | Result |
|---|---|
| Build / commit accepted | |
| Total cases | 57 (to be updated if planned sections refined) |
| Passed / Failed / Blocked / Not Run / Planned | Pending |
| Open blocker defects | Pending |
| Open major defects | Pending |
| Accepted limitations/waivers (IDs) | Pending |
| Master QA recommendation | **Pending** (GO / NO-GO) |
| QA executor / date | |
| Product owner / release approver / date | |

**Decision rule:** GO requires zero open blocker/major defects unless explicitly waived and recorded above, all executed cases with recorded evidence, and explicit acceptance of known limitations (at minimum L-01 through L-12 as applicable). Any case still `Planned`, `Not Run` or `Blocked` must be listed as an exception with rationale.

---

## 16. Maintenance rules

1. **Keep retrospective sections stable.** GUI-01–04 cases are grounded in current implementation. Modify/retire a case only when implementation or product requirements change, and record the reason in the change log.
2. **Refine planned sections after implementation.** When GUI-05, GUI-06 or GUI-07 lands, replace the `PLANNED — TO BE REFINED AFTER IMPLEMENTATION` banner, refine provisional expectations/classifications against the actual implementation, add real evidence references, and update limitation L-10.
3. **Unique, stable IDs.** IDs (`GUI01-QA-01` … `GUI07-QA-04`, `XGUI-QA-01` … `XGUI-QA-05`, `UX-QA-01` … `UX-QA-06`) are never reused or renumbered. Retire with a note if a case no longer applies.
4. **Avoid duplicate checks.** If new automation fully covers a case, update its evidence/classification rather than adding a duplicate case. Add cases only for distinct user-visible risks or journeys.
5. **Never assert success without evidence.** Only set `Passed` with recorded build/evidence; use `Failed`/`Blocked` with defect/blocker records; do not mark planned/unimplemented capabilities passed.
6. **Update the summary counts.** Whenever cases/classifications/statuses change, update §12 tables and sign-off totals.
7. **Focused execution per milestone.** Reuse the focused test commands in §2.4; avoid running the exhaustive backend suite at every milestone. Reserve full-checklist execution (and optional full-suite release validation) for the final acceptance pass.
8. **Keep this document documentation-only.** Do not add app code, tests, fixtures or sandbox projects as part of checklist maintenance; if acceptance execution creates temporary disposable projects, keep them outside the repository and record only sanitized evidence paths.

---

*End of GUI Final Acceptance Checklist.*
