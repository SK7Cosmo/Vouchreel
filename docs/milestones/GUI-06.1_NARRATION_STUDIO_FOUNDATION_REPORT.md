# Vouchreel GUI-06.1 — Narration Studio Foundation Report

**Status:** Implemented — frontend foundation only
**Milestone:** GUI-06.1 (Narration Studio foundation)
**Branch:** `feature/gui-06-narration-studio`
**Date:** 2026-01-01
**Scope:** Establish the Narration Studio workspace structure, navigation, visual hierarchy and honest empty states. No narration editing, approval, synthesis, playback, timeline rendering or backend changes.

---

## 1. Architectural constraints established during reconnaissance

- The existing workspace shell is state-driven (`App.tsx` owns `view`/`sectionId`; `Workspace.tsx` owns `workspaceSections` and section rendering). Enabling the `narration` entry makes it selectable from the existing sidebar and breadcrumb navigation without introducing a new router.
- The frontend API contract has **no narration read/write endpoints**. `ProjectDetail` exposes only workflow projections, including `hasNarration` (`bool(action.narration)`), `stepCount`, and project identity. `narration/script.yaml`, `narration/approval.json`, `narration/audio.json` and `narration/plan.json` are not reachable from the frontend.
- There is no narration job runner integration, no artifact/audio endpoint, no waveform data, and no timing-plan read model exposed to the GUI. `plan.json` is only produced by captures/render/preview jobs.
- `ProjectDetail.workflow[].hasNarration` is a saved-workflow fact (an audio path is assigned to the step). It is **not** approval or audio readiness and is not used as such.
- Shared GUI-02/GUI-03/GUI-04/GUI-05 presentation patterns were reused: `.card`/`.card-head`/`.card-kicker`, `.chip`, `.eyebrow`, `.overview-title`, `.verif-lede`/`.verif-head-copy`, `.upcoming-mark`, and existing design tokens. No second styling system or palette was introduced.
- Recording Studio remains disabled/Upcoming; no other workspace availability or navigation behavior changed.

---

## 2. Files created and modified

### Created

- `frontend/src/screens/NarrationStudio.tsx` — Narration Studio foundation workspace with project context and four reserved regions.
- `docs/milestones/GUI-06.1_NARRATION_STUDIO_FOUNDATION_REPORT.md` — this report.

### Modified

