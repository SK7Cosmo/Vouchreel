# Vouchreel GUI-06.2.3 — Dashboard & Workspace Navigation Refinement Report

**Status:** Implemented — dashboard made actionable with project command centre, Narration Studio overview-first navigation, and scroll-position reset on workspace entry.
**Milestone:** GUI-06.2.3 (Dashboard & workspace navigation refinement)
**Branch:** `feature/gui-06-narration-studio`
**Date:** 2027-01-02
**Scope:** Dashboard interactivity, Narration Studio overview-first, scroll lifecycle. No changes to narration schema, review semantics, TTS, synthesis, or audio. All changes uncommitted; nothing committed or pushed.

---

## 1. Reconnaissance findings

### Dashboard
- `frontend/src/screens/Dashboard.tsx` rendered a static project summary: welcome text, recent projects list, and a non-clickable "production workflow" pipeline describing the studio stages (not project progress).
- The Dashboard received no project data — no `project` prop, no narration state, no verification state.
- Pipeline stage cards were purely descriptive, not interactive.
- When no project was open, Dashboard showed the same static content; when a project was open, the Dashboard was not rendered at all (the app showed the Workspace with Overview as default).

### Narration Studio
- `frontend/src/screens/NarrationStudio.tsx::applyState` auto-selected the first segment on load (`nextScript?.segments[0]?.id`), immediately opening the segment editor instead of presenting an overview.
- This differed from the intended "overview → explicit selection → inspector" pattern.

### Scroll position
- No scroll reset existed when navigating between workspace sections (`sectionId` changes in `App.tsx`).
- `window.scrollTo(0, 0)` was never called on section transitions, so entering a section could land at a previously scrolled position.

---

## 2. Dashboard improvements

### `frontend/src/screens/Dashboard.tsx`

**New props:**
- `project?: ProjectDetail | null` — the active project, when one is open.
- `onNavigate?: (section: SectionId) => void` — callback to navigate to a workspace section.

**Project command centre (shown when `project` is provided):**

A full-width section below the welcome area, titled with the project name and path, containing:

- **Command summary stats:**
  - Workflow steps (`project.stepCount`)
  - Validation status (`project.validation.valid` → "Valid"/"Problems", with problem count)
  - Narration segments — total, Ready, Needs review, Omitted (from `api.narration()`, fetched when project changes; shows "Not drafted" when no script, "Loading…" during fetch)
  - Approval blockers (from narration review), listed honestly when present

- **Open workspace stage grid:** five clickable stage cards:
  - Workflow Editor (`list` icon) → `onNavigate("workflow")`
  - Narration Studio (`mic` icon) → `onNavigate("narration")`
  - Verification (`shield` icon) → `onNavigate("verification")`
  - Presentation Editor (`presentation` icon) → `onNavigate("preview")`
  - Export Workspace (`export` icon) → `onNavigate("export")`

Each card has an obvious interaction affordance (hover state, arrow icon). Disabled when `onNavigate` is not provided.

**Narration data fetching:**
- `useEffect` calls `api.narration()` when `project` changes.
- Narration review summary (`ready`, `needs_review`, `omitted`) and `blockers` are displayed.
- Errors are swallowed silently — an unavailable script shows "Not drafted" rather than fabricating data.

**No-project view:** Unchanged — static welcome, recent projects, and pipeline description.

### `frontend/src/App.tsx`

- Passes `project={project}` and `onNavigate={navigateSection}` to `<Dashboard>`.
- When a project is open and the user clicks "Dashboard" in the sidebar, the Dashboard now renders the project command centre.

---

## 3. Narration Studio navigation changes

### `frontend/src/screens/NarrationStudio.tsx`

**Overview-first behavior:**
- `applyState()` no longer auto-selects the first segment on load.
- `setSelectedId(null)` is called instead, so the segment list and summary are shown without an open editor.
- The user explicitly selects a segment to open its editor (`selectSegment` → `setSelectedId(id)` + `requestInspectorScroll()`).
- Selecting a segment scrolls the inspector into view via the existing `useInspectorScroll` hook (unchanged).
- Save, revert, reload, dirty-state guard, `beforeunload`, omission, and restoration behavior are all preserved.

---

## 4. Scroll-position fix

### `frontend/src/App.tsx`

Added a `useEffect` that resets scroll to the top when `view` or `sectionId` changes:

```tsx
useEffect(() => {
  window.scrollTo(0, 0);
}, [view, sectionId]);
```

**Behavior:**
- Enter Dashboard → top
- Enter Overview → top
- Enter Narration Studio → top
- Enter Workflow Editor → top (overview)
- Select workflow step → inspector scrolls (preserved by `useInspectorScroll`, not reset)
- Select narration segment → inspector scrolls (preserved)
- Switch between major workspace sections → resets to new section's top
- Ordinary editing within a section → no scroll reset (sectionId unchanged)

Does not conflict with `useInspectorScroll` in Narration Studio, which only scrolls when a segment is explicitly selected.

---

## 5. Files modified

| File | Change |
|---|---|
| `frontend/src/screens/Dashboard.tsx` | Added `project` and `onNavigate` props; project command centre with clickable stage cards; narration state fetching via `api.narration()` |
| `frontend/src/App.tsx` | Passes `project` and `onNavigate` to Dashboard; scroll reset on `view`/`sectionId` change |
| `frontend/src/screens/NarrationStudio.tsx` | Removed auto-selection of first segment; overview-first on load |
| `frontend/src/styles.css` | Added styles for `.project-command-centre`, `.command-summary`, `.command-stat`, `.command-stages`, `.command-stage-btn`, etc. |

---

## 6. Verification results

- `npm run build` (`tsc --noEmit && vite build`) → clean
- `npm run check:narration-draft` → `narrationDraft checks passed`
- `python -m pytest tests/test_app_narration.py tests/test_narration_script.py` → 65 passed
- Full narration suite (5 files) → 148 passed
- New static assets generated: `index-DOXb2v7T.js`, `index-D9J6AJc6.css`; `index.html` references rebuilt bundles

---

## 7. Remaining limitations

- Acceptance cases in `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` remain `Planned`; no execution pass was recorded.
- Packaged WebView2 runtime verification not performed in this slice.
- Narration counts on the dashboard are fetched via `api.narration()` — if the backend is unavailable, "Not drafted" is shown (honest unavailable state).
- Verification and render state are not shown on the dashboard (no relevant data exposed by the current backend read model for those surfaces).
- Dashboard does not duplicate every workspace; it provides summary + navigation only.
- `examples/narration/script.yaml` user artifact left untouched.

---

## 8. Related documents

- `docs/milestones/GUI-06.1_NARRATION_STUDIO_FOUNDATION_REPORT.md`
- `docs/milestones/GUI-06.2_NARRATION_SCRIPT_DRAFTING_EDITING_REPORT.md`
- `docs/milestones/GUI-06.2.1_NARRATION_REVIEW_SEMANTICS_OMISSION_REPORT.md`
- `GUI-06.2.2_SUMMARY_REPORT.md`
- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`
