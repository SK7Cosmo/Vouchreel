# Vouchreel GUI-06.2 — Narration Script Drafting & Editing Report

**Status:** Implemented — Narration Studio now supports auditable script drafting, inspection, text editing, segment review-state resolution and explicit save for a project's narration script.
**Milestone:** GUI-06.2 (Narration script drafting and editing)
**Branch:** `feature/gui-06-narration-studio`
**Date:** 2027-01-01
**Scope:** Script workflow only. Approval creation, voice/TTS selection, synthesis, audio import, timeline data, playback and waveform rendering are **not implemented** in this slice and remain reserved for later work (GUI-06.3 and beyond).

---

## 1. Architectural constraints established during reconnaissance

- `vouchreel.narration_script` owns the script schema (`NarrationScript` / `ScriptSegment`), hashing, drafting, mapping checks, approval-state checks and `approval_blockers`. GUI-06.2 keeps those rules in the engine; the application service is a thin adapter and translates engine/validation failures into safe application errors.
- The single write path remains `narration/script.yaml` for one project. Writes are atomic and deterministic; the GUI never edits YAML manually or exposes YAML text as an editing surface.
- The contract requires one segment per workflow step, with unique segment IDs and step mappings. Adding, removing or reordering segments in the editor would invent a different contract, so the GUI preserves identity, step mapping and order.
- Status is the engine-owned review vocabulary: `ready` or `needs_review`. A new draft is initially unsaved; its `needs_review` segments are actionable only through an explicit user review decision, never through silently invented text.
- `check_approval` / `approval_blockers` remain read-only here. Approval state and staleness are surfaced as review information; this slice does **not** approve, synthesize or re-approve anything.
- The GUI-06.1 two-column Narration Studio layout is retained. Loading, empty, unsaved, saved, validation-error, stale-conflict and save-failure states are wired; no fake timing, playback, waveform or provider-status data was introduced.
- No SAPI5, Kokoro/sherpa, model paths, speaker IDs or other synthesis controls were added. Those belong to GUI-06.3.

## 2. Backend design

### `vouchreel/app/narration.py`

`NarrationService` requires the locked active project session and exposes:

- **Current state** (`GET /api/projects/narration`)
  - Resolves `narration/script.yaml` through `resolve_project_reference` so project-relative containment, link/junction safety and path escaping are enforced before any read/write.
  - Returns availability, the relative script path, `scriptSha256` (byte hash used for optimistic concurrency), the loaded script payload and the engine review payload.
  - If a saved script exists but cannot be parsed/validated, returns the safe `invalid_narration_script` application error without leaking project paths.

- **Draft from evidence** (`POST /api/projects/narration/draft`)
  - Refuses to overwrite an existing script with `narration_script_exists`.
  - Calls the engine's deterministic evidence drafter (no model, network, API key or TTS). Evidence is not invented; missing/unsafe evidence produces empty `needs_review` segments.
  - Returns the candidate script plus a candidate review with `schema_version`, `generator`, approval state, `mapping_valid`, `validation_errors`, engine `approval_blockers`, `summary`, per-segment status/review reasons/overflow/provenance/audio and `action` association.
  - Writes nothing to disk. A draft is lost only when the user explicitly discards it.

- **Preview/review candidate** (`POST /api/projects/narration/preview`)
  - Validates and reviews a candidate against the current workflow without writing it, using the same shape as draft/current review.
  - Maps Pydantic failures directly to the narration script when present, and reports mapping errors when a candidate does not cover the current workflow.

- **Save** (`POST /api/projects/narration/save`)
  - Requires `scriptSha256` (`null` only for creating a new script).
  - Refuses stale writes with `stale_script` instead of overwriting another writer; a correct post-save response returns the new hash and review.
  - For an existing script, loads the current file and merges only editable/transitionable fields:
    - segment `id`, `step`, ordering, `overflow`, `provenance` and `uploaded_audio` are preserved from disk;
    - `schema_version` and `generator` are preserved from disk;
    - `text` is editable;
    - review status can only move `needs_review` → `ready`, clearing review reasons; arbitrary ready/needs_review rewriting is rejected;
    - adding/removing segments is rejected.
  - For a new script, requires the current workflow to map exactly once to all candidate segments, otherwise rejects the save before touching the filesystem.
  - Writes atomically with the engine's `write_script` and returns the saved state and engine review.