- `frontend/src/screens/Workspace.tsx` — imports and renders `NarrationStudio` for the `narration` section; sets `narration` section `enabled: true` (removes lock/Upcoming presentation while preserving the existing section id, label, eyebrow, icon and description).
- `frontend/src/styles.css` — adds a scoped `.narration-*` design-system extension (grid, context chips, reserved list, empty-state and readiness layout, responsive collapse at 1180px/640px).
- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` — snapshot/banner wording updated to note the GUI-06.1 foundation; all GUI-06 acceptance cases remain `Planned` with provisional classifications.
- `vouchreel/app/static/*` — production frontend build output refreshed via `npm run build`.

---

## 3. Workspace architecture and navigation changes

- `SectionId` contract is unchanged. The narration section keeps its existing label ("Narration Studio"), short label, icon (`mic`) and eyebrow ("Voice").
- `workspaceSections` now marks `narration.enabled = true`; `App.tsx` therefore no longer applies `is-future` or the lock affordance to it, and its active state/`aria-current` works through the existing sidebar mapping.
- `Workspace.tsx` renders `<NarrationStudio projectName={project.name} stepCount={project.stepCount} narratedStepCount={stats.narrated} />` for `sectionId === "narration"`, reusing the existing breadcrumb/top bar and project navigation.
- Existing workspace switching guard/dirty handling is unaffected; Narration Studio has no editable state yet and adds no dirty state.
- Recording Studio remains disabled/Upcoming. Workflow, Presentation, Verification and Export behavior is unchanged.

### Workspace layout

- **Header:** "Narration Studio" title, concise description, and factual project context chips derived from `ProjectDetail` (`project.stepCount` and the count of workflow steps with `hasNarration`).
- **Main column:**
  - **Script workspace** — explains the future one-segment-per-step script editor; honest empty state when no script data is connected.
  - **Timeline & preview** — reserved layout region for future timing/scene windows/playback; honest unavailable state with no fabricated waveform, duration, playback status or segments.
- **Side column:**
  - **Narration configuration** — reserved description of future voice/engine, synthesis and uploaded-audio areas; no inputs, buttons, toggles or disabled controls.
  - **Readiness** — restrained Script / Approval / Audio rows, each explicitly `Not reported`, with a note that readiness is not inferred.

---

## 4. Implemented empty states and data sources

| Region | Presentation | Data source / honesty basis |
|---|---|---|
| Project context chips | Workflow step count; steps with narration audio | `ProjectDetail.stepCount`; `ProjectDetail.workflow[].hasNarration` (saved-workflow fact only). Chips are labelled as project context from the saved workflow. |
| Script workspace | "No script data available here yet" empty state, card chip `Not connected` | No narration script API/read model exists in the frontend. Copy states data is not connected rather than claiming no script exists. |
| Narration configuration | Reserved description list with card chip `Reserved` | No voice/synthesis services or controls are connected. No interactive controls are rendered. |
| Timeline & audio preview | "No timing or audio preview yet" unavailable state, card chip `Unavailable` | No timing-plan or audio-preview read model/artifact endpoint exists. No waveform, duration, playhead, segments or playback state is rendered. |
| Readiness | Script / Approval / Audio each `Not reported` | No script/approval/audio readiness read model exists. Approval is never inferred from workflow or script presence. |

No controls or buttons are rendered in the workspace, so there are no dead affordances. Copy avoids YAML filenames, CLI commands and internal implementation jargon.

---

## 5. Verification commands and results

All commands were run on the working tree after implementation:

```powershell
cd frontend
npm run build
# tsc --noEmit clean; vite build succeeded (54 modules)
# ../vouchreel/app/static/index.html 0.83 kB
# assets/index-JgRcFCZQ.css 71.17 kB
# assets/index-CKslV0if.js 334.16 kB

npm run check:workflow-draft          # ALL WORKFLOW DRAFT CHECKS PASSED
npm run check:presentation-draft      # ALL PRESENTATION DRAFT CHECKS PASSED
npm run check:verification-presentation  # verification presentation checks passed
npm run check:export-presentation     # export presentation checks passed
npm run check:layout-utilities        # layout utility checks passed
npm run check:dialog-requests         # dialog request checks passed

python -m pytest tests/test_app_api.py -q   # 25 passed
```

Backend regression was limited to `tests/test_app_api.py` because no backend production contract was modified; only generated static assets under `vouchreel/app/static` changed, and the API/static-serving tests passed.

Manual visual inspection and packaged WebView2 runtime verification remain outstanding (consistent with the existing acceptance checklist's automation gaps).

---

## 6. Known limitations and deferred functionality

Deferred to subsequent GUI-06 slices (not implemented here):

- Script drafting/import, segment editing, validation and review reasons.
- Script generation/review payloads and segment CRUD/reordering.
- Approval display/hashing/invalidation and re-approval flow.
- SAPI/sherpa voice selection and TTS/synthesis configuration.
- TTS synthesis jobs, uploaded audio import and per-segment status.
- Timing-plan read model (`plan.json`), timeline segment bars, scene windows, slack/overflow and playhead synchronization.
- Audio preview playback and any waveform (waveform requires new peak-envelope backend data; must not be fabricated).
- Readiness computation/display from real script/approval/audio state.
- Dirty-state integration in the application-level leave guard when editing lands.

No backend endpoints, narration engine contracts, CLI behavior or worker/job infrastructure were touched.

---

## 7. Design decisions requiring product-owner input

1. **Readiness vocabulary:** the foundation uses a neutral `Not reported` status until real script/approval/audio state exists. Product may prefer a different neutral label (for example `Unavailable` or `Not connected`) when the final status model is defined.
2. **Project context scope:** the header currently shows workflow step count and steps with narration audio because those are the only narration-related facts in `ProjectDetail`. Additional context (for example script/audio file presence) requires a narration read model decision.
3. **Section description copy:** the existing `workspaceSections` description still describes the full future workspace ("Draft, review and approve the script, choose a voice and synthesize narration"). Confirm whether it should remain as roadmap orientation or be softened while features are still unavailable.
4. **Visual layout confirmation:** the foundation uses a two-column desktop layout (script/timeline main column, configuration/readiness side column) collapsing at 1180px. Confirm this matches the expected Narration Studio workspace hierarchy before GUI-06.2 adds editing controls.

---

*End of GUI-06.1 foundation report.*
