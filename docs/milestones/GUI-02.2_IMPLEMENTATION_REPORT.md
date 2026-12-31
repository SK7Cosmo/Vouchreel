# Vouchreel GUI-02.2 — Workflow Editor Overview: Implementation Report

**Status:** Implemented and verified against a real project; ready for user design review (not independently audited yet)
**Milestone:** GUI-02.2 (first visible Workflow Editor experience; depends on GUI-02.1)
**Branch:** `feature/build_GUI` (not merged, not pushed)
**Date:** 2026-12-31

---

## 1. Summary

The `workflow` workspace section is now a real, read-only **Workflow Overview** instead of the GUI-01 `Upcoming` placeholder. It loads the GUI-02.1 project document (`GET /api/projects/document`), renders the workflow as a **linear ordered pipeline** (dot-and-connector nodes in step order), and shows a **selected-step information panel** for the chosen step. All displayed values come from the saved project; nothing is executed, simulated, or inferred. Field editing and saving are deferred to GUI-02.3/02.4 as specified.

Verified live against the repository's real `examples/workflow.yaml` (11 steps): all steps render in order with correct action badges, captions, and factual flags (assertions/cues/annotations/keyframe/narration); selecting step 04 updates the detail panel with its actual selector, typed text, zoom and assertion.

## 2. Files changed

| File | Change |
|---|---|
| `frontend/src/types.ts` | Added `CaptionCueEntry`, `AnnotationEntry`, `AssertionEntry`, `WorkflowStepDetail`, `WorkflowCard`, `WorkflowProjectSettings`, `WorkflowDocument` — matching the GUI-02.1 response exactly, including nullable fields (`selector/text/url/transition/expected`, annotation `end`) and the raw `source` mapping |
| `frontend/src/api.ts` | Added `api.document()` (`GET /api/projects/document`); added a typed `api.updateDocument(patch, documentSha256?)` contract for the GUI-02.4 save flow (not yet invoked by any UI) |
| `frontend/src/screens/WorkflowEditor.tsx` | **New.** The read-only overview screen (see §4) |
| `frontend/src/screens/Workspace.tsx` | `workflow` section `enabled: true` (lock removed, same `SectionId` rail); renders `<WorkflowEditor projectName={project.name} />` for that section; Overview workflow-card footer copy updated from "Editing steps arrives…" to "Open Workflow Editor"; section description updated to neutral inspect/configure wording |
| `frontend/src/styles.css` | +248 lines: `.workflow-editor-*` / `.workflow-node-*` / `.workflow-pipeline*` / `.workflow-detail*` / `.workflow-group*` rules, reusing existing tokens/components (`.card`, `.chip`, `.mini-tag`, `.action-badge`, `.detail-list`, `.alert`, `.boot-bar`) and the existing 1180/640 breakpoints |
| `vouchreel/app/static/**` | Rebuilt frontend bundle (expected output of `npm run build`, tracked in this repo by GUI-01 convention) |

No backend files were modified in this slice. No dependencies added. GUI-01 screens (Dashboard, Create Project, shell) untouched except the two copy/enabled-flag lines noted above.

## 3. API integration

- `api.document()` calls the existing `call<T>()` helper, so it inherits the bearer-token header, JSON handling, `ApiError`/`errorMessage` behaviour, and in-flight supersession is handled in the component via a `requestId` ref (a slow earlier load cannot overwrite a newer one).
- Response contract consumed exactly as implemented in GUI-02.1: `{ document: null | WorkflowDocument }`. The component treats `null` as the no-project state rather than rendering an empty workflow.
- Errors are **not** swallowed: the failure state shows the server message with a working **Try again** retry, and states that the project file was not changed (the GET is read-only by construction).
- The raw `source` mapping is held in the type but **never rendered** as YAML in this slice.

## 4. UI components and interactions

`WorkflowEditor` (`frontend/src/screens/WorkflowEditor.tsx`):

| Element | Behaviour |
|---|---|
| Header | Eyebrow "Direct", project name as title, mono URL (ellipsis + `title`), `workflow.yaml · N steps · M assertions · K narrated` derived from actual data, existing "Valid project" chip |
| Pipeline card | `<ol>` of step buttons in workflow order; connecting gradient rail with a node dot per step; pad-formatted index; action-tone badge (same tones as Overview); caption/chapter/selector/URL headline; factual flags only (assertions count, cues count, annotations count, "narrated" when `hasNarration`, "keyframe" when `keyframe`) |
| Selected-step panel | `aria-current` on the selected node; panel (`aria-live="polite"`) shows caption, chapter, selector, URL, typed text, scroll distance (scroll steps), pause, zoom, transition (or "Project default"), highlight/cursor state, keyframe note, observed selectors, narration offset; grouped lists for assertions, timed cues, and annotations when present |
| Mobile/narrow | Below 1180 px the two columns stack and the pipeline becomes a height-capped scroll region; below 640 px the node rows tighten and the URL wraps |