- **Read-only review**
  - Engine `review_script`, `script_mapping_errors`, `check_approval` and `approval_blockers` remain authoritative.
  - The saved review is the engine payload plus `blockers`; no application-layer rules are implemented a second time.
  - Candidate review is assembled from the same engine primitives for an unsaved draft, with the same keys as the saved review plus the candidate script.
  - Approval is shown verbatim as `{ state, reasons }`, never auto-approved and never converted into a synthesis control.

### Application and API registration

- `Application` now owns `self.narration = NarrationService(self.projects)`.
- `api.py` exposes:
  - `GET  /api/projects/narration`
  - `POST /api/projects/narration/draft`
  - `POST /api/projects/narration/preview`
  - `POST /api/projects/narration/save`
- All four routes require an open project and the existing local bearer token/Host/Origin policy. POST routes require JSON objects and enforce the existing body-size/content-type rules.

## 3. Frontend design

### `NarrationStudio.tsx`

- Preserves the two-column layout: script workspace and Timeline & preview in the main column; Configuration and Readiness in the side column. Collapses at 1180px and small screens as before.
- Receives the saved workflow summary (`index`, `action`, `caption`, `selector`, `chapter`) so every segment is visibly associated with its workflow step.

Script workspace states:

- **Loading** — honest loading panel, no fabricated script content.
- **Load error** — actionable error with Try again; project file untouched.
- **No script** — honest empty state with the explicit action **Draft script from evidence** and a clear explanation that the deterministic drafter does not guess labels, outcomes or success claims. Nothing is written until the user saves.
- **Draft candidate** — full script payload and engine review shown before any write; each segment is selectable; unsaved state is visible through the chip and `EditorActionBar`.
- **Saved/editing** — one segment per workflow step, ordered; selectable segment rows show step/action, text, review status, overflow and issue counts.
- **Save conflict** — stale script changed on disk; unsaved draft is preserved visually, saving is paused, and explicit Reload latest script restores the on-disk baseline after confirmation.
- **Save failure / validation errors** — error is shown without losing the draft; application-layer field errors are mapped back to segment/field rows and disable Save.

Segment editor capabilities:

- Edit narration text per segment.
- Display the workflow step association, caption (when present), workflow action, engine review status, review reasons, provenance kind/generator/evidence count, overflow policy and uploaded-audio reference (read-only; no import/upload action).
- Explicitly mark an empty/reviewed `needs_review` segment as `ready` when non-empty text or an uploaded audio file exists. This records the user's review decision only; it does not approve the script or synthesize audio.
- Revert one segment, or the whole script/draft, behind explicit confirmation dialogs.
- Add/remove/reorder controls are intentionally absent; identity and workflow mapping are preserved.
- Empty ready text is flagged as a warning that will block approval; empty `needs_review` text is allowed and remains actionable honestly.

Review and approval display:

- Script workspace shows a genuine engine review section: review summary, workflow/script mapping errors, approval blockers and a **Review draft** action. Unsaved edits are clearly excluded when the displayed review is stale.
- Readiness panel shows Script, Review, Approval and Audio as read-only, evidence-derived rows. Approval state/reasons come from `check_approval`; script/review issues come from the engine review/blockers. Audio remains honestly `Not reported`.
- No approval button, re-approval flow, synthesis, voice list, TTS provider availability or playback controls are present.

Persistence and navigation:

- `scriptSha256` is the concurrency token for save; a stale conflict is shown rather than overwriting.
- Dirty state (including an unsaved new candidate) is reported through `onDirtyChange`; `App.tsx` now guards Workflow, Presentation and Narration editors in the same discard dialog and `beforeunload` still warns while narration work is unsaved.
- `Workspace.tsx` keys the workspace remount by project path and passes workflow/dirty/saved callbacks into `NarrationStudio`.

### Timeline & preview and configuration

- Timeline & preview remains unavailable and shows no fake bars, waveforms, durations or playback state.
- Narration configuration remains reserved. It has no voice/engine/synthesis controls; script drafting never reads or mutates those values.

## 4. User capabilities

A user can now:

- Open Narration Studio and see whether `narration/script.yaml` exists.
- Draft a deterministic candidate script from workflow evidence; missing evidence yields `needs_review`, not invented copy.
- Inspect each segment's step, action, text, review status/reasons, provenance, overflow policy and uploaded-audio reference.
- Edit narration text inline and explicitly mark a reviewed `needs_review` segment `ready`.
- See workflow/script mapping mismatches, approval blockers and approval state/staleness as read-only, engine-derived findings.
- Save a new script or edit an existing one with stale-write protection; unrelated YAML fields are preserved by the existing project persistence path and the narration service never rewrites unrelated files.
- Revert segment-level or all edits with explicit confirmation.
- Navigate away with unsaved narration drafts protected by the application leave guard.
- Reload the latest script after an external change and accept that unsaved local edits are discarded, after confirming.

A user still cannot (by design):

- Import a script through the GUI (CLI import remains available).
- Add/delete/reorder segments in the editor.
- Approve, re-approve, choose SAPI/sherpa/model paths/speaker IDs or synthesize.
- Import audio files, generate timing plans, view waveforms or play narration audio.

## 5. Files created and modified

### New (GUI-06.2)

- `vouchreel/app/narration.py` — application-layer narration script adapter.
- `tests/test_app_narration.py` — service/API tests for draft/current/save/review/staleness/concurrency/path safety/routes.
- `frontend/src/screens/narrationDraft.ts` — pure draft-state/dirty/review-issue helpers.
- `frontend/src/screens/NarrationStudio.tsx` — functional script workspace, segment list/editor, review findings, readiness/config; Timeline remains unavailable.
- `frontend/scripts/check-narration-draft.mjs`
- `frontend/scripts/narrationDraft.checks.ts`
- `docs/milestones/GUI-06.2_NARRATION_SCRIPT_DRAFTING_EDITING_REPORT.md` — this report.

### Modified (GUI-06.2)

- `vouchreel/app/runtime.py` — register `NarrationService`.
- `vouchreel/app/api.py` — expose the four narration endpoints.
- `frontend/package.json` — add `check:narration-draft`.
- `frontend/src/api.ts` — typed narration API client and error payload support.
- `frontend/src/types.ts` — narration script/review state types.
- `frontend/src/screens/Workspace.tsx` — pass workflow/dirty/saved plumbing into `NarrationStudio`.
- `frontend/src/screens/NarrationStudio.tsx` — complete GUI-06.2 rework from GUI-06.1 empty-state foundation to functional script workspace.
- `frontend/src/App.tsx` — include narration in the app-level dirty guard.
- `frontend/src/styles.css` — script workspace/segment editor/review styling plus responsive layout.
- `vouchreel/app/static/index.html` — production bundle reference refresh.
- `vouchreel/app/static/assets/index-DR57jlt5.js` — refreshed production JavaScript bundle.
- `vouchreel/app/static/assets/index-CG09sKih.css` — refreshed production CSS bundle.
- Tracked production asset `index-CZr6mqW9.js` / `index-IMYuiFwX.css` were removed as the hashed bundle changed (same behavior as prior GUI milestones).
- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` — GUI-06 snapshot/QA-01/QA-02/dirty-guard/limitations updated without changing any acceptance status from `Planned`.

### GUI-06.1 foundation carried forward in the same uncommitted branch

- `frontend/src/screens/NarrationStudio.tsx` was created for GUI-06.1 and reworked in GUI-06.2.
- `frontend/src/screens/Workspace.tsx`, `frontend/src/styles.css`, `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`, static assets and `docs/milestones/GUI-06.1_NARRATION_STUDIO_FOUNDATION_REPORT.md` likewise contain GUI-06.1 changes.

The working tree remains intentionally uncommitted and contains both the GUI-06.1 and GUI-06.2 changes. Do not discard or revert without explicitly reviewing those files.

## 6. Persistence, conflicts and approval integrity

- **Atomic writes:** new scripts and edited scripts are written through the engine's deterministic `write_script`; the application service never performs partial/destructive YAML rewrites and preserves unrelated project fields.
- **Optimistic concurrency:** `scriptSha256` is computed over `narration/script.yaml` bytes. A stale token returns `stale_script`; after a successful save the client receives the new token.
- **Stale recovery:** the GUI keeps unsaved edits visible, pauses saving, explains what changed, and only Reloads latest script replaces the local draft after confirmation.
- **Identity:** segment IDs, step mapping, order, overflow, provenance, uploaded audio, `schema_version` and generator are preserved from the saved file; the GUI cannot add/remove/reorder segments.
- **Approval invalidation:** approval is hash-bound to script speech content/mapping and workflow identity. Saving changed text or review status invalidates a prior approval; changing a selector (or other workflow identity fields) is reported as stale; mapping mismatch is exposed as a validation error.
- **No auto-approval:** an edited script is never accepted as approved without an explicit future approval flow. Read-only approval reasons are shown verbatim.
- **Read-only review:** blockers and check approval may be refreshed with Review draft; engine results are not cached as success in the UI.
- **Path safety:** the service validates the script path through project-reference containment/link checks before reading or writing; malformed saved scripts produce sanitized errors instead of tracebacks or leaked paths.

## 7. Verification

Executed successfully during this milestone:

```text
python -m pytest tests/test_app_narration.py -q
# 12 passed