State coverage implemented:

- **Loading:** card with "Loading the workflow for {project}…" and the existing boot bar (`aria-busy`).
- **Error:** alert with message + Try again (no silent empty workflow).
- **No project:** "No project is open" empty state (defensive; normally unreachable because the workspace requires an active project).
- **Empty workflow:** a dedicated empty state (defensive — the backend model requires ≥1 step, so this is unreachable for a loaded project; kept so the UI can never render a misleading blank).
- **Long workflows/content:** pipeline column scrolls (`max-height: min(62vh, 560px)`); captions ellipsis with `title`; selectors/URLs/text wrap with `break-all`.

## 5. Test commands and actual results

```
cd frontend && npm run build
→ tsc --noEmit clean; vite build OK (38 modules)

.\.venv\Scripts\python.exe -m pytest tests/test_app_api.py tests/test_app_projects.py tests/test_app_persistence.py tests/test_app_jobs.py tests/test_app_workflow.py -q
→ 35 passed
```

There is no frontend unit-test harness in this repo (`frontend/package.json` has no test script), so frontend verification is the TypeScript check + production build above, plus live browser verification (§6). No test infrastructure was added in this slice.

## 6. Live verification and screenshots (local only, not committed)

Screenshots were captured from the running application (built frontend served by `vouchreel.app`, project pre-opened: `examples/workflow.yaml`) using the in-app browser:

- `docs/screenshots/gui-02.2/01-workflow-overview-narrow.png` — header, context line, pipeline card at narrow width.
- `docs/screenshots/gui-02.2/02-step-selection.png` — step 04 (TYPE) selected; detail panel below shows selector `#task-title`, text "Approve campaign brief", zoom 1.40×, value assertion.

Both live under `docs/screenshots/` (git-ignored, confirmed via `git check-ignore` and `git status`).

Verified interactively during capture:

1. Sidebar **Workflow Editor** entry is enabled (no lock) and highlights when selected; breadcrumb reads Dashboard › examples › Workflow Editor.
2. All 11 real steps render in order with correct actions/captions/flags (10 assertions total, keyframe flags on steps 1,4,5,6,7,9,11).
3. Clicking step 04 updates the detail panel with that step's real configuration.
4. Browser console shows only the pre-existing GUI-01 findings (Google Fonts blocked by CSP — audit F-01; favicon 404). No errors from the new code.

## 7. Known limitations

- **Read-only.** No field can be edited and nothing can be saved yet (GUI-02.3/02.4). The detail panel says so explicitly.
- **Narrow-capture caveat:** the in-app browser viewport used for screenshots is ~560 px wide, so captures show the stacked responsive layout, not the two-column desktop layout. The two-column layout is the default ≥1180 px and uses the same components; a desktop-width capture should be taken during the audit (e.g. in the real pywebview shell or a wide window).
- **Error/no-project/empty states** are implemented and type-checked but were not live-captured: the error state requires the document request to fail while bootstrap succeeds (not reproducible without fault injection), and the other two are unreachable for a valid opened project.
- The detail panel sits **below** the pipeline in the stacked layout; on narrow windows a selection updates a panel that may be below the fold. Acceptable for a read-only overview; revisit in 02.3 when the panel becomes an editor.
- Pipeline captions ellipsis-truncate at narrow widths (full text is in `title` and in the detail panel).

## 8. Recommended next steps for GUI-02.3

1. Turn the detail panel into the step configuration editor: action select, selector/text/URL inputs, caption/chapter, pause/zoom/transition/highlight/keyframe controls, each labelled with help text using existing model semantics (e.g. zoom 1.00–1.65, transition overrides project default).
2. Keep edits in component state seeded from `document.source` step mappings (the GUI-02.1 round-trip design), so untouched fields and relative paths survive. `api.updateDocument` is already typed.
3. Add per-field client validation mirroring the model rules (click/type/hover/select require a selector; type/select require text) but treat the backend 400 (`details.errors`) as authoritative.
4. Surface step add/remove/reorder controls once editing exists; keep the linear pipeline metaphor.

---

*End of GUI-02.2 report.*