python -m pytest tests/test_narration_script.py tests/test_narration.py tests/test_narration_alignment.py tests/test_app_api.py tests/test_app_workflow.py -q
# 99 passed

cd frontend; npm run build
# tsc --noEmit && vite build passed; static bundle refreshed

npm run check:narration-draft      # narrationDraft checks passed
npm run check:workflow-draft       # ALL WORKFLOW DRAFT CHECKS PASSED
npm run check:presentation-draft   # ALL PRESENTATION DRAFT CHECKS PASSED
npm run check:verification-presentation # verification presentation checks passed
npm run check:export-presentation  # export presentation checks passed
npm run check:layout-utilities      # layout utility checks passed
npm run check:dialog-requests       # dialog request checks passed
```

Not executed:

- Real browser/WebView2 interaction pass for the new segment editor (no browser automation is added by this milestone).
- GUI06 acceptance cases; all remain `Planned` in `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`.
- Any approval, synthesis, playback or timing flow; no implementation exists yet.

## 8. Limitations and deferred work

- **Import UI is absent.** Plain-text/strict-YAML import and script replacement remain CLI concerns; the GUI draft action refuses to overwrite an existing script.
- **No structural editing.** One segment remains mapped to one workflow step, preserving the engine's contract; adding, deleting or reordering segments is deliberately unsupported.
- **Review reasons are not user-editable.** Reasons belong to the engine/review contract; users can only resolve `needs_review` to `ready` when text/audio requirements are met.
- **No automatic status conversion.** Typing text does not silently clear review reasons; the user must explicitly Mark ready.
- **Draft without events.** GUI-06.2 drafts from the saved workflow only; interactive click/type/select/hover labels generally remain `needs_review` until a future evidence picker/recording flow exists.
- **External workflow edits are not pushed live.** A script saved against an older workflow is detected on the next review/save/current read and surfaced as stale approval/mapping mismatch, not silently relabeled.
- **Timeline & preview remains reserved.** No `plan.json`, preview audio, playback state, waveform or durations are fabricated.
- **Audio remains report-only.** Uploaded-audio display is read-only; no import, upload, digest check UI or synthesis job exists yet.
- **Runtime verification gap.** Frontend checks compile pure TS logic, but the rendered segment editor has not been browser-tested in this environment.

## 9. Recommended GUI-06.3 dependencies

- **Approval flow service + UI** with explicit engine/TTS configuration (`create_tts_config` / `approve_script`) and provider availability checks; `approve_script` remains unused by the GUI today.
- **Synthesis job model/runner** wired to `synthesize_project`, with failure isolation, artifact lookup and progress reporting.
- **Imported-audio route/picker** and safe artifact delivery for `narration/step-XX/...` audio, including read-only status and manifest validation.
- **Timeline read model** from real `plan.json` (`preview_narration` / managed plan) with scene windows, absolute seconds and overflow behavior; no waveform unless genuine peak data is added.
- **Preview playback** via authenticated, project-scoped artifact streaming and WebView2 playback verification.
- **Readiness vocabulary alignment** before exposing final labels: script, review, approval, audio availability, synthesis state, timing/playback status.
- **Browser/integration evidence** for the complete approve → synthesize → preview → play journey, plus dirty-guard checks for any new editor-like state.
